#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
STATE="$HOME/.local/share/paper-experiments"
mkdir -p "$STATE"
chmod 700 "$STATE"
umask 077
export EXPERIMENT_DB="$STATE/paper.sqlite"
if [ -f "$STATE/env.sh" ]; then
  set -a
  source "$STATE/env.sh"
  set +a
fi
exec 9>"$STATE/run.lock"
flock -n 9 || { echo "Experiment already running"; exit 1; }
python3 -m unittest discover -s experiments -p 'test_*.py'
exec python3 -u experiments/run_system.py --mode "${1:-prediction}" >>"$STATE/system.log" 2>&1
