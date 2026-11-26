import numpy as np
import pytest

from kt.terrain import decode_terrain_rgb, encode_terrain_rgb, sea_mask, slope_degrees


@pytest.mark.parametrize("deg", [0, 5, 10, 30, 45])
def test_slope_of_plane(deg):
    cell = 30.0
    cols = np.arange(20) * cell
    dem = np.tile(cols * np.tan(np.radians(deg)), (15, 1))
    s = slope_degrees(dem, cell)
    np.testing.assert_allclose(s[1:-1, 1:-1], deg, atol=1e-4)


def test_slope_diagonal_plane():
    cell = 30.0
    y, x = np.mgrid[0:20, 0:20] * cell
    dem = (x + y) * np.tan(np.radians(20)) / np.sqrt(2)
    s = slope_degrees(dem, cell)
    np.testing.assert_allclose(s[1:-1, 1:-1], 20, atol=1e-3)


def test_slope_nan_propagates():
    dem = np.zeros((5, 5))
    dem[2, 2] = np.nan
    s = slope_degrees(dem, 30)
    assert np.isnan(s[2, 2]) and np.isnan(s[1, 1]) and not np.isnan(s[0, 4])


def test_sea_mask_edge_connected_only():
    dem = np.full((6, 6), 50.0)
    dem[:, 0] = 0          # coast on west edge
    dem[3, 3] = -1         # inland depression, not sea
    dem[0, 5] = np.nan     # nodata at edge counts as sea
    m = sea_mask(dem, 0)
    assert m[:, 0].all() and not m[3, 3] and m[0, 5] and not m[2, 2]


def test_terrain_rgb_roundtrip():
    e = np.array([[-50.2, 0.0, 12.3], [1658.7, 8848.0, np.nan]])
    back = decode_terrain_rgb(encode_terrain_rgb(e))
    np.testing.assert_allclose(back[0], e[0], atol=0.051)
    np.testing.assert_allclose(back[1, :2], e[1, :2], atol=0.051)
    assert back[1, 2] == pytest.approx(0.0, abs=0.051)


def test_terrain_rgb_known_value():
    # 0 m -> 100000 -> (1, 134, 160)
    assert encode_terrain_rgb(np.array([[0.0]]))[0, 0].tolist() == [1, 134, 160]
