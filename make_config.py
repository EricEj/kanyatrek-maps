"""Writes a pipeline config for any region: config.yaml's settings with the given bbox, the
OpenStreetMap extracts that cover it (smallest Geofabrik regions), the UTM zone from the bbox,
Microsoft buildings from every country there, and the satellite photos from the past year.

  python make_config.py <id> <min_lon> <min_lat> <max_lon> <max_lat> > config-<id>.yaml
"""
import datetime as dt
import sys
import time

import json
import random
from pathlib import Path
import requests
import yaml
from shapely.geometry import box, shape

INDEX = "https://download.geofabrik.de/index-v1.json"


def extracts(area, index) -> list[str]:
    """pbf URLs of the smallest Geofabrik regions (no sub-regions) that touch `area`."""
    feats = index["features"]
    parents = {f["properties"].get("parent") for f in feats}
    hits = [f for f in feats if f["properties"]["id"] not in parents and f.get("geometry")
            and shape(f["geometry"]).intersects(area)]
    # Big groups (us-west, alps, dach) also have no sub-regions: drop a file (biggest first) when the smaller ones already
    # cover its part of the square, so a square downloads the state, not a 3 GB group too. Neighbouring countries both stay.
    from shapely.ops import unary_union
    picked = sorted(hits, key=lambda f: -shape(f["geometry"]).area)
    for f in list(picked):
        rest = unary_union([shape(o["geometry"]) for o in picked if o is not f and shape(o["geometry"]).area < shape(f["geometry"]).area])
        if shape(f["geometry"]).intersection(area).difference(rest).area < area.area * 0.005:
            picked.remove(f)
    return sorted(f["properties"]["urls"]["pbf"] for f in picked)


def main():
    rid, *b = sys.argv[1:]
    w, s, e, n = map(float, b)
    if not (-180 <= w < e <= 180 and -85 <= s < n <= 85) or (e - w) * (n - s) > 1.5:
        sys.exit("bad bbox (max about 1.5 square degrees)")
    # A saved copy of the list (it rarely changes) saves asking the busy site on every build.
    saved = Path(__file__).parent / "geofabrik-index.json"
    for i in range(0 if saved.exists() else 10):  # the download site turns busy callers away for a while: wait longer each time (~25 min in all)
        try:
            r = requests.get(INDEX, timeout=120, headers={"User-Agent": "kanyatrek-pipeline"})
            break
        except requests.ConnectionError:
            if i == 9:
                raise
            time.sleep(30 * (i + 1) + random.uniform(0, 20))
    if saved.exists():
        index = json.loads(saved.read_text())
    else:
        r.raise_for_status()
        index = r.json()
    urls = extracts(box(w, s, e, n), index)
    if not urls:
        sys.exit("no OpenStreetMap extract covers this area (open sea?)")
    cfg = yaml.safe_load(open("config.yaml"))
    cfg["area"] = {"name": rid, "bbox": {"min_lon": w, "min_lat": s, "max_lon": e, "max_lat": n}}
    cfg["crs"] = "auto"
    cfg["paths"] = {"work": f"work-{rid}", "out": f"regions/{rid}", "layers": "layers"}
    cfg["osm"]["pbf_urls"] = urls
    cfg["buildings"]["microsoft_location"] = "any"
    today = dt.date.today()
    cfg["imagery"]["datetime"] = f"{today.replace(year=today.year - 1).isoformat()}/{today.isoformat()}"
    yaml.safe_dump(cfg, sys.stdout, sort_keys=False)


if __name__ == "__main__":
    main()
