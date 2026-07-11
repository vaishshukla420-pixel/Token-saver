#!/usr/bin/env python3
"""token-saver session primer (SessionStart hook).

Injects a ~140-token efficiency policy once per session. This is the only
always-on context cost of the plugin, and it is what redirects thousands of
tokens of default behavior (whole-file reads, verbose test output, code
echoing) toward cheap patterns. Also points at .claude/HANDOFF.md when a
previous session left one, so the new session skips re-exploration.
"""
import json
import os
import sys


def load_config(cwd):
    cfg = {"primer": True}
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    for path in (os.path.join(home, "token-saver.json"),
                 os.path.join(cwd or ".", ".claude", "token-saver.json")):
        try:
            with open(path) as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    return cfg


PRIMER = """<token-saver policy>
Token-efficiency rules for this session (quality is never traded away — only waste):
- Search before reading: Grep (head_limit, output_mode=files_with_matches) -> Read only the matching ranges (offset/limit). Avoid whole-file reads of files >200 lines.
- Delegate: exploration across >2 files -> token-saver `scout` agent; distilling big files/logs -> `digest` agent; test/build runs -> `checker` agent (returns failures only). Only their summaries belong in this context.
- Output: prefer Edit over Write; never re-print file contents or unchanged code in replies; cite file:line instead.
- Verify quietly: pytest -q / --silent reporters; grep logs for errors before reading them.
- For any multi-step task, load the token-saver:token-discipline skill first for the full playbook.
</token-saver policy>"""

HANDOFF_NOTE = ("\nA handoff from a previous session exists at .claude/HANDOFF.md — "
                "read it FIRST instead of re-exploring the codebase.")


def main():
    try:
        data = json.load(sys.stdin)
        cwd = data.get("cwd") or "."
        cfg = load_config(cwd)
        if not cfg.get("primer", True):
            return
        ctx = PRIMER
        if os.path.exists(os.path.join(cwd, ".claude", "HANDOFF.md")):
            ctx += HANDOFF_NOTE
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": ctx,
            }
        }))
    except Exception:
        return


if __name__ == "__main__":
    main()
