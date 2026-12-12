#!/usr/bin/env bash
# Build static/css/site.css with the Tailwind standalone CLI (no Node).
# Used by the deploy workflow and by CI's browser tests, so both serve the
# same stylesheet. Pinned version; see tailwind.config.js.
set -euo pipefail
cd "$(dirname "$0")/.."
TAILWIND_VERSION=v3.4.17
curl -fsSL -o tailwindcss "https://github.com/tailwindlabs/tailwindcss/releases/download/$TAILWIND_VERSION/tailwindcss-linux-x64"
chmod +x tailwindcss
./tailwindcss -c tailwind.config.js -i static/css/tailwind.input.css -o static/css/site.css --minify
rm tailwindcss
test -s static/css/site.css
