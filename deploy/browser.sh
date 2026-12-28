#!/usr/bin/env bash
# Installs the browser for cancelling on company websites. Run once inside the Sprite, from the tollbane folder.
set -euo pipefail
cd "$(dirname "$0")/.."
.venv/bin/pip install -q "playwright>=1.49"
sudo env PATH="$PATH" .venv/bin/playwright install-deps chromium
.venv/bin/playwright install chromium-headless-shell
echo "Done. Set TOLLBANE_BROWSER=owner (or everyone) in .env and restart the service."
