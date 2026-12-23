# Changelog

## 0.3.1

- Requires Python 3.11 or later. On Python 3.10 the lock file installed `filelock` 4.1.0, which has 44 known vulnerabilities; the fixed releases do not support 3.10.

## 0.3.0

- The installer asks which browser to use, or takes it from `--browser NAME_OR_PATH`. The choice is saved in `~/.config/agycl/browser.txt`.
- When the browser is not found, the error says where its path is set and how to find the right one.

## 0.2.0

- Detects the installed Chromium-based browser on every run: Edge, Chrome, Chromium, Brave or Vivaldi. `AGYCL_BROWSER` overrides the choice. 0.1.0 worked with Edge only.
- The `agy` server entry is now `agycl-browser` instead of `edge-devtools`. To upgrade, run the installer with `--force`; it removes the old entry.
- Healthcheck names changed: `browser`, `browser_mcp`, `browser_permission`, `orphaned_browser`.

## 0.1.0

First public release: `agy_healthcheck`, `agy_browser_qa`, `agy_second_opinion`, and an installer that also declares the server in `CLAUDE.md`, with dry-run and uninstall.
