# Token Saver

**Maximum output quality at minimum token cost — a Claude Code plugin.**

Token Saver attacks every major token sink in a Claude Code session with a
deterministic mechanism — not just advice. It blocks context-flooding
commands *before* they execute, delegates expensive exploration to disposable
Haiku agents, audits your real transcripts to show exactly where tokens went,
and replaces expensive compaction with cheap session handoffs. Quality is
never traded away — only waste is.

> The full research behind the design (where every token goes, with measured
> numbers and sources) is in [docs/RESEARCH.md](docs/RESEARCH.md).

## Install

```
/plugin marketplace add vaishshukla420-pixel/token-saver
/plugin install token-saver@token-saver
```

Requirements: Claude Code ≥ 2.x, `python3` on PATH (all scripts are pure
stdlib — no dependencies to install).

## What you get

| Component | Kind | What it does |
|---|---|---|
| **Bash guard** | PreToolUse hook | Denies context-flooding commands (`cat` file dumps, unbounded `grep -r`, `git log -p`, bare `pytest`/`npm test`, `find /`, `tree`, `npm ls`) with a corrective reason the model acts on immediately. Escape hatch: append `# token-ok`. |
| **Session primer** | SessionStart hook | Injects ~200 tokens of efficiency policy once per session — the highest-leverage tokens in the plugin. Also points new sessions at a handoff file if one exists. |
| **Output watcher** | PostToolUse hook | If a tool result >~25k tokens lands in context, injects a one-time corrective note (max 2× per session) so the model changes strategy. Also watches total context size: when it crosses ~110k tokens, it automatically instructs the model to write a handoff and recommend `/clear` at the next task boundary. |
| **`scout` agent** | Haiku subagent | Codebase exploration/search in a disposable context. Returns `file:line` references, never file dumps. |
| **`digest` agent** | Haiku subagent | Distills big files, logs, diffs, and data files into a compact brief. |
| **`checker` agent** | Haiku subagent | Runs tests/builds/linters, returns pass/fail + failures only — verbose output never touches your context. |
| **`/token-saver:audit`** | Skill | Parses your real session transcript: per-model usage, cache-aware cost estimate, heaviest context consumers, waste flags, prioritized recommendations. |
| **`/token-saver:token-discipline`** | Skill | The full efficiency playbook, loaded on demand (progressive disclosure — costs nothing until used). |
| **`/token-saver:handoff`** | Skill | Writes a ~300-token state file so you can `/clear` and resume without re-exploration or auto-compact. |
| **`/token-saver:memory`** | Skill | Automated, token-budgeted project memory: durable facts are captured as one-liners in `.claude/memory/` topic files as Claude learns them; a tiny auto-injected index gives every future session instant recall without loading the files. |
| **`/token-saver:trim`** | Skill | Audits and slims CLAUDE.md / rules / MCP overhead — the tokens you pay in *every* session. |
| **`/token-saver:guard`** | Skill | Switch guard mode: `strict` (default) / `warn` / `off` / `status`. |
| **Statusline** | Optional script | Live `model \| ctx 113k/200k (57%) \| $1.23` meter. Run `/statusline` and point it at `statusline/token_statusline.py`. |

## How it saves tokens (the 30-second version)

1. **Tokens compound.** Everything that enters context is re-sent with every
   subsequent request (cache reads still cost 10%), and large contexts also
   degrade answer quality. The guard and the delegate agents keep bulk data
   out of the permanent context entirely.
2. **Output costs 5× input.** The primer and playbook enforce Edit-over-Write,
   no code echoing, and terse summaries.
3. **Subagent context is free after it returns.** A scout can burn 50k tokens
   searching and hand back 300 — on Haiku, at 1/5 the input price and 1/5 the
   output price of Sonnet.
4. **The cheapest fix is visibility.** The audit and statusline show you where
   tokens actually go, so the habit loop closes.

Typical results depend on your workflow: sessions dominated by exploration,
logs, and test output see the largest wins (often well over half of context
growth eliminated); short, surgical sessions see less. The audit tells you
your real number — run it after a normal day's session.

## Project memory: remember everything, load almost nothing

Memory has a token paradox: always-loaded memory costs tokens in every
session, but *no* memory costs 10-50k tokens of re-exploration per session.
Token Saver resolves it with three layers:

1. **Always-on (tiny):** your trimmed CLAUDE.md plus an auto-injected index
   of `.claude/memory/` — one line per topic file (~20 tokens each), added by
   the session hook.
2. **On-demand (the actual memory):** `.claude/memory/architecture.md`,
   `commands.md`, `gotchas.md`, `decisions.md` — one-line facts with hard
   budgets (≤50 lines/file). Claude reads a topic file only when the task
   touches that topic.
3. **Task state:** `.claude/HANDOFF.md` for resuming work after `/clear`.

Capture is automatic: the session primer instructs Claude to record durable,
non-obvious facts *at the moment it learns them*, and the handoff/context-full
flows sweep anything missed. Commit `.claude/memory/` to git and your whole
team's Claude shares the same project knowledge.

## Usage

Nothing to learn for the basics — the hooks and primer work automatically.
The model will also start delegating to `scout`/`digest`/`checker` on its own
(their descriptions mark them for proactive use). Explicitly useful:

```
/token-saver:audit          # where did this session's tokens go?
/token-saver:handoff        # save state, then /clear guilt-free
/token-saver:trim           # slim your CLAUDE.md and startup overhead
/token-saver:guard warn     # loosen the guard (or: strict / off / status)
```

You can also run the auditor standalone, outside Claude Code:

```
python3 skills/audit/scripts/audit.py --list
python3 skills/audit/scripts/audit.py --session 1 --json
```

## Configuration

Project `.claude/token-saver.json` overrides global `~/.claude/token-saver.json`:

```json
{
  "guard": "strict",             // strict | warn | off
  "primer": true,                // SessionStart policy injection
  "output_watch": true,          // PostToolUse oversized-result notes
  "context_nudge": true,         // auto handoff-and-/clear advice when context fills
  "context_nudge_tokens": 110000, // threshold for the nudge
  "memory_index": true           // auto-inject the project-memory recall index
}
```

- Env `TOKEN_SAVER_GUARD=strict|warn|off` overrides both files.
- Per-command bypass: append `# token-ok` to any Bash command.
- Audit pricing overrides: `TOKEN_SAVER_PRICING_JSON='{"model-substring": [in, out]}'`.

## What the plugin itself costs (honesty section)

A token-efficiency plugin must be cheap to carry:

| Item | When paid | Approx. cost |
|---|---|---|
| Session primer | once per session | ~250 tokens |
| Skill + agent descriptions | once per session | ~300 tokens |
| Project-memory recall index | once per session, only if memory exists | ~20 tokens per topic file |
| Output-watcher / context-nudge notes | max 3× per session, only on evidence of waste | ~60 tokens each |
| Guard denials | only when a wasteful command was attempted | ~50 tokens, replacing a result that would have cost thousands |

Total steady-state overhead: **~600 tokens per session**, typically repaid
by the first prevented `cat` of a large file.

## FAQ

**Does blocking commands break anything?** The guard only denies commands
whose *output* would flood context, and every denial tells the model the
efficient equivalent — it recovers in one turn. Semantics are never silently
rewritten (see RESEARCH.md for why auto-rewriting is a trap). `# token-ok`
bypasses any single command; `/token-saver:guard warn` or `off` disables it.

**Will quality drop?** No — that's the design constraint. The techniques
here remove *redundant* context (whole files where 40 lines were needed,
passing-test logs, re-reads), which measurably *improves* attention quality
in long sessions. Verification is delegated, not skipped.

**I'm on a subscription plan — why care?** Plans meter usage. Less waste =
more real work per session/week limit, longer sessions before compaction,
and better answers from a cleaner context.

**Windows?** The hook scripts invoke `python3`. Native Windows usually ships
`python` instead — use WSL, or alias `python3`. The skills and agents work
everywhere.

## License

MIT — see [LICENSE](LICENSE).
