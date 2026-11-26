import json

import numpy as np
from pyproj import Transformer

from conftest import load_script


def test_layers_extension_point(tmp_path, grid):
    mod = load_script("05_cost_grid.py")
    t = Transformer.from_crs(grid.crs, 4326, always_xy=True)
    a = t.transform(*grid.cell_center(1, 0))
    b = t.transform(*grid.cell_center(1, 9))
    c = t.transform(*grid.cell_center(5, 0))
    d = t.transform(*grid.cell_center(5, 9))
    (tmp_path / "fences.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "LineString", "coordinates": [a, b]}}]}))
    (tmp_path / "zz_quarry.geojson").write_text(json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"mode": "block"}, "geometry": {"type": "LineString", "coordinates": [c, d]}}]}))
    (tmp_path / "empty.geojson").write_text('{"type":"FeatureCollection","features":[]}')
    cfg = {"_paths": {"layers": tmp_path},
           "cost": {"layers": {"fences.geojson": {"mode": "multiply", "value": 20, "buffer_m": 0}},
                    "layer_default": {"mode": "multiply", "value": 5, "buffer_m": 0}}}
    mult, add, block = mod.load_layers(cfg, grid)
    assert (mult[1] == 20).all() and (mult[0] == 1).all()
    assert block[5].all() and block.sum() == grid.width
    assert (add == 0).all()


def test_shipped_fences_layer_is_empty_featurecollection():
    from conftest import ROOT
    fc = json.loads((ROOT / "layers" / "fences.geojson").read_text())
    assert fc["type"] == "FeatureCollection" and fc["features"] == []
