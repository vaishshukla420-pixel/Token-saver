# The Research Behind Token Saver

This document is the full engineering rationale for the plugin: how Claude
Code actually spends tokens, what the measured numbers are, which levers
exist, and why each component is built the way it is.

## 1. How a Claude Code session spends tokens

Claude Code is an agentic loop over the Claude API. Every turn, the API
receives the **entire conversation so far**: system prompt, tool definitions,
memory files, every user message, every assistant message, and — critically —
**every tool result ever produced in the session**. Three facts follow:

### 1.1 Context is permanent and compounding

A tool result does not "scroll away." A 5,000-token `cat` of a file is
re-sent on every subsequent request until the session ends or compacts.
Prompt caching softens this — cached input is billed at **10%** of the base
input price — but 10% of a large number, paid on every turn, still compounds.
Cache *writes* cost extra (**1.25×** base for the 5-minute tier, **2×** for
the 1-hour tier), and the cache is invalidated by prefix changes
(model switches, MCP server changes) and by idle gaps past the TTL.

There is also a quality cost that has nothing to do with billing: long
contexts measurably degrade attention ("context rot" — practitioners report
noticeable degradation well before the window is full). Removing redundant
context is a *quality* optimization too, which is why "no compromise in
results" and "fewer tokens" are not in tension — waste hurts both.

### 1.2 Output tokens cost 5× input

Across the current lineup (Opus 4.x $5/$25, Sonnet $3/$15, Haiku 4.5 $1/$5
per MTok in/out), output is uniformly ~5× the input price. Thinking tokens
bill as output. So the most expensive habits are output habits: re-printing
code into chat, `Write`-ing a whole file to change three lines, long
narrations. A whole-file `Write` of a 400-line file is ~4k tokens *at output
prices* — the same change as a targeted `Edit` of ~100 output tokens.

### 1.3 Session-start overhead is paid in every session, forever

Before you type anything, a session loads the system prompt, tool
definitions, memory files, MCP tool schemas, and skill/agent descriptions —
commonly **20-30k tokens**. Of that, the parts *you* control:

| Source | Typical size | Measured references |
|---|---|---|
| CLAUDE.md memory files | 500–4,000+ tokens | one documented trim: 3,847 → 312 tokens (−91.9%) with no quality loss |
| MCP servers | ~10–20k tokens per server (classic full-schema loading); heavy setups recover 50–70k with deferred tool search | community measurements; Claude Code now defers MCP schemas by default, but per-server overhead remains |
| Skills/agents/plugins | 30–100 tokens per description; bodies load on demand | official skills design ("progressive disclosure") |

## 2. The ranked token sinks and the plugin's answer to each

Ordered by how much they typically cost in real sessions:

| # | Sink | Mechanism | Token Saver's answer |
|---|---|---|---|
| 1 | **Exploration in the main context** — reading whole files, walking directories, running searches whose raw output lands in permanent context | every byte compounds (§1.1) | `scout`/`digest` **Haiku subagents**: exploration happens in a disposable context at 1/5 the token price; only a compact answer returns. Guard denies `cat`-dumps and unbounded greps with a corrective pointer to Grep-with-limit / Read-with-range. |
| 2 | **Verbose verification output** — full test suite logs, build output, linters | thousands of lines of passing-test noise for a handful of relevant lines | `checker` agent (returns failures only); guard nudges bare `pytest`/`npm test` toward quiet flags; playbook teaches redirect-to-file + grep. |
| 3 | **Output habits** — code echoed into chat, whole-file rewrites, narration | 5× pricing (§1.2) | Primer + playbook: Edit-over-Write, `file:line` citations instead of re-printing, terse summaries. |
| 4 | **Stale context dragged across tasks** — one long session for many unrelated tasks; auto-compact firing mid-task | every turn re-pays the whole history; compaction itself is a paid summarization pass and invalidates the cache | `handoff` skill: ~300-token state file + `/clear` beats a multi-thousand-token compact. SessionStart hook auto-points the next session at the handoff. Statusline makes context size visible so users act at boundaries. |
| 5 | **Session-start overhead** (§1.3) | paid in *every* session | `trim` skill: classify every CLAUDE.md line (KEEP / MOVE-to-skill / MOVE-to-scoped-rule / DELETE), report MCP server count. |
| 6 | **Web content** — raw pages average ~38k tokens; extracted content ~2-3k (−94%) | HTML boilerplate | Playbook: WebFetch with narrow prompts, never fetch the same URL twice. |
| 7 | **Retry loops** — failed `Edit` (stale `old_string`) → re-read → retry | each loop re-pays reads at input prices and emissions at output prices | Audit flags failed-edit counts; playbook: read exact target lines before editing. |
| 8 | **Repeated reads** of files already in context | pure duplication | Audit flags ×3+ reads; primer forbids re-reading after edits. |
| 9 | **Cache breaks** — model/MCP changes mid-session, long idle gaps | full-price re-write of the entire prefix (up to 2× for 1h tier) | Audit counts mid-session cache-creation spikes and explains the causes. |

## 3. Why these specific mechanisms

### 3.1 Why deny instead of auto-rewrite (the exit-code trap)

An obvious "better" design is to silently rewrite wasteful commands — e.g.
turn `npm test` into `npm test 2>&1 | grep -E 'FAIL|ERROR' | head -100`.
Even official documentation shows this pattern. We rejected it after analysis:

- **It corrupts exit codes.** `cmd | grep` returns *grep's* status; a fully
  passing suite greps to nothing and exits 1, so the model sees "failure" on
  success. Debugging that costs far more than the tokens saved.
- **It hides information the model may genuinely need** (the model can't know
  the output was filtered — it never consented to the rewrite).
- A **deny with a reason** keeps the model in the loop: it reads the reason,
  picks the efficient variant *itself*, and semantics stay intact. Recovery
  is one cheap turn (~50 tokens) versus a possible multi-thousand-token dump.

The guard also fails **open** (any script error allows the command) and has a
per-command escape hatch (`# token-ok`), because a safety mechanism that
blocks legitimate work costs more trust — and more tokens in workarounds —
than it saves.

### 3.2 Why Haiku subagents are the single biggest lever

Subagent context is **disposable**: the agent can read 50k tokens of files
and return 300; the 50k is never billed again. Two multipliers stack:

1. **Context isolation** — intermediate reads never enter the permanent
   window (saving both the one-time cost and the compounding 10% cache reads
   on every later turn).
2. **Model arbitrage** — Haiku 4.5 is $1/$5 vs Sonnet $3/$15 vs Opus $5/$25.
   Mechanical search/summarize/verify does not need frontier reasoning.

Rule of thumb encoded in the playbook: delegate when intermediate reading
will exceed ~3× the size of the needed answer. The agents' descriptions say
"use PROACTIVELY," which Claude Code honors when choosing to delegate. Each
agent has hard output limits (bullets, line caps, max quoted code) because a
subagent that returns a full file defeats the purpose.

### 3.3 Why the primer is ~200 tokens and always-on, while the playbook is on-demand

Always-on context must clear a high bar (§1.3). The primer carries only the
rules that pay for themselves within one prevented mistake (search-then-read,
delegate, Edit-over-Write, quiet tests) plus a pointer to the full playbook
skill. The playbook (~900 tokens) loads only for multi-step tasks — the
progressive-disclosure pattern skills were designed for.

### 3.4 Why measurement is a feature, not an afterthought

Every efficiency claim in this repo is checkable against **your** transcript,
because Claude Code writes complete session logs
(`~/.claude/projects/<project>/<session>.jsonl`) including the API `usage`
object per request. The audit engine:

- **De-duplicates usage by `requestId`** — the transcript writes one line per
  content block, each repeating the same usage object; naive summation
  overcounts several-fold.
- Prices **cache-aware** (reads 0.1×, 5m writes 1.25×, 1h writes 2×, output
  5×) with per-model tables and an env override for new models.
- Separates **main-window** growth (what pollutes your context) from
  **sidechain** (subagent) spend (what costs money but evaporates).
- Detects the §2 waste patterns mechanically (whole-file reads, ×3 re-reads,
  wasteful bash, failed-edit retries, cache-creation spikes, oversized
  results) and emits prioritized recommendations.

During development, the engine was validated against this repository's own
build session and correctly reconstructed request counts, cache read/write
volumes, per-tool context footprints, and produced an actionable
recommendation list.

### 3.5 The output watcher: teaching at the moment of failure

Static rules can't foresee every source of flooding (a chatty MCP tool, an
unexpected command). The PostToolUse watcher waits for the *evidence* — a
result over ~25k tokens — and injects a one-time strategy correction. It is
capped at 2 firings per session because the note itself costs tokens; a
teaching mechanism that nags is a token sink with good intentions.

## 4. What we deliberately did NOT build

- **Silent command rewriting** — §3.1.
- **A UserPromptSubmit hook** — it would fire on *every* prompt, charging
  tokens continuously for guidance that a once-per-session primer delivers.
- **Tool-result truncation** — hooks cannot modify a result after the fact;
  anything pretending to do this from outside the harness (wrappers,
  proxies) risks corrupting what the model believes it saw.
- **Aggressive auto-compaction** — compaction is itself a paid model call and
  loses detail nondeterministically; the handoff skill achieves the goal
  deterministically for ~300 tokens.
- **Blocking `git diff` / project-specific commands** — output size is
  unknowable in general; false positives erode trust. The guard's rule set is
  deliberately high-precision over high-recall; the watcher catches the rest.

## 5. Expected savings, honestly stated

Savings depend on workflow mix. Combining the measured public numbers with
the mechanisms above:

| Workflow | Dominant waste | Realistic reduction in context growth |
|---|---|---|
| Exploration-heavy (debugging unfamiliar code) | sinks 1, 2, 8 | 50–70% |
| Long feature sessions | sinks 3, 4, 9 | 30–50% |
| Short surgical edits | little waste to remove | 5–15% |
| Any project with a bloated CLAUDE.md / many MCP servers | sink 5 | up to ~90% of *startup* overhead, every session |

Reference points from published measurements: CLAUDE.md trims of ~92%; web
extraction −94% vs raw HTML; model routing worth up to ~75% on delegated
work; MCP schema deferral recovering 50–70k tokens on heavy setups; quiet
reporters and log filtering reducing verification output by 80–99%.
Run `/token-saver:audit` on your own sessions — the report computes *your*
avoidable-token estimate rather than promising a universal number.

## 6. Sources

Official documentation:

- [Manage costs effectively — Claude Code Docs](https://code.claude.com/docs/en/costs)
- [Hooks reference — Claude Code Docs](https://code.claude.com/docs/en/hooks)
- [Plugins reference — Claude Code Docs](https://code.claude.com/docs/en/plugins-reference)
- [Plugin marketplaces — Claude Code Docs](https://code.claude.com/docs/en/plugin-marketplaces)
- [Subagents — Claude Code Docs](https://code.claude.com/docs/en/sub-agents)
- [Prompt caching — Claude Platform Docs](https://platform.claude.com/docs/en/build-with-claude/prompt-caching)
- [Pricing — Claude Platform Docs](https://platform.claude.com/docs/en/about-claude/pricing)

Community measurements referenced in §1–2 and §5:

- [12 Ways to Cut Token Consumption in Claude Code — Firecrawl](https://www.firecrawl.dev/blog/claude-code-token-efficiency)
- [Claude Code Token Optimization: 19 Changes to Cut Costs](https://buildtolaunch.substack.com/p/claude-code-token-optimization)
- [How to Reduce Claude Code Token Usage: 8 Proven Methods](https://www.agensi.io/learn/how-to-reduce-claude-code-token-usage)
- [Prompt Caching in Claude Code — MindStudio](https://www.mindstudio.ai/blog/prompt-caching-claude-code-save-tokens)
- [Claude API Pricing 2026 breakdowns](https://www.cloudzero.com/blog/claude-api-pricing/) ([calculator](https://invertedstone.com/calculators/claude-pricing))

All schema details (hooks I/O, plugin/marketplace manifests, agent
frontmatter) were verified against the official docs pages above at build
time; the audit engine's transcript format was verified against real session
transcripts.
