"""Find hilltops in a DEM by topographic prominence (pure numpy + union-find, testable).

Prominence is how far you must descend from a summit before you can climb to anything
higher. A hill of prominence 80 m is a real, separate top; a bump of 5 m on a ridge is not.

Algorithm (standard "flooding from the top"): visit cells from highest to lowest. Each new
cell either starts a new island (a summit), joins one neighbouring island, or connects
several islands. When islands meet at a cell of elevation h (the key col), every island
except the one with the highest summit ends there, and its summit's prominence = summit - h.
"""
from __future__ import annotations

import numpy as np


def _pool_max(dem: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Max-pool by k x k. Returns pooled elevations and the (row, col) of each block's max."""
    h, w = dem.shape
    H, W = h // k, w // k
    blocks = dem[:H * k, :W * k].reshape(H, k, W, k).transpose(0, 2, 1, 3).reshape(H, W, k * k)
    filled = np.where(np.isnan(blocks), -np.inf, blocks)
    arg = filled.argmax(axis=2)
    pooled = np.take_along_axis(filled, arg[..., None], axis=2)[..., 0]
    pooled[np.isneginf(pooled)] = np.nan
    rows = np.arange(H)[:, None] * k + arg // k
    cols = np.arange(W)[None, :] * k + arg % k
    return pooled, rows, cols


def prominent_summits(dem: np.ndarray, min_prominence: float, min_elevation: float = 0.0,
                      pool: int = 1, edge_cells: int = 2) -> list[tuple[int, int, float, float]]:
    """Summits as (row, col, elevation, prominence) in `dem` cell coordinates, highest first.

    dem: 2-D float array, NaN = no data. `pool` > 1 max-pools first (faster; summit positions
    are refined back to the full-resolution cell). Summits within `edge_cells` of the grid edge
    or of no-data are dropped, because the hill may continue beyond what we can see.
    """
    dem = np.asarray(dem, dtype="float64")
    if pool > 1:
        z, rmap, cmap = _pool_max(dem, pool)
    else:
        z = dem
        rmap, cmap = np.indices(dem.shape)
    H, W = z.shape
    flat = z.ravel()
    valid = ~np.isnan(flat)
    order = np.argsort(-np.where(valid, flat, -np.inf), kind="stable")
    order = order[valid[order]]

    parent = np.full(H * W, -1, dtype=np.int64)
    peak = np.full(H * W, -1, dtype=np.int64)     # summit cell of each root
    prom = {}

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:              # path compression
            parent[a], a = root, parent[a]
        return root

    offs = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    for c in order:
        r, q = divmod(int(c), W)
        roots = set()
        for dr, dq in offs:
            rr, qq = r + dr, q + dq
            if 0 <= rr < H and 0 <= qq < W:
                n = rr * W + qq
                if parent[n] != -1:
                    roots.add(find(n))
        parent[c] = c
        if not roots:
            peak[c] = c
            continue
        # The island with the highest summit survives; the others end at this col.
        best = max(roots, key=lambda x: (flat[peak[x]], -peak[x]))
        h = flat[c]
        for x in roots:
            if x != best:
                prom[int(peak[x])] = flat[peak[x]] - h
                parent[x] = best
        parent[c] = best
    # Highest summit of each remaining island: prominence relative to its lowest cell.
    low = float(flat[order[-1]]) if len(order) else 0.0
    for c in order:
        if parent[c] == c and int(peak[c]) not in prom:
            prom[int(peak[c])] = flat[peak[c]] - low

    nodata = np.isnan(z)
    out = []
    for p, pr in prom.items():
        r, q = divmod(p, W)
        if pr < min_prominence or flat[p] < min_elevation:
            continue
        if r < edge_cells or q < edge_cells or r >= H - edge_cells or q >= W - edge_cells:
            continue
        r0, r1, q0, q1 = max(r - edge_cells, 0), r + edge_cells + 1, max(q - edge_cells, 0), q + edge_cells + 1
        if nodata[r0:r1, q0:q1].any():
            continue
        out.append((int(rmap[r, q]), int(cmap[r, q]), float(flat[p]), float(pr)))
    out.sort(key=lambda t: -t[2])
    return out
