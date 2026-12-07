"""Mac helper for the map robot: cut each premade square from Geofabrik here (Geofabrik lets home machines in, not the
build machines) and keep it on GitHub, where the robot looks first (kt/osm.py _download_ready).

Usage: .venv/bin/python 16_feed.py   (same order as 15_premake.py; safe to stop and run again; needs gh and osmium)
Each country file is deleted as soon as no square left needs it, so the Mac holds only a few GB at a time.
A square whose build already failed is started again once its piece is up.
"""
import importlib.util, json, math, subprocess, sys
from collections import Counter
from pathlib import Path

import geopandas
from shapely.geometry import box

import make_config
from kt.osm import ready_tag

HERE = Path(__file__).parent
REPO = "EricEj/kanyatrek-maps"
WORK = HERE / "work/feed"
DONE = HERE / "work/feed-done.txt"


def premake():
    spec = importlib.util.spec_from_file_location("premake", HERE / "15_premake.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def cells(p):
    """The squares in 15_premake.py's order: famous places, then India, then the USA."""
    out = sorted({(x, y) for w, s, e, n in p.PLACES.values() for x in range(w, e) for y in range(s, n)},
                 key=lambda c: list(p.PLACES).index(next(k for k, v in p.PLACES.items() if v[0] <= c[0] < v[2] and v[1] <= c[1] < v[3])))
    world = geopandas.read_file("zip://" + str(HERE / "work/naturalearth/ne_10m_admin_0_countries.zip"))
    for a3 in ("IND", "USA"):
        land = world[world.ADM0_A3 == a3].geometry.union_all()
        w, s, e, n = land.bounds
        out += [(x, y) for x in range(math.floor(w), math.ceil(e)) for y in range(math.floor(s), math.ceil(n))
                if land.intersects(box(x, y, x + 1, y + 1)) and (x, y) not in out]
    return out


def osmium(*a):
    subprocess.run(["osmium", *map(str, a)], check=True, capture_output=True)


def fetch(url):
    """A whole Geofabrik file, resumed until osmium can read all of it (a sleeping Mac cuts downloads short)."""
    f = WORK / url.rsplit("/", 1)[1]
    for _ in range(6):
        if f.exists() and subprocess.run(["osmium", "fileinfo", "-e", str(f)], capture_output=True).returncode == 0:
            return f
        subprocess.run(["curl", "-fsL", "--retry", "5", "-C", "-", "-o", str(f), url])
    raise RuntimeError(f"could not download {url}")


def gh(*a):
    return subprocess.run(["gh", *a, "-R", REPO], capture_output=True, text=True)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    p = premake()
    index = json.loads((HERE / "geofabrik-index.json").read_text())
    done = set(DONE.read_text().split()) if DONE.exists() else set()
    runs = json.loads(gh("run", "list", "-L", "5000", "--json", "displayTitle,conclusion").stdout or "[]")
    built = {r["displayTitle"].split()[-1] for r in runs if r["conclusion"] == "success"}
    todo = []
    for x, y in cells(p):
        rid = p.rid(x, y, x + 1, y + 1)
        if rid not in done and rid not in built:
            todo.append((x, y, rid, make_config.extracts(box(x, y, x + 1, y + 1), index)))
    need = Counter(u for *_, urls in todo for u in urls)
    print(len(todo), "squares to cut,", len(need), "Geofabrik files", flush=True)
    tags = set()
    for x, y, rid, urls in todo:
        tag = ready_tag(x)
        if tag not in tags:  # make the release once (an error just means it is there already)
            gh("release", "create", tag, "--title", f"Ready-cut map squares ({tag})", "--notes", "Cut by 16_feed.py; the build robot uses these first.")
            tags.add(tag)
        parts = []
        for i, u in enumerate(urls):
            part = WORK / f"{rid}_{i}.osm.pbf"
            osmium("extract", "-b", f"{x},{y},{x + 1},{y + 1}", "--strategy", "smart", "--overwrite", "-o", part, fetch(u))
            parts.append(part)
        out = WORK / f"{rid}.osm.pbf"
        if len(parts) == 1:
            parts[0].replace(out)
        else:  # files from different days hold different versions of border objects: keep the newest
            merged = WORK / f"{rid}.osh.pbf"
            osmium("merge", "--overwrite", "-o", merged, *parts)
            osmium("time-filter", "--overwrite", "-o", out, merged)
            for f in [merged, *parts]:
                f.unlink()
        r = gh("release", "upload", tag, str(out), "--clobber")
        out.unlink()
        if r.returncode:
            print(rid, "upload failed:", r.stderr.strip()[-100:], flush=True)
            continue
        with DONE.open("a") as f:
            f.write(rid + "\n")
        # Its build already failed (no data then): start it again now that the piece is up.
        if any(r["displayTitle"].split()[-1] == rid and r["conclusion"] == "failure" for r in runs):
            gh("workflow", "run", "build-region.yml", "-f", f"id={rid}", "-f", f"bbox={x},{y},{x + 1},{y + 1}")
            print(rid, "cut, restarted", flush=True)
        else:
            print(rid, "cut", flush=True)
        for u in urls:
            need[u] -= 1
            if need[u] == 0:
                (WORK / u.rsplit("/", 1)[1]).unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
