---
name: audit
description: Analyze where this session's (or a previous session's) Claude Code tokens actually went and produce a savings report with cost estimates. Use when the user asks about token usage, cost, why the context is full, where tokens went, or to audit efficiency.
---

# Token Audit

Run the bundled analyzer against the real session transcript — do not
estimate usage from memory. The script is pure stdlib Python 3.

## Procedure

1. Locate the script: `$CLAUDE_PLUGIN_ROOT/skills/audit/scripts/audit.py` if
   that variable is set; otherwise it is at `scripts/audit.py` relative to
   the directory containing this SKILL.md.
2. Run it: `python3 <script> --cwd "$(pwd)"`.
   - `--list` shows all sessions for this project; `--session 1` audits the
     previous one; `--transcript <path>` targets any transcript file.
   - `--json` if you want to post-process the numbers.
   - Note: the transcript is written incrementally, so the current session's
     numbers exclude the last few seconds.
3. Present the results to the user:
   - Lead with the headline: estimated cost, current context size, and the
     estimated avoidable tokens.
   - Show the top 3-5 heaviest context consumers and any waste flags, in
     plain language (not raw script output).
   - End with the report's recommendations, ordered by expected savings, and
     offer to act on them (e.g. run /token-saver:trim, enable strict guard,
     do a handoff + /clear).
4. Do NOT paste the full raw report if it is long — summarize; offer to save
   the full report to a file if the user wants it.

Costs are estimates from a built-in pricing table (override via the
TOKEN_SAVER_PRICING_JSON env var); billing on subscription plans differs.
