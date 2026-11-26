"""Small raster tiler: in-memory array -> XYZ web-mercator tiles -> PMTiles."""
from __future__ import annotations

import io
import pathlib
from typing import Callable

import mercantile
import numpy as np
from affine import Affine
from PIL import Image
from pmtiles.tile import Compression, TileType, zxy_to_tileid
from pmtiles.writer import Writer
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import from_bounds

TILE = 256


def tiles_for_bbox(bbox, min_zoom: int, max_zoom: int):
    w, s, e, n = bbox
    return list(mercantile.tiles(w, s, e, n, zooms=range(min_zoom, max_zoom + 1)))


def warp_tile(src: np.ndarray, src_transform: Affine, src_crs, tile, *,
              resampling=Resampling.bilinear, src_nodata=None, size: int = TILE) -> np.ndarray:
    """Reproject src (bands, h, w) into one 256x256 web-mercator tile. Missing -> NaN."""
    b = mercantile.xy_bounds(tile)
    dst_t = Affine((b.right - b.left) / size, 0, b.left, 0, -(b.top - b.bottom) / size, b.top)
    bands = src.shape[0]
    dst = np.full((bands, size, size), np.nan, dtype="float32")
    # Crop the source to the tile footprint (+ padding) so each warp touches little data.
    l, bt, r, tp = transform_bounds("EPSG:3857", src_crs, b.left, b.bottom, b.right, b.top)
    win = from_bounds(l, bt, r, tp, src_transform)
    pad = 3
    r0 = max(int(np.floor(win.row_off)) - pad, 0)
    c0 = max(int(np.floor(win.col_off)) - pad, 0)
    r1 = min(int(np.ceil(win.row_off + win.height)) + pad, src.shape[1])
    c1 = min(int(np.ceil(win.col_off + win.width)) + pad, src.shape[2])
    if r1 <= r0 or c1 <= c0:
        return dst
    src = src[:, r0:r1, c0:c1]
    src_transform = src_transform @ Affine.translation(c0, r0)
    reproject(
        source=np.ascontiguousarray(src, dtype="float32"), destination=dst,
        src_transform=src_transform, src_crs=src_crs, src_nodata=src_nodata if src_nodata is not None else np.nan,
        dst_transform=dst_t, dst_crs="EPSG:3857", dst_nodata=np.nan,
        resampling=resampling,
    )
    return dst


def png_bytes(rgb: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def jpeg_bytes(rgb: np.ndarray, quality: int) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgb, "RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def webp_bytes(rgba: np.ndarray, quality: int) -> bytes:
    """Lossy WebP that keeps transparency (JPEG can't): see-through where there's no data."""
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="WEBP", quality=quality, method=4)  # 6 is ~3x slower for ~2% smaller
    return buf.getvalue()


def write_pmtiles(path: pathlib.Path, tiles: dict[tuple[int, int, int], bytes], *,
                  tile_type: TileType, bbox, metadata: dict) -> None:
    if not tiles:
        raise ValueError(f"no tiles to write for {path}")
    zs = [z for z, _, _ in tiles]
    w, s, e, n = bbox
    header = {
        "tile_type": tile_type,
        "tile_compression": Compression.NONE,
        "min_zoom": min(zs), "max_zoom": max(zs),
        "min_lon_e7": int(w * 1e7), "min_lat_e7": int(s * 1e7),
        "max_lon_e7": int(e * 1e7), "max_lat_e7": int(n * 1e7),
        "center_zoom": min(zs) + 2,
        "center_lon_e7": int((w + e) / 2 * 1e7), "center_lat_e7": int((s + n) / 2 * 1e7),
    }
    ordered = sorted(tiles.items(), key=lambda kv: zxy_to_tileid(*kv[0]))
    with open(path, "wb") as f:
        wr = Writer(f)
        for (z, x, y), data in ordered:
            wr.write_tile(zxy_to_tileid(z, x, y), data)
        wr.finalize(header, metadata)


def render(src: np.ndarray, src_transform, src_crs, bbox, min_zoom, max_zoom,
           encode: Callable[[np.ndarray], bytes | None], *,
           resampling: Resampling | Callable[[int], Resampling] = Resampling.bilinear,
           progress: Callable[[int, int], None] | None = None) -> dict:
    """Render every tile in the bbox. `encode(float bands,h,w) -> bytes or None (skip)`.

    `resampling` may be a function of zoom, e.g. average when downsampling, bilinear above.
    """
    tl = tiles_for_bbox(bbox, min_zoom, max_zoom)
    out = {}
    for i, t in enumerate(tl):
        rs = resampling(t.z) if callable(resampling) else resampling
        arr = warp_tile(src, src_transform, src_crs, t, resampling=rs)
        data = encode(arr)
        if data is not None:
            out[(t.z, t.x, t.y)] = data
        if progress and (i % 200 == 0 or i == len(tl) - 1):
            progress(i + 1, len(tl))
    return out
