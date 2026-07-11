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
CTX_NUDGE_TOKENS = 110_000  # ~55% of a 200k window
SKIP_TOOLS = {"Task", "Agent", "TodoWrite", "ExitPlanMode"}


def fire_count_path(session_id, kind="fires"):
    return os.path.join(tempfile.gettempdir(),
                        "token-saver-%s.%s" % (session_id or "unknown", kind))


def context_size(transcript_path):
    """Current context = full prompt of the last main-chain request.
    Reads only the transcript tail to stay fast on every tool call."""
    try:
        size = os.path.getsize(transcript_path)
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            if size > 262_144:
                f.seek(size - 262_144)
                f.readline()  # discard partial line
            lines = f.readlines()
        for line in reversed(lines):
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
                return ((u.get("input_tokens", 0) or 0)
                        + (u.get("cache_read_input_tokens", 0) or 0)
                        + (u.get("cache_creation_input_tokens", 0) or 0))
    except Exception:
        pass
    return None


def context_nudge(data, cfg):
    """Once per session, when main context crosses the threshold, tell the
    model to proactively write a handoff and suggest /clear at the next
    task boundary — automation of the single biggest saver."""
    if not cfg.get("context_nudge", True):
        return None
    threshold = int(cfg.get("context_nudge_tokens", CTX_NUDGE_TOKENS))
    path = fire_count_path(data.get("session_id"), "ctx")
    if os.path.exists(path):
        return None
    ctx = context_size(data.get("transcript_path") or "")
    if ctx is None or ctx < threshold:
        return None
    with open(path, "w") as f:
        f.write(str(ctx))
    return ("[token-saver] Main context has crossed ~%dk tokens; from here every "
            "turn gets pricier and attention quality degrades. At the next natural "
            "task boundary: (1) move durable facts learned this session into "
            ".claude/memory/ (token-saver:memory skill), (2) write a compact "
            ".claude/HANDOFF.md per the token-saver:handoff skill, (3) tell the "
            "user it's saved and recommend running /clear — the next session "
            "resumes from the handoff automatically." % (ctx // 1000))


def main():
    try:
        data = json.load(sys.stdin)
        tool = data.get("tool_name") or ""
        if tool in SKIP_TOOLS:
            return
        cwd = data.get("cwd") or "."
        cfg = {}
        cfg_path = os.path.join(cwd, ".claude", "token-saver.json")
        try:
            with open(cfg_path) as f:
                cfg = json.load(f)
        except Exception:
            pass
        nudge = context_nudge(data, cfg)
        if nudge:
            print(json.dumps({"hookSpecificOutput": {
                "hookEventName": "PostToolUse", "additionalContext": nudge}}))
            return
        if not cfg.get("output_watch", True):
            return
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
