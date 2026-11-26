"""Step 2: slope in degrees from the projected DEM.

Output: work/slope_deg.tif  float32, same grid as work/dem_utm.tif
"""
import numpy as np
import rasterio

from kt.config import cli, work
from kt.terrain import slope_degrees


def main():
    cfg = cli(__doc__)
    with rasterio.open(work(cfg, "dem_utm.tif")) as src:
        dem = src.read(1)
        profile = src.profile
        cell = src.transform.a
    slope = slope_degrees(dem, cell)
    p = work(cfg, "slope_deg.tif")
    with rasterio.open(p, "w", **profile) as dst:
        dst.write(slope, 1)
    v = slope[np.isfinite(slope)]
    print(f"wrote {p}  mean={v.mean():.1f}°  p95={np.percentile(v, 95):.1f}°  max={v.max():.1f}°  "
          f"> {cfg['cost']['max_slope_deg']}°: {100 * (v > cfg['cost']['max_slope_deg']).mean():.2f}% of cells")


if __name__ == "__main__":
    main()
