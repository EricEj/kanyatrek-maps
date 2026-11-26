import mercantile
import numpy as np
from affine import Affine
from pmtiles.reader import MmapSource, Reader
from pmtiles.tile import TileType

from conftest import load_script
from kt import tiles
from kt.terrain import decode_terrain_rgb, encode_terrain_rgb


def test_warp_tile_constant_dem():
    # 0.2 deg DEM at 1 arcsec, constant 123 m
    n = 720
    dem = np.full((1, n, n), 123.0, dtype="float32")
    t = Affine(0.2 / n, 0, 77.2, 0, -0.2 / n, 8.4)
    tile = mercantile.tile(77.3, 8.3, 12)
    out = tiles.warp_tile(dem, t, "EPSG:4326", tile)
    assert out.shape == (1, 256, 256)
    np.testing.assert_allclose(out, 123.0)


def test_warp_tile_outside_is_nan():
    dem = np.full((1, 10, 10), 5.0, dtype="float32")
    t = Affine(0.001, 0, 77.2, 0, -0.001, 8.4)
    out = tiles.warp_tile(dem, t, "EPSG:4326", mercantile.tile(10.0, 50.0, 12))
    assert np.isnan(out).all()


def test_pmtiles_roundtrip(tmp_path):
    bbox = (77.1, 8.0, 77.6, 8.6)
    data = {}
    for t in tiles.tiles_for_bbox(bbox, 8, 10):
        data[(t.z, t.x, t.y)] = tiles.png_bytes(encode_terrain_rgb(np.full((256, 256), float(t.z))))
    p = tmp_path / "t.pmtiles"
    tiles.write_pmtiles(p, data, tile_type=TileType.PNG, bbox=bbox, metadata={"name": "t"})
    with open(p, "rb") as f:
        r = Reader(MmapSource(f))
        h = r.header()
        assert h["tile_type"] == TileType.PNG and h["min_zoom"] == 8 and h["max_zoom"] == 10
        assert r.metadata()["name"] == "t"
        (z, x, y), _ = next(iter(data.items()))
        import io
        from PIL import Image
        img = np.array(Image.open(io.BytesIO(r.get(z, x, y))))
        assert abs(decode_terrain_rgb(img)[0, 0] - z) < 0.06


def test_contours_of_cone():
    mod = load_script("07_tiles.py")
    cell = 30.0
    y, x = np.mgrid[0:101, 0:101]
    r = np.hypot(x - 50, y - 50) * cell
    dem = (500 - r * 0.2).astype("float32")  # cone, 500 m peak, ring at 400 m has radius 500 m
    t = Affine(cell, 0, 0, 0, -cell, 101 * cell)
    lines = mod.contour_lines(dem, t, interval=100, index_every=200, sigma=0)
    ring = [g for g, e, _ in lines if e == 400]
    assert len(ring) == 1
    cx, cy = 50.5 * cell, 101 * cell - 50.5 * cell
    radii = [np.hypot(px - cx, py - cy) for px, py in ring[0].coords]
    assert abs(np.mean(radii) - 500) < 5
    assert {e for _, e, _ in lines} == {100.0, 200.0, 300.0, 400.0}
    assert dict((e, i) for _, e, i in lines)[400.0] is True
