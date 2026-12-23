"""Find an installed Chromium-based browser and run chrome-devtools-mcp on it.

agy starts this module (the agycl-browser command) as an MCP server, so the browser is looked up on every run.
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

PROFILE = Path.home() / ".cache" / "agycl" / "browser-profile"
CHOICE_FILE = Path.home() / ".config" / "agycl" / "browser.txt"  # a name from BROWSERS or a path; written by the installer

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


def installed() -> list[tuple[str, Path]]:
    return [(name, path) for name in BROWSERS if (path := _locate(name))]


def resolve(choice: str) -> tuple[str, Path] | None:
    """Turn a browser name or a path into (name, executable); None if it does not exist."""
    if choice.lower() in BROWSERS:
        path = _locate(choice.lower())
        return (choice.lower(), path) if path else None
    path = Path(choice).expanduser()
    return (path.stem, path) if path.is_file() else None


def configured() -> tuple[str, str] | None:
    """The user's choice as (choice, where it is set), or None to detect automatically."""
    saved = CHOICE_FILE.read_text(encoding="utf-8-sig") if CHOICE_FILE.is_file() else ""
    for value, source in ((os.environ.get("AGYCL_BROWSER", ""), "AGYCL_BROWSER"), (saved, str(CHOICE_FILE))):
        value = value.strip().strip('"')
        if value:
            return value, source
    return None


def find_browser() -> tuple[str, Path] | None:
    """The browser to use as (name, executable): the user's choice, otherwise the first one installed."""
    choice = configured()
    return resolve(choice[0]) if choice else next(iter(installed()), None)


def not_found_message() -> str:
    choice = configured()
    if choice:
        problem, fix = f"browser '{choice[0]}' (set in {choice[1]}) was not found", f"Correct it in {choice[1]}"
    else:
        problem, fix = f"no Chromium-based browser found (looked for {', '.join(BROWSERS)})", f"Write its path in {CHOICE_FILE}"
    return (f"{problem}. {fix}, or run the installer with --browser PATH. To find the path, open chrome://version "
            "in that browser and copy 'Executable Path'.")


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
