# AGENTS.md: ground rules for every agent in this repo

> Every agent reads this file first, every session. It holds **rules only**. Each rule's backstory lives in
> `docs/lessons.md` (cite it by id, e.g. L-07). Keep this file short: every session and every lane pays
> for its length in context.
> Fill in the `<<...>>` parts for your project.

## 1. Roles
See `docs/roles.md`. The short form:
- **The builder is the only writer of product code** (`<<src/, ...>>`). Exactly one builder at a time.
- **A maker never checks its own work.** Every prompt, card, fix and landing is verified by a *different, fresh*
  session before it runs or is trusted. (L-12)
- **An auditor is never the builder**, in the same session or on the same work.
- If your dispatch does not name your role and task, **ask before touching files**.

## 2. Startup (bounded)
1. Read this file.
2. Read the state file `<<docs/STATE.md>>`, which must stay small.
3. Read the **last N entries** of the handoff log with `tail -n 40` or an editor line range, never the whole file. (L-01)
4. Read the card or spec named in your dispatch.
5. If your task appears nowhere: write a question entry and stop.

## 3. Single writer
- One agent edits one file at a time. Corrections are new versions or new entries, never overwrites of
  another agent's file. **Before writing, `ls` the path; if it exists and is not yours, choose a new name.** (L-17)
- Never rename, move or delete a queue item the driver may be running. Change state with
  `wrightcrew/driver.py set-state` only. (L-16)

## 4. Build discipline (builder)
1. **Backup → edit → verify → log**, in that order. The backup is taken *before* the first touch and is proven to
   differ from live afterwards. (L-08)
2. **Restore only from your own card's snapshot**, taken after GREEN, fingerprinted (md5), and re-checked before
   every restore. Never restore from an older card's folder or kit. (L-09)
3. **Green gate or no claim.** The gate is the suite's own summary line (`N failing; allowlist = M`, N==M),
   never a grep count, and with the same failing names as the baseline, with one exception: the card's own acceptance test.
   It is on the list of known failures (the allowlist) with the card id; the builder removes exactly that line, so N and M
   both drop by one. No other line of the list changes. (L-10, L-51)
4. **Card-conflict = stop.** If the card cannot be satisfied as written, stop with zero product files changed and
   report why. Do not bend the card. At most 3 fix cycles; the same FAIL twice = hard stop and restore.
5. **New features ship OFF** behind a flag unless the card says otherwise. (L-14)
6. **Every commit subject starts with the card id**: `[FIX-S02] ...`. The driver reads it. One exception: the planner's test
   commit must not look like a landing: `test for FIX-S02: ...` (in this repo `[TEST-FIX-S02] test for FIX-S02`, for rule 9.6).

## 5. Writing cards and prompts (planner)
- **Re-measure every anchor** on the current disk, with line numbers, immediately before handing over. Code moves.
- **Every exit criterion must be satisfiable and visible to the named instrument.** If the change must move an
  existing assert, the card names and licenses that edit. (L-11)
- **No exact counts the work itself changes**; use measured pairs (AFTER == BEFORE + k) with the command that
  measures them.
- **Mutations must turn red for the stated reason**, not vacuously.
- **Unit and live parity:** every timer states its unit and the live caller's tick.
- **Write the acceptance test before the build** (`templates/card.md`). Commit it together with its line on the list of known
  failures, marked with the card id. If you drop or park the card, remove both; if you re-issue it, re-mark the line.

## 6. Common discipline (all roles)
1. **Premise check.** A claim you were handed is a hypothesis until you measure it.
2. **Act → measure → write.** Write "landed", "committed" or "N fails" only after the command that proves it ran.
   A query that returns nothing is reported as "query failed", never as "found none".
3. **Host safety.** Close every process you start, by PID, and report leftovers (expected 0). Never kill by
   image name. Never touch files or processes you did not create. (L-04)
4. **Shell safety.** In Git Bash never put `$` code inside a double-quoted PowerShell string. Always pass
   `-NonInteractive`. Wrap anything that can hang in `timeout`. Quote every path (it may contain a space) and never open a file with `start`, `explorer` or `os.startfile`. (L-18, L-55)
5. **Loop prevention.** Reading the same thing 3 times without writing = write. Stuck 5 turns = log the block and stop.

## 7. Decisions
- **The user's words outrank every recommendation.** Record them verbatim, with their scope.
- Locked decisions live in `<<docs/adr/>>`. Never relitigate one; log evidence and defer. (L-13)
- A mentor decision made under delegation is **provisional**, recorded as such, and vetoable in one line.

## 8. Unattended runs
- The user starts the driver; agents never start their own unattended loops. (L-15)
- Permissions: see `docs/permissions.md`. Use scoped rules or auto mode for the run. **Revert on return.**
- Stop files: `<<.wrightcrew/run/STOP>>` (any agent may create it on a real defect) and `<<.wrightcrew/run/USER_BACK>>`.
- When the user is present and interacting, no lanes run. Their remote check-ins do not count as present;
  only the `USER_BACK` file does. (L-06)
- Paid-model pacing: see `docs/budget.md`. Draft while the usage window is full; launch heavy agents after the reset. (L-31)

## 9. Versioning
These rules apply from v0.4.0 on. Before them, v0.3.2, v0.3.3 and the v0.4 draft reached origin/main untagged, and v0.3.1 is a lightweight tag; none of that is rewritten. The one exception to rule 3: v0.4.0 is built on origin/main (afb1876), which carries that untagged work, and it is the first release to follow these rules. (L-12, L-23)
1. One version is one CHANGELOG entry and one annotated tag on main (v0.4.0 onward), made only after a fresh check passes. Unchecked work is "Unreleased" at the top of the CHANGELOG, never a numbered draft.
2. A release bumps one step. Patch for a fix that cannot wait for the next minor; minor for one whole capability (rule 7). Never stack drafts (no x.y.1 on an unreleased x.y.0). Docs changes ride along in the next release and never get their own number.
3. A release branch starts from the previous release tag, with no unreleased work underneath it.
4. Only checked releases go on main. Drafts live on branches, never on main; delete a draft branch after its merge. Local main equals origin/main after each release.
5. The same commit updates the README status, test counts and lesson range; the checker verifies them against the CHANGELOG.
6. Set `user.name` and the noreply email before the first commit. Every commit subject starts with `[CARD-ID]`, release commits included.
7. Pace. A minor number is for one capability a user can name (for example "memory: look-up, approval gate and ledger"), released when the whole capability is in the kit and checked, not for each part of it. Parts, docs and fixes that can wait stay under "Unreleased" and ride along. Next: v0.6.0 is the whole memory part.
8. v1.0 is a decision, never the next number after v0.9 (after v0.9 comes v0.10). It needs all four, each with its evidence named in the CHANGELOG: (a) the driver has run real model lanes from this kit, not only the fake-agent demo; (b) memory is whole: look-up, approval gate and ledger; (c) someone other than the author has followed the quick start from a fresh clone and it worked; (d) the origin project runs on the kit instead of its own copies.
