"""Shared Overpass helpers (osmnx) with retries across mirror endpoints."""
from __future__ import annotations

import time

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


def area_pbf(cfg):
    """Download the configured extracts once, clip each to the bbox and merge.

    Returns work/osm/area.osm.pbf (rebuilt when the bbox or the extracts change).
    """
    import json
    import subprocess

    w, s, e, n = bbox_tuple(cfg)
    urls = cfg["osm"]["pbf_urls"]
    stamp = work(cfg, "osm", "area.stamp.json")
    area = work(cfg, "osm", "area.osm.pbf")
    clips = []
    for url in urls:
        pbf = work(cfg, "pbf", url.rsplit("/", 1)[-1])
        if not pbf.exists():
            print(f"downloading {url} (one time, cached at {pbf})...")
            tmp = pbf.with_name(pbf.name + ".part")
            subprocess.run(["curl", "-fL", "--retry", "5", "--retry-all-errors", "-C", "-", "-o", str(tmp), url], check=True)
            tmp.rename(pbf)
        clips.append(pbf)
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


def features_from_pbf(cfg, filters: list[str], name: str) -> gpd.GeoDataFrame:
    """osmium tags-filter + export to a GeoDataFrame with every tag as a column.

    `filters` use osmium syntax, e.g. "nwr/highway", "nwr/natural=water,wetland".
    Adds `osm_id` like "w123".
    """
    area = area_pbf(cfg)
    filt = work(cfg, "osm", f"{name}.osm.pbf")
    seq = work(cfg, "osm", f"{name}.geojsonseq")
    _osmium("tags-filter", "--overwrite", "-o", filt, area, *filters)
    _osmium("export", "--overwrite", "-f", "geojsonseq", "--attributes=type,id", "-o", seq, filt)
    if not seq.read_bytes()[:4096].strip():  # nothing matched (e.g. no private land): osmium writes "\n"
        return gpd.GeoDataFrame({"osm_id": []}, geometry=[], crs=4326)
    gdf = gpd.read_file(seq)
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    gdf["osm_id"] = gdf["@type"].str[0] + gdf["@id"].astype(str)
    return gdf
