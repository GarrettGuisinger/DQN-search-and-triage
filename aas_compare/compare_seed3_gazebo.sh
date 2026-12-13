#!/usr/bin/env bash
# Seed-3 DQN (h256_stage3_seed3) on the REAL Gazebo sim, on the same 30 layouts as the Dec 3 DQN vs BA* grid
# (40/60/80 m x hood/downtown x seeds 0-4). Only the DQN is flown: the BA* runs from that grid are reused
# (merge_gazebo_results.py combines them). The script resumes from OUTDIR if it is stopped and restarted.
#
# Run from WSL:
#   wsl -d Ubuntu-24.04 -- bash /mnt/c/<path-to>/DQN-search-and-triage/aas_compare/compare_seed3_gazebo.sh
set -uo pipefail   # not -e: a single failed run must not kill the whole job

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTDIR="${OUTDIR:-$HOME/aas_experiments/size_tile6_gazebo_seed3}"
MODEL="${MODEL:-$HOME/models/h256_stage3_seed3.pth}"

source "$HOME/aas-venv/bin/activate"

python3 "$SCRIPT_DIR/run_experiment_gazebo.py" \
    --outdir "$OUTDIR" \
    --out-png "$OUTDIR/unused.png" \
    --model "$MODEL" \
    --label h256_stage3_seed3 \
    --algs dqn \
    --sizes 40 60 80 \
    --styles hood downtown \
    --max-seeds 5 \
    --tile 6 \
    --time 500 \
    --deadline-hours "${DEADLINE_HOURS:-30}" \
    --per-run-cap-s 4200

echo "seed-3 Gazebo run finished (or hit its deadline). raw logs + npz + summary in $OUTDIR"
