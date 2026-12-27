#!/usr/bin/env bash
# Run once inside the Sprite, from the tollbane folder.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Copy .env.example to .env and fill it in first."; exit 1; }
chmod 600 .env
python3 -m venv .venv
.venv/bin/pip install -q -r requirements.txt
sprite-env services create tollbane --cmd bash --args "$PWD/deploy/run.sh" --http-port 8080
echo "Running. Next: make the URL public, then run: bash deploy/run.sh webhook <your Sprite URL>"
