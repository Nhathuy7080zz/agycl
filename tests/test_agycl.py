import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from agycl import browser, server

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("setup_agycl", ROOT / "scripts" / "setup_agycl.py")
setup_agycl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_agycl)


@pytest.fixture
def agy_home(tmp_path, monkeypatch):
    monkeypatch.setattr(server, "GEMINI_MCP_CONFIG", tmp_path / "mcp_config.json")
    monkeypatch.setattr(server, "AGY_SETTINGS", tmp_path / "settings.json")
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


ENTRY = setup_agycl.browser_entry("uv")
LEGACY = {"command": "chrome-devtools-mcp", "args": [f"--userDataDir={setup_agycl.LEGACY_PROFILE}"]}


def write_agy_config(servers, allow):
    server.GEMINI_MCP_CONFIG.write_text(json.dumps({"mcpServers": servers}), encoding="utf-8")
    server.AGY_SETTINGS.write_text(json.dumps({"theme": "dark", "permissions": {"allow": allow}}), encoding="utf-8")


def agy_config():
    return read(server.GEMINI_MCP_CONFIG)["mcpServers"], read(server.AGY_SETTINGS)["permissions"]["allow"]


def test_install_then_uninstall_keeps_unrelated_config(agy_home):
    other = {"other": {"command": "other"}, "edge-devtools": {"command": "not-agycl"}}
    write_agy_config(other, ["read(*)", setup_agycl.LEGACY_RULE])
    setup_agycl.update_agy_config(ENTRY, force=True, drop_legacy=True, dry_run=False)
    servers, allow = agy_config()
    assert servers == {**other, "agycl-browser": ENTRY}
    assert allow == ["read(*)", setup_agycl.LEGACY_RULE, server.BROWSER_ALLOW_RULE]
    assert len(list(agy_home.glob("*.bak-*"))) == 2

    setup_agycl.update_agy_config(None, force=False, drop_legacy=True, dry_run=False)
    assert agy_config() == (other, ["read(*)", setup_agycl.LEGACY_RULE])
    assert read(server.AGY_SETTINGS)["theme"] == "dark"


def test_upgrade_replaces_the_edge_only_entry(agy_home):
    write_agy_config({"edge-devtools": LEGACY}, [setup_agycl.LEGACY_RULE])
    setup_agycl.update_agy_config(ENTRY, force=False, drop_legacy=False, dry_run=False)
    assert set(agy_config()[0]) == {"edge-devtools", "agycl-browser"}
    setup_agycl.update_agy_config(ENTRY, force=True, drop_legacy=True, dry_run=False)
    assert agy_config() == ({"agycl-browser": ENTRY}, [server.BROWSER_ALLOW_RULE])


def test_user_flags_survive_a_reinstall_but_a_moved_folder_is_updated(agy_home):
    headed = {**ENTRY, "args": [arg for arg in ENTRY["args"] if arg != "--headless"]}
    write_agy_config({"agycl-browser": headed}, [])
    setup_agycl.update_agy_config(ENTRY, force=False, drop_legacy=False, dry_run=False)
    assert agy_config()[0]["agycl-browser"] == headed
    write_agy_config({"agycl-browser": {"command": "uv", "args": ["--directory", "/old/place"]}}, [])
    setup_agycl.update_agy_config(ENTRY, force=False, drop_legacy=False, dry_run=False)
    assert agy_config()[0]["agycl-browser"] == ENTRY


def test_dry_run_and_uninstall_create_no_files(agy_home):
    setup_agycl.update_agy_config(ENTRY, force=False, drop_legacy=True, dry_run=True)
    setup_agycl.update_agy_config(None, force=False, drop_legacy=True, dry_run=False)
    assert list(agy_home.iterdir()) == []


@pytest.fixture
def windows_programs(tmp_path, monkeypatch):
    """A fake Windows machine; returns a function that installs a browser on it."""
    monkeypatch.setattr(browser.platform, "system", lambda: "Windows")
    monkeypatch.delenv("AGYCL_BROWSER", raising=False)
    monkeypatch.setattr(browser, "CHOICE_FILE", tmp_path / "config" / "browser.txt")
    for var in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.setenv(var, str(tmp_path / var))

    def install(name, var="ProgramFiles"):
        path = tmp_path / var / browser.BROWSERS[name][0]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path
    return install


@pytest.mark.parametrize("name", browser.BROWSERS)
@pytest.mark.parametrize("var", ["ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"])
def test_each_browser_is_detected(windows_programs, name, var):
    assert browser.find_browser() is None
    path = windows_programs(name, var)
    assert browser.find_browser() == (name, path)


def test_agycl_browser_overrides_the_order(windows_programs, tmp_path, monkeypatch):
    windows_programs("edge")
    brave = windows_programs("brave")
    assert browser.find_browser()[0] == "edge"
    monkeypatch.setenv("AGYCL_BROWSER", "Brave")
    assert browser.find_browser() == ("brave", brave)
    custom = tmp_path / "thorium.exe"
    custom.touch()
    monkeypatch.setenv("AGYCL_BROWSER", str(custom))
    assert browser.find_browser() == ("thorium", custom)
    monkeypatch.setenv("AGYCL_BROWSER", "vivaldi")
    assert browser.find_browser() is None
    assert "vivaldi" in server.agy_browser_qa(url="http://localhost", checklist="x")["error"]


def test_browser_option_is_saved_and_auto_clears_it(windows_programs, tmp_path):
    windows_programs("edge")
    brave = windows_programs("brave")
    setup_agycl.choose_browser("Brave", dry_run=True)
    assert not browser.CHOICE_FILE.exists()
    setup_agycl.choose_browser("Brave", dry_run=False)
    assert browser.CHOICE_FILE.read_text(encoding="utf-8") == "brave\n"
    assert browser.find_browser() == ("brave", brave)
    custom = tmp_path / "my apps" / "thorium.exe"
    custom.parent.mkdir()
    custom.touch()
    setup_agycl.choose_browser(str(custom), dry_run=False)
    assert browser.find_browser() == ("thorium", custom.resolve())
    with pytest.raises(SystemExit, match="chrome://version"):
        setup_agycl.choose_browser("vivaldi", dry_run=False)
    assert browser.find_browser()[0] == "thorium"
    setup_agycl.choose_browser("auto", dry_run=False)
    assert browser.find_browser()[0] == "edge"


@pytest.mark.parametrize("answers, expected", [(["2"], "brave"), (["9", "C:/nope.exe", "1"], "edge"), ([""], None)])
def test_browser_menu(windows_programs, monkeypatch, answers, expected):
    windows_programs("edge")
    windows_programs("brave")
    replies = iter(answers)
    monkeypatch.setattr("builtins.input", lambda prompt: next(replies))
    assert setup_agycl.ask_browser() == expected


def test_menu_without_a_keyboard_keeps_the_current_setting(windows_programs, monkeypatch):
    windows_programs("edge")

    def no_input(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", no_input)
    assert setup_agycl.ask_browser() is None


def test_menu_accepts_a_quoted_path_when_nothing_is_found(windows_programs, tmp_path, monkeypatch):
    custom = tmp_path / "opera.exe"
    custom.touch()
    replies = iter(["", f'"{custom}"'])
    monkeypatch.setattr("builtins.input", lambda prompt: next(replies))
    assert setup_agycl.ask_browser() == str(custom)


def test_hand_edited_file_and_its_error(windows_programs, tmp_path):
    windows_programs("edge")
    browser.CHOICE_FILE.parent.mkdir()
    custom = tmp_path / "opera.exe"
    browser.CHOICE_FILE.write_text(f'"{custom}"\r\n', encoding="utf-8-sig")
    assert browser.find_browser() is None
    message = browser.not_found_message()
    assert str(browser.CHOICE_FILE) in message and "chrome://version" in message
    custom.touch()
    assert browser.find_browser() == ("opera", custom)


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
        setup_agycl.update_agy_config(ENTRY, force=False, drop_legacy=False, dry_run=False)
    assert server.GEMINI_MCP_CONFIG.read_text(encoding="utf-8") == "{broken"
