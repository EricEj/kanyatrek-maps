"""An area with nothing to match (e.g. no private land) must give an empty layer, not a crash."""
import importlib.util
from pathlib import Path


from kt import osm


def test_empty_export_gives_empty_layer(tmp_path, monkeypatch):
    monkeypatch.setattr(osm, "area_pbf", lambda cfg: tmp_path / "area.osm.pbf")
    monkeypatch.setattr(osm, "work", lambda cfg, *p: tmp_path.joinpath(*p))
    (tmp_path / "osm").mkdir()
    monkeypatch.setattr(osm, "_osmium", lambda *a: Path(a[a.index("-o") + 1]).write_text("\n"))
    r = osm.features_from_pbf({}, ["nwr/access=private"], "restricted")
    assert len(r) == 0 and r.crs.to_epsg() == 4326

    spec = importlib.util.spec_from_file_location("osm03", Path(__file__).parents[1] / "03_osm.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    r["kind"] = [x for x in m.col(r, "landuse")]
    assert m.save(r, ["kind", "name"], tmp_path / "restricted.geojson") == 0
