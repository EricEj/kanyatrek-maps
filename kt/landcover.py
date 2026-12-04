"""Plants from ESA WorldCover 2021 (10 m, CC BY 4.0), read from its public files."""
import math

import numpy as np
import rasterio
from scipy import ndimage
from rasterio.env import Env
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling

URL = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{}_Map.tif"
# How green each spot is through the year; band 3 is its least green time.
GREEN_URL = "https://esa-worldcover-s2.s3.eu-central-1.amazonaws.com/ndvi/2021/{}/ESA_WorldCover_10m_2021_v200_{}_NDVI.tif"

EASY, MEDIUM, TOUGH = 1, 2, 3
# Trees this green even in the driest time are thick forest (about the top third around Kanyakumari).
THICK = 205


def tiles_for_bbox(w, s, e, n, step=3):
    """Names of the tiles (`step` degrees wide) that touch the box, e.g. N06E075."""
    return [f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"
            for la in range(math.floor(s / step) * step, math.ceil(n / step) * step, step)
            for lo in range(math.floor(w / step) * step, math.ceil(e / step) * step, step)]


def _read(urls, grid, band, resampling, nodata):
    """One band on the grid's cells, 0 = unknown."""
    out = np.zeros((grid.height, grid.width), "uint8")
    with Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2"):
        for url in urls:
            try:
                with rasterio.open(url) as src, WarpedVRT(
                        src, crs=grid.crs, transform=grid.transform, width=grid.width, height=grid.height,
                        resampling=resampling, nodata=0, src_nodata=nodata) as vrt:
                    a = vrt.read(band)
            except rasterio.errors.RasterioIOError as err:  # all-sea tiles don't exist
                print(f"  WARNING: no plant data: {err}")
                continue
            out = np.where(out == 0, a, out)
    return out


def plants(bbox, grid):
    """How hard the plants are to walk through per cell: EASY, MEDIUM, TOUGH, or 0 (water, towns, unknown)."""
    cover = _read([URL.format(t) for t in tiles_for_bbox(*bbox)], grid, 1, Resampling.mode, 0)
    green = _read([GREEN_URL.format(t[:3], t) for t in tiles_for_bbox(*bbox, step=1)], grid, 3, Resampling.average, 255)
    return plant_classes(cover, green)


def plant_classes(cover, green):
    thick = ndimage.gaussian_filter(green.astype("float32"), 1.5) >= THICK  # smoothed: no speckles
    out = np.zeros(cover.shape, "uint8")
    out[np.isin(cover, (30, 40, 60, 100))] = EASY  # grass, crops, bare ground, moss
    out[cover == 10] = MEDIUM
    out[((cover == 10) & thick) | np.isin(cover, (20, 90, 95))] = TOUGH  # thick forest, bushes, marsh, mangroves
    return out
