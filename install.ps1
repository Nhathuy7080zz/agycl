# Installs agycl. Options: --browser NAME_OR_PATH, --dry-run, --force, --uninstall
$ErrorActionPreference = 'Stop'
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host 'error: uv not found. Install it from https://docs.astral.sh/uv/ and run this again.'
    exit 1
}
uv sync --frozen --no-dev --directory $PSScriptRoot
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
uv run --no-sync --directory $PSScriptRoot python scripts/setup_agycl.py @args
exit $LASTEXITCODE
