"""Shared Overpass helpers (osmnx) with retries across mirror endpoints."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import geopandas as gpd
import osmnx as ox

from .config import bbox_tuple, work


def configure_overpass(cfg) -> None:
    ox.settings.use_cache = True
    ox.settings.cache_folder = str(work(cfg, "osmnx_cache", "x").parent)
    ox.settings.requests_timeout = cfg["osm"]["overpass_timeout_s"]
    ox.settings.overpass_settings = f"[out:json][timeout:{cfg['osm']['overpass_timeout_s']}]{{maxsize}}"
    ox.settings.log_console = False


def fetch(cfg, tags):
    """Query each Overpass endpoint in turn with exponential backoff."""
    endpoints = cfg["osm"]["overpass_urls"]
    delay = 15
    last = None
    for attempt in range(cfg["osm"].get("retries", 6)):
        url = endpoints[attempt % len(endpoints)]
        ox.settings.overpass_url = url
        try:
            print(f"  {list(tags)} from {url} (attempt {attempt + 1})")
            return ox.features.features_from_bbox(bbox=bbox_tuple(cfg), tags=tags)
        except Exception as e:  # noqa: BLE001 - server busy / timeout / bad gateway
            if "No matching features" in str(e) or e.__class__.__name__ == "InsufficientResponseError":
                return gpd.GeoDataFrame(geometry=[], crs=4326)
            last = e
            print(f"    failed: {str(e).splitlines()[0][:120]}; retrying in {delay}s")
            time.sleep(delay)
            delay = min(delay * 2, 240)
    raise SystemExit(f"Overpass failed after retries: {last}")


# ---------------------------------------------------------------------------
# Downloaded .osm.pbf extracts (default source): reliable, no public API involved.

def _osmium(*args) -> None:
    import shutil
    import subprocess
    exe = shutil.which("osmium")
    if not exe:
        raise SystemExit("osmium not found: brew install osmium-tool")
    print("  $ osmium " + " ".join(str(a) for a in args))
    subprocess.run([exe, *map(str, args)], check=True)


READY = "https://github.com/EricEj/kanyatrek-maps/releases/download"


def ready_tag(w: float) -> str:
    """GitHub release that holds a square's ready-cut piece (one per 20° of longitude: a release holds at most 1,000 files)."""
    return f"areas-{int((w + 180) // 20)}"


def _download_ready(rid: str, w: float, area: Path) -> bool:
    import subprocess
    tmp = area.with_name("part-" + area.name)  # osmium tells the format from the name, so it must end in .osm.pbf
    url = f"{READY}/{ready_tag(w)}/{rid}.osm.pbf"
    r = subprocess.run(["curl", "-fsSL", "--retry", "3", "-o", str(tmp), url], capture_output=True, text=True)
    check = None if r.returncode else subprocess.run(["osmium", "fileinfo", "-e", str(tmp)], capture_output=True, text=True)
    if r.returncode or check.returncode:
        print(f"no ready-cut piece for {rid} ({url}): {(r.stderr if r.returncode else check.stderr).strip()[-200:]}")
        tmp.unlink(missing_ok=True)
        return False
    print(f"using the ready-cut piece for {rid}")
    tmp.replace(area)
    return True


def _download(url: str, pbf: Path) -> bool:
    """One extract: Geofabrik, then the same file on openstreetmap.fr. False if no copy could be had."""
    import subprocess
    tmp = pbf.with_name(pbf.name + ".part")
    fr = url.replace("https://download.geofabrik.de/", "https://download.openstreetmap.fr/extracts/")
    head, name = fr.rsplit("/", 1)
    # openstreetmap.fr names files like Geofabrik but with _ for -, and one folder up (europe/switzerland-latest).
    tries = [url, fr, f"{head}/{name.replace('-', '_').replace('_latest', '-latest')}", f"{head.rsplit('/', 1)[0]}/{name}"]
    for src in dict.fromkeys(tries):
        print(f"downloading {src} (one time, cached at {pbf})...")
        # Fail fast: Geofabrik refuses some build machines outright, and Overpass is the last resort anyway.
        if subprocess.run(["curl", "-fL", "--retry", "2", "--connect-timeout", "20", "-o", str(tmp), src]).returncode == 0:
            tmp.rename(pbf)
            return True
    tmp.unlink(missing_ok=True)
    return False


def _overpass_area(cfg, w, s, e, n, out: Path, depth: int = 0, until: float = 0) -> None:
    """The bbox straight from Overpass (no extract site needed); splits into quarters if a server says it's too big."""
    import subprocess
    q = (f"[out:xml][timeout:900][maxsize:2000000000];(nw({s},{w},{n},{e});"
         f"rel({s},{w},{n},{e})[type~\"^(multipolygon|route)$\"];);(._;>;);out body;")
    raw = out.with_suffix(".osm")
    # At most 20 minutes in all: a square Overpass can't give fails fast and is tried again later, instead of holding a build for hours.
    until = until or time.time() + 1200
    for i, ep in enumerate(cfg["osm"]["overpass_urls"] * 2):
        if time.time() > until:
            raise RuntimeError(f"Overpass gave nothing in 20 minutes for {w},{s},{e},{n}")
        print(f"  Overpass {ep} for {w},{s},{e},{n} (try {i + 1})")
        r = subprocess.run(["curl", "-sf", "-m", str(max(30, int(until - time.time()))), "-A", "KanyaTrek-pipeline", "-o", str(raw), f"{ep}/interpreter", "--data-urlencode", f"data={q}"])
        # A full answer ends with </osm>; a timed-out one carries a <remark> instead.
        if r.returncode == 0 and raw.exists() and b"</osm>" in raw.read_bytes()[-200:] and b"<remark" not in raw.read_bytes()[-2000:]:
            _osmium("sort", "--overwrite", "-o", out, raw)
            raw.unlink()
            return
        time.sleep(10 * (i + 1))  # servers take turns, so a down one costs little
    if depth >= 2:
        raise RuntimeError(f"Overpass could not give {w},{s},{e},{n}")
    mx, my, parts = (w + e) / 2, (s + n) / 2, []
    for j, (a, b, c, d) in enumerate([(w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)]):
        part = out.with_name(f"{out.stem}_{j}.osm.pbf")
        _overpass_area(cfg, a, b, c, d, part, depth + 1, until)
        parts.append(part)
    _osmium("merge", "--overwrite", "-o", out, *parts)


def area_pbf(cfg):
    """The map data for the bbox: the configured extracts, clipped and merged (or Overpass if no extract can be had).

    Returns work/osm/area.osm.pbf (rebuilt when the bbox or the extracts change).
    """
    import json

    w, s, e, n = bbox_tuple(cfg)
    urls = cfg["osm"]["pbf_urls"]
    stamp = work(cfg, "osm", "area.stamp.json")
    area = work(cfg, "osm", "area.osm.pbf")
    # The Mac helper (16_feed.py) cuts squares from Geofabrik at home and keeps them on GitHub: use that first, so a build
    # never depends on Geofabrik letting the build machine in or on Overpass being up.
    rid = cfg.get("area", {}).get("name", "")
    if os.environ.get("PBF_CACHE") and rid and _download_ready(rid, w, area):
        stamp.write_text(json.dumps({"bbox": [w, s, e, n], "ready": rid}))
        return area
    clips = []
    for url in urls:
        # PBF_CACHE: a folder the build robot keeps between builds, so one state is downloaded once, not once per square.
        cache = os.environ.get("PBF_CACHE")
        pbf = Path(cache, url.rsplit("/", 1)[-1]) if cache else work(cfg, "pbf", url.rsplit("/", 1)[-1])
        pbf.parent.mkdir(parents=True, exist_ok=True)
        if not pbf.exists() and not _download(url, pbf):
            clips = None
            break
        clips.append(pbf)
    if clips is None:
        key = {"bbox": [w, s, e, n], "overpass": True}
        if not (area.exists() and stamp.exists() and json.loads(stamp.read_text()) == key):
            _overpass_area(cfg, w, s, e, n, area)
            stamp.write_text(json.dumps(key))
        return area
    key = {"bbox": [w, s, e, n], "files": {str(p): p.stat().st_mtime for p in clips}}
    if area.exists() and stamp.exists() and json.loads(stamp.read_text()) == key:
        return area
    parts = []
    for i, pbf in enumerate(clips):
        part = work(cfg, "osm", f"clip_{i}.osm.pbf")
        _osmium("extract", "-b", f"{w},{s},{e},{n}", "--strategy", "smart", "--overwrite", "-o", part, pbf)
        parts.append(part)
    if len(parts) == 1:
        parts[0].replace(area)
    else:
        # Extracts from different days hold different versions of border objects: keep the newest.
        merged = work(cfg, "osm", "merged.osh.pbf")
        _osmium("merge", "--overwrite", "-o", merged, *parts)
        _osmium("time-filter", "--overwrite", "-o", area, merged)
    stamp.write_text(json.dumps(key))
    return area


def features_from_pbf(cfg, filters: list[str], name: str, keep: list[str] | None = None) -> gpd.GeoDataFrame:
    """osmium tags-filter + export to a GeoDataFrame with every tag as a column.

    `filters` use osmium syntax, e.g. "nwr/highway", "nwr/natural=water,wetland".
    Adds `osm_id` like "w123". `keep`: only these tags become columns. A city has thousands of different tags, and a
    column for each over every building ran the build machine out of memory.
    """
    area = area_pbf(cfg)
    filt = work(cfg, "osm", f"{name}.osm.pbf")
    seq = work(cfg, "osm", f"{name}.geojsonseq")
    _osmium("tags-filter", "--overwrite", "-o", filt, area, *filters)
    _osmium("export", "--overwrite", "-f", "geojsonseq", "--attributes=type,id", "-o", seq, filt)
    if not seq.read_bytes()[:4096].strip():  # nothing matched (e.g. no private land): osmium writes "\n"
        return gpd.GeoDataFrame({"osm_id": []}, geometry=[], crs=4326)
    if keep:
        import json
        slim, want = work(cfg, "osm", f"{name}.slim.geojsonseq"), {"@type", "@id", *keep}
        with open(seq, encoding="utf-8") as src, open(slim, "w", encoding="utf-8") as dst:
            for line in src:
                f = json.loads(line.lstrip("\x1e"))
                f["properties"] = {k: v for k, v in f["properties"].items() if k in want}
                dst.write(json.dumps(f, ensure_ascii=False) + "\n")
        seq = slim
    gdf = gpd.read_file(seq, datetime_as_string=True)  # OSM tags such as start_date=20225 are text, not dates
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    gdf["osm_id"] = gdf["@type"].str[0] + gdf["@id"].astype(str)
    return gdf
