"""Slope, sea mask and terrain-RGB encoding."""
from __future__ import annotations

import numpy as np
from scipy import ndimage


def slope_degrees(dem: np.ndarray, cell: float) -> np.ndarray:
    """Horn (1981) 3x3 slope in degrees. NaN in the DEM propagates to NaN slope."""
    z = np.pad(dem.astype("float64"), 1, mode="edge")
    a, b, c = z[:-2, :-2], z[:-2, 1:-1], z[:-2, 2:]
    d, f = z[1:-1, :-2], z[1:-1, 2:]
    g, h, i = z[2:, :-2], z[2:, 1:-1], z[2:, 2:]
    dzdx = ((c + 2 * f + i) - (a + 2 * d + g)) / (8 * cell)
    dzdy = ((g + 2 * h + i) - (a + 2 * b + c)) / (8 * cell)
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy))).astype("float32")
    slope[np.isnan(dem)] = np.nan  # Horn ignores the centre cell; keep nodata as nodata
    return slope


def sea_mask(dem: np.ndarray, level: float) -> np.ndarray:
    """Cells at or below `level` (or NaN) that are connected to the grid edge."""
    low = ~(dem > level)  # True for <= level and NaN
    labels, _ = ndimage.label(low)
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    edge = edge[edge != 0]
    return np.isin(labels, edge)


def encode_terrain_rgb(elev: np.ndarray) -> np.ndarray:
    """Mapbox terrain-RGB: h = -10000 + (R*65536 + G*256 + B) * 0.1. NaN -> 0 m."""
    e = np.nan_to_num(elev.astype("float64"), nan=0.0)
    v = np.clip(np.round((e + 10000.0) * 10.0), 0, 2**24 - 1).astype("uint32")
    rgb = np.stack([(v >> 16) & 255, (v >> 8) & 255, v & 255], axis=-1)
    return rgb.astype("uint8")


def decode_terrain_rgb(rgb: np.ndarray) -> np.ndarray:
    r, g, b = (rgb[..., k].astype("float64") for k in range(3))
    return -10000.0 + (r * 65536 + g * 256 + b) * 0.1
