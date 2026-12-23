## QA and second opinions (`agycl` MCP)

- `agy_browser_qa`: run after web UI changes when verification is needed. Pass a reachable `url` and a concrete `checklist`. Never pass secrets.
- If `passed` is false, fix only `critical` and `major` issues, `console_errors` and unexpected `network_errors`.
- Stop after 4 fix-and-retest rounds, or 2 identical failures in a row, and report the root cause.
- Never start two browser runs at once.
- `agy_second_opinion`: use on risky diffs, migrations or complex designs before finalizing.
- If a tool fails to start, run `agy_healthcheck` first.
- If `permission_notices` or `denied_actions` is not empty, report it instead of retrying with broader permissions.
