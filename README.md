# KanyaTrek data pipeline (runs on the laptop)

Builds every offline file the phone app needs for the area in `config.yaml`
(default: Kanyakumari, lon 77.1–77.6, lat 8.0–8.6). Internet is needed **only here**,
never on the phone.

## One-time setup (macOS)

```bash
brew install tippecanoe osmium-tool
cd data-pipeline
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

No system GDAL is needed — `rasterio` ships its own. Python 3.12 is used because
geospatial wheels are most reliable there.

## Run everything

```bash
cd data-pipeline
./run_all.sh            # or: ./run_all.sh my-other-area.yaml
```

First full run: about 10 minutes (it downloads ~310 MB of OSM state extracts, ~60 MB of
Microsoft buildings, ~35 MB of Natural Earth and the DEM/imagery windows). Everything is
cached in `work/`, so re-runs take a minute or two.

## Steps one by one

All commands run from `data-pipeline/`; every script accepts `--config path.yaml`.

| # | Command | What it does | Output files |
|---|---|---|---|
| 1 | `.venv/bin/python 01_dem.py` | Reads Copernicus GLO-30 COG tiles covering the bbox straight from the public AWS bucket, merges, then reprojects to the 30 m UTM 43N grid | `work/dem_wgs84.tif`, `work/dem_utm.tif` |
| 2 | `.venv/bin/python 02_slope.py` | Horn slope in degrees | `work/slope_deg.tif` |
| 3a | `.venv/bin/python 03_osm.py` | OSM highways, water areas, wetlands, waterways and buildings. Default `osm.source: pbf`: downloads the Tamil Nadu + Kerala extracts from download.openstreetmap.fr once, clips them to the bbox and merges them with osmium. Alternative `overpass` (public API, often overloaded). Roads and water get a Latin-script `label` |  `work/osm/highways.geojson`, `water_areas.geojson`, `wetlands.geojson`, `waterways.geojson`, `buildings_osm.geojson` |
| 3b | `.venv/bin/python 04_buildings.py` | Microsoft ML building footprints for the bbox, keeping only those that don't overlap an OSM building | `work/osm/buildings_ms.geojson`, `work/osm/buildings.geojson` (combined) |
| 4 | `.venv/bin/python 05_cost_grid.py` | Combines slope, trails, water, buildings, sea and `layers/*.geojson` into the cost grid | `out/costgrid.bin`, `out/costgrid.json`, `out/elevation.bin`, `work/cost.tif`, `work/osm/sea.geojson` |
| 5a | `.venv/bin/python 06_imagery.py` | Sentinel-2 L2A true-colour mosaic (least-cloudy scenes first) from Earth Search | `work/imagery_3857.tif`, `work/imagery_scenes.txt` |
| 5b | `.venv/bin/python 07_tiles.py` | Tiles everything into PMTiles + writes the manifest. `--only terrain,imagery,contours,map` runs a subset | `out/terrain.pmtiles`, `out/imagery.pmtiles`, `out/contours.pmtiles`, `out/map.pmtiles`, `out/manifest.json` |
| 6 | `.venv/bin/python 08_preview.py` (optional) | Renders a 4-panel check image | `out/preview.png` |
| 7 | `.venv/bin/python 09_places.py` | Landmarks (places, peaks, waterfalls, viewpoints, temples, schools, hospitals, stations…) from the same OSM source, classified by `kt/places.py` | `out/places.pmtiles`, `out/places.json` (offline search index) |
| 8 | `.venv/bin/python 10_world.py` | Low-detail world basemap from Natural Earth (public domain), zoom 0–7 | `out/world.pmtiles` |
| 9 | `.venv/bin/python 11_fonts.py` | Noto Sans label fonts (Latin glyph ranges, OFL) for offline map labels | `out/fonts/…/*.pbf` |

Each script prints what it wrote plus a few sanity numbers (e.g. slope stats,
% impassable cells, tile counts, file sizes).

### Expected `out/` for the default bbox (measured on the first run)

See the table in [../PROGRESS.md](../PROGRESS.md) ("Stage 1 results").

## Tests

```bash
cd data-pipeline
.venv/bin/python -m pytest -q
```

Offline, synthetic-data tests for the grid format, slope, sea mask, terrain-RGB encoding,
cost model, rasterisation, layers extension point, tiling and contours.

## Checking the results on the laptop (optional)

Open in QGIS (free): `work/dem_utm.tif`, `work/slope_deg.tif`, `work/cost.tif`
(set the colour ramp; `inf` cells are impassable), and the `work/osm/*.geojson` files.
`out/*.pmtiles` can be dropped onto <https://pmtiles.io> (it reads the file locally in
the browser) to preview the tiles.

## Tuning the cost model

Everything lives under `cost:` in `config.yaml`; re-run `05_cost_grid.py` after editing.

- `slope_curve` — `[slope_deg, multiplier]` points, linearly interpolated. Flat open ground = 1.0.
- `max_slope_deg` — cells steeper than this are impassable (unless a trail runs through them and `trails_override_max_slope` is true).
- `trail_factors` — multiplier by OSM `highway=*` value; `null` ignores that class.
- `building_buffer_m`, `river_buffer_m`, `river_block_types`, `stream_factors`, `wetland_factor`.
- `sea_level_block_m` — DEM cells at or below this height that touch the grid edge become sea.

## Extra cost layers (extension point)

Every `layers/*.geojson` (WGS84) is burned into the grid. Per-file defaults come from
`cost.layers` in the config (else `cost.layer_default`); any feature can override with
properties:

| property | values | meaning |
|---|---|---|
| `mode` | `block` / `multiply` / `add` | impassable / multiply the cost / add to the multiplier |
| `value` | number | factor or addend (ignored for `block`) |
| `buffer_m` | number | buffer before rasterising |

`layers/fences.geojson` ships empty (multiply ×20, 3 m buffer). To add fences: draw lines in
QGIS or <https://geojson.io>, save into that file, re-run `05_cost_grid.py`. Future AI
outputs (detected fences, houses, trails) should be written here as new files.

## Grid file format

Documented in [../SPEC.md](../SPEC.md#grid-file-format-costgridbin-elevationbin).
Cost cell value `v`: multiplier = `v / 100`, `65535` = impassable.

## Data sources and licences

| Data | Source | Licence / attribution |
|---|---|---|
| Elevation | Copernicus DEM GLO-30 (AWS open data) | © DLR e.V. 2010-2014 and © Airbus 2014-2018, provided under COPERNICUS by the EU and ESA |
| Map, trails, water, buildings, landmarks | OpenStreetMap (download.openstreetmap.fr extracts) | © OpenStreetMap contributors, ODbL |
| World basemap | Natural Earth | Public domain |
| Label fonts | Noto Sans (via protomaps/basemaps-assets) | SIL Open Font License |
| Extra buildings | Microsoft Global ML Building Footprints | ODbL |
| Imagery | Sentinel-2 L2A via Earth Search (AWS open data) | Contains modified Copernicus Sentinel data |

These strings are also in `out/manifest.json` so the app can show them.

## After changing data

The iPhone app bundles `out/` at build time. After re-running any step:

```bash
cd ../app && npm run sync-data
```

then rebuild the app (see `app/README.md`).
