## Global QA & Second-Opinion Worker (`agycl` MCP)
You have access to a global MCP server (`agycl`) wrapping Google Antigravity CLI (`agy`) with Chromium browser DevTools in a sandboxed, zero-context session:

- `agy_healthcheck`: If `agy_browser_qa` fails, run this first to verify `agy`, `chrome-devtools-mcp`, and the browser.
- `agy_browser_qa`: Run after web UI/E2E changes or staging deploys when verification is requested/required.
  - Pass a reachable `url` and a concrete, spec-derived `checklist`. Never pass secrets or raw `.env` values.
  - On `passed: false`, fix ONLY `critical`, `major`, `console_errors`, and unexpected `network_errors`; ignore `minor` cosmetics unless requested.
  - **Circuit Breaker:** Max 4 consecutive fix-and-retest rounds. Stop immediately and report root cause after 4 rounds OR 2 consecutive identical failure signatures.
  - Serialized background runs often exceed 2 minutes — wait for completion; never launch concurrent browser runs.
  - If `permission_notices` or `denied_actions` appear, report to the user instead of retrying with broader permissions.
- `agy_second_opinion`: Request an independent zero-context critique on risky diffs, migrations, or complex designs before finalizing.
