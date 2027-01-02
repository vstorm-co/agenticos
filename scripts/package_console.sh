#!/bin/bash
# Puts the console's screens in an app's package (`<app>/ui/console`), where the next
# build of that app embeds them. Without it every screen opens from the server.
#
#   scripts/package_console.sh mobile    # iPhone
#   scripts/package_console.sh desktop   # macOS
set -euo pipefail
app="${1:-}"
case "$app" in
  mobile | desktop) ;;
  *)
    echo "usage: $0 mobile|desktop" >&2
    exit 2
    ;;
esac
cd "$(dirname "$0")/.."
(cd frontend && bun run build:local)
rm -rf "$app/ui/console"
cp -R frontend/local-dist "$app/ui/console"
# The app writes this page itself, from the copy in `manifest.json`.
rm "$app/ui/console/index.html"
