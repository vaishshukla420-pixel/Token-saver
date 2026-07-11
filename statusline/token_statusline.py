#!/usr/bin/env python3
"""token-saver statusline — live context-size meter for Claude Code.

Shows: model | context tokens used (% of window) | session cost estimate.
Seeing the meter is the cheapest intervention there is: users clear/handoff
at boundaries instead of dragging 150k tokens of stale context around.

Install: run /statusline in Claude Code and ask it to use this script, or add
to settings.json:
  "statusLine": {"type": "command",
                 "command": "python3 /path/to/statusline/token_statusline.py"}
"""
import json
import sys


def context_tokens(transcript_path):
    """Context size = full prompt of the last main-chain request."""
    last = None
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                if '"usage"' not in line:
                    continue
                try:
                    e = json.loads(line)
                except Exception:
                    continue
                if e.get("type") != "assistant" or e.get("isSidechain"):
                    continue
                u = (e.get("message") or {}).get("usage")
                if u:
                    last = u
    except Exception:
        return None
    if not last:
        return None
    return ((last.get("input_tokens", 0) or 0)
            + (last.get("cache_read_input_tokens", 0) or 0)
            + (last.get("cache_creation_input_tokens", 0) or 0))


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        print("token-saver")
        return
    parts = []
    model = (data.get("model") or {}).get("display_name") or ""
    if model:
        parts.append(model)
    ctx = context_tokens(data.get("transcript_path") or "")
    if ctx is not None:
        window = 1_000_000 if data.get("exceeds_200k_tokens") else 200_000
        pct = 100.0 * ctx / window
        flag = " !" if pct >= 70 else ""
        parts.append("ctx %.0fk/%dk (%.0f%%)%s" % (ctx / 1000, window / 1000, pct, flag))
    cost = (data.get("cost") or {}).get("total_cost_usd")
    if isinstance(cost, (int, float)):
        parts.append("$%.2f" % cost)
    print(" | ".join(parts) if parts else "token-saver")


if __name__ == "__main__":
    main()
