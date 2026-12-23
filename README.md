# Antigravity in Claude (`agycl`)

An MCP server that lets Claude Code hand work to the Google Antigravity CLI (`agy`): browser QA in the Chromium-based browser you already have, and an independent second opinion on a diff, plan or spec. Each call starts a fresh `agy` session that knows nothing about your project beyond what the call sends.

> Unofficial project. Not affiliated with or endorsed by Google, Anthropic or Microsoft.

```
Claude Code ──stdio──> agycl ──> agy (new session, empty sandbox)
                                  └──> agycl-browser (finds the browser)
                                        └──> chrome-devtools-mcp ──> headless browser (separate profile)
```

## Tools

| Tool | What it does | Main arguments |
|---|---|---|
| `agy_healthcheck` | Checks `agy`, Node, `chrome-devtools-mcp`, the detected browser, the `agy` config and the sandbox | none |
| `agy_browser_qa` | Works through a checklist on a page and reports issues, console errors and failed requests | `url`, `checklist`, `viewports`, `extra_instructions` |
| `agy_second_opinion` | Reviews material adversarially and returns a verdict with findings | `task`, `content` (up to 80,000 characters), `focus` |

`agy_browser_qa` and `agy_second_opinion` also accept `model`, `effort` and `timeout_seconds` (30 to 900).

They return `{ok, result, meta, permission_notices, denied_actions}`, or `{ok: false, error, ...}` on failure. The shape of `result` is defined in [qa_report.json](src/agycl/schemas/qa_report.json) and [review_report.json](src/agycl/schemas/review_report.json).

## Requirements

- [Claude Code](https://code.claude.com/docs)
- Google Antigravity CLI: `agy` on `PATH`, already signed in
- [uv](https://docs.astral.sh/uv/) (it supplies Python 3.11+ if you have none)
- [Node.js](https://nodejs.org/) with npm
- A Chromium-based browser: Edge, Chrome, Chromium, Brave or Vivaldi. Google Chrome itself is not required.

Developed and used on Windows 11 with Edge; the other browsers have not been tested in a full run. The code has macOS and Linux paths, but a full run there has not been tested.

## Install

Clone into a folder you intend to keep: Claude Code runs the server from there.

Windows (PowerShell):

```powershell
git clone https://github.com/Nhathuy7080zz/agycl.git
cd agycl
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

macOS / Linux:

```bash
git clone https://github.com/Nhathuy7080zz/agycl.git
cd agycl
sh install.sh
```

Then start a new Claude Code session and ask Claude to run `agy_healthcheck`.

The installer:

1. Installs the locked Python dependencies into `.venv` in this folder.
2. Asks which browser to use: pick one from the list or paste a path. See [Choosing the browser](#choosing-the-browser).
3. Runs `npm install -g chrome-devtools-mcp` if it is missing.
4. Adds an `agycl-browser` server to `~/.gemini/config/mcp_config.json`.
5. Allows `mcp(agycl-browser/*)` in `~/.gemini/antigravity-cli/settings.json`.
6. Registers `agycl` with Claude Code at user scope, so it works in every project.
7. Adds the rules in [examples/CLAUDE.md](examples/CLAUDE.md) to `~/.claude/CLAUDE.md`, so Claude knows when to use the tools. They sit between `<!-- agycl:start -->` and `<!-- agycl:end -->`; running the installer again updates only that block. If your `CLAUDE.md` already mentions `agycl` outside such a block, it is left alone.

Config files are backed up next to the original as `*.bak-<timestamp>` before each change. An `agycl` registration, or an `agycl-browser` entry that already runs this folder, is left alone unless you pass `--force`.

| Option | Effect |
|---|---|
| `--browser NAME_OR_PATH` | Uses this browser without asking; `auto` goes back to automatic detection |
| `--dry-run` | Shows the configuration changes without making them (dependencies are still installed into `.venv`) |
| `--force` | Replaces an existing registration and `agycl-browser` entry |
| `--uninstall` | Removes the registration, the `agy` config, the `CLAUDE.md` block, the browser profile and the saved browser choice |

### Manual setup

Run `npm install -g chrome-devtools-mcp` and `uv sync --frozen --no-dev`, copy the entry from [examples/agycl-browser.json](examples/agycl-browser.json) into `mcp_config.json`, add the allow rule from step 5, then register the server:

```bash
claude mcp add --scope user agycl -- uv --directory /absolute/path/to/agycl run --no-sync agycl
```

Finally, copy [examples/CLAUDE.md](examples/CLAUDE.md) into your `~/.claude/CLAUDE.md`.

To register the server for a single project instead, use [examples/project.mcp.json](examples/project.mcp.json) as that project's `.mcp.json`.

## Usage

Ask Claude in plain language:

> Run `agy_browser_qa` on http://localhost:3000. Checklist: the sign-up form rejects an invalid email; the menu opens at mobile width.

> Get a second opinion from agy on this migration, focused on data loss.

Browser runs can take several minutes and happen one at a time. A second call waits for the first and returns a `busy` error if it cannot start in time.

Claude also uses the tools on its own, following the rules the installer adds to `CLAUDE.md`. Edit or delete them there to change that. Running the installer again restores the block.

## Choosing the browser

The installer lists the browsers it finds and asks which one to use. You can also name it directly:

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1 --browser brave
powershell -ExecutionPolicy Bypass -File .\install.ps1 --browser "D:\Apps\Thorium\thorium.exe"
```

Known names are `edge`, `chrome`, `chromium`, `brave` and `vivaldi`. Any other Chromium-based browser works by path; Firefox and Safari do not. If you never choose, the first installed browser in that order is used.

### If the browser is not found

1. Open the browser you want to use and go to `chrome://version`.
2. Copy the value of **Executable Path** (called **Executable path** in Edge). It looks like this:

   | System | Example |
   |---|---|
   | Windows | `C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe` |
   | macOS | `/Applications/Brave Browser.app/Contents/MacOS/Brave Browser` |
   | Linux | `/usr/bin/brave-browser` |

3. Put it on a single line in `~/.config/agycl/browser.txt` (on Windows, `C:\Users\YOU\.config\agycl\browser.txt`), replacing what is there. Create the file if it does not exist. Quotes and double backslashes are not needed.
4. Ask Claude to run `agy_healthcheck`. The `browser` check shows the path in use.

The change applies from the next run; nothing needs reinstalling. A chosen browser that goes missing causes an error instead of a silent switch to another one. Delete the file to return to automatic detection.

## Configuration

Set these as environment variables on the server, for example with `claude mcp add -e AGY_BIN=...`. `AGYCL_BROWSER` is the exception: set it for your whole user account, because `agy` needs it too.

| Variable | Default | Purpose |
|---|---|---|
| `AGY_BIN` | `agy` from `PATH` | Path to the `agy` binary |
| `AGYCL_BROWSER` | unset | Browser name or path; overrides the choice saved by the installer |
| `AGYCL_SKIP_PERMISSIONS` | unset | `1` passes `--dangerously-skip-permissions` to `agy`. This removes the isolation described below, so leave it unset. |

To watch the browser while it runs, remove `--headless` from the `agycl-browser` entry.

## Security and privacy

- **Data leaves your machine.** Checklists, page contents and review material go to the model behind `agy`. Do not send secrets.
- **Isolation.** `agy` runs with `--sandbox` in an empty folder under the system temp directory. The server selects `agy`'s Default mode for that session, in which reads outside the folder are refused and listed in `denied_actions`.
- **Known gap.** `agy` can still read other files in the system temp directory. Do not keep secrets there.
- **Browser.** Runs use their own profile in `~/.cache/agycl/browser-profile`, wiped before each run. Your own profile, logins and cookies are not used. Only browser processes on the agycl profile are ever killed.

`agy`'s permission behavior was checked on version 1.5.25 and may change in later releases.

## Update

```bash
git pull
```

Then run the installer again to sync the dependencies. Coming from 0.1.0, add `--force` to move from the Edge-only setup to browser detection.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `agy binary not found on PATH` | Install `agy`, or set `AGY_BIN` |
| `browser` fails | Follow [If the browser is not found](#if-the-browser-is-not-found) |
| `browser_mcp` or `browser_permission` fails | Run the installer again; add `--force` if the entry was edited |
| `orphaned_browser` fails | A run was interrupted. The next browser run cleans it up |
| `authentication failed or timed out` | Run `agy` in a terminal and sign in. The healthcheck does not detect this |
| `agy timed out` | Shorten the checklist or raise `timeout_seconds` |
| Server missing in Claude Code | Run `claude mcp list`, then start a new session |

## Development

```bash
uv sync
uv run pytest
```

The tests do not call `agy` or open a browser.

## License

Copyright (C) 2026 Nhathuy7080zz

[GNU AGPL v3.0 or later](LICENSE). You may use, change and share this project. If you distribute a modified version, or let others use it over a network, you must offer them its source code under the same license.
