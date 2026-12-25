TASK (builder role, <LOCAL lane | paid model>, <attended | unattended until <date>>): implement card <ID> exactly as written below; that card only, then STOP.

# Builder prompt <ID> (card: <path>) · maker <who> · checked by <who>, <date>

## 0. Read first
- `AGENTS.md` §3-§6. The last 3 handoff entries (`tail`, never the whole log).
- Never read <big files> whole.

## 1. Preconditions (if any fails: CARD-CONFLICT, zero product files changed, report why)
- [ ] The guarded paths are clean: `git status --short <paths>` = 0 lines
- [ ] The previous card landed (if ordered): `git log --oneline -30 | grep -F "[<PREV-ID>]" | grep -v CARD-CONFLICT` ≥ 1 line (the planner's `test for <PREV-ID>` commit does not match)
- [ ] Each anchor occurs exactly once (count with `grep -c -F '<anchor text>' <file>`):
  | file | anchor (exact text) | expected count | measured at <commit> line |
  |---|---|---|---|

## 2. Baseline
- Run the suite once **before** the first write; record its summary line and failing set.

## 3. Backup (before the first touch)
- `mkdir -p backups/<id>_<date>/` and copy every write-set file there; record the md5s.

## 4. Edits
After each step, write `<work>/<id>/progress.md` (step done, files touched). A resumed card starts from it, so a budget stop costs one step, not the card.
For each edit: file, anchor (exact), replacement (exact), and how the lander verifies it (count after == 1).
Prefer an anchor-guarded script that refuses non-unique anchors and preserves line endings.

## 5. Proof
- **Acceptance test** `<path and command>`: the planner wrote it. It is not in your write set: never edit it. Run it before your first edit and show it RED; after the edit show it GREEN (3 standalone runs). If a correct change cannot make it pass: CARD-CONFLICT. (A card with no test names the cases to check by hand instead.)
- Tests of your own are optional, under other names, in the write set.
- **Snapshot:** right after GREEN, copy the live write-set files to `<work>/<id>/landed/`, record LANDED_MD5, and prove
  each one differs from its backup.
- **Mutations M1..Mn:** apply each to a COPY, or to live and then restore **only from this card's `landed/`** after re-checking
  LANDED_MD5. Each must turn the named assert RED.
- **Gate:** the suite's own line, N == M, with the same failing set as the baseline, except this card's acceptance test: it goes green, and you remove exactly its own line from the list of known failures, so N and M both drop by one. Change no other line of the list: waiting cards have their lines there.
- Flag-OFF parity: <digest / probe>.

## 6. Commit (only after the gate is green)
- Subject: `[<ID>] <what landed>, ships <ON|OFF>, test <n/n>, gate <N==M>`
- Commit exactly the write set, plus generated files the suite rebuilt, plus the green stamp. Never `git add -A`.

## 7. Stops
- **Unattended: never ask.** If you would ask a question, write `blocked` and the reason in your report and stop. Your own summary is a claim; the checker verifies it (L-47).
- CARD-CONFLICT: restore from the backup, run `git checkout --` on generated files, prove the guarded status = 0 lines,
  then commit only a report entry: `[<ID>] CARD-CONFLICT: <reason>`.
- Max 3 fix cycles. The same FAIL twice = HARD STOP and restore.

## 8. Shell safety
In Git Bash, never put `$` code inside a double-quoted PowerShell string. Always pass `-NonInteractive`.
Use `timeout 600` on anything that can hang. Close every process you start.
Quote every path (the project folder may contain a space) and pass arguments as a list. Never open a file with `start`, `explorer` or `os.startfile` (L-55).
