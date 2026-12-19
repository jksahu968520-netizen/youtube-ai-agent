#!/usr/bin/env bash
# Auto Pilot ka data (state, settings, uploads) "autopilot-data" branch me save karo.
# Tokens/secrets kabhi save nahi hote; wo GitHub secret YOUTUBE_AUTH se aate hain.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
[ -d data ] || exit 0

rm -rf data/tokens data/.secret data/.fc-cache data/fonts.conf data/server.pid data/server.log
rm -f data/ui_*.png data/autopilot.tmp
rm -rf data/jobs/*/__pycache__

export GIT_AUTHOR_NAME="Auto Pilot"
export GIT_AUTHOR_EMAIL="autopilot@users.noreply.github.com"
export GIT_COMMITTER_NAME="Auto Pilot"
export GIT_COMMITTER_EMAIL="autopilot@users.noreply.github.com"

PARENT=""
if git ls-remote --exit-code --heads origin autopilot-data >/dev/null 2>&1; then
  git fetch --depth=1 origin autopilot-data >/dev/null 2>&1
  PARENT="$(git rev-parse FETCH_HEAD)"
fi

IDX="$ROOT/.data-index"
TREE="$(cd data && GIT_DIR="$ROOT/.git" GIT_WORK_TREE="$ROOT/data" GIT_INDEX_FILE="$IDX" git add -A -f . \
  && GIT_DIR="$ROOT/.git" GIT_WORK_TREE="$ROOT/data" GIT_INDEX_FILE="$IDX" git write-tree)"
rm -f "$IDX"

if [ -n "$PARENT" ] && [ "$(git rev-parse "$PARENT^{tree}")" = "$TREE" ]; then
  echo "Auto Pilot data me koi badlav nahi. Save skip."
  exit 0
fi

STAMP="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
if [ -n "$PARENT" ]; then
  COMMIT="$(git commit-tree "$TREE" -p "$PARENT" -m "Auto Pilot data $STAMP")"
else
  COMMIT="$(git commit-tree "$TREE" -m "Auto Pilot data $STAMP")"
fi
git push origin "$COMMIT:refs/heads/autopilot-data"
echo "Auto Pilot data saved."
