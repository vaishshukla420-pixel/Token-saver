---
name: memory
description: Persistent, token-budgeted project memory. Use PROACTIVELY to record durable, non-obvious project facts (gotchas, working commands, architecture insights, decisions and their reasons) the moment they are learned, and to recall or curate memory when the user says remember, forget, what do you know about this project, or update memory.
---

# Project Memory

Memory that is always loaded costs tokens in every session; memory that
doesn't exist costs re-discovery in every session (often 10-50k tokens of
exploration). This system takes the third path: a tiny always-on index
(injected automatically by the token-saver session hook) plus on-demand
topic files that are read only when relevant.

## Layout

`.claude/memory/<topic>.md` — standard topics: `architecture.md`,
`commands.md`, `gotchas.md`, `decisions.md`. Other kebab-case topics are
fine. Create files and the directory on first use.

**The first line of each file must be a one-line summary of its contents** —
the session hook injects those first lines as the recall index, so they are
what future sessions see before deciding to read the file.

## Writing memory (capture)

- Record a fact AT THE MOMENT you learn it, not at session end.
- One line per fact: `- fact — why it matters (YYYY-MM)`.
- Record only facts that are **durable** (true next month), **non-obvious**
  (not inferable from the code in seconds), and **cross-session useful**:
  build/test quirks, environment requirements, decisions with their WHY,
  fragile areas, naming conventions that deviate from appearances.
- Never record: task state (that belongs in the handoff), anything readable
  in two seconds from an obvious file, or secrets/credentials/tokens/PII —
  memory files are plain text and may be committed to git.

## Budgets (hard limits — memory must stay cheaper than rediscovery)

- Each file ≤ 50 lines; whole memory dir ≤ 200 lines total.
- When a file exceeds its budget, compress it in the same edit: merge
  related lines, delete stale facts (verify a fact is stale before deleting),
  keep the most-load-bearing ones.

## Reading memory (recall)

- The session hook injects the index automatically. Read a topic file ONLY
  when the current task touches that topic — never read all memory files
  by default.
- Trust but verify: if a memory fact contradicts what the code says now,
  the code wins — fix the memory line in place.

## Curation (user commands)

- "what do you remember / show memory" → print the index with line counts,
  offer to show a topic.
- "forget X" → remove the matching line(s), confirm what was removed.
- "compact memory" → run the compression pass on every file over budget.

## Sharing

If the team uses Claude Code, commit `.claude/memory/` to git — everyone's
sessions inherit the same knowledge. If memory should stay personal, add
`.claude/memory/` to `.gitignore` instead. Ask the user once which they want
if it isn't already decided.
