"""Step 3a: download OSM highways, water, waterways, wetlands and buildings for the bbox.

osm.source in config.yaml:
  pbf (default) - downloads the state .osm.pbf extracts in osm.pbf_urls once (cached in
                  work/pbf/), clips them to the bbox and merges/exports with osmium-tool.
  overpass      - queries public Overpass servers via osmnx with retries + mirrors (small
                  download, but the public servers are often overloaded or down).
Outputs (EPSG:4326 GeoJSON in work/osm/):
  highways.geojson     lines, props: highway, class (road|track|path), name, bridge
  water_areas.geojson  polygons: lakes, ponds, reservoirs, riverbanks
  wetlands.geojson     polygons
  waterways.geojson    lines, props: waterway (river|canal|stream|drain|ditch), name
  buildings_osm.geojson polygons
  restricted.geojson   polygons you may not walk into, props: kind (private|military|protected)
"""
import geopandas as gpd
import osmnx as ox
import pandas as pd

from kt.config import bbox_tuple, cli, work
from kt.osm import configure_overpass, features_from_pbf, fetch
from kt.places import label_for

ROADS = {"motorway", "trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
         "service", "living_street", "road", "motorway_link", "trunk_link", "primary_link",
         "secondary_link", "tertiary_link"}
TRACKS = {"track"}
PATHS = {"path", "footway", "bridleway", "steps", "cycleway", "pedestrian"}
WATERWAYS = {"river", "canal", "stream", "drain", "ditch"}
LINES = {"LineString", "MultiLineString"}
POLYS = {"Polygon", "MultiPolygon"}

# Queried as separate, smaller requests (public Overpass servers reject big ones when busy).
TAG_GROUPS = [
    {"highway": True},
    {"waterway": True, "natural": ["water", "wetland"], "landuse": ["reservoir", "basin"], "water": True},
    {"building": True},
]


def col(gdf, name):
    return gdf[name] if name in gdf.columns else pd.Series(index=gdf.index, dtype=object)


def add_label(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Latin-script map label (name:en, else a Latin name). The map renderer cannot shape
    Tamil/Malayalam, so non-Latin names are not drawn."""
    tag_cols = [c for c in ("name:en", "name", "official_name", "alt_name") if c in gdf.columns]
    gdf = gdf.copy()
    gdf["label"] = [label_for({c: r[c] for c in tag_cols}) for _, r in gdf[tag_cols].iterrows()] if tag_cols else None
    return gdf


def save(gdf: gpd.GeoDataFrame, keep: list[str], path) -> int:
    gdf = add_label(gdf)
    keep = keep + ["label"]
    cols = [c for c in keep if c in gdf.columns]
    out = gdf[cols + ["geometry"]].copy()
    for c in cols:
        out[c] = out[c].map(lambda v: None if (v is None or (isinstance(v, float) and pd.isna(v))) else str(v))
    out["osm_id"] = gdf["osm_id"].values
    out = out.reset_index(drop=True)
    if out.empty:
        path.write_text('{"type":"FeatureCollection","features":[]}\n')
    else:
        out.to_file(path, driver="GeoJSON")
    print(f"  {path.name}: {len(out)} features")
    return len(out)


def from_overpass(cfg) -> gpd.GeoDataFrame:
    configure_overpass(cfg)
    print("querying Overpass (first run can take several minutes)...")
    parts = [fetch(cfg, tags) for tags in TAG_GROUPS]
    gdf = pd.concat([p for p in parts if len(p)])
    gdf = gdf[~gdf.index.duplicated()]
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs=4326)
    gdf["osm_id"] = [f"{el[0]}{i}" for el, i in gdf.index]
    return gdf.reset_index(drop=True)


def from_pbf(cfg) -> gpd.GeoDataFrame:
    return features_from_pbf(cfg, ["nwr/highway", "nwr/waterway", "nwr/natural=water,wetland",
                                   "nwr/landuse=reservoir,basin", "nwr/water", "nwr/building"], "base", keep=["name", "name:en", "official_name", "alt_name", "highway", "waterway", "natural", "landuse", "water", "wetland", "building",
                                    "tunnel", "bridge", "surface", "class"])


def main():
    cfg = cli(__doc__)
    src = cfg["osm"].get("source", "pbf")
    gdf = from_pbf(cfg) if src == "pbf" else from_overpass(cfg)
    print(f"  {len(gdf)} raw features from {src}")
    gt = gdf.geometry.geom_type

    hw = col(gdf, "highway")
    lines = gdf[gt.isin(LINES) & hw.notna()].copy()
    lines["highway"] = hw[lines.index]  # an area with no roads or paths at all has no highway column
    lines["class"] = lines["highway"].map(
        lambda h: "road" if h in ROADS else "track" if h in TRACKS else "path" if h in PATHS else None)
    lines = lines[lines["class"].notna()]
    d = work(cfg, "osm", "x").parent
    save(lines, ["highway", "class", "name", "bridge", "tunnel", "surface"], d / "highways.geojson")

    nat, lu, ww, wat = col(gdf, "natural"), col(gdf, "landuse"), col(gdf, "waterway"), col(gdf, "water")
    is_poly = gt.isin(POLYS)
    water = is_poly & ((nat == "water") | lu.isin(["reservoir", "basin"]) | (ww == "riverbank") | wat.notna())
    save(gdf[water], ["natural", "water", "landuse", "name"], d / "water_areas.geojson")
    save(gdf[is_poly & (nat == "wetland")], ["natural", "wetland", "name"], d / "wetlands.geojson")
    save(gdf[gt.isin(LINES) & ww.isin(WATERWAYS)], ["waterway", "name", "tunnel"], d / "waterways.geojson")
    save(gdf[is_poly & col(gdf, "building").notna()], ["building", "name"], d / "buildings_osm.geojson")

    # Private, military and protected land (optional map layer). pbf source only.
    if src == "pbf":
        r = features_from_pbf(cfg, ["nwr/access=private,no", "nwr/landuse=military", "nwr/military",
                                    "nwr/boundary=protected_area", "nwr/leisure=nature_reserve"], "restricted")
        r = r[r.geometry.geom_type.isin(POLYS)].copy()
        r["kind"] = ["military" if m == "military" or pd.notna(x) else "protected" if b == "protected_area" or l == "nature_reserve" else "private"
                     for m, x, b, l in zip(col(r, "landuse"), col(r, "military"), col(r, "boundary"), col(r, "leisure"))]
        save(r, ["kind", "name"], d / "restricted.geojson")


if __name__ == "__main__":
    main()
