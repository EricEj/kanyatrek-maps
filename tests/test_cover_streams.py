import json

import geopandas as gpd
import numpy as np
from shapely.geometry import LineString

from kt.landcover import plant_classes, tiles_for_bbox
from kt.streams import streams_json


def test_tiles():
    assert tiles_for_bbox(77.1, 8.0, 77.6, 8.6) == ["N06E075"]
    assert tiles_for_bbox(-1, -1, 1, 1) == ["S03W003", "S03E000", "N00W003", "N00E000"]


def test_plant_classes():
    def one(cover, green):
        return int(plant_classes(np.full((9, 9), cover), np.full((9, 9), green, "uint8"))[4, 4])
    assert [one(30, 250), one(10, 180), one(10, 220), one(20, 100), one(80, 0)] == [1, 2, 3, 3, 0]


def test_stream_has_a_gap_at_a_road_but_not_at_a_path():
    crs = "EPSG:32643"
    ww = gpd.GeoDataFrame({"waterway": ["stream"], "name": ["A"]}, geometry=[LineString([(8e5, 9e5), (8e5, 901000)])], crs=crs)
    across = [LineString([(799900, 900500), (800100, 900500)])]
    road = gpd.GeoDataFrame({"class": ["road"], "bridge": [None]}, geometry=across, crs=crs)
    path = gpd.GeoDataFrame({"class": ["path"], "bridge": [None]}, geometry=across, crs=crs)
    assert len(json.loads(streams_json(ww, road, crs))) == 2
    assert len(json.loads(streams_json(ww, path, crs))) == 1
