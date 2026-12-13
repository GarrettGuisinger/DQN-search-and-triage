#!/usr/bin/env bash
# Overnight DQN vs BA*(tile=6) comparison on the REAL Gazebo sim (headless), across 40/60/80 m city sizes and
# hood/downtown styles. See run_experiment_gazebo.py's docstring for the time budget / ordering rationale.
#
# Run from WSL:
#   wsl -d Ubuntu-24.04 -- bash /mnt/c/<path-to>/DQN-search-and-triage/aas_compare/compare_sizes_gazebo.sh
set -uo pipefail   # not -e: a single failed run must not kill the whole overnight job

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTDIR="${OUTDIR:-$HOME/aas_experiments/size_tile6_gazebo}"

source "$HOME/aas-venv/bin/activate"

python3 "$SCRIPT_DIR/run_experiment_gazebo.py" \
    --outdir "$OUTDIR" \
    --out-png "$SCRIPT_DIR/compare_sizes_curves_gazebo.png" \
    --sizes 40 60 80 \
    --styles hood downtown \
    --max-seeds 5 \
    --tile 6 \
    --time 500 \
    --deadline-hours 9.0 \
    --per-run-cap-s 4200

cp "$OUTDIR/summary.txt" "$SCRIPT_DIR/compare_sizes_summary_gazebo.txt" 2>/dev/null || true
echo "overnight run finished (or hit its deadline). images/summary in $SCRIPT_DIR, raw logs + npz in $OUTDIR"
