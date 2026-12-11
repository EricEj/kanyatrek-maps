"""Burn vector layers onto the cost grid."""
from __future__ import annotations

import pathlib

import geopandas as gpd
import numpy as np
import shapely
from rasterio import features

from .grid import GridSpec

LINE_TYPES = {"LineString", "MultiLineString"}


def read_vector(path, columns=None, skip=0, limit=None) -> gpd.GeoDataFrame:
    """gpd.read_file, except OSM tags GDAL takes for dates (start_date=20225-01-01) stay text instead of crashing.
    columns=[] reads the shapes only: far less memory for millions of city buildings."""
    try:
        return gpd.read_file(path, columns=columns, skip_features=skip, max_features=limit)
    except ValueError:  # pyogrio can't make year 20225 a date, and no GDAL option stops it guessing; slower pure-Python read
        import json
        text = pathlib.Path(path).read_text(encoding="utf-8")
        try:
            feats = json.loads(text)["features"]
        except json.JSONDecodeError:  # GeoJSON sequence: one feature per line
            feats = [json.loads(l.lstrip("\x1e")) for l in text.splitlines() if l.strip("\x1e \t")]
        feats = feats[skip:None if limit is None else skip + limit]
        gdf = gpd.GeoDataFrame.from_features(feats, crs=4326) if feats else gpd.GeoDataFrame(geometry=[], crs=4326)
        return gdf if columns is None else gdf[[*columns, "geometry"]]


def read_layer(path: pathlib.Path, crs: str, columns=None, skip=0, limit=None) -> gpd.GeoDataFrame:
    if not path.exists() or path.stat().st_size == 0:
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    gdf = read_vector(path, columns, skip, limit)
    if gdf.empty:
        return gpd.GeoDataFrame(geometry=[], crs=crs)
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    gdf = gdf[gdf.geometry.notna() & ~gdf.geometry.is_empty]
    return gdf.to_crs(crs)


def mask(geoms, grid: GridSpec, *, all_touched: bool, buffer_m: float = 0.0) -> np.ndarray:
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if buffer_m > 0:
        geoms = list(shapely.buffer(geoms, buffer_m))  # all at once: millions of buildings in a big city
    if not geoms:
        return np.zeros((grid.height, grid.width), dtype=bool)
    out = features.rasterize(
        ((g, 1) for g in geoms),
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        fill=0,
        all_touched=all_touched,
        dtype="uint8",
    )
    return out.astype(bool)


def min_value(pairs, grid: GridSpec, *, all_touched: bool) -> np.ndarray:
    """Rasterise (geom, value) keeping the minimum value per cell; NaN where empty."""
    pairs = [(g, float(v)) for g, v in pairs if g is not None and not g.is_empty]
    out = np.full((grid.height, grid.width), np.nan, dtype="float64")
    if not pairs:
        return out
    # rasterize: later shapes overwrite earlier, so burn highest value first.
    pairs.sort(key=lambda p: -p[1])
    burned = features.rasterize(
        pairs,
        out_shape=(grid.height, grid.width),
        transform=grid.transform,
        fill=np.nan,
        all_touched=all_touched,
        dtype="float64",
    )
    return burned


def burn_geom(geom, grid: GridSpec, buffer_m: float) -> np.ndarray:
    """One feature: lines use all_touched (stay continuous), polygons use cell centres."""
    is_line = geom.geom_type in LINE_TYPES
    return mask([geom], grid, all_touched=is_line or buffer_m > 0, buffer_m=buffer_m)
