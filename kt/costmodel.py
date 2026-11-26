"""Pure-numpy cost model. No I/O here so it is easy to test."""
from __future__ import annotations

import numpy as np

SCALE = 100          # stored value = multiplier * SCALE
IMPASSABLE = 65535
MAX_FINITE = 65534


def slope_multiplier(slope: np.ndarray, curve, max_slope: float) -> np.ndarray:
    """Interpolate the slope curve; > max_slope or NaN -> inf (impassable)."""
    xs = np.array([p[0] for p in curve], dtype="float64")
    ys = np.array([p[1] for p in curve], dtype="float64")
    m = np.interp(np.nan_to_num(slope, nan=0.0), xs, ys)
    return np.where(np.isnan(slope) | (slope > max_slope), np.inf, m)


def combine(
    slope: np.ndarray,
    cost_cfg: dict,
    *,
    trail_factor: np.ndarray | None = None,
    soft_multiplier: np.ndarray | None = None,
    hard_multiplier: np.ndarray | None = None,
    add: np.ndarray | None = None,
    soft_block: np.ndarray | None = None,
    hard_block: np.ndarray | None = None,
) -> np.ndarray:
    """Return a float64 multiplier grid (inf = impassable).

    trail_factor:    factor per cell, NaN where there is no trail.
    soft_*:          water/building effects that a trail can override (bridges, streets).
    hard_*:          sea, DEM nodata, manual layers: always applied.
    """
    shape = slope.shape
    ones = np.ones(shape)
    tf = trail_factor if trail_factor is not None else np.full(shape, np.nan)
    on_trail = ~np.isnan(tf)
    override_blocks = bool(cost_cfg.get("trails_override_blocks", True))

    max_slope = float(cost_cfg["max_slope_deg"])
    base = slope_multiplier(slope, cost_cfg["slope_curve"], max_slope)
    if cost_cfg.get("trails_override_max_slope", True):
        cap = slope_multiplier(np.array([max_slope]), cost_cfg["slope_curve"], max_slope)[0]
        base = np.where(on_trail & np.isinf(base) & ~np.isnan(slope), cap, base)

    off = float(cost_cfg.get("off_trail_factor", 1.0))
    mult = np.where(on_trail, base * np.nan_to_num(tf, nan=1.0), base * off)

    sm = soft_multiplier if soft_multiplier is not None else ones
    if override_blocks:
        sm = np.where(on_trail, 1.0, sm)
    mult = mult * sm
    if hard_multiplier is not None:
        mult = mult * hard_multiplier
    if add is not None:
        mult = mult + add

    if soft_block is not None:
        sb = soft_block & ~on_trail if override_blocks else soft_block
        mult = np.where(sb, np.inf, mult)
    if hard_block is not None:
        mult = np.where(hard_block, np.inf, mult)
    return mult


def encode(mult: np.ndarray) -> np.ndarray:
    """float multiplier -> uint16 (value/100 = multiplier, 65535 = impassable)."""
    finite = np.isfinite(mult)
    v = np.clip(np.round(np.where(finite, mult, 0) * SCALE), 1, MAX_FINITE)
    return np.where(finite, v, IMPASSABLE).astype("uint16")


def decode(v: np.ndarray) -> np.ndarray:
    return np.where(v == IMPASSABLE, np.inf, v.astype("float64") / SCALE)
