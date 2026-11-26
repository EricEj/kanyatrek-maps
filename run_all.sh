#!/usr/bin/env bash
# Run the whole data pipeline in order. Usage: ./run_all.sh [path/to/config.yaml]
set -euo pipefail
cd "$(dirname "$0")"
CFG=${1:-config.yaml}
PY=.venv/bin/python
# 07_tiles runs last so out/manifest.json lists every file.
for step in 01_dem 02_slope 03_osm 04_buildings 05_cost_grid 06_imagery 09_places 10_world 11_fonts 07_tiles; do
  echo "=== $step ==="
  "$PY" "$step.py" --config "$CFG"
done
