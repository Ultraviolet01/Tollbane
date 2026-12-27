#!/usr/bin/env bash
# Starts Tollbane on a Sprite with the settings in .env
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
exec .venv/bin/python -m tollbane "${1:-serve}" "${@:2}"
