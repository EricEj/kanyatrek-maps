"""Step 5a: Sentinel-2 L2A true-colour mosaic for the bbox (Earth Search STAC, public AWS COGs).

Least-cloudy scenes are used first; later scenes only fill pixels still empty.
Cloud and cloud-shadow pixels (the scene's own SCL map) are skipped, so a later clear
scene fills them; any still cloudy at the end take the least-cloudy scene's pixels.
Output: work/imagery_3857.tif  uint8 RGB, EPSG:3857, ~10 m pixels (0 = no data)
"""
import mercantile
import numpy as np
import rasterio
from affine import Affine
from scipy.ndimage import binary_dilation
from pystac_client import Client
from rasterio.env import Env
from rasterio.vrt import WarpedVRT
from rasterio.warp import Resampling

from kt.config import bbox_tuple, cli, work

# Sentinel-2 SCL classes to skip: 3 cloud shadow, 8 cloud medium, 9 cloud high, 10 thin cirrus.
CLOUDY = [3, 8, 9, 10]
# SCL classes that are clear ground: 4 vegetation, 5 bare, 6 water, 11 snow.
CLEAR = [4, 5, 6, 11]
# Aerosol optical thickness x1000 above which a scene counts as hazy.
HAZE = 200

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
    print(f"  {len(items)} candidate scenes")
    if not items:
        print("  no scenes found (remote islands, polar edges); imagery skipped, the map shows without photos")
        return
    # Pick scenes one at a time: next is the one adding the most clear ground still missing, on a 200 m grid
    # (a scene's own cloud % covers its whole 110 km tile, and a square can straddle two tiles).
    # "Clear" = vegetation, bare ground, water or snow; clouds don't count. Haze reads as clear ground, so
    # first only low-haze ground counts (aerosol optical thickness < 0.2), then any clear ground for the rest.
    cw, ch = max(1, width // 20), max(1, height // 20)
    coarse = Affine(res * width / cw, 0, left, 0, -res * height / ch, top)
    items.sort(key=lambda it: it.properties.get("eo:cloud_cover", 100))
    good, crisp = {}, {}
    with Env(**GDAL_ENV):
        for it in items:
            if "scl" in it.assets:
                good[it.id] = np.isin(read(it.assets["scl"].href, coarse, cw, ch, Resampling.nearest)[0], CLEAR)
                aot = read(it.assets["aot"].href, coarse, cw, ch, Resampling.nearest)[0] if "aot" in it.assets else None
                crisp[it.id] = good[it.id] & (aot < HAZE) if aot is not None else good[it.id]
    order, have = [], np.zeros((ch, cw), bool)
    for ok in (crisp, good):
        rest = [it for it in items if it.id in ok and it not in order]
        while rest:
            best = max(rest, key=lambda it: (ok[it.id] & ~have).sum())  # ties: least cloudy (sorted above)
            if not (ok[best.id] & ~have).any():
                break
            order.append(best)
            rest.remove(best)
            have |= ok[best.id]
    items = order + [it for it in items if it not in order]

    mosaic = np.zeros((3, height, width), dtype="uint8")
    backup = np.zeros_like(mosaic)  # cloudy pixels too, used only where no clear one was found
    used = []
    with Env(**GDAL_ENV):
        for it in items:
            # Scenes chosen above for their clear ground always count; the cap is for the rest.
            if len(used) >= ic["max_scenes"] and (it not in order or len(used) >= 3 * ic["max_scenes"]):
                break
            empty = (mosaic == 0).all(axis=0)
            if empty.mean() < 0.0001:  # under 0.01% left: more scenes add almost nothing but time
                break
            arr = read(it.assets["visual"].href, transform, width, height, Resampling.bilinear)
            has = (arr != 0).any(axis=0)
            gap = (backup == 0).all(axis=0) & has
            backup[:, gap] = arr[:, gap]
            if "scl" in it.assets:
                scl = read(it.assets["scl"].href, transform, width, height, Resampling.nearest)[0]
                # Grown by 50 m so the bright cloud edges go too.
                has &= ~binary_dilation(np.isin(scl, CLOUDY), iterations=5)
            fill = empty & has
            if fill.sum() == 0:
                continue
            mosaic[:, fill] = arr[:, fill]
            used.append(it.id)
            print(f"  + {it.id} cloud={it.properties.get('eo:cloud_cover'):.1f}%  "
                  f"filled {100 * fill.mean():.1f}%  remaining empty {100 * (mosaic == 0).all(axis=0).mean():.1f}%")

    left_over = (mosaic == 0).all(axis=0)
    mosaic[:, left_over] = backup[:, left_over]
    print(f"  cloudy everywhere, kept as is: {100 * left_over.mean():.1f}%")

    p = work(cfg, "imagery_3857.tif")
    with rasterio.open(p, "w", driver="GTiff", width=width, height=height, count=3, dtype="uint8",
                       crs="EPSG:3857", transform=transform, nodata=0, compress="deflate",
                       tiled=True, photometric="RGB") as dst:
        dst.write(mosaic)
        dst.update_tags(scenes=",".join(used))
    work(cfg, "imagery_scenes.txt").write_text("\n".join(used) + "\n")
    print(f"wrote {p} {width}x{height} from {len(used)} scenes")


def read(href, transform, width, height, resampling):
    """One scene asset warped onto the output grid (0 = no data)."""
    with rasterio.open(href) as src, WarpedVRT(src, crs="EPSG:3857", transform=transform, width=width,
                                               height=height, resampling=resampling, nodata=0) as vrt:
        return vrt.read()


if __name__ == "__main__":
    main()
