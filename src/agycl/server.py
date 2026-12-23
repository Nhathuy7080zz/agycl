"""agycl: global MCP server wrapping Google Antigravity CLI (agy) as a zero-context QA / review worker.

STDIO transport: stdout carries JSON-RPC frames only. Never print(); log to stderr.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

import psutil
from filelock import FileLock, Timeout
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[agycl] %(levelname)s %(message)s")
log = logging.getLogger("agycl")

SERVER_DIR = Path(__file__).resolve().parent
SCHEMAS = SERVER_DIR / "schemas"
SANDBOX = Path(tempfile.gettempdir()) / "agycl-sandbox"
EDGE_PROFILE = Path.home() / ".cache" / "agycl" / "edge-profile"
GEMINI_MCP_CONFIG = Path.home() / ".gemini" / "config" / "mcp_config.json"
AGY_SETTINGS = Path.home() / ".gemini" / "antigravity-cli" / "settings.json"
EDGE_ALLOW_RULE = "mcp(edge-devtools/*)"
# agy >= 1.5.x ignores "--mode default" (valid: accept-edits, auto, plan) and headless -p runs default to Auto,
# which reads files outside the workspace without asking. "agentMode": "" selects Default mode for this
# session only (never saved), so outside-workspace access is soft-denied.
SESSION_SETTINGS = '{"agentMode":""}'
MAX_OUT = 2000

_browser_lock = threading.Lock()

mcp = MCPServer("agycl")


def _sandbox() -> Path:
    SANDBOX.mkdir(parents=True, exist_ok=True)
    return SANDBOX


def _edge_binary() -> Path | None:
    system = platform.system()
    if system == "Windows":
        candidates = [
            Path(os.environ.get(var, default)) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            for var, default in (("ProgramFiles(x86)", r"C:\Program Files (x86)"), ("ProgramFiles", r"C:\Program Files"))
        ]
    elif system == "Darwin":
        candidates = [Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge")]
    else:
        candidates = [Path(p) for p in (shutil.which("microsoft-edge"), shutil.which("microsoft-edge-stable"), "/usr/bin/microsoft-edge") if p]
    return next((p for p in candidates if p.exists()), None)


def _truncate(text: str | None, limit: int = MAX_OUT) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit] + f"... [truncated {len(text) - limit} chars]"


def _kill_tree(proc: psutil.Process) -> None:
    try:
        procs = proc.children(recursive=True) + [proc]
    except psutil.Error:
        return
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=5)


def _agycl_edge_processes() -> list[psutil.Process]:
    """msedge processes whose command line names the agycl profile. Never matches other profiles."""
    marker = str(EDGE_PROFILE).lower().replace("\\", "/")
    found = []
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            name = (p.info["name"] or "").lower()
            if "edge" not in name:
                continue
            cmdline = " ".join(p.info["cmdline"] or []).lower().replace("\\", "/")
            if marker in cmdline:
                found.append(p)
        except psutil.Error:
            continue
    return found


def _kill_agycl_edge() -> int:
    procs = _agycl_edge_processes()
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=5)
    if procs:
        log.info("terminated %d msedge process(es) on the agycl profile", len(procs))
    return len(procs)


def _reset_edge_profile() -> None:
    _kill_agycl_edge()
    shutil.rmtree(EDGE_PROFILE, ignore_errors=True)
    if EDGE_PROFILE.exists():
        log.warning("could not fully delete %s; continuing with leftover state", EDGE_PROFILE)
    EDGE_PROFILE.mkdir(parents=True, exist_ok=True)


def _write_input(text: str) -> Path:
    """Per-call input file inside the sandbox; returns its path relative to the sandbox."""
    rel = Path("inputs") / f"{uuid.uuid4().hex}.md"
    path = _sandbox() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def _parse_envelope(stdout: str) -> dict | None:
    stdout = (stdout or "").strip()
    try:
        env = json.loads(stdout)
        if isinstance(env, dict):
            return env
    except ValueError:
        pass
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                env = json.loads(line)
                if isinstance(env, dict):
                    return env
            except ValueError:
                continue
    return None


def _permission_notices(stderr: str) -> list[str]:
    keys = ("permission", "denied", "allow-rule", "soft-den")
    return [line.strip()[:500] for line in (stderr or "").splitlines() if any(k in line.lower() for k in keys)][:5]


def _run_agy(prompt: str, schema_path: Path, timeout_seconds: int, model: str = "", effort: str = "") -> dict:
    agy_bin = os.environ.get("AGY_BIN") or shutil.which("agy")
    if not agy_bin:
        return {"ok": False, "error": "agy binary not found on PATH (set AGY_BIN)"}
    if len(prompt) > 8000:
        return {"ok": False, "error": f"internal: prompt too long for the command line ({len(prompt)} chars)"}

    cmd = [
        agy_bin,
        "--output-format", "json",
        "--json-schema", str(schema_path),
        "--settings", SESSION_SETTINGS,
        "--sandbox",
        "--print-timeout", f"{max(timeout_seconds - 15, 15)}s",
    ]
    if os.environ.get("AGYCL_SKIP_PERMISSIONS") == "1":
        # Opt-in only. Auto-approves every write and command and voids the isolation policy.
        cmd.append("--dangerously-skip-permissions")
    if model:
        cmd.extend(["--model", model])
    if effort:
        cmd.extend(["--effort", effort])
    cmd.extend(["-p", prompt])

    meta: dict = {"model_requested": model or None}
    started = time.monotonic()
    proc = subprocess.Popen(
        cmd, cwd=_sandbox(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace",
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout_seconds)
    except subprocess.TimeoutExpired:
        _kill_tree(psutil.Process(proc.pid))
        stdout, stderr = proc.communicate()
        return {
            "ok": False, "error": f"agy timed out after {timeout_seconds}s",
            "meta": {**meta, "wall_seconds": round(time.monotonic() - started, 1)},
            "stdout": _truncate(stdout), "stderr": _truncate(stderr),
        }

    notices = _permission_notices(stderr)
    env = _parse_envelope(stdout)
    if env is None:
        return {"ok": False, "error": f"agy produced no JSON envelope (exit {proc.returncode})", "meta": meta,
                "permission_notices": notices, "stdout": _truncate(stdout), "stderr": _truncate(stderr)}

    meta.update({
        "status": env.get("status"),
        "duration_seconds": env.get("duration_seconds"),
        "num_turns": env.get("num_turns"),
        "total_tokens": (env.get("usage") or {}).get("total_tokens"),
        "exit_code": proc.returncode,
    })
    base = {"meta": meta, "permission_notices": notices, "denied_actions": env.get("denied_actions") or []}

    if env.get("status") != "SUCCESS":
        return {"ok": False, "error": env.get("error") or f"agy status {env.get('status')}", **base,
                "stderr": _truncate(stderr)}

    result = env.get("structured_output")
    if result is None:
        try:
            result = json.loads(env.get("response") or "")
        except ValueError:
            return {"ok": False, "error": "agy returned no structured_output and response is not JSON", **base,
                    "response": _truncate(env.get("response")), "stderr": _truncate(stderr)}
    return {"ok": True, "result": result, **base}


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def agy_healthcheck() -> dict:
    """Check agy, node, chrome-devtools-mcp, Microsoft Edge, the edge-devtools config and the sandbox."""
    checks: dict[str, dict] = {}

    def run_version(binary: str | None, *args: str) -> dict:
        if not binary:
            return {"ok": False, "detail": "not found on PATH"}
        try:
            out = subprocess.run([binary, *args], capture_output=True, text=True, timeout=30,
                                 stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace")
            return {"ok": out.returncode == 0, "path": binary, "version": (out.stdout or out.stderr).strip()[:100]}
        except (OSError, subprocess.SubprocessError) as exc:
            return {"ok": False, "path": binary, "detail": str(exc)[:200]}

    checks["agy"] = run_version(os.environ.get("AGY_BIN") or shutil.which("agy"), "--version")
    checks["node"] = run_version(shutil.which("node"), "--version")
    checks["chrome_devtools_mcp"] = run_version(shutil.which("chrome-devtools-mcp"), "--version")

    edge = _edge_binary()
    checks["edge_binary"] = {"ok": edge is not None, "path": str(edge) if edge else None}

    try:
        servers = json.loads(GEMINI_MCP_CONFIG.read_text(encoding="utf-8-sig")).get("mcpServers", {})
        entry = servers.get("edge-devtools")
        checks["edge_devtools_mcp"] = {"ok": bool(entry) and not entry.get("disabled", False),
                                       "config": str(GEMINI_MCP_CONFIG),
                                       "args": entry.get("args") if entry else None}
    except (OSError, ValueError) as exc:
        checks["edge_devtools_mcp"] = {"ok": False, "detail": str(exc)[:200]}

    try:
        allow = json.loads(AGY_SETTINGS.read_text(encoding="utf-8-sig")).get("permissions", {}).get("allow", [])
        checks["edge_devtools_permission"] = {"ok": EDGE_ALLOW_RULE in allow, "rule": EDGE_ALLOW_RULE}
    except (OSError, ValueError) as exc:
        checks["edge_devtools_permission"] = {"ok": False, "detail": str(exc)[:200]}

    orphans = [p.pid for p in _agycl_edge_processes()]
    checks["orphaned_edge"] = {"ok": not orphans, "pids": orphans, "profile": str(EDGE_PROFILE)}

    try:
        probe = _sandbox() / f".probe-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks["sandbox_dir"] = {"ok": True, "path": str(SANDBOX)}
    except OSError as exc:
        checks["sandbox_dir"] = {"ok": False, "path": str(SANDBOX), "detail": str(exc)[:200]}

    return {"ok": all(c["ok"] for c in checks.values()), "checks": checks}


QA_PROMPT = """You are an independent, zero-context browser QA agent. You know nothing about this project beyond what is below.

Rules:
1. Use ONLY the edge-devtools MCP server tools (via call_mcp_tool with ServerName "edge-devtools") to drive Microsoft Edge. Do NOT use /browser and do NOT use the built-in browser_* tools.
2. Open {url} in a fresh tab (new_page).
3. Read the checklist in the workspace file {checklist_file} and execute EVERY item by actually clicking, typing, submitting, and inspecting rendered DOM / accessibility snapshots. Do not assume; verify.
4. Test layout and overflow at each of these viewports by resizing the page: {viewports}.
5. Inspect console messages and network requests. Record every console error and every failed request (HTTP 4xx/5xx) with its URL.
6. Classify issues strictly:
   - critical: app crash, broken core flow, auth/RBAC bypass, data corruption, unhandled runtime error, HTTP 5xx.
   - major: broken button/form, missing required element, horizontal overflow or overlapping UI at a tested viewport, HTTP 4xx on a valid action, console errors.
   - minor: cosmetic spacing/polish only; minor issues must NOT make passed false.
7. Set passed=true ONLY when there are zero critical issues, zero major issues, zero console_errors and zero unexpected network_errors.
8. Do not read or write any file except {checklist_file}. Return only the structured report."""


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=False, open_world_hint=True))
def agy_browser_qa(
    url: str,
    checklist: str,
    viewports: str = "1440x900 (desktop), 390x844 (mobile)",
    extra_instructions: str = "",
    model: str = "",
    effort: str = "",
    timeout_seconds: int = 300,
) -> dict:
    """Run an independent browser QA pass in headless Microsoft Edge via a fresh, sandboxed agy session.

    Returns a qa_report (passed, summary, tested_url, viewports_checked, console_errors, network_errors, issues).
    Browser runs are serialized; a concurrent call waits and returns a busy error if it cannot start in time.
    """
    if not url.startswith(("http://", "https://")):
        raise ToolError("url must start with http:// or https://")
    if not checklist.strip():
        raise ToolError("checklist must not be empty")
    timeout_seconds = max(30, min(int(timeout_seconds), 900))

    deadline = time.monotonic() + timeout_seconds
    if not _browser_lock.acquire(timeout=timeout_seconds):
        return {"ok": False, "error": "busy: another browser QA run is in progress in this server"}
    try:
        try:
            file_lock = FileLock(str(_sandbox() / "edge.lock"), timeout=max(deadline - time.monotonic(), 0))
            file_lock.acquire()
        except Timeout:
            return {"ok": False, "error": "busy: another browser QA run (other session) holds the Edge profile"}
        try:
            remaining = int(deadline - time.monotonic())
            if remaining < 30:
                return {"ok": False, "error": "busy: waited too long for the Edge profile lock"}
            body = checklist.strip()
            if extra_instructions.strip():
                body += "\n\nAdditional instructions:\n" + extra_instructions.strip()
            rel = _write_input(body)
            try:
                _reset_edge_profile()
                prompt = QA_PROMPT.format(url=url, viewports=viewports, checklist_file=rel.as_posix())
                return _run_agy(prompt, SCHEMAS / "qa_report.json", remaining, model, effort)
            finally:
                _kill_agycl_edge()
                (_sandbox() / rel).unlink(missing_ok=True)
        finally:
            file_lock.release()
    finally:
        _browser_lock.release()


REVIEW_PROMPT = """You are an independent, adversarial, zero-context reviewer. You have no access to the project; judge only the material provided.

Task: {task}
Focus: {focus}

The material to review is in the workspace file {content_file}. Read it completely. Do not read any other file and do not run commands.
Report concrete problems with severity (critical, major, minor, note), the affected area, the issue and a specific recommendation.
Use verdict "approve" only if there are no critical or major findings; "blocked" for critical problems; otherwise "changes_requested".
Return only the structured review."""

MAX_CONTENT = 80_000


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False))
def agy_second_opinion(
    task: str,
    content: str,
    focus: str = "bugs, security, edge cases, and spec compliance",
    model: str = "",
    effort: str = "",
    timeout_seconds: int = 180,
) -> dict:
    """Get an independent, zero-context critique (git diff, plan, spec) from a fresh, sandboxed agy session.

    Returns a review_report (verdict, summary, findings). content is capped at 80,000 characters.
    """
    if not task.strip() or not content.strip():
        raise ToolError("task and content must not be empty")
    if len(content) > MAX_CONTENT:
        raise ToolError(f"content is {len(content)} chars; the cap is {MAX_CONTENT}. Send a smaller, focused excerpt.")
    if len(task) + len(focus) > 4000:
        raise ToolError("task and focus together must stay under 4,000 characters; put long material in content")
    timeout_seconds = max(30, min(int(timeout_seconds), 900))

    rel = _write_input(content)
    try:
        prompt = REVIEW_PROMPT.format(task=task.strip(), focus=focus.strip(), content_file=rel.as_posix())
        return _run_agy(prompt, SCHEMAS / "review_report.json", timeout_seconds, model, effort)
    finally:
        (_sandbox() / rel).unlink(missing_ok=True)


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
