"""Step 3b: Microsoft Global ML Building Footprints where OSM has no building.

Downloads only the zoom-9 quadkey files that touch the bbox (cached in work/ms_buildings/).
Outputs:
  work/osm/buildings_ms.geojson   ML footprints not overlapping any OSM building
  work/osm/buildings.geojson      OSM + ML combined (props: source=osm|ms)
"""
import gzip
import json

import geopandas as gpd
import mercantile
import pandas as pd
import requests
from shapely.geometry import box, shape

from kt.config import bbox_tuple, cli, work
from kt.rasterize import read_vector


def download(url, dest):
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    tmp = dest.with_suffix(".part")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.rename(dest)
    return dest


def main():
    cfg = cli(__doc__)
    osm_path = work(cfg, "osm", "buildings_osm.geojson")
    osm = read_vector(osm_path) if osm_path.exists() else gpd.GeoDataFrame(geometry=[], crs=4326)
    if osm.crs is None:
        osm = osm.set_crs(4326)
    osm = osm[["geometry"]].assign(source="osm")

    ms = gpd.GeoDataFrame(geometry=[], crs=4326)
    if cfg["buildings"]["enabled"]:
        bbox = bbox_tuple(cfg)
        qks = {mercantile.quadkey(t) for t in mercantile.tiles(*bbox, zooms=9)}
        idx_path = download(cfg["buildings"]["microsoft_index_url"], work(cfg, "ms_buildings", "dataset-links.csv"))
        idx = pd.read_csv(idx_path, dtype={"QuadKey": str})
        idx = idx[idx["QuadKey"].str.zfill(9).isin(qks)]
        loc = cfg["buildings"].get("microsoft_location", "any")
        if loc != "any":  # "any": every country's files for these tiles (areas on a border)
            idx = idx[idx["Location"] == loc]
        print(f"  {len(idx)} Microsoft files for quadkeys {sorted(qks)}")
        area = box(*bbox)
        geoms = []
        for i, (_, row) in enumerate(idx.iterrows()):
            f = download(row["Url"], work(cfg, "ms_buildings", f"{row['QuadKey']}_{i}.csv.gz"))
            with gzip.open(f, "rt") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    g = shape(json.loads(line)["geometry"])
                    if g.intersects(area):
                        geoms.append(g)
        ms = gpd.GeoDataFrame(geometry=geoms, crs=4326)
        print(f"  {len(ms)} Microsoft footprints inside bbox")
        if len(osm) and len(ms):
            hit = gpd.sjoin(ms, osm[["geometry"]], how="inner", predicate="intersects").index.unique()
            ms = ms.drop(index=hit)
        print(f"  {len(ms)} remain where OSM has no building")

    ms = ms.assign(source="ms")
    out_ms = work(cfg, "osm", "buildings_ms.geojson")
    if ms.empty:
        out_ms.write_text('{"type":"FeatureCollection","features":[]}\n')
    else:
        ms.to_file(out_ms, driver="GeoJSON")
    combined = pd.concat([osm, ms], ignore_index=True)
    combined = gpd.GeoDataFrame(combined, geometry="geometry", crs=4326)
    out_all = work(cfg, "osm", "buildings.geojson")
    combined.to_file(out_all, driver="GeoJSON")
    print(f"wrote {out_ms.name} ({len(ms)}) and {out_all.name} ({len(combined)} total)")


if __name__ == "__main__":
    main()
