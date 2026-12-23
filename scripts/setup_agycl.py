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

from agycl import server

REPO = Path(__file__).resolve().parent.parent
CLAUDE_MD = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "CLAUDE.md"
CLAUDE_MD_RULES = REPO / "examples" / "CLAUDE.md"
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


def edge_entry(edge: Path) -> dict:
    return {
        "command": "chrome-devtools-mcp",
        "args": [
            f"--executablePath={edge}",
            f"--userDataDir={server.EDGE_PROFILE}",
            "--headless",
            "--viewport=1440x900",
        ],
    }


def is_ours(entry: dict) -> bool:
    return f"--userDataDir={server.EDGE_PROFILE}" in entry.get("args", [])


def add_agy_config(edge: Path, force: bool, dry_run: bool) -> None:
    config = load_json(server.GEMINI_MCP_CONFIG)
    servers = config.setdefault("mcpServers", {})
    current = servers.get("edge-devtools")
    if current is not None and is_ours(current) and not force:
        print("  edge-devtools already configured")
    elif current is not None and not force:
        print("  edge-devtools exists with different settings; left unchanged (--force replaces it)")
    else:
        servers["edge-devtools"] = edge_entry(edge)
        save_json(server.GEMINI_MCP_CONFIG, config, dry_run)

    settings = load_json(server.AGY_SETTINGS)
    allow = settings.setdefault("permissions", {}).setdefault("allow", [])
    if server.EDGE_ALLOW_RULE in allow:
        print("  agy allow rule already present")
    else:
        allow.append(server.EDGE_ALLOW_RULE)
        save_json(server.AGY_SETTINGS, settings, dry_run)


def remove_agy_config(dry_run: bool) -> None:
    config = load_json(server.GEMINI_MCP_CONFIG)
    entry = config.get("mcpServers", {}).get("edge-devtools")
    if entry is None:
        print("  no edge-devtools entry")
    elif not is_ours(entry):
        print("  edge-devtools does not use the agycl profile; it and its allow rule were left unchanged")
        return
    else:
        del config["mcpServers"]["edge-devtools"]
        save_json(server.GEMINI_MCP_CONFIG, config, dry_run)

    settings = load_json(server.AGY_SETTINGS)
    allow = settings.get("permissions", {}).get("allow", [])
    if server.EDGE_ALLOW_RULE in allow:
        allow.remove(server.EDGE_ALLOW_RULE)
        save_json(server.AGY_SETTINGS, settings, dry_run)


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


def install(force: bool, dry_run: bool) -> None:
    print("[1/5] Checking prerequisites")
    tools = {name: shutil.which(name) for name in ("uv", "node", "npm", "agy", "claude")}
    edge = server._edge_binary()
    missing = [name for name, path in tools.items() if not path] + ([] if edge else ["Microsoft Edge"])
    if missing:
        sys.exit(f"error: missing {', '.join(missing)}. See Requirements in README.md.")

    print("[2/5] chrome-devtools-mcp")
    if shutil.which("chrome-devtools-mcp"):
        print("  already installed")
    else:
        run([tools["npm"], "install", "-g", "chrome-devtools-mcp"], dry_run)

    print("[3/5] agy configuration")
    add_agy_config(edge, force, dry_run)

    print("[4/5] Claude Code registration (user scope)")
    registered = is_registered(tools["claude"])
    if registered and not force:
        print("  agycl is already registered; left unchanged (--force replaces it)")
    else:
        if registered:
            run([tools["claude"], "mcp", "remove", "--scope", "user", "agycl"], dry_run)
        run([tools["claude"], "mcp", "add", "--scope", "user", "agycl", "--",
             tools["uv"], "--directory", str(REPO), "run", "--no-sync", "agycl"], dry_run)

    print("[5/5] CLAUDE.md rules")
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
    remove_agy_config(dry_run)

    print("[3/4] CLAUDE.md rules")
    remove_claude_md(dry_run)

    print("[4/4] agycl Edge profile")
    print(f"  {'would delete' if dry_run else 'deleting'} {server.EDGE_PROFILE}")
    if dry_run:
        print("\nDry run: no configuration was changed.")
        return
    server._kill_agycl_edge()
    shutil.rmtree(server.EDGE_PROFILE, ignore_errors=True)
    print("\nDone. chrome-devtools-mcp and this folder were kept; delete them yourself if unused.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--uninstall", action="store_true", help="undo the installation")
    parser.add_argument("--force", action="store_true", help="replace an existing registration and edge-devtools entry")
    parser.add_argument("--dry-run", action="store_true", help="show what would change without changing it")
    args = parser.parse_args()
    if args.uninstall:
        uninstall(args.dry_run)
    else:
        install(args.force, args.dry_run)


if __name__ == "__main__":
    main()
