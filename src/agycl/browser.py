"""Find an installed Chromium-based browser and run chrome-devtools-mcp on it.

agy starts this module (the agycl-browser command) as an MCP server, so the browser is detected on every run.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

PROFILE = Path.home() / ".cache" / "agycl" / "browser-profile"

# In order of preference: name -> (path below a Windows program folder, macOS app name, Linux commands)
BROWSERS = {
    "edge": (r"Microsoft\Edge\Application\msedge.exe", "Microsoft Edge", ("microsoft-edge", "microsoft-edge-stable")),
    "chrome": (r"Google\Chrome\Application\chrome.exe", "Google Chrome", ("google-chrome", "google-chrome-stable")),
    "chromium": (r"Chromium\Application\chrome.exe", "Chromium", ("chromium", "chromium-browser")),
    "brave": (r"BraveSoftware\Brave-Browser\Application\brave.exe", "Brave Browser", ("brave-browser", "brave")),
    "vivaldi": (r"Vivaldi\Application\vivaldi.exe", "Vivaldi", ("vivaldi", "vivaldi-stable")),
}


def _locate(name: str) -> Path | None:
    windows_path, mac_app, linux_commands = BROWSERS[name]
    system = platform.system()
    if system == "Windows":
        folders = [os.environ.get(var) for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
        candidates = [Path(folder) / windows_path for folder in folders if folder]
    elif system == "Darwin":
        folders = [Path("/Applications"), Path.home() / "Applications"]
        candidates = [folder / f"{mac_app}.app" / "Contents" / "MacOS" / mac_app for folder in folders]
    else:
        candidates = [Path(found) for found in map(shutil.which, linux_commands) if found]
    return next((path for path in candidates if path.is_file()), None)


def find_browser() -> tuple[str, Path] | None:
    """The browser to use as (name, executable). AGYCL_BROWSER, a name or a path, overrides detection."""
    choice = os.environ.get("AGYCL_BROWSER", "").strip()
    if choice and choice.lower() not in BROWSERS:
        path = Path(choice).expanduser()
        return (path.stem, path) if path.is_file() else None
    for name in [choice.lower()] if choice else BROWSERS:
        path = _locate(name)
        if path:
            return name, path
    return None


def not_found_message() -> str:
    choice = os.environ.get("AGYCL_BROWSER", "").strip()
    if choice:
        return f"AGYCL_BROWSER is set to {choice!r}, which was not found"
    return f"no Chromium-based browser found (looked for {', '.join(BROWSERS)}); set AGYCL_BROWSER to its path"


def main() -> None:
    """Run chrome-devtools-mcp on the detected browser, passing extra arguments through. stdout is MCP only."""
    browser = find_browser()
    if browser is None:
        sys.exit(f"agycl-browser: {not_found_message()}")
    devtools = shutil.which("chrome-devtools-mcp")
    if devtools is None:
        sys.exit("agycl-browser: chrome-devtools-mcp not found; run npm install -g chrome-devtools-mcp")
    print(f"agycl-browser: using {browser[0]} at {browser[1]}", file=sys.stderr, flush=True)
    sys.exit(subprocess.run(
        [devtools, f"--executablePath={browser[1]}", f"--userDataDir={PROFILE}", *sys.argv[1:]]).returncode)


if __name__ == "__main__":
    main()
