---
name: handoff
description: Save a compact session-state handoff to .claude/HANDOFF.md so the user can /clear and resume in a fresh session without re-exploration. Use when the user says handoff, save state, wrap up, park this, or when context is nearly full at a task boundary.
---

# Session Handoff

A fresh session re-explores everything it doesn't know — often 10-50k tokens
of reads that THIS session already paid for. A ~300-token handoff file
transfers that knowledge for almost nothing, and beats auto-compact (which
costs a summarization pass and invalidates the prompt cache mid-task).

## Procedure

1. First, move any DURABLE facts learned this session (gotchas, decisions +
   why, working commands) into `.claude/memory/` per the token-saver:memory
   skill — the handoff holds only *task state*, memory holds *project
   knowledge*. Don't duplicate between them.
2. Write `.claude/HANDOFF.md` (create the directory if needed) using the
   template below. Be ruthless: facts the next session cannot cheaply
   rediscover, nothing else. Target under 60 lines.
3. Confirm to the user: handoff saved — you can `/clear` (or start a new
   session) and I'll pick up from the handoff. The token-saver session hook
   automatically tells the next session to read it.
4. In a fresh session where `.claude/HANDOFF.md` exists: read it FIRST,
   verify only what it flags as unverified, and delete or update the file
   once its contents are absorbed or stale.

## Template

```markdown
# Handoff — <task title> (<date>)

## Goal
<one or two lines: what the user ultimately wants>

## State
- DONE: <what is complete and verified, with file:line refs>
- IN PROGRESS: <exactly where work stopped, mid-step detail>
- NOT STARTED: <remaining steps in order>

## Key knowledge (expensive to rediscover)
- <architecture facts, e.g. "auth flows through src/mw/auth.ts:41 verifyJwt">
- <decisions made and WHY, e.g. "chose X over Y because Z">
- <gotchas hit, e.g. "tests need DATABASE_URL set; fixture in tests/conftest.py">

## Commands
- build/test/run commands that were confirmed to work, verbatim

## Next action
<the single concrete step the next session should take first>
```

Keep every line load-bearing. No narrative, no history of attempts (except
gotchas that would be re-hit), no code blocks longer than 3 lines.
