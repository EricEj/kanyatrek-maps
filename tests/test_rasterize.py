import numpy as np
from shapely.geometry import LineString, Point

from kt.rasterize import burn_geom, mask, min_value


def test_building_buffer_blocks_cell_centre(grid):
    x, y = grid.cell_center(3, 3)
    small = Point(x + 6, y).buffer(3)          # 3 m radius house 6 m off centre
    assert not mask([small], grid, all_touched=False).any()
    m = mask([small], grid, all_touched=False, buffer_m=5)
    assert m[3, 3] and m.sum() == 1


def test_lines_are_8_connected(grid):
    x0, y0 = grid.cell_center(0, 0)
    x1, y1 = grid.cell_center(7, 9)
    m = mask([LineString([(x0, y0), (x1, y1)])], grid, all_touched=True)
    rows, cols = np.nonzero(m)
    cells = set(zip(rows.tolist(), cols.tolist()))
    # every touched cell except the end has a neighbour (8-conn) closer to the end
    assert (0, 0) in cells and (7, 9) in cells
    from scipy import ndimage
    _, n = ndimage.label(m, structure=np.ones((3, 3)))
    assert n == 1


def test_min_value_cheapest_wins(grid):
    x0, y = grid.cell_center(2, 0)
    x1, _ = grid.cell_center(2, 9)
    road = (LineString([(x0, y), (x1, y)]), 0.6)
    path = (LineString([(x0, y), (x1, y)]), 0.8)
    v = min_value([road, path], grid, all_touched=True)
    assert np.nanmax(v[2]) == 0.6
    assert np.isnan(v[0]).all()
    v2 = min_value([path, road], grid, all_touched=True)
    np.testing.assert_array_equal(np.nan_to_num(v), np.nan_to_num(v2))


def test_burn_geom_line_vs_polygon(grid):
    x, y = grid.cell_center(4, 4)
    poly = Point(x, y).buffer(10)
    assert burn_geom(poly, grid, 0).sum() == 1
    line = LineString([grid.cell_center(4, 0), grid.cell_center(4, 9)])
    assert burn_geom(line, grid, 0)[4].all()


def test_read_vector_keeps_bad_osm_dates_as_text(tmp_path):
    import json
    from kt.rasterize import read_vector
    feats = [{"type": "Feature", "properties": {"start_date": v}, "geometry": {"type": "Point", "coordinates": [1, 2]}}
             for v in ("2020-01-01", "20225-01-01")]
    seq = tmp_path / "a.geojsonseq"
    seq.write_text("".join("\x1e" + json.dumps(f) + "\n" for f in feats))
    fc = tmp_path / "a.geojson"
    fc.write_text(json.dumps({"type": "FeatureCollection", "features": feats}))
    for p in (seq, fc):
        g = read_vector(p)
        assert list(g.start_date) == ["2020-01-01", "20225-01-01"] and g.crs.to_epsg() == 4326
