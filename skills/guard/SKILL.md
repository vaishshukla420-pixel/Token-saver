---
name: guard
description: Configure the token-saver guard hooks (strict / warn / off) or show current status.
disable-model-invocation: true
---

# Configure Token-Saver Guard

The user invoked `/token-saver:guard`, optionally with an argument.

Modes:
- **strict** (default) — wasteful Bash commands (whole-file cats, unbounded
  recursive greps, bare verbose test runs, etc.) are denied with a corrective
  reason so the model immediately retries efficiently.
- **warn** — commands are allowed but the user sees a warning.
- **off** — the guard does nothing. The session primer and output watcher can
  also be disabled via the `primer` and `output_watch` config keys.

## Procedure

1. If the argument is `strict`, `warn`, or `off`: read
   `.claude/token-saver.json` in the project root if it exists, set/merge
   `{"guard": "<mode>"}`, and write it back (create `.claude/` if needed).
   To change the default for ALL projects, write the same key to
   `~/.claude/token-saver.json` instead — do this only if the user says
   "globally".
2. If the argument is `status` or empty: read both config files and report
   the effective mode (project overrides global; `TOKEN_SAVER_GUARD` env var
   overrides both), plus the `primer` and `output_watch` settings.
3. Confirm the change in one line. Remind the user that any single command
   can bypass the guard by appending `# token-ok`.
