"""Step 5a: Sentinel-2 L2A true-colour mosaic for the bbox (Earth Search STAC, public AWS COGs).

Least-cloudy scenes are used first; later scenes only fill pixels still empty.
Output: work/imagery_3857.tif  uint8 RGB, EPSG:3857, ~10 m pixels (0 = no data)
"""
import mercantile
import numpy as np
import rasterio
from affine import Affine
from pystac_client import Client
from rasterio.env import Env
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling

from kt.config import bbox_tuple, cli, work

GDAL_ENV = dict(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", AWS_NO_SIGN_REQUEST="YES",
                GDAL_HTTP_MAX_RETRY="4", GDAL_HTTP_RETRY_DELAY="2", VSI_CACHE="TRUE")


def main():
    cfg = cli(__doc__)
    ic = cfg["imagery"]
    w, s, e, n = bbox_tuple(cfg)
    left, bottom = mercantile.xy(w, s)
    right, top = mercantile.xy(e, n)
    res = ic["resolution_m"]
    width, height = int(np.ceil((right - left) / res)), int(np.ceil((top - bottom) / res))
    transform = Affine(res, 0, left, 0, -res, top)

    items = list(Client.open(ic["stac_url"]).search(
        collections=[ic["collection"]], bbox=[w, s, e, n], datetime=ic["datetime"],
        query={"eo:cloud_cover": {"lt": ic["max_cloud_pct"]}}, max_items=200).items())
    items.sort(key=lambda it: (it.properties.get("eo:cloud_cover", 100),
                               it.properties.get("s2:nodata_pixel_percentage", 100)))
    print(f"  {len(items)} candidate scenes")
    if not items:
        print("  no scenes found (remote islands, polar edges); imagery skipped, the map shows without photos")
        return

    mosaic = np.zeros((3, height, width), dtype="uint8")
    used = []
    with Env(**GDAL_ENV):
        for it in items:
            if len(used) >= ic["max_scenes"]:
                break
            empty = (mosaic == 0).all(axis=0)
            if empty.mean() < 0.001:
                break
            href = it.assets["visual"].href
            with rasterio.open(href) as src, WarpedVRT(
                    src, crs="EPSG:3857", transform=transform, width=width, height=height,
                    resampling=Resampling.bilinear, nodata=0) as vrt:
                arr = vrt.read()
            fill = empty & (arr != 0).any(axis=0)
            if fill.sum() == 0:
                continue
            mosaic[:, fill] = arr[:, fill]
            used.append(it.id)
            print(f"  + {it.id} cloud={it.properties.get('eo:cloud_cover'):.1f}%  "
                  f"filled {100 * fill.mean():.1f}%  remaining empty {100 * (mosaic == 0).all(axis=0).mean():.1f}%")

    p = work(cfg, "imagery_3857.tif")
    with rasterio.open(p, "w", driver="GTiff", width=width, height=height, count=3, dtype="uint8",
                       crs="EPSG:3857", transform=transform, nodata=0, compress="deflate",
                       tiled=True, photometric="RGB") as dst:
        dst.write(mosaic)
        dst.update_tags(scenes=",".join(used))
    work(cfg, "imagery_scenes.txt").write_text("\n".join(used) + "\n")
    print(f"wrote {p} {width}x{height} from {len(used)} scenes")


if __name__ == "__main__":
    main()
