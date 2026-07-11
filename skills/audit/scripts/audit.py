#!/usr/bin/env python3
"""token-saver audit — analyze Claude Code session transcripts for token waste.

Standalone (pure stdlib, Python 3.8+). Works inside or outside the plugin:

    python3 audit.py                     # newest session for the current project
    python3 audit.py --transcript X.jsonl
    python3 audit.py --list              # list this project's sessions
    python3 audit.py --json              # machine-readable output
    python3 audit.py --brief             # totals only

What it measures (from the JSONL transcript Claude Code writes):
  - real token usage per model, deduplicated by requestId (Claude Code writes
    one line per content block, repeating the same usage object)
  - cache-aware cost estimate (reads 0.1x, 5m writes 1.25x, 1h writes 2x)
  - main-conversation vs subagent (sidechain) split
  - which tools brought the most bytes into permanent context
  - waste patterns: whole-file reads, repeated reads, wasteful bash, failed
    edits, oversized results, cache breaks, verbose chat output
  - always-loaded project overhead (CLAUDE.md, rules, MCP servers)
"""
import argparse
import glob as globmod
import json
import os
import re
import sys
from collections import defaultdict

# USD per MTok (input, output). Longest key matching the model id wins.
# Override with env TOKEN_SAVER_PRICING_JSON = '{"my-model": [3, 15]}'.
PRICES = {
    "opus-4-0": (15, 75), "opus-4-1": (15, 75),
    "opus": (5, 25),                      # Opus 4.5+ pricing
    "sonnet": (3, 15),
    "haiku-3": (0.25, 1.25), "haiku-3-5": (0.8, 4),
    "haiku": (1, 5),
    "fable": (5, 25), "mythos": (5, 25),  # fallback estimate, not published
}
CACHE_READ_X, CACHE_W5M_X, CACHE_W1H_X = 0.10, 1.25, 2.00
CHARS_PER_TOKEN = 4  # rough, for sizing tool results


def price_for(model):
    m = (model or "").lower().replace(".", "-")
    try:
        PRICES.update({k: tuple(v) for k, v in
                       json.loads(os.environ.get("TOKEN_SAVER_PRICING_JSON", "{}")).items()})
    except Exception:
        pass
    best = None
    for k, v in PRICES.items():
        if k in m and (best is None or len(k) > len(best[0])):
            best = (k, v)
    return best[1] if best else (5, 25)


def config_base():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def project_transcripts(cwd):
    ap = os.path.abspath(cwd)
    # Claude Code munges the project path into a directory name; the exact
    # rule has varied across versions (underscores kept or replaced), so
    # try both candidates.
    candidates = {re.sub(r"[^A-Za-z0-9]", "-", ap),
                  re.sub(r"[^A-Za-z0-9_]", "-", ap)}
    files = set()
    for m in candidates:
        files.update(globmod.glob(os.path.join(config_base(), "projects", m, "*.jsonl")))
    return sorted(files, key=os.path.getmtime, reverse=True)


def block_size(content):
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        total = 0
        for b in content:
            if isinstance(b, dict):
                total += len(b.get("text", "") or "") or len(json.dumps(b, default=str))
            else:
                total += len(str(b))
        return total
    return len(json.dumps(content, default=str)) if content is not None else 0


WASTEFUL_BASH = [
    (re.compile(r"^\s*cat\s+(?:-[A-Za-z]+\s+)*[^|;&<>]+$"), "whole-file cat"),
    (re.compile(r"^\s*(?:grep|egrep|fgrep)\b.*(?:\s-[a-zA-Z]*r|-R\b|--recursive)"), "recursive grep"),
    (re.compile(r"^\s*git\s+log\b.*(?:\s-p\b|--patch)"), "git log -p"),
    (re.compile(r"^\s*find\s+(?:/|~)(?:\s|$)"), "filesystem-wide find"),
    (re.compile(r"^\s*(?:python\s+-m\s+)?pytest\s*$"), "bare verbose pytest"),
    (re.compile(r"^\s*npm\s+(?:run\s+)?test\s*$"), "bare npm test"),
]


def analyze(path):
    usage_by_rid = {}            # rid -> (usage, model, sidechain)
    tool_uses = {}               # tool_use_id -> {name, input, sidechain}
    tool_results = []            # {name, descriptor, chars, error, sidechain}
    read_counts = defaultdict(int)
    full_reads = []              # (file_path, chars)
    wasteful_bash = []           # (label, command)
    failed_edits = 0
    error_results = 0
    assistant_chat_chars = 0
    verbose_msgs = 0
    order = []                   # main-chain rids in order, for cache-break detection

    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except Exception:
                continue
            etype = e.get("type")
            side = bool(e.get("isSidechain"))
            msg = e.get("message") or {}

            if etype == "assistant":
                rid = e.get("requestId") or msg.get("id")
                usage = msg.get("usage")
                if rid and usage and rid not in usage_by_rid:
                    usage_by_rid[rid] = (usage, msg.get("model") or "", side)
                    if not side:
                        order.append(rid)
                for b in msg.get("content") or []:
                    if not isinstance(b, dict):
                        continue
                    if b.get("type") == "tool_use":
                        tool_uses[b.get("id")] = {
                            "name": b.get("name") or "?",
                            "input": b.get("input") or {},
                            "sidechain": side,
                        }
                    elif b.get("type") == "text" and not side:
                        n = len(b.get("text") or "")
                        assistant_chat_chars += n
                        if n > 4000:
                            verbose_msgs += 1

            elif etype == "user":
                content = msg.get("content")
                if not isinstance(content, list):
                    continue
                for b in content:
                    if not (isinstance(b, dict) and b.get("type") == "tool_result"):
                        continue
                    tu = tool_uses.get(b.get("tool_use_id"), {})
                    name = tu.get("name", "?")
                    tin = tu.get("input", {})
                    chars = block_size(b.get("content"))
                    err = bool(b.get("is_error"))
                    desc = (tin.get("file_path") or tin.get("command")
                            or tin.get("pattern") or tin.get("url")
                            or tin.get("query") or tin.get("prompt")
                            or tin.get("description") or "")
                    desc = str(desc).replace("\n", " ")[:80]
                    tool_results.append({
                        "name": name, "descriptor": desc, "chars": chars,
                        "error": err, "sidechain": tu.get("sidechain", side),
                    })
                    if err:
                        error_results += 1
                        if name == "Edit":
                            failed_edits += 1
                    if name == "Read" and tin.get("file_path"):
                        read_counts[tin["file_path"]] += 1
                        if not tin.get("limit") and chars > 15000 and not err:
                            full_reads.append((tin["file_path"], chars))
                    if name == "Bash" and tin.get("command"):
                        cmd = str(tin["command"])
                        for rx, label in WASTEFUL_BASH:
                            if rx.search(cmd):
                                wasteful_bash.append((label, cmd[:80]))
                                break

    # ---- totals & cost ----
    per_model = defaultdict(lambda: {"requests": 0, "input": 0, "output": 0,
                                     "cache_read": 0, "cache_w5m": 0, "cache_w1h": 0,
                                     "cost": 0.0})
    split = {"main": 0.0, "subagent": 0.0}
    for rid, (u, model, side) in usage_by_rid.items():
        cc = u.get("cache_creation") or {}
        w5 = cc.get("ephemeral_5m_input_tokens")
        w1 = cc.get("ephemeral_1h_input_tokens")
        if w5 is None and w1 is None:
            w5, w1 = u.get("cache_creation_input_tokens", 0) or 0, 0
        w5, w1 = w5 or 0, w1 or 0
        pi, po = price_for(model)
        cost = (u.get("input_tokens", 0) * pi
                + u.get("cache_read_input_tokens", 0) * pi * CACHE_READ_X
                + w5 * pi * CACHE_W5M_X + w1 * pi * CACHE_W1H_X
                + u.get("output_tokens", 0) * po) / 1e6
        m = per_model[model or "?"]
        m["requests"] += 1
        m["input"] += u.get("input_tokens", 0) or 0
        m["output"] += u.get("output_tokens", 0) or 0
        m["cache_read"] += u.get("cache_read_input_tokens", 0) or 0
        m["cache_w5m"] += w5
        m["cache_w1h"] += w1
        m["cost"] += cost
        split["subagent" if side else "main"] += cost

    # context size now = full prompt of the last main-chain request
    context_now = 0
    if order:
        u = usage_by_rid[order[-1]][0]
        cc = u.get("cache_creation") or {}
        context_now = ((u.get("input_tokens", 0) or 0)
                       + (u.get("cache_read_input_tokens", 0) or 0)
                       + (u.get("cache_creation_input_tokens", 0)
                          or (cc.get("ephemeral_5m_input_tokens", 0) or 0)
                          + (cc.get("ephemeral_1h_input_tokens", 0) or 0)))

    cache_breaks = 0
    for rid in order[1:]:
        u = usage_by_rid[rid][0]
        if (u.get("cache_creation_input_tokens", 0) or 0) > 20000:
            cache_breaks += 1

    # tool census (main chain only — that's what pollutes the window)
    census = defaultdict(lambda: {"calls": 0, "chars": 0})
    for r in tool_results:
        if r["sidechain"]:
            continue
        c = census[r["name"]]
        c["calls"] += 1
        c["chars"] += r["chars"]
    heaviest = sorted((r for r in tool_results if not r["sidechain"]),
                      key=lambda r: -r["chars"])[:10]
    repeated = {p: n for p, n in read_counts.items() if n >= 3}

    # rough avoidable estimate: excess over a "well-scoped" version of each op
    avoidable_chars = sum(max(0, r["chars"] - 8000) for r in heaviest)
    avoidable_chars += sum(max(0, c - 2000) for _, c in full_reads)

    return {
        "transcript": path,
        "per_model": {k: dict(v) for k, v in per_model.items()},
        "cost_split": split,
        "total_cost": sum(m["cost"] for m in per_model.values()),
        "context_now_tokens": context_now,
        "cache_breaks": cache_breaks,
        "tool_census": {k: dict(v) for k, v in sorted(census.items(), key=lambda kv: -kv[1]["chars"])},
        "heaviest_results": heaviest,
        "full_reads": sorted(full_reads, key=lambda t: -t[1])[:10],
        "repeated_reads": repeated,
        "wasteful_bash": wasteful_bash[:10],
        "failed_edits": failed_edits,
        "error_results": error_results,
        "assistant_chat_tokens": assistant_chat_chars // CHARS_PER_TOKEN,
        "verbose_messages": verbose_msgs,
        "est_avoidable_tokens": avoidable_chars // CHARS_PER_TOKEN,
    }


def project_overhead(cwd):
    items = []
    candidates = [os.path.join(cwd, "CLAUDE.md"),
                  os.path.join(cwd, "CLAUDE.local.md"),
                  os.path.join(cwd, ".claude", "CLAUDE.md"),
                  os.path.join(config_base(), "CLAUDE.md")]
    for p in candidates:
        if os.path.isfile(p):
            items.append((p, os.path.getsize(p) // CHARS_PER_TOKEN))
    rules = globmod.glob(os.path.join(cwd, ".claude", "rules", "*"))
    if rules:
        items.append((".claude/rules/* (%d files)" % len(rules),
                      sum(os.path.getsize(r) for r in rules if os.path.isfile(r)) // CHARS_PER_TOKEN))
    mcp = 0
    for p in (os.path.join(cwd, ".mcp.json"), os.path.join(config_base(), ".mcp.json")):
        try:
            with open(p) as f:
                mcp += len((json.load(f).get("mcpServers") or {}))
        except Exception:
            pass
    return {"always_loaded": items, "mcp_servers": mcp}


def recommendations(a, o):
    recs = []
    if a["full_reads"]:
        recs.append("Whole-file reads of large files detected (%d). Grep first, then Read "
                    "with offset/limit, or use the digest agent. Est. waste: ~%dk tokens."
                    % (len(a["full_reads"]), sum(c for _, c in a["full_reads"]) // 4000))
    if a["repeated_reads"]:
        worst = max(a["repeated_reads"].items(), key=lambda kv: kv[1])
        recs.append("Files re-read multiple times (worst: %s ×%d). The content is already "
                    "in context after the first read." % (os.path.basename(worst[0]), worst[1]))
    if a["wasteful_bash"]:
        recs.append("Wasteful bash patterns used %d times (%s). Enable the token-saver guard "
                    "(strict) to auto-redirect these."
                    % (len(a["wasteful_bash"]), ", ".join(sorted({l for l, _ in a["wasteful_bash"]}))))
    if a["failed_edits"] >= 2:
        recs.append("%d failed Edit attempts — each retry re-reads and re-emits. Read the "
                    "exact target lines before editing." % a["failed_edits"])
    if a["cache_breaks"] >= 3:
        recs.append("%d prompt-cache breaks (large cache re-writes mid-session). Avoid "
                    "changing models/MCP servers mid-session; long idle gaps expire the cache."
                    % a["cache_breaks"])
    if a["verbose_messages"] >= 3:
        recs.append("%d very long assistant replies. Output tokens cost 5x input — ask for "
                    "terse summaries and file:line references instead of code echoes."
                    % a["verbose_messages"])
    subagent_share = a["cost_split"]["subagent"] / a["total_cost"] if a["total_cost"] else 0
    if a["total_cost"] > 1 and subagent_share < 0.05 and any(
            k in a["tool_census"] for k in ("Read", "Grep", "Bash")):
        recs.append("Almost no subagent use — exploration ran in the main window. Delegate "
                    "search/log-reading to the scout/digest/checker agents (Haiku, disposable "
                    "context).")
    startup = sum(t for _, t in o["always_loaded"])
    if startup > 1500:
        recs.append("~%dk tokens of always-loaded memory files — run /token-saver:trim "
                    "(target: CLAUDE.md under ~500 tokens)." % (startup // 1000))
    if o["mcp_servers"] > 3:
        recs.append("%d MCP servers configured. Disable unused ones with /mcp — each adds "
                    "overhead to every session." % o["mcp_servers"])
    if a["context_now_tokens"] > 120000:
        recs.append("Context is at ~%dk tokens — quality degrades and every turn is pricier. "
                    "Use /token-saver:handoff then /clear at the next task boundary."
                    % (a["context_now_tokens"] // 1000))
    if not recs:
        recs.append("No significant waste patterns detected — this session is running lean.")
    return recs


def fmt_tokens(n):
    return "%.1fk" % (n / 1000) if n >= 1000 else str(n)


def render(a, o, brief=False):
    L = []
    L.append("# Token audit — %s" % os.path.basename(a["transcript"]))
    L.append("")
    L.append("| Metric | Value |")
    L.append("|---|---|")
    for model, m in a["per_model"].items():
        L.append("| %s | %d requests, in %s / out %s, cache read %s / written %s |" % (
            model, m["requests"], fmt_tokens(m["input"]), fmt_tokens(m["output"]),
            fmt_tokens(m["cache_read"]), fmt_tokens(m["cache_w5m"] + m["cache_w1h"])))
    L.append("| Est. cost | $%.2f (main $%.2f / subagents $%.2f) |"
             % (a["total_cost"], a["cost_split"]["main"], a["cost_split"]["subagent"]))
    L.append("| Context size now | ~%s tokens |" % fmt_tokens(a["context_now_tokens"]))
    L.append("| Est. avoidable | ~%s tokens of oversized results |" % fmt_tokens(a["est_avoidable_tokens"]))
    L.append("")
    if not brief:
        if a["tool_census"]:
            L.append("## What filled the context (main conversation)")
            L.append("")
            L.append("| Tool | Calls | Est. tokens |")
            L.append("|---|---|---|")
            for name, c in list(a["tool_census"].items())[:8]:
                L.append("| %s | %d | %s |" % (name, c["calls"], fmt_tokens(c["chars"] // 4)))
            L.append("")
        if a["heaviest_results"]:
            L.append("## Heaviest single results")
            L.append("")
            for r in a["heaviest_results"][:5]:
                L.append("- **%s** ~%s tokens — `%s`" % (r["name"], fmt_tokens(r["chars"] // 4), r["descriptor"]))
            L.append("")
        flags = []
        if a["full_reads"]:
            flags.append("full reads of large files: %d" % len(a["full_reads"]))
        if a["repeated_reads"]:
            flags.append("repeatedly-read files: %d" % len(a["repeated_reads"]))
        if a["wasteful_bash"]:
            flags.append("wasteful bash commands: %d" % len(a["wasteful_bash"]))
        if a["failed_edits"]:
            flags.append("failed edits: %d" % a["failed_edits"])
        if a["error_results"]:
            flags.append("error results: %d" % a["error_results"])
        if a["cache_breaks"]:
            flags.append("cache breaks: %d" % a["cache_breaks"])
        if flags:
            L.append("## Waste flags")
            L.append("")
            for fl in flags:
                L.append("- " + fl)
            L.append("")
        if o["always_loaded"] or o["mcp_servers"]:
            L.append("## Always-loaded project overhead (paid every session)")
            L.append("")
            for p, t in o["always_loaded"]:
                L.append("- %s: ~%s tokens" % (p, fmt_tokens(t)))
            L.append("- MCP servers configured: %d" % o["mcp_servers"])
            L.append("")
    L.append("## Recommendations")
    L.append("")
    for i, r in enumerate(recommendations(a, o), 1):
        L.append("%d. %s" % (i, r))
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="Analyze Claude Code transcripts for token waste")
    ap.add_argument("--transcript", help="path to a .jsonl transcript")
    ap.add_argument("--cwd", default=os.getcwd(), help="project dir (default: cwd)")
    ap.add_argument("--session", type=int, default=0, help="0=newest, 1=previous, ...")
    ap.add_argument("--list", action="store_true", help="list this project's transcripts")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--brief", action="store_true")
    args = ap.parse_args()

    if args.list:
        for p in project_transcripts(args.cwd):
            print("%s  (%.0f KB)" % (p, os.path.getsize(p) / 1024))
        return

    path = args.transcript
    if not path:
        found = project_transcripts(args.cwd)
        if not found:
            sys.exit("No transcripts found for %s under %s/projects/. "
                     "Pass --transcript explicitly." % (args.cwd, config_base()))
        path = found[min(args.session, len(found) - 1)]

    a = analyze(path)
    o = project_overhead(args.cwd)
    if args.json:
        print(json.dumps({"analysis": a, "overhead": o,
                          "recommendations": recommendations(a, o)},
                         indent=1, default=str))
    else:
        print(render(a, o, brief=args.brief))


if __name__ == "__main__":
    main()
