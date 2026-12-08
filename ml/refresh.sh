#!/bin/bash
# Refresh site-data with the newest reports and push it, so the site updates.
# Run daily by ~/Library/LaunchAgents/com.drainwatch.refresh.plist; log in ml/raw/refresh.log.
# Only reports change day to day. The checks in validate.py cover past seasons, so they are not rerun.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=.venv/bin/python
caffeinate -i -w $$ &  # or the Mac falls asleep mid-download
echo "== $(date '+%Y-%m-%d %H:%M')"

# never sweep up work in progress
[ "$(git branch --show-current)" = main ] || { echo "skipped: not on main"; exit 0; }
[ -z "$(git status --porcelain --untracked-files=no)" ] || { echo "skipped: uncommitted changes"; exit 0; }
git fetch -q origin main
[ -z "$(git rev-list origin/main..HEAD)" ] || { echo "skipped: local commits not pushed yet"; exit 0; }
git merge -q --ff-only origin/main

# download.py skips files it has, so set the old ones aside, and put them back if anything fails.
# Get It Done files from before last year no longer change, so they stay.
FRESH=(sd_reports.csv sd_report_counts.csv)
for name in "closed_$(date +%Y)" "closed_$(($(date +%Y) - 1))" open; do FRESH+=("get_it_done/${name}_water.csv" "get_it_done/${name}_other.csv"); done
OLD=ml/raw/previous
mkdir -p $OLD/get_it_done
for f in "${FRESH[@]}"; do [ ! -f "ml/raw/$f" ] || mv "ml/raw/$f" "$OLD/$f"; done
restore() {
  for f in "${FRESH[@]}"; do [ -f "ml/raw/$f" ] || [ ! -f "$OLD/$f" ] || mv "$OLD/$f" "ml/raw/$f"; done
  git checkout -q -- site-data  # the tree was clean at the start, so this only drops a half-made export
}
trap restore EXIT
$PY ml/download.py | grep -v "already here"
$PY -W ignore ml/export.py
$PY contract/check.py

git add site-data
git diff --cached --quiet && { echo "no change"; exit 0; }
through=$($PY -c "import pandas as pd; print(pd.read_csv('ml/raw/sd_reports.csv', usecols=['date_requested']).date_requested.max()[:10])")
git commit -q -m "chore(data): refresh ratings with reports through $through"
git pull -q --rebase origin main || { git rebase --abort; echo "stopped: rebase conflict, refresh commit kept locally"; exit 1; }
git push -q origin main
echo "pushed reports through $through"
