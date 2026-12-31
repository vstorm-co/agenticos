#!/bin/bash
# Puts the console's screens in the app's package (`mobile/ui/console`), where the
# next build of the app embeds them. Without it every screen opens from the server.
set -euo pipefail
cd "$(dirname "$0")"
(cd ../frontend && bun run build:local)
rm -rf ui/console
cp -R ../frontend/local-dist ui/console
# The app writes this page itself, from the copy in `manifest.json`.
rm ui/console/index.html
