"""Step 5b: export everything the phone needs into out/.

  out/terrain.pmtiles   terrain-RGB PNG tiles from work/dem_wgs84.tif
  out/imagery.pmtiles   WebP tiles (see-through outside the photos) from work/imagery_3857.tif (skipped if missing)
  out/contours.pmtiles  vector contours (layer "contours": ele, idx) via tippecanoe
  out/map.pmtiles       vector basemap (layers: highways, water_areas, waterways,
                        wetlands, buildings, sea) via tippecanoe
  out/plants.pmtiles    plants in green, yellow and red from work/plants.tif
  out/manifest.json     bbox, zooms, sizes, attributions

Usage: python 07_tiles.py [--config config.yaml] [--only terrain,imagery,contours,map,plants]
"""
import argparse
import json
import shutil
import subprocess
import sys

import geopandas as gpd
import numpy as np
import rasterio
from pmtiles.tile import TileType
from rasterio.warp import Resampling
from scipy import ndimage
from shapely.geometry import LineString
from skimage import measure

from kt import tiles
from kt.config import bbox_tuple, load_config, out, work
from kt.terrain import encode_terrain_rgb

ATTRIBUTION = {
    "osm": "© OpenStreetMap contributors (ODbL)",
    "dem": "Copernicus DEM GLO-30 © DLR e.V. 2010-2014 and © Airbus 2014-2018, provided under COPERNICUS by the EU and ESA",
    "imagery": "Contains modified Copernicus Sentinel data",
    "cover": "© ESA WorldCover project 2021 / Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium (CC BY 4.0)",
    "buildings": "Building footprints © Microsoft (ODbL) and OpenStreetMap contributors",
}


def progress(name):
    return lambda i, n: print(f"\r  {name}: {i}/{n} tiles", end="\n" if i == n else "", flush=True)


def terrain(cfg):
    with rasterio.open(work(cfg, "dem_wgs84.tif")) as src:
        dem, t, crs = src.read(), src.transform, src.crs
    z = cfg["tiles"]["terrain"]
    src_res_m = abs(t.a) * 111_320

    def rs(zoom):  # average when downsampling, bilinear otherwise
        return Resampling.average if 156543 / 2 ** zoom > src_res_m * 1.5 else Resampling.bilinear

    def enc(arr):
        return tiles.png_bytes(encode_terrain_rgb(arr[0]))

    tl = tiles.render(dem, t, crs, bbox_tuple(cfg), z["min_zoom"], z["max_zoom"], enc,
                      resampling=rs, progress=progress("terrain"))
    p = out(cfg, "terrain.pmtiles")
    tiles.write_pmtiles(p, tl, tile_type=TileType.PNG, bbox=bbox_tuple(cfg), metadata={
        "name": "terrain", "encoding": "mapbox", "attribution": ATTRIBUTION["dem"]})
    print(f"wrote {p}")


def imagery(cfg):
    src_p = work(cfg, "imagery_3857.tif")
    if not src_p.exists():
        print("  (no work/imagery_3857.tif — run 06_imagery.py first; skipping imagery)")
        return
    with rasterio.open(src_p) as src:
        img, t, crs = src.read().astype("float32"), src.transform, src.crs
    img[:, (img == 0).all(axis=0)] = np.nan
    z = cfg["tiles"]["imagery"]
    q = z.get("jpeg_quality", 80)
    res = abs(t.a)

    def rs(zoom):
        return Resampling.average if 156543 / 2 ** zoom > res * 1.5 else Resampling.bilinear

    def enc(arr):
        if np.isnan(arr).all():
            return None
        # Outside the photos is see-through, so a neighbouring map shows through at the join.
        alpha = np.where(np.isnan(arr).any(axis=0), 0, 255)[None]
        rgba = np.concatenate([np.nan_to_num(arr, nan=0).clip(0, 255), alpha]).astype("uint8")
        return tiles.webp_bytes(rgba.transpose(1, 2, 0), q)

    tl = tiles.render(img, t, crs, bbox_tuple(cfg), z["min_zoom"], z["max_zoom"], enc,
                      resampling=rs, progress=progress("imagery"))
    p = out(cfg, "imagery.pmtiles")
    tiles.write_pmtiles(p, tl, tile_type=TileType.WEBP, bbox=bbox_tuple(cfg), metadata={
        "name": "imagery", "attribution": ATTRIBUTION["imagery"]})
    print(f"wrote {p}")


PLANT_COLOURS = np.array([[0, 0, 0, 0], [52, 199, 89, 255], [255, 204, 0, 255], [255, 59, 48, 255]], "uint8")


def plants(cfg):
    """Plants in green (easy), yellow (medium) and red (tough)."""
    src_p = work(cfg, "plants.tif")
    if not src_p.exists():
        print("  (no work/plants.tif: run 05_cost_grid.py first; skipping plants)")
        return
    with rasterio.open(src_p) as src:
        a, t, crs = src.read().astype("float32"), src.transform, src.crs

    def enc(arr):
        cls = np.nan_to_num(arr[0], nan=0).astype("uint8")
        return tiles.webp_bytes(PLANT_COLOURS[cls], 85) if cls.any() else None

    tl = tiles.render(a, t, crs, bbox_tuple(cfg), 8, 13, enc,
                      resampling=lambda z: Resampling.mode if z < 12 else Resampling.nearest, progress=progress("plants"))
    if not tl:
        return
    p = out(cfg, "plants.pmtiles")
    tiles.write_pmtiles(p, tl, tile_type=TileType.WEBP, bbox=bbox_tuple(cfg), metadata={
        "name": "plants", "attribution": ATTRIBUTION["cover"]})
    print(f"wrote {p}")


def contour_lines(dem, transform, interval, index_every, sigma):
    """Contour LineStrings in the DEM's CRS as (geom, ele, is_index)."""
    z = dem.astype("float64")
    nan = np.isnan(z)
    z = np.where(nan, -1000.0, z)
    if sigma > 0:
        z = ndimage.gaussian_filter(z, sigma)
        z[nan] = -1000.0
    hi = np.nanmax(dem)
    levels = np.arange(interval, hi + interval, interval)
    outl = []
    for lev in levels:
        for c in measure.find_contours(z, lev):
            if len(c) < 4:
                continue
            rows, cols = c[:, 0], c[:, 1]
            xs = transform.c + (cols + 0.5) * transform.a
            ys = transform.f + (rows + 0.5) * transform.e
            outl.append((LineString(np.column_stack([xs, ys])), float(lev), bool(lev % index_every == 0)))
    return outl


def run_tippecanoe(args):
    exe = shutil.which("tippecanoe")
    if not exe:
        sys.exit("tippecanoe not found: brew install tippecanoe")
    print("  $ tippecanoe " + " ".join(args))
    subprocess.run([exe, *args], check=True)


def contours(cfg):
    zc = cfg["tiles"]["contours"]
    with rasterio.open(work(cfg, "dem_utm.tif")) as src:
        dem, t, crs = src.read(1), src.transform, src.crs
    lines = contour_lines(dem, t, zc["interval_m"], zc["index_every_m"], zc["smooth_sigma"])
    gdf = gpd.GeoDataFrame({"ele": [e for _, e, _ in lines], "idx": [int(i) for _, _, i in lines]},
                           geometry=[g.simplify(5) for g, _, _ in lines], crs=crs).to_crs(4326)
    gj = work(cfg, "contours.geojson")
    gdf.to_file(gj, driver="GeoJSON")
    if gdf.empty:
        print("  no contour lines (flat or all sea), contours.pmtiles skipped")
        return
    print(f"  {len(gdf)} contour lines -> {gj.name}")
    run_tippecanoe(["-o", str(out(cfg, "contours.pmtiles")), "--force", "-q", "-l", "contours",
                    "-Z", str(zc["min_zoom"]), "-z", str(zc["max_zoom"]),
                    "--no-tile-size-limit", "--simplification=2", "-n", "contours",
                    "--attribution", ATTRIBUTION["dem"], str(gj)])


def basemap(cfg):
    zm = cfg["tiles"]["map"]
    osm = work(cfg, "osm", "x").parent
    layers = ["highways", "water_areas", "waterways", "wetlands", "buildings", "sea", "restricted"]
    args = ["-o", str(out(cfg, "map.pmtiles")), "--force", "-q", "-n", "map",
            "-Z", str(zm["min_zoom"]), "-z", str(zm["max_zoom"]),
            "--drop-densest-as-needed", "--extend-zooms-if-still-dropping", "--detect-shared-borders",
            "-j", json.dumps({"buildings": [">=", "$zoom", 13]}),
            "--attribution", ATTRIBUTION["osm"]]
    for name in layers:
        f = osm / f"{name}.geojson"
        if f.exists():
            args += ["-L", f"{name}:{f}"]
        else:
            print(f"  (missing {f.name}, layer skipped)")
    run_tippecanoe(args)


def manifest(cfg):
    w, s, e, n = bbox_tuple(cfg)
    files = {}
    for p in sorted(cfg["_paths"]["out"].iterdir()):
        if p.suffix in (".pmtiles", ".bin"):
            files[p.name] = p.stat().st_size
    m = {"area": cfg["area"]["name"], "bbox": [w, s, e, n], "center": [(w + e) / 2, (s + n) / 2],
         "zooms": cfg["tiles"], "files": files, "attribution": ATTRIBUTION,
         "costgrid": json.loads(out(cfg, "costgrid.json").read_text()) if out(cfg, "costgrid.json").exists() else None}
    out(cfg, "manifest.json").write_text(json.dumps(m, indent=2))
    total = sum(files.values()) / 1e6
    print("out/ contents:")
    for k, v in files.items():
        print(f"  {k:22s} {v / 1e6:8.1f} MB")
    print(f"  total {total:.1f} MB; wrote out/manifest.json")


STEPS = {"terrain": terrain, "imagery": imagery, "contours": contours, "map": basemap, "plants": plants}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", default=None)
    ap.add_argument("--only", default=",".join(STEPS), help="comma list of: " + ",".join(STEPS))
    a = ap.parse_args()
    cfg = load_config(a.config)
    for name in a.only.split(","):
        print(f"[{name}]")
        STEPS[name.strip()](cfg)
    manifest(cfg)


if __name__ == "__main__":
    main()
