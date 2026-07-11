---
name: token-discipline
description: Token-efficiency playbook — load at the start of any multi-step coding task, refactor, debugging session, codebase exploration, or long-running work to minimize context growth while keeping full output quality. Also load when the user mentions tokens, cost, context window, or efficiency.
---

# Token Discipline

Every token that enters this conversation is re-sent with EVERY subsequent
request (cached reads still cost 10% of full price, and context past ~40% of
the window measurably degrades attention quality). Output tokens cost 5x
input. The cheapest token is the one that never enters context. Quality is
never traded away — only waste is.

## 1. Retrieval: search, then read ranges

- **Grep before Read.** Locate with Grep (`head_limit`,
  `output_mode=files_with_matches`, `-C 3` for context) and then Read only
  the matching range with `offset`/`limit`. A 2,000-line file read whole is
  ~20k tokens; the 40 lines you needed are ~400.
- Never read a file >200 lines in full unless you are about to edit
  throughout it.
- Never re-read a file you just edited — the edit result already confirmed it.
- Read a file at most once; if you need it again, you already have it above.

## 2. Delegation: keep exploration out of this context

Subagent contexts are DISPOSABLE — they can burn 50k tokens reading and
return a 300-token answer, and the 50k evaporates. This conversation's
context is PERMANENT until compaction. Therefore:

- Exploration/search across more than ~2 files → `scout` agent.
- Any file >300 lines, any log, any large diff/JSON → `digest` agent with a
  specific question.
- Test suites, builds, linters → `checker` agent (returns failures only).
- Rule of thumb: delegate when intermediate reading will exceed ~3x the size
  of the answer you need back.
- Give delegates ONE precise question each; batch independent delegations in
  a single message so they run in parallel.

## 3. Output: the 5x-priced tokens

- **Edit, don't Write**, for existing files — a Write re-emits the whole file
  at output prices; an Edit emits only the changed lines.
- Never echo file contents, diffs, or unchanged code into chat. Cite
  `file:line` instead — it's clickable.
- Summaries: lead with the outcome, cut process narration. Don't restate what
  the diff already shows.
- Don't regenerate content that already exists in context — reference it.

## 4. Verification: signal, not logs

- Quiet flags always: `pytest -q -x`, `--reporter=dot`, `--silent`,
  `go test ./... 2>&1 | tail -20`.
- Big command output → redirect to a file, grep it:
  `cmd > /tmp/out.txt 2>&1; echo "exit=$?"` then grep for FAIL/ERROR.
- Run the ONE failing test while iterating, the full suite once at the end
  (via `checker`).

## 5. Web and external data

- WebFetch with a narrow prompt extracts what you need (~2-3k tokens);
  raw HTML pages average ~38k tokens. Never fetch the same URL twice —
  the answer is already above.
- Paste-in data: reference paths, don't inline file contents into prompts.

## 6. Session hygiene (advise the user when relevant)

- At a natural task boundary with a full context: suggest
  `/token-saver:handoff` then `/clear` — a 300-token handoff file beats a
  multi-thousand-token auto-compact and total cache invalidation.
- Repeated failed attempts polluting context: suggest `/rewind` to a
  checkpoint instead of pushing forward through the debris.
- If the user asks where their tokens went: run `/token-saver:audit`.

## 7. Anti-patterns (never do these)

- `cat file` to see a file; unbounded `grep -r`/`rg`; `find /`;
  `git log -p` with no bound; bare `pytest`/`npm test`; `tree` with no `-L`.
- Reading node_modules, lockfiles, build artifacts, or generated code.
- Writing a whole new version of a file to change three lines.
- Apologizing/explaining at length after an error — fix it; brevity recovers
  the cost.
