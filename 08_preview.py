"""Optional: render out/preview.png to eyeball the products (needs matplotlib).

Panels: imagery mosaic, hillshade + 50 m contours, slope, routing cost (impassable = black).
"""
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import rasterio
from matplotlib.colors import LogNorm

from kt.config import cli, out, work
from kt.grid import read_grid
from kt import costmodel


def hillshade(z, cell, az=315, alt=45):
    gy, gx = np.gradient(np.nan_to_num(z), cell)
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)
    a, al = np.radians(az), np.radians(alt)
    return np.sin(al) * np.cos(slope) + np.cos(al) * np.sin(slope) * np.cos(a - aspect)


def main():
    cfg = cli(__doc__)
    _, cost = read_grid(out(cfg, "costgrid.bin"))
    _, elev = read_grid(out(cfg, "elevation.bin"))
    dem = np.where(elev == -32768, np.nan, elev).astype(float)
    with rasterio.open(work(cfg, "slope_deg.tif")) as s:
        slope = s.read(1)
    fig, ax = plt.subplots(1, 4, figsize=(24, 7.5), dpi=110)
    ip = work(cfg, "imagery_3857.tif")
    if ip.exists():
        with rasterio.open(ip) as s:
            img = s.read(out_shape=(3, s.height // 4, s.width // 4)).transpose(1, 2, 0)
        ax[0].imshow(img)
    ax[0].set_title("Sentinel-2 imagery (web mercator)")
    ax[1].imshow(hillshade(dem, cfg["cell_size_m"]), cmap="gray")
    ax[1].contour(np.nan_to_num(dem), levels=np.arange(50, np.nanmax(dem), 50), linewidths=0.3, cmap="terrain")
    ax[1].set_title("Hillshade + 50 m contours")
    im = ax[2].imshow(slope, cmap="magma", vmin=0, vmax=45)
    fig.colorbar(im, ax=ax[2], shrink=0.6, label="slope °")
    ax[2].set_title("Slope")
    mult = costmodel.decode(cost)
    show = np.ma.masked_invalid(np.where(np.isinf(mult), np.nan, mult))
    cmap = plt.get_cmap("viridis").copy()
    cmap.set_bad("black")
    im = ax[3].imshow(show, cmap=cmap, norm=LogNorm(vmin=0.5, vmax=20))
    fig.colorbar(im, ax=ax[3], shrink=0.6, label="effort multiplier (log)")
    ax[3].set_title("Routing cost (black = impassable)")
    for a in ax:
        a.set_xticks([]); a.set_yticks([])
    fig.tight_layout()
    p = out(cfg, "preview.png")
    fig.savefig(p)
    print(f"wrote {p}")


if __name__ == "__main__":
    main()
