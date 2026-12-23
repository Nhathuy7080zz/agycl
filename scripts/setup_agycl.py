"""Install or uninstall agycl. Run through install.ps1 / install.sh.

Edits two agy config files and the user CLAUDE.md (with timestamped backups), and registers the server
with Claude Code.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from agycl import browser, server

REPO = Path(__file__).resolve().parent.parent
CLAUDE_MD = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "CLAUDE.md"
CLAUDE_MD_RULES = REPO / "examples" / "CLAUDE.md"
# 0.1.0 pinned Microsoft Edge under this name and profile.
LEGACY_SERVER, LEGACY_RULE = "edge-devtools", "mcp(edge-devtools/*)"
LEGACY_PROFILE = Path.home() / ".cache" / "agycl" / "edge-profile"
BLOCK_START, BLOCK_END = "<!-- agycl:start -->", "<!-- agycl:end -->"


def load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8-sig").strip()
    try:
        data = json.loads(text) if text else {}
    except ValueError as exc:
        sys.exit(f"error: {path} is not valid JSON ({exc}). Fix it first; nothing was written to it.")
    if not isinstance(data, dict):
        sys.exit(f"error: {path} does not contain a JSON object")
    return data


def save_text(path: Path, text: str, dry_run: bool) -> None:
    print(f"  {'would update' if dry_run else 'updating'} {path}")
    if dry_run:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}"))
    path.write_bytes(text.encode("utf-8"))


def save_json(path: Path, data: dict, dry_run: bool) -> None:
    save_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", dry_run)


def browser_entry(uv: str) -> dict:
    return {
        "command": uv,
        "args": ["--directory", str(REPO), "run", "--no-sync", "agycl-browser", "--headless", "--viewport=1440x900"],
    }


def is_legacy(entry: dict | None) -> bool:
    return entry is not None and f"--userDataDir={LEGACY_PROFILE}" in entry.get("args", [])


def update_agy_config(entry: dict | None, force: bool, drop_legacy: bool, dry_run: bool) -> None:
    """Add the browser server and its allow rule, or remove them when entry is None."""
    config = load_json(server.GEMINI_MCP_CONFIG)
    settings = load_json(server.AGY_SETTINGS)
    old_config, old_settings = json.dumps(config), json.dumps(settings)
    servers = config.setdefault("mcpServers", {})
    allow = settings.setdefault("permissions", {}).setdefault("allow", [])

    if entry is None:
        servers.pop(server.BROWSER_SERVER, None)
        if server.BROWSER_ALLOW_RULE in allow:
            allow.remove(server.BROWSER_ALLOW_RULE)
    else:
        # An entry that already runs this folder may carry the user's own flags, so keep it.
        if force or str(REPO) not in servers.get(server.BROWSER_SERVER, {}).get("args", []):
            servers[server.BROWSER_SERVER] = entry
        if server.BROWSER_ALLOW_RULE not in allow:
            allow.append(server.BROWSER_ALLOW_RULE)
    if drop_legacy and is_legacy(servers.get(LEGACY_SERVER)):
        del servers[LEGACY_SERVER]
        if LEGACY_RULE in allow:
            allow.remove(LEGACY_RULE)

    changed = False
    for path, data, old in ((server.GEMINI_MCP_CONFIG, config, old_config), (server.AGY_SETTINGS, settings, old_settings)):
        if json.dumps(data) != old and (entry is not None or path.exists()):
            save_json(path, data, dry_run)
            changed = True
    if not changed:
        print("  nothing to change")


def split_claude_md() -> tuple[str, str, str]:
    """CLAUDE.md as (before, agycl block, after); the block is empty when absent. Line endings are kept."""
    text = CLAUDE_MD.read_bytes().decode("utf-8") if CLAUDE_MD.exists() else ""
    start, end = text.find(BLOCK_START), text.find(BLOCK_END)
    if start == -1 and end == -1:
        return text, "", ""
    if start == -1 or end < start:
        sys.exit(f"error: {CLAUDE_MD} has a broken agycl block. Fix or delete its markers; nothing was written to it.")
    end += len(BLOCK_END)
    return text[:start], text[start:end], text[end:]


def add_claude_md(dry_run: bool) -> None:
    before, block, after = split_claude_md()
    if not block and "agycl" in before:
        print("  CLAUDE.md already mentions agycl; left unchanged")
        return
    newline = "\r\n" if "\r\n" in before + after else "\n"
    rules = CLAUDE_MD_RULES.read_text(encoding="utf-8").strip()
    wanted = f"{BLOCK_START}\n{rules}\n{BLOCK_END}".replace("\n", newline)
    if block == wanted:
        print("  CLAUDE.md block already up to date")
        return
    if not block:
        before = before.rstrip() + newline * 2 if before.strip() else ""
        after = newline
    save_text(CLAUDE_MD, before + wanted + after, dry_run)


def remove_claude_md(dry_run: bool) -> None:
    before, block, after = split_claude_md()
    if not block:
        print("  no agycl block added by the installer")
        return
    newline = "\r\n" if "\r\n" in block else "\n"
    parts = [part for part in (before.rstrip(), after.strip()) if part]
    save_text(CLAUDE_MD, (newline * 2).join(parts) + newline if parts else "", dry_run)


def run(cmd: list[str], dry_run: bool) -> None:
    print(f"  {'would run' if dry_run else 'running'}: {' '.join(cmd)}", flush=True)
    if not dry_run and subprocess.run(cmd).returncode != 0:
        sys.exit(f"error: command failed: {' '.join(cmd)}")


def is_registered(claude: str) -> bool:
    return subprocess.run([claude, "mcp", "get", "agycl"], capture_output=True).returncode == 0


def ask_browser() -> str | None:
    """Let the user pick a browser. Returns a name or a path, or None to keep the current setting."""
    found, current = browser.installed(), browser.find_browser()
    print("  Browsers found:" if found else "  No known browser found.")
    for number, (name, path) in enumerate(found, 1):
        print(f"    {number}. {name}  {path}")
    print("  For another Chromium-based browser, open chrome://version in it and copy 'Executable Path'.")
    hint = f"Enter keeps {current[0]}" if current else "a path is required"
    while True:
        try:
            answer = input(f"  Number or path ({hint}): ").strip().strip('"')
        except EOFError:  # no keyboard: Windows reports the null device as a terminal
            print()
            return None
        if not answer and current:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(found):
            return found[int(answer) - 1][0]
        if answer and not answer.isdigit() and browser.resolve(answer):
            return answer
        print("  Not found. Enter a number from the list, or the full path of the browser's executable file.")


def choose_browser(option: str | None, dry_run: bool) -> None:
    if option is None and sys.stdin.isatty():
        option = ask_browser()
    if option == "auto":
        print(f"  {'would clear' if dry_run else 'cleared'} the saved choice")
        if not dry_run:
            browser.CHOICE_FILE.unlink(missing_ok=True)
    elif option:
        chosen = browser.resolve(option)
        if chosen is None:
            sys.exit(f"error: browser '{option}' was not found. Use one of {', '.join(browser.BROWSERS)}, or the full "
                     "path of its executable file (open chrome://version in the browser and copy 'Executable Path').")
        value = chosen[0] if option.lower() in browser.BROWSERS else str(chosen[1].resolve())
        save_text(browser.CHOICE_FILE, value + "\n", dry_run)
        if os.environ.get("AGYCL_BROWSER"):
            print("  note: AGYCL_BROWSER is set and takes precedence over this choice")
        if dry_run:
            print(f"  browser: {chosen[0]} ({chosen[1]})")
            return
    found = browser.find_browser()
    if found is None:
        sys.exit(f"error: {browser.not_found_message()}")
    print(f"  browser: {found[0]} ({found[1]})")


def install(browser_option: str | None, force: bool, dry_run: bool) -> None:
    print("[1/6] Checking prerequisites")
    tools = {name: shutil.which(name) for name in ("uv", "node", "npm", "agy", "claude")}
    missing = [name for name, path in tools.items() if not path]
    if missing:
        sys.exit(f"error: missing {', '.join(missing)}. See Requirements in README.md.")

    print("[2/6] Browser")
    choose_browser(browser_option, dry_run)

    print("[3/6] chrome-devtools-mcp")
    if shutil.which("chrome-devtools-mcp"):
        print("  already installed")
    else:
        run([tools["npm"], "install", "-g", "chrome-devtools-mcp"], dry_run)

    print("[4/6] agy configuration")
    # Without --force an existing registration may still run 0.1.0, which needs the old entry.
    registered = is_registered(tools["claude"])
    update_agy_config(browser_entry(tools["uv"]), force, drop_legacy=force or not registered, dry_run=dry_run)

    print("[5/6] Claude Code registration (user scope)")
    if registered and not force:
        print("  agycl is already registered; left unchanged (--force replaces it)")
    else:
        if registered:
            run([tools["claude"], "mcp", "remove", "--scope", "user", "agycl"], dry_run)
        run([tools["claude"], "mcp", "add", "--scope", "user", "agycl", "--",
             tools["uv"], "--directory", str(REPO), "run", "--no-sync", "agycl"], dry_run)

    print("[6/6] CLAUDE.md rules")
    add_claude_md(dry_run)

    if dry_run:
        print("\nDry run: no configuration was changed.")
        return
    report = server.agy_healthcheck()
    print("\nHealthcheck:")
    for name, check in report["checks"].items():
        print(f"  {'ok  ' if check['ok'] else 'FAIL'} {name}")
    if not report["ok"]:
        sys.exit("Installed, but the healthcheck failed. See Troubleshooting in README.md.")
    print("\nDone. Start a new Claude Code session to load the tools.")


def uninstall(dry_run: bool) -> None:
    print("[1/4] Claude Code registration")
    claude = shutil.which("claude")
    if claude and is_registered(claude):
        run([claude, "mcp", "remove", "--scope", "user", "agycl"], dry_run)
    else:
        print("  not registered")

    print("[2/4] agy configuration")
    update_agy_config(None, force=False, drop_legacy=True, dry_run=dry_run)

    print("[3/4] CLAUDE.md rules")
    remove_claude_md(dry_run)

    print("[4/4] agycl browser profile and saved choice")
    print(f"  {'would delete' if dry_run else 'deleting'} {browser.PROFILE}")
    print(f"  {'would delete' if dry_run else 'deleting'} {browser.CHOICE_FILE}")
    if dry_run:
        print("\nDry run: no configuration was changed.")
        return
    server._kill_profile_browser()
    shutil.rmtree(browser.PROFILE, ignore_errors=True)
    shutil.rmtree(LEGACY_PROFILE, ignore_errors=True)
    browser.CHOICE_FILE.unlink(missing_ok=True)
    print("\nDone. chrome-devtools-mcp and this folder were kept; delete them yourself if unused.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true", help="undo the installation")
    parser.add_argument("--browser", metavar="NAME_OR_PATH",
                        help=f"browser to use: {', '.join(browser.BROWSERS)}, a path, or auto to detect it")
    parser.add_argument("--force", action="store_true", help="replace an existing registration and agy browser entry")
    parser.add_argument("--dry-run", action="store_true", help="show what would change without changing it")
    args = parser.parse_args()
    if args.uninstall:
        uninstall(args.dry_run)
    else:
        install(args.browser, args.force, args.dry_run)


if __name__ == "__main__":
    main()
