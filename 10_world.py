"""Low-detail world basemap from Natural Earth (public domain), zoom 0-7.

Output: out/world.pmtiles with layers
  ocean, lakes, rivers, roads (scalerank), borders (country), states (admin-1 lines),
  cities (name, scalerank, pop), countries (label points: name),
  peaks (name, ele), ranges (mountain ranges, deserts and other regions: name)
Downloads are cached in work/naturalearth/.
"""
import json
import shutil
import subprocess
import sys

import geopandas as gpd
import requests
from shapely.geometry import Point

from kt.config import cli, out, work

NE = "https://naciscdn.org/naturalearth/10m/{kind}/ne_10m_{name}.zip"
SOURCES = {
    "ocean": ("physical", "ocean"),
    "lakes": ("physical", "lakes"),
    "rivers": ("physical", "rivers_lake_centerlines"),
    "roads": ("cultural", "roads"),
    "borders": ("cultural", "admin_0_boundary_lines_land"),
    "states": ("cultural", "admin_1_states_provinces_lines"),
    "cities": ("cultural", "populated_places_simple"),
    "countries": ("cultural", "admin_0_countries"),
    "peaks": ("physical", "geography_regions_elevation_points"),
    "ranges": ("physical", "geography_regions_points"),
}


def get(cfg, kind, name):
    dest = work(cfg, "naturalearth", f"ne_10m_{name}.zip")
    if not dest.exists():
        url = NE.format(kind=kind, name=name)
        print(f"  downloading {url}")
        r = requests.get(url, timeout=300, headers={"User-Agent": "kanyatrek-pipeline"})
        r.raise_for_status()
        dest.write_bytes(r.content)
    return gpd.read_file(f"zip://{dest}")


def minzoom_from_scalerank(sr, base=0, top=7):
    try:
        return int(max(base, min(top, round(float(sr) * 0.6))))
    except (TypeError, ValueError):
        return top


def to_geojson(gdf, path, props, minzoom_col=None):
    feats = []
    for _, r in gdf.iterrows():
        g = r.geometry
        if g is None or g.is_empty:
            continue
        p = {k: (None if r.get(k) != r.get(k) else r.get(k)) for k in props if k in r}
        f = {"type": "Feature", "geometry": g.__geo_interface__, "properties": p}
        if minzoom_col:
            f["tippecanoe"] = {"minzoom": minzoom_from_scalerank(r.get(minzoom_col))}
        feats.append(f)
    path.write_text(json.dumps({"type": "FeatureCollection", "features": feats}, default=str))
    return len(feats)


def main():
    cfg = cli(__doc__)
    d = work(cfg, "naturalearth", "x").parent
    layers = {}
    for layer, (kind, name) in SOURCES.items():
        gdf = get(cfg, kind, name).to_crs(4326)
        p = d / f"{layer}.geojson"
        if layer == "roads":
            n = to_geojson(gdf, p, ["scalerank", "type"], "scalerank")
        elif layer == "cities":
            gdf["name"] = gdf.get("nameascii", gdf.get("name"))
            n = to_geojson(gdf, p, ["name", "scalerank", "pop_max"], "scalerank")
        elif layer == "countries":
            pts = gdf.copy()
            pts["geometry"] = [Point(x, y) if x == x else g.representative_point()
                               for x, y, g in zip(pts.get("LABEL_X"), pts.get("LABEL_Y"), pts.geometry)]
            pts["name"] = pts["NAME"]
            pts["scalerank"] = pts.get("LABELRANK", 3)
            n = to_geojson(pts, p, ["name", "scalerank"], "scalerank")
        elif layer == "peaks":
            gdf["ele"] = gdf.get("elevation")
            n = to_geojson(gdf, p, ["name", "ele", "scalerank"], "scalerank")
        elif layer == "ranges":
            gdf["name"] = gdf.get("name", gdf.get("NAME"))
            n = to_geojson(gdf, p, ["name", "scalerank"], "scalerank")
        elif layer == "rivers":
            n = to_geojson(gdf, p, ["name", "scalerank"], "scalerank")
        else:
            n = to_geojson(gdf, p, ["name"] if "name" in gdf else [])
        layers[layer] = p
        print(f"  {layer}: {n} features")

    # Names from 14_world_names.py, when it has run: parks, forests, long trails, towns.
    for kind in ("parks", "forests", "trails", "towns"):
        f = work(cfg, "world-names", "x").parent.parent / "world-names" / f"{kind}.geojson"
        if f.exists():
            layers[kind] = f
    exe = shutil.which("tippecanoe") or sys.exit("tippecanoe not found: brew install tippecanoe")
    args = [exe, "-o", str(out(cfg, "world.pmtiles")), "--force", "-q", "-n", "world", "-Z", "0", "-z", "7",
            "--drop-densest-as-needed", "--simplification=4", "--detect-shared-borders",
            "--attribution", "Made with Natural Earth"]
    for name, p in layers.items():
        args += ["-L", f"{name}:{p}"]
    subprocess.run(args, check=True)
    print(f"wrote out/world.pmtiles ({out(cfg, 'world.pmtiles').stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
