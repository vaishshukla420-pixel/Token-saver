#!/usr/bin/env python3
"""token-saver bash guard (PreToolUse hook).

Intercepts Bash commands whose OUTPUT would flood the context window and
denies them with a corrective reason that is fed back to the model, so it
retries with a token-efficient equivalent (usually within one turn).

Design rules:
  - Deny only high-confidence waste. Never silently rewrite a command:
    rewrites can change exit-code semantics (`cmd | grep` returns grep's
    exit code) and mislead the model.
  - Fail open: any error in this script allows the command through.
  - Escape hatch: append `# token-ok` to any command to bypass the guard.

Modes (config `guard` key, or TOKEN_SAVER_GUARD env var):
  strict  - deny flagged commands with a corrective reason  [default]
  warn    - allow, but show the user a warning
  off     - do nothing
"""
import json
import os
import re
import sys


def load_config(cwd):
    """Project .claude/token-saver.json overrides ~/.claude/token-saver.json."""
    cfg = {"guard": "strict", "primer": True, "output_watch": True}
    home = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    for path in (os.path.join(home, "token-saver.json"),
                 os.path.join(cwd or ".", ".claude", "token-saver.json")):
        try:
            with open(path) as f:
                cfg.update(json.load(f))
        except Exception:
            pass
    env = os.environ.get("TOKEN_SAVER_GUARD")
    if env in ("strict", "warn", "off"):
        cfg["guard"] = env
    return cfg


# Each rule: (regex on the command, extra predicate or None, reason).
# Reasons are written FOR THE MODEL: say what to do instead, tersely.

def _no_head_or_limit(cmd):
    return not re.search(r"\|\s*head\b|\|\s*tail\b|\|\s*wc\b|-m\s*\d|--max-count", cmd)


RULES = [
    # Bare `cat file` (no pipe/redirect/heredoc) dumps whole files into context.
    (r"^\s*cat\s+(?:-[A-Za-z]+\s+)*[^|;&<>]+$", None,
     "Dumping whole files with `cat` floods the context. Use the Read tool "
     "with offset/limit for the lines you need, or Grep to find the relevant "
     "section first. If you truly need this, append `# token-ok`."),

    # Recursive grep with unbounded output.
    (r"^\s*(?:grep|egrep|fgrep)\b.*(?:\s-[a-zA-Z]*r|-R\b|--recursive)", _no_head_or_limit,
     "Unbounded recursive grep can print thousands of lines. Use the Grep "
     "tool (head_limit, output_mode=files_with_matches) or add `-m`/`| head -50`. "
     "Bypass with `# token-ok`."),

    # ripgrep without any output cap.
    (r"^\s*rg\b(?!.*(?:-l\b|--files-with-matches|--count|-c\b))", _no_head_or_limit,
     "Uncapped `rg` output can flood the context. Use the Grep tool with "
     "head_limit, or add `-m 5`, `--files-with-matches`, or `| head -50`. "
     "Bypass with `# token-ok`."),

    # Filesystem-wide find.
    (r"^\s*find\s+(?:/|~)(?:\s|$)", None,
     "Filesystem-wide `find` produces enormous output. Use the Glob tool "
     "scoped to the project, or add -maxdepth and a -name filter. "
     "Bypass with `# token-ok`."),

    # git log with full patches and no bound.
    (r"^\s*git\s+log\b.*(?:\s-p\b|--patch)", lambda c: not re.search(r"\s-n?\s*\d|-\d+\b|\|\s*head|\s--\s", c),
     "`git log -p` without a count or pathspec prints entire history diffs. "
     "Use `git log --oneline -20` to find the commit, then `git show <sha> -- <path>`. "
     "Bypass with `# token-ok`."),

    # Huge head/tail requests.
    (r"^\s*(?:head|tail)\b.*-n?\s*(\d{4,})", None,
     "Reading thousands of lines at once wastes context. Use the Read tool "
     "with offset/limit to target the range you need. Bypass with `# token-ok`."),

    # Full dependency trees.
    (r"^\s*npm\s+(?:ls|list)\s*$", None,
     "The full npm dependency tree is huge. Use `npm ls --depth=0` or "
     "`npm ls <package>`. Bypass with `# token-ok`."),

    # Whole-repo tree dumps.
    (r"^\s*tree\s*$|^\s*tree\s+(?!.*-L\s*[123]\b)", None,
     "Unbounded `tree` prints the entire repo. Use `tree -L 2` or the Glob "
     "tool. Bypass with `# token-ok`."),

    # Bare verbose test runs: nudge toward quiet flags or the checker agent.
    (r"^\s*(?:python\s+-m\s+)?pytest\s*$", None,
     "A bare `pytest` run prints verbose output for every test. Run "
     "`pytest -q` (add -x to stop at first failure), target specific tests, "
     "or delegate to the token-saver `checker` agent which returns only "
     "failures. Bypass with `# token-ok`."),

    (r"^\s*npm\s+(?:run\s+)?test\s*$", None,
     "Bare `npm test` output is verbose. Append a quiet reporter "
     "(e.g. `npm test -- --silent` / `--reporter=dot`) or pipe through "
     "`| tail -40`, or delegate to the token-saver `checker` agent. "
     "Bypass with `# token-ok`."),
]


def check(cmd):
    # Rules are anchored to the start of a statement, so split compound
    # commands (&&, ||, ;, newlines) and check each segment — otherwise
    # `cd src && cat main.py` slips through. Pipes stay inside a segment
    # (piped output is being consumed, which is the mitigated case).
    # Heredoc bodies are scripts, not statements: don't split them, or a
    # literal line like `cat = 1` inside would be falsely flagged.
    if "<<" in cmd:
        segments = [cmd]
    else:
        segments = [s.strip() for s in re.split(r"&&|\|\||;|\n", cmd) if s.strip()] or [cmd]
    for seg in segments:
        for pattern, pred, reason in RULES:
            if re.search(pattern, seg) and (pred is None or pred(seg)):
                return reason
    return None


def main():
    try:
        data = json.load(sys.stdin)
        if data.get("tool_name") != "Bash":
            return
        cmd = (data.get("tool_input") or {}).get("command") or ""
        if "token-ok" in cmd:
            return
        cfg = load_config(data.get("cwd"))
        mode = cfg.get("guard", "strict")
        if mode == "off":
            return
        reason = check(cmd)
        if not reason:
            return
        if mode == "warn":
            print(json.dumps({
                "systemMessage": "token-saver: potentially wasteful command allowed (warn mode): " + cmd[:80]
            }))
            return
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": "[token-saver] " + reason,
            }
        }))
    except Exception:
        # Fail open — never block work because the guard itself broke.
        return


if __name__ == "__main__":
    main()
