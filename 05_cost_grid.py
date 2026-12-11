"""Step 4: build the routing cost grid (+ elevation grid on the same cells).

Inputs:  work/dem_utm.tif, work/slope_deg.tif, work/osm/*.geojson, layers/*.geojson
Outputs:
  out/costgrid.bin      uint16 multipliers x100, 65535 = impassable (format: SPEC.md)
  out/costgrid.json     the same JSON header, for humans
  out/elevation.bin     int16 metres, same grid
  out/plants.bin        uint16, same grid: 1 easy, 2 medium, 3 tough plants, 0 none or on a trail
  out/streams.json      streams to cross on foot (not under roads or bridges)
  work/cost.tif         float32 multiplier GeoTIFF (inf = impassable) for checking in QGIS
  work/osm/sea.geojson  sea polygons (used by the map tiles)
"""
import json

import numpy as np
import rasterio
from rasterio import features
from shapely.geometry import shape

from kt import costmodel
from kt.config import bbox_tuple, cli, out, work
from kt.grid import GridSpec, grid_from_bbox, write_grid
from kt.landcover import plants
from kt.rasterize import burn_geom, mask, min_value, read_layer
from kt.streams import streams_json
from kt.terrain import sea_mask


def load_layers(cfg, grid: GridSpec):
    """Extension point: every layers/*.geojson becomes block / multiply / add."""
    shape_ = (grid.height, grid.width)
    hard_mult, add, block = np.ones(shape_), np.zeros(shape_), np.zeros(shape_, bool)
    defaults = cfg["cost"].get("layer_default", {"mode": "multiply", "value": 5, "buffer_m": 0})
    layer_dir = cfg["_paths"]["layers"]
    for path in sorted(layer_dir.glob("*.geojson")) if layer_dir.exists() else []:
        file_cfg = {**defaults, **cfg["cost"].get("layers", {}).get(path.name, {})}
        gdf = read_layer(path, grid.crs)
        for _, feat in gdf.iterrows():
            props = {k: feat[k] for k in ("mode", "value", "buffer_m") if k in feat and feat[k] is not None
                     and not (isinstance(feat[k], float) and np.isnan(feat[k]))}
            c = {**file_cfg, **props}
            m = burn_geom(feat.geometry, grid, float(c["buffer_m"]))
            if c["mode"] == "block":
                block |= m
            elif c["mode"] == "multiply":
                hard_mult = np.where(m, hard_mult * float(c["value"]), hard_mult)
            elif c["mode"] == "add":
                add = np.where(m, add + float(c["value"]), add)
            else:
                raise ValueError(f"{path.name}: unknown mode {c['mode']!r}")
        print(f"  layer {path.name}: {len(gdf)} features ({file_cfg['mode']})")
    return hard_mult, add, block


def main():
    cfg = cli(__doc__)
    cc = cfg["cost"]
    grid = grid_from_bbox(bbox_tuple(cfg), cfg["crs"], cfg["cell_size_m"])
    with rasterio.open(work(cfg, "dem_utm.tif")) as src:
        dem = src.read(1)
        assert (src.width, src.height) == (grid.width, grid.height), "re-run 01_dem.py (grid changed)"
    with rasterio.open(work(cfg, "slope_deg.tif")) as src:
        slope = src.read(1)
    osm = work(cfg, "osm", "x").parent
    shp = (grid.height, grid.width)

    # Trails: cheapest class wins per cell.
    hw = read_layer(osm / "highways.geojson", grid.crs)
    factors = cc["trail_factors"]
    pairs = []
    for g, h in zip(hw.geometry, hw.get("highway", [])):
        f = factors.get(h, factors["default"])
        if f is not None:
            pairs.append((g, f))
    trail = min_value(pairs, grid, all_touched=True)
    print(f"  trails: {len(pairs)} lines -> {np.isfinite(trail).sum()} cells")

    # Water + buildings (soft: a trail through the cell overrides them).
    wa = read_layer(osm / "water_areas.geojson", grid.crs)
    soft_block = mask(wa.geometry, grid, all_touched=False, buffer_m=cc["water_block_buffer_m"])
    ww = read_layer(osm / "waterways.geojson", grid.crs)
    if "tunnel" in ww:
        ww = ww[ww["tunnel"].isna()]  # culverts are not obstacles
    wtype = ww.get("waterway")
    rivers = ww[wtype.isin(cc["river_block_types"])] if len(ww) else ww
    soft_block |= mask(rivers.geometry, grid, all_touched=True, buffer_m=cc["river_buffer_m"])
    soft_mult = np.ones(shp)
    for kind, fac in sorted(cc["stream_factors"].items(), key=lambda kv: kv[1]):
        sel = ww[wtype == kind] if len(ww) else ww
        m = mask(sel.geometry, grid, all_touched=True)
        soft_mult = np.where(m, np.maximum(soft_mult, fac), soft_mult)
    wl = read_layer(osm / "wetlands.geojson", grid.crs)
    soft_mult = np.where(mask(wl.geometry, grid, all_touched=False), soft_mult * cc["wetland_factor"], soft_mult)
    water_cells = int(soft_block.sum())
    out(cfg, "streams.json").write_text(streams_json(ww, hw, grid.crs))

    # Plants: kept out of the costs, as avoiding them is a choice in the app. Trails are clear.
    veg = plants(bbox_tuple(cfg), grid)
    write_grid(out(cfg, "plants.bin"), np.where(np.isnan(trail), veg, 0).astype("uint16"),
               {"kind": "plants", "dtype": "uint16", **grid.header(), "bbox_wgs84": list(bbox_tuple(cfg))})
    with rasterio.open(work(cfg, "plants.tif"), "w", driver="GTiff", width=grid.width, height=grid.height,
                       count=1, dtype="uint8", crs=grid.crs, transform=grid.transform, compress="deflate") as dst:
        dst.write(veg, 1)

    # Shapes only, half a million at a time: Tokyo has 7.7 million buildings, too many for the build machine at once.
    bmask, nb, step = np.zeros_like(soft_block), 0, 500_000
    while True:
        b = read_layer(osm / "buildings.geojson", grid.crs, columns=[], skip=nb, limit=step)
        bmask |= mask(b.geometry, grid, all_touched=False, buffer_m=cc["building_buffer_m"])
        nb += len(b)
        if len(b) < step:
            break
    soft_block |= bmask
    print(f"  water: {water_cells} cells blocked; buildings: {nb} -> {int(bmask.sum())} cells")

    sea = sea_mask(dem, cc["sea_level_block_m"])
    hard_block = sea | np.isnan(dem)
    hard_mult, add, layer_block = load_layers(cfg, grid)
    hard_block |= layer_block

    mult = costmodel.combine(slope, cc, trail_factor=trail, soft_multiplier=soft_mult,
                             hard_multiplier=hard_mult, add=add, soft_block=soft_block,
                             hard_block=hard_block)
    enc = costmodel.encode(mult)

    header = {"kind": "cost", "dtype": "uint16", "scale": 1 / costmodel.SCALE,
              "impassable": costmodel.IMPASSABLE, **grid.header(),
              "bbox_wgs84": list(bbox_tuple(cfg)), "max_slope_deg": cc["max_slope_deg"]}
    write_grid(out(cfg, "costgrid.bin"), enc, header)
    out(cfg, "costgrid.json").write_text(json.dumps(header, indent=2))

    elev = np.where(np.isnan(dem), -32768, np.clip(np.round(dem), -32767, 32767)).astype("int16")
    eheader = {"kind": "elevation", "dtype": "int16", "nodata": -32768, "units": "m",
               "vertical_datum": "EGM2008", **grid.header(), "bbox_wgs84": list(bbox_tuple(cfg))}
    write_grid(out(cfg, "elevation.bin"), elev, eheader)

    with rasterio.open(work(cfg, "cost.tif"), "w", driver="GTiff", width=grid.width, height=grid.height,
                       count=1, dtype="float32", crs=grid.crs, transform=grid.transform,
                       compress="deflate") as dst:
        dst.write(mult.astype("float32"), 1)

    # Sea polygons for the basemap (simplified, WGS84).
    import geopandas as gpd
    polys = [shape(g).simplify(grid.cell) for g, v in
             features.shapes(sea.astype("uint8"), mask=sea, transform=grid.transform) if v == 1]
    sea_gdf = gpd.GeoDataFrame(geometry=polys, crs=grid.crs).to_crs(4326)
    sp = osm / "sea.geojson"
    if sea_gdf.empty:
        sp.write_text('{"type":"FeatureCollection","features":[]}\n')
    else:
        sea_gdf.to_file(sp, driver="GeoJSON")

    imp = enc == costmodel.IMPASSABLE
    fin = costmodel.decode(enc[~imp])
    print(f"wrote out/costgrid.bin {grid.width}x{grid.height} ({enc.nbytes / 1e6:.1f} MB): "
          f"{100 * imp.mean():.1f}% impassable (sea {100 * sea.mean():.1f}%), " +
          (f"passable multiplier median={np.median(fin):.2f} p95={np.percentile(fin, 95):.2f}" if fin.size else "no passable land"))
    print("wrote out/elevation.bin, out/costgrid.json, work/cost.tif, work/osm/sea.geojson")


if __name__ == "__main__":
    main()
