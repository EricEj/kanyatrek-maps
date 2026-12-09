"""Landmarks + offline search index (Stage 2).

Extracts named places and points of interest for the bbox from OSM (same source as 03_osm.py),
classifies them (kt/places.py) and writes:
  work/osm/places.geojson   points: label, cat, ele, tippecanoe minzoom per category
  out/places.pmtiles        vector tiles, layer "places" (every feature kept, no dropping)
  out/places.json           search index: {"fields": [...], "rows": [[name, alt, cat, lon, lat, ele, near], ...]}
"""
import json
import shutil
import subprocess
import sys

import geopandas as gpd
import numpy as np
import pandas as pd
from pyproj import Transformer

from kt.config import cli, out, work
from kt.osm import configure_overpass, features_from_pbf, fetch
from kt.grid import read_grid
from kt.places import (MINZOOM, RANK, SETTLEMENTS, classify, label_for, nearest_settlement, parse_ele,
                       search_names, summit_minzoom, summit_name)
from kt.summits import prominent_summits

TAG_GROUPS = [
    {"place": ["city", "town", "village", "suburb", "hamlet", "locality", "neighbourhood", "island", "islet"]},
    {"natural": ["peak", "hill", "volcano", "waterfall", "beach", "cave_entrance", "spring"],
     "waterway": ["waterfall", "dam", "weir"], "man_made": ["lighthouse"]},
    {"tourism": ["viewpoint", "attraction", "museum", "gallery", "theme_park", "zoo", "camp_site",
                 "picnic_site", "alpine_hut", "wilderness_hut"], "historic": True},
    {"amenity": ["place_of_worship", "hospital", "clinic", "police", "school", "college", "university",
                 "bus_station", "fuel", "drinking_water"],
     "railway": ["station", "halt"], "healthcare": ["hospital", "clinic"]},
]


# The same selection in osmium tags-filter syntax.
PBF_FILTERS = [
    "nwr/place=city,town,village,suburb,hamlet,locality,neighbourhood,island,islet",
    "nwr/natural=peak,hill,volcano,waterfall,beach,cave_entrance,spring",
    "nwr/waterway=waterfall,dam,weir", "nwr/man_made=lighthouse",
    "nwr/tourism=viewpoint,attraction,museum,gallery,theme_park,zoo,camp_site,picnic_site,alpine_hut,wilderness_hut",
    "nwr/historic",
    "nwr/amenity=place_of_worship,hospital,clinic,police,school,college,university,bus_station,fuel,drinking_water",
    "nwr/railway=station,halt", "nwr/healthcare=hospital,clinic",
]


def load_dem(cfg):
    """Elevation grid from 05_cost_grid.py as float (NaN = no data), plus its header."""
    path = out(cfg, "elevation.bin")
    if not path.exists():
        print("  out/elevation.bin missing (run 05_cost_grid.py): no hilltops or DEM elevations")
        return None, None
    hdr, a = read_grid(path)
    dem = a.astype("float64")
    dem[a == hdr.get("nodata", -32768)] = np.nan
    return hdr, dem


def add_dem_places(cfg, rows, feats):
    """Hilltops from the DEM, and DEM elevations for places that have no OSM ele tag."""
    pc = cfg.get("places", {})
    hdr, dem = load_dem(cfg)
    if dem is None:
        return
    to_ll = Transformer.from_crs(hdr["crs"], "EPSG:4326", always_xy=True)
    to_xy = Transformer.from_crs("EPSG:4326", hdr["crs"], always_xy=True)
    cell, x0, y0 = hdr["cell_size"], hdr["origin_x"], hdr["origin_y"]

    def cell_of(lon, lat):
        x, y = to_xy.transform(lon, lat)
        r, c = int((y0 - y) // cell), int((x - x0) // cell)
        return (r, c) if 0 <= r < dem.shape[0] and 0 <= c < dem.shape[1] else None

    if pc.get("fill_elevation", True):
        filled = 0
        for r in rows:
            if r[5] is None and (rc := cell_of(r[3], r[4])) and not np.isnan(dem[rc]):
                r[5] = int(dem[rc]); filled += 1
        print(f"  DEM elevation filled for {filled} places without an ele tag")

    sc = pc.get("summits", {})
    if not sc.get("enabled", True):
        return
    found = prominent_summits(dem, sc.get("min_prominence_m", 60), sc.get("min_elevation_m", 50), pool=2)
    osm_peaks = [to_xy.transform(r[3], r[4]) for r in rows if r[2] == "peak"]
    near_m = sc.get("dedupe_m", 400)
    added = 0
    for row, col, ele, prom in found:
        x, y = x0 + (col + 0.5) * cell, y0 - (row + 0.5) * cell
        if any((x - px) ** 2 + (y - py) ** 2 < near_m ** 2 for px, py in osm_peaks):
            continue
        lon, lat = (round(v, 6) for v in to_ll.transform(x, y))
        rows.append([summit_name(ele), "", "summit", lon, lat, int(ele)])
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [lon, lat]},
                      "properties": {"label": f"{round(ele):,} m", "cat": "summit", "rank": RANK["summit"],
                                     "prom": int(prom)},
                      "tippecanoe": {"minzoom": summit_minzoom(prom)}})
        added += 1
    print(f"  {added} hilltops from the DEM ({len(found) - added} already named in OSM)")


def main():
    cfg = cli(__doc__)
    if cfg["osm"].get("source", "pbf") == "pbf":
        gdf = features_from_pbf(cfg, PBF_FILTERS, "places")
    else:
        configure_overpass(cfg)
        parts = [fetch(cfg, t) for t in TAG_GROUPS]
        gdf = pd.concat([p for p in parts if len(p)])
        gdf = gdf[~gdf.index.duplicated()]
        gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=4326)
    print(f"  {len(gdf)} raw features")

    feats, rows = [], []
    for _, r in gdf.iterrows():
        tags = {k: v for k, v in r.items() if k != "geometry" and isinstance(v, str)}
        cat = classify(tags)
        names = search_names(tags)
        if not cat or not names:
            continue
        pt = r.geometry if r.geometry.geom_type == "Point" else r.geometry.representative_point()
        ele = parse_ele(tags.get("ele"))
        label = label_for(tags)
        rows.append([names[0], " | ".join(names[1:]), cat, round(pt.x, 6), round(pt.y, 6), ele])
        if label:
            feats.append({"type": "Feature",
                          "geometry": {"type": "Point", "coordinates": [round(pt.x, 6), round(pt.y, 6)]},
                          "properties": {"label": label, "cat": cat, "rank": RANK[cat],
                                         **({"ele": ele} if ele is not None else {})},
                          "tippecanoe": {"minzoom": MINZOOM[cat]}})
    add_dem_places(cfg, rows, feats)
    # "near <village>" helps tell apart the many places OSM simply names "Temple" or "School".
    settl = [(r[0], r[3], r[4]) for r in rows if r[2] in SETTLEMENTS]
    near = nearest_settlement([(r[3], r[4]) for r in rows], settl)
    for r, n in zip(rows, near):
        r.append(None if r[2] in SETTLEMENTS or n == r[0] else n)
    rows.sort(key=lambda x: (RANK[x[2]], x[0].lower()))

    gj = work(cfg, "osm", "places.geojson")
    gj.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    idx = {"fields": ["name", "alt", "cat", "lon", "lat", "ele", "near"], "rows": rows}
    out(cfg, "places.json").write_text(json.dumps(idx, ensure_ascii=False, separators=(",", ":")))
    counts = pd.Series([r[2] for r in rows]).value_counts().to_dict()
    print(f"  {len(rows)} searchable places, {len(feats)} with map labels: {counts}")

    if not feats:
        print("  no map labels, places.pmtiles skipped")
        return
    exe = shutil.which("tippecanoe") or sys.exit("tippecanoe not found: brew install tippecanoe")
    subprocess.run([exe, "-o", str(out(cfg, "places.pmtiles")), "--force", "-q", "-l", "places",
                    "-n", "places", "-Z", "8", "-z", "14", "-r1", "--no-feature-limit",
                    "--no-tile-size-limit", "--attribution", "© OpenStreetMap contributors (ODbL)",
                    str(gj)], check=True)
    print("wrote out/places.pmtiles, out/places.json")


if __name__ == "__main__":
    main()
