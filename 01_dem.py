"""Step 1: download Copernicus GLO-30 DEM for the bbox, reproject to the cost grid, save.

Outputs:
  work/dem_wgs84.tif   float32, EPSG:4326, native 1 arc-second, bbox + margin
  work/dem_utm.tif     float32, config CRS, exactly the cost-grid cells (bilinear)
"""
import math
import sys

import numpy as np
import rasterio
from rasterio.env import Env
from rasterio.merge import merge
from rasterio.warp import Resampling, reproject

from kt.config import bbox_tuple, cli, work
from kt.grid import grid_from_bbox

GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2")


def tile_urls(cfg, bbox):
    w, s, e, n = bbox
    for lat in range(math.floor(s), math.floor(n - 1e-9) + 1):
        for lon in range(math.floor(w), math.floor(e - 1e-9) + 1):
            yield cfg["dem"]["url_template"].format(
                ns="N" if lat >= 0 else "S", lat=abs(lat), ew="E" if lon >= 0 else "W", lon=abs(lon))


def main():
    cfg = cli(__doc__)
    m = cfg["dem"]["margin_deg"]
    w, s, e, n = bbox_tuple(cfg)
    bounds = (w - m, s - m, e + m, n + m)

    with Env(**GDAL_ENV):
        srcs = []
        for url in tile_urls(cfg, bounds):
            try:
                srcs.append(rasterio.open("/vsicurl/" + url))
                print("  DEM tile:", url.rsplit("/", 1)[-1])
            except rasterio.errors.RasterioIOError:
                print("  (no tile, ocean?)", url.rsplit("/", 1)[-1])
        if not srcs:
            sys.exit("No DEM tiles found for bbox")
        arr, transform = merge(srcs, bounds=bounds, nodata=-32767.0, dtype="float32")
        for d in srcs:
            d.close()

    dem = arr[0].astype("float32")
    dem[dem <= -32767] = np.nan
    p = work(cfg, "dem_wgs84.tif")
    profile = dict(driver="GTiff", width=dem.shape[1], height=dem.shape[0], count=1, dtype="float32",
                   crs="EPSG:4326", transform=transform, nodata=np.nan, compress="deflate", tiled=True)
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(dem, 1)
    print(f"wrote {p}  {dem.shape[1]}x{dem.shape[0]}  min={np.nanmin(dem):.1f} max={np.nanmax(dem):.1f} m")

    grid = grid_from_bbox(bbox_tuple(cfg), cfg["crs"], cfg["cell_size_m"])
    utm = np.full((grid.height, grid.width), np.nan, dtype="float32")
    reproject(dem, utm, src_transform=transform, src_crs="EPSG:4326", src_nodata=np.nan,
              dst_transform=grid.transform, dst_crs=grid.crs, dst_nodata=np.nan,
              resampling=Resampling.bilinear)
    p2 = work(cfg, "dem_utm.tif")
    with rasterio.open(p2, "w", driver="GTiff", width=grid.width, height=grid.height, count=1,
                       dtype="float32", crs=grid.crs, transform=grid.transform, nodata=np.nan,
                       compress="deflate", tiled=True) as dst:
        dst.write(utm, 1)
    print(f"wrote {p2}  {grid.width}x{grid.height} cells of {grid.cell} m in {grid.crs}")


if __name__ == "__main__":
    main()
