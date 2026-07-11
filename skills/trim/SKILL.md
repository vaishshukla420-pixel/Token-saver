---
name: trim
description: Audit and slim the project's always-loaded session-start context — CLAUDE.md memory files, rules, and MCP overhead. Use when asked to trim/optimize CLAUDE.md, reduce startup context, or when an audit shows heavy session-start overhead.
---

# Trim Session-Start Overhead

Everything loaded at session start (CLAUDE.md files, rules, MCP schemas,
skill descriptions) is paid on EVERY request of EVERY session, forever.
Community benchmarks show typical CLAUDE.md files trim by ~90% with no
quality loss (one documented case: 3,847 → 312 tokens). Target: CLAUDE.md
under ~500 tokens / 60 lines.

## Procedure

1. **Measure.** For each of `CLAUDE.md`, `CLAUDE.local.md`, `.claude/rules/*`,
   and `~/.claude/CLAUDE.md`: `wc -c` (tokens ≈ chars/4). Count MCP servers in
   `.mcp.json` and settings. Report the numbers before changing anything.

2. **Classify every line of CLAUDE.md:**
   - **KEEP** — things Claude cannot infer and needs on most tasks: build/test
     commands, hard constraints ("never touch X"), non-obvious architecture
     facts, style rules that differ from the codebase's visible conventions.
   - **MOVE → skill** — workflow instructions used only sometimes (release
     process, PR conventions, migration steps). Skills load on demand;
     CLAUDE.md is always-on.
   - **MOVE → .claude/rules/ with `paths:` frontmatter** — rules relevant only
     to part of the tree (e.g. frontend styling rules scoped to `src/ui/**`).
   - **DELETE** — anything Claude infers from the code itself (language,
     framework, obvious directory layout), aspirational prose, stale info,
     politeness, repeated defaults ("write clean code").

3. **Propose, then apply.** Show the user the before/after token counts and
   the classified lines (KEEP/MOVE/DELETE) BEFORE writing anything. Never
   silently delete user instructions — they may encode hard-won lessons; ask
   about any line whose purpose is unclear. Create the target skill/rule
   files for every MOVE in the same change.

4. **MCP check.** List configured MCP servers; ask which are actually used in
   this project and suggest disabling the rest (each server's tool listing
   costs context in every session; the user can re-enable any time with
   `/mcp`).

5. **Verify.** Re-measure and report the savings: tokens saved × sessions per
   week is the real number the user cares about.
