import numpy as np
from pyproj import Transformer

from kt.grid import MAGIC, grid_from_bbox, read_grid, write_grid


def test_roundtrip_uint16_and_alignment(tmp_path, grid):
    arr = np.arange(grid.width * grid.height, dtype="uint16").reshape(grid.height, grid.width)
    arr[0, 0] = 65535
    hdr = {"kind": "cost", "dtype": "uint16", **grid.header()}
    p = tmp_path / "g.bin"
    write_grid(p, arr, hdr)
    buf = p.read_bytes()
    assert buf[:8] == MAGIC
    n = int.from_bytes(buf[8:12], "little")
    assert (12 + n) % 8 == 0
    assert len(buf) == 12 + n + arr.size * 2
    h2, a2 = read_grid(p)
    assert h2["width"] == grid.width and h2["origin_y"] == grid.origin_y
    np.testing.assert_array_equal(a2, arr)


def test_roundtrip_int16_negative(tmp_path, grid):
    arr = np.full((grid.height, grid.width), -32768, dtype="int16")
    arr[3, 4] = -5
    arr[4, 3] = 1658
    p = tmp_path / "e.bin"
    write_grid(p, arr, {"kind": "elevation", "dtype": "int16", **grid.header()})
    _, a2 = read_grid(p)
    np.testing.assert_array_equal(a2, arr)


def test_little_endian_on_disk(tmp_path, grid):
    arr = np.zeros((grid.height, grid.width), dtype="uint16")
    arr[0, 0] = 0x0102
    p = tmp_path / "g.bin"
    write_grid(p, arr, {"dtype": "uint16", **grid.header()})
    buf = p.read_bytes()
    n = int.from_bytes(buf[8:12], "little")
    assert buf[12 + n:12 + n + 2] == b"\x02\x01"


def test_grid_from_bbox_covers_and_aligned():
    bbox = (77.1, 8.0, 77.6, 8.6)
    g = grid_from_bbox(bbox, "EPSG:32643", 30)
    assert g.origin_x % 30 == 0 and g.origin_y % 30 == 0
    t = Transformer.from_crs(4326, 32643, always_xy=True)
    minx, miny, maxx, maxy = g.bounds
    for lon in (77.1, 77.35, 77.6):
        for lat in (8.0, 8.3, 8.6):
            x, y = t.transform(lon, lat)
            assert minx <= x <= maxx and miny <= y <= maxy
    # ~55 km x 66 km at 30 m
    assert 1800 < g.width < 1900 and 2150 < g.height < 2250


def test_cell_center(grid):
    assert grid.cell_center(0, 0) == (700_015.0, 949_985.0)
    assert grid.cell_center(7, 9) == (700_000 + 9.5 * 30, 950_000 - 7.5 * 30)
