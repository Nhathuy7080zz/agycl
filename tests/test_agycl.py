import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from agycl import server

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("setup_agycl", ROOT / "scripts" / "setup_agycl.py")
setup_agycl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_agycl)


@pytest.fixture
def agy_home(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "GEMINI_MCP_CONFIG", tmp_path / "mcp_config.json")
    monkeypatch.setattr(server, "AGY_SETTINGS", tmp_path / "settings.json")
    monkeypatch.setattr(server, "EDGE_PROFILE", tmp_path / "edge-profile")
    return tmp_path


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_server_lists_its_tools_over_stdio():
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    ]
    proc = subprocess.Popen([sys.executable, "-m", "agycl.server"], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        for message in messages:
            proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()
        replies = {}
        while 2 not in replies:
            line = proc.stdout.readline()
            assert line, "server exited before answering tools/list"
            reply = json.loads(line)
            replies[reply.get("id")] = reply
    finally:
        proc.kill()
        proc.communicate()
    names = {tool["name"] for tool in replies[2]["result"]["tools"]}
    assert names == {"agy_healthcheck", "agy_browser_qa", "agy_second_opinion"}


def test_schemas_ship_with_the_package():
    for name in ("qa_report.json", "review_report.json"):
        assert read(server.SCHEMAS / name)["type"] == "object"


def test_envelope_is_found_after_log_lines():
    assert server._parse_envelope('warning\n{"status": "SUCCESS"}') == {"status": "SUCCESS"}
    assert server._parse_envelope("no json here") is None


def test_invalid_arguments_are_rejected():
    with pytest.raises(ToolError):
        server.agy_browser_qa(url="file:///etc/passwd", checklist="x")
    with pytest.raises(ToolError):
        server.agy_second_opinion(task="review", content="x" * (server.MAX_CONTENT + 1))


def test_install_then_uninstall_keeps_unrelated_config(agy_home):
    config = {"mcpServers": {"other": {"command": "other"}}}
    settings = {"theme": "dark", "permissions": {"allow": ["read(*)"]}}
    server.GEMINI_MCP_CONFIG.write_text(json.dumps(config), encoding="utf-8")
    server.AGY_SETTINGS.write_text(json.dumps(settings), encoding="utf-8")

    setup_agycl.add_agy_config(Path("msedge"), force=False, dry_run=False)
    assert set(read(server.GEMINI_MCP_CONFIG)["mcpServers"]) == {"other", "edge-devtools"}
    assert server.EDGE_ALLOW_RULE in read(server.AGY_SETTINGS)["permissions"]["allow"]
    assert len(list(agy_home.glob("*.bak-*"))) == 2

    setup_agycl.remove_agy_config(dry_run=False)
    assert read(server.GEMINI_MCP_CONFIG) == config
    assert read(server.AGY_SETTINGS) == settings


def test_dry_run_writes_nothing(agy_home):
    setup_agycl.add_agy_config(Path("msedge"), force=False, dry_run=True)
    assert list(agy_home.iterdir()) == []


def test_custom_edge_entry_is_kept_unless_forced(agy_home):
    custom = {"mcpServers": {"edge-devtools": {"command": "mine", "args": []}}}
    server.GEMINI_MCP_CONFIG.write_text(json.dumps(custom), encoding="utf-8")
    setup_agycl.add_agy_config(Path("msedge"), force=False, dry_run=False)
    setup_agycl.remove_agy_config(dry_run=False)
    assert read(server.GEMINI_MCP_CONFIG) == custom
    setup_agycl.add_agy_config(Path("msedge"), force=True, dry_run=False)
    assert setup_agycl.is_ours(read(server.GEMINI_MCP_CONFIG)["mcpServers"]["edge-devtools"])


@pytest.mark.parametrize("original", [None, "# Mine\n\n- rule\n", "# Mine\r\n\r\n- r\u00e8gle\r\n"])
def test_claude_md_block_round_trip(tmp_path, monkeypatch, original):
    path = tmp_path / "CLAUDE.md"
    monkeypatch.setattr(setup_agycl, "CLAUDE_MD", path)
    if original is not None:
        path.write_bytes(original.encode("utf-8"))

    setup_agycl.add_claude_md(dry_run=False)
    installed = path.read_bytes()
    assert b"agy_browser_qa" in installed
    assert installed.startswith((original or "").encode("utf-8"))
    if original and "\r\n" in original:
        assert installed.count(b"\n") == installed.count(b"\r\n")

    setup_agycl.add_claude_md(dry_run=False)
    assert path.read_bytes() == installed

    path.write_bytes(installed.replace(b"agy_browser_qa", b"old_name"))
    setup_agycl.add_claude_md(dry_run=False)
    assert path.read_bytes() == installed

    setup_agycl.remove_claude_md(dry_run=False)
    assert path.read_bytes() == (original or "").encode("utf-8")


def test_handwritten_claude_md_rules_are_kept(tmp_path, monkeypatch):
    path = tmp_path / "CLAUDE.md"
    monkeypatch.setattr(setup_agycl, "CLAUDE_MD", path)
    path.write_text("Use agycl for QA.\n", encoding="utf-8")
    setup_agycl.add_claude_md(dry_run=False)
    setup_agycl.remove_claude_md(dry_run=False)
    assert path.read_text(encoding="utf-8") == "Use agycl for QA.\n"


def test_broken_config_is_not_overwritten(agy_home):
    server.GEMINI_MCP_CONFIG.write_text("{broken", encoding="utf-8")
    with pytest.raises(SystemExit):
        setup_agycl.add_agy_config(Path("msedge"), force=False, dry_run=False)
    assert server.GEMINI_MCP_CONFIG.read_text(encoding="utf-8") == "{broken"
