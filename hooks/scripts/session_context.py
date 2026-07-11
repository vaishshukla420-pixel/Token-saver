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
- Memory: when you learn a durable, non-obvious project fact (gotcha, decision + why, working command), record it as one line in .claude/memory/ per the token-saver:memory skill — at the moment you learn it.
- For any multi-step task, load the token-saver:token-discipline skill first for the full playbook.
</token-saver policy>"""

HANDOFF_NOTE = ("\nA handoff from a previous session exists at .claude/HANDOFF.md — "
                "read it FIRST instead of re-exploring the codebase.")


def memory_index(cwd):
    """Tiny recall index: first line + size of each memory file. The files
    themselves load on demand only — this index is the whole always-on cost."""
    d = os.path.join(cwd, ".claude", "memory")
    try:
        files = sorted(f for f in os.listdir(d) if f.endswith(".md"))
    except Exception:
        return ""
    lines = []
    for fn in files[:10]:
        p = os.path.join(d, fn)
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                first = f.readline().strip().lstrip("#").strip()
            lines.append("- %s (~%d tokens): %s"
                         % (fn, max(os.path.getsize(p) // 4, 1), first[:80]))
        except Exception:
            continue
    if not lines:
        return ""
    return ("\nProject memory exists in .claude/memory/ — read the relevant "
            "file BEFORE exploring that area (cheaper than rediscovery), and "
            "keep it updated per the token-saver:memory skill:\n" + "\n".join(lines))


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
        if cfg.get("memory_index", True):
            ctx += memory_index(cwd)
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
