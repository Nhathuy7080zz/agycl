#!/bin/sh
# Installs agycl. Options: --browser NAME_OR_PATH, --dry-run, --force, --uninstall
set -e
root=$(cd "$(dirname "$0")" && pwd)
if ! command -v uv >/dev/null 2>&1; then
    echo "error: uv not found. Install it from https://docs.astral.sh/uv/ and run this again." >&2
    exit 1
fi
uv sync --frozen --no-dev --directory "$root"
exec uv run --no-sync --directory "$root" python scripts/setup_agycl.py "$@"
