import math

from conftest import load_script
from kt.places import MINZOOM, RANK, classify, is_latin, label_for, nearest_settlement, parse_ele, search_names


def test_classify_first_rule_wins():
    assert classify({"place": "town"}) == "town"
    assert classify({"natural": "peak", "name": "X"}) == "peak"
    assert classify({"waterway": "waterfall"}) == "waterfall"
    assert classify({"amenity": "place_of_worship", "religion": "hindu"}) == "worship"
    assert classify({"historic": "fort"}) == "historic"          # any value
    assert classify({"tourism": "viewpoint", "historic": "yes"}) == "viewpoint"
    assert classify({"amenity": "bench"}) is None
    assert classify({"place": float("nan"), "natural": "peak"}) == "peak"


def test_label_prefers_english_and_skips_non_latin():
    assert label_for({"name": "நாகர்கோவில்", "name:en": "Nagercoil"}) == "Nagercoil"
    assert label_for({"name": "Suchindram"}) == "Suchindram"
    assert label_for({"name": "சுசீந்திரம்"}) is None
    assert is_latin("Mahendragiri Hill") and not is_latin("மகேந்திரகிரி")


def test_search_names_dedupe_and_split():
    names = search_names({"name": "A;B", "name:en": "A", "name:ta": "அ"})
    assert names == ["A", "B", "அ"]


def test_parse_ele():
    assert parse_ele("1645") == 1645
    assert parse_ele("1645 m") == 1645
    assert parse_ele("1000 ft") == 305
    assert parse_ele("approx") is None
    assert parse_ele(None) is None


def test_every_category_has_rank_and_zoom():
    assert set(RANK) == set(MINZOOM)
    assert RANK["city"] < RANK["village"] < RANK["fuel"]


def test_app_categories_match_pipeline():
    """The app's category list (TypeScript) must cover every pipeline category."""
    from conftest import ROOT
    ts = (ROOT.parent / "app" / "src" / "places" / "categories.ts").read_text()
    for cat in RANK:
        assert f"  {cat}: {{" in ts, f"category {cat} missing in app/src/places/categories.ts"


def test_world_minzoom_from_scalerank():
    mod = load_script("10_world.py")
    assert mod.minzoom_from_scalerank(0) == 0
    assert mod.minzoom_from_scalerank(5) == 3
    assert mod.minzoom_from_scalerank(20) == 7
    assert mod.minzoom_from_scalerank(None) == 7
    assert mod.minzoom_from_scalerank(math.nan) == 7


def test_nearest_settlement():
    settl = [("Nagercoil", 77.43, 8.18), ("Thuckalay", 77.32, 8.25)]
    assert nearest_settlement([(77.42, 8.17), (77.31, 8.26)], settl) == ["Nagercoil", "Thuckalay"]
    assert nearest_settlement([(77.0, 8.0)], []) == [None]
