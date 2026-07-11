#!/usr/bin/env python3
"""token-saver output watcher (PostToolUse hook).

When a tool result larger than ~25k tokens lands in context, injects a short
one-time corrective note so the model changes strategy for subsequent calls
(filter, limit, or delegate). Fires at most twice per session — the note
itself costs tokens, so it must stay rare.
"""
import json
import os
import sys
import tempfile

THRESHOLD_CHARS = 100_000  # ~25k tokens at ~4 chars/token
MAX_FIRES = 2
SKIP_TOOLS = {"Task", "Agent", "TodoWrite", "ExitPlanMode"}


def fire_count_path(session_id):
    return os.path.join(tempfile.gettempdir(),
                        "token-saver-%s.fires" % (session_id or "unknown"))


def main():
    try:
        data = json.load(sys.stdin)
        tool = data.get("tool_name") or ""
        if tool in SKIP_TOOLS:
            return
        cwd = data.get("cwd") or "."
        cfg_path = os.path.join(cwd, ".claude", "token-saver.json")
        try:
            with open(cfg_path) as f:
                if not json.load(f).get("output_watch", True):
                    return
        except Exception:
            pass
        response = data.get("tool_response")
        size = len(response) if isinstance(response, str) else len(json.dumps(response, default=str))
        if size < THRESHOLD_CHARS:
            return
        path = fire_count_path(data.get("session_id"))
        fires = 0
        try:
            with open(path) as f:
                fires = int(f.read().strip() or 0)
        except Exception:
            pass
        if fires >= MAX_FIRES:
            return
        with open(path, "w") as f:
            f.write(str(fires + 1))
        approx_k = size // 4000
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PostToolUse",
                "additionalContext": (
                    "[token-saver] That %s result was ~%dk tokens and is now a permanent "
                    "part of this context. For similar operations, narrow it first "
                    "(head_limit, offset/limit line ranges, quiet flags, grep-then-read) "
                    "or delegate to a token-saver agent (scout/digest/checker) so only a "
                    "summary returns." % (tool, max(approx_k, 1))
                ),
            }
        }))
    except Exception:
        return


if __name__ == "__main__":
    main()
