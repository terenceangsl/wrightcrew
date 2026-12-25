# Card <ID>: <one-line title>

- **Maker:** <role/model> · **date:** <clock read> · **parent:** <spec or plan item>
- **Goal it serves:** <the goal-list line this advances>

## What and why
<2-5 lines: the change and the reason. Link the finding, spec or ruling.>

## Size (the author's starting numbers, a proposal: tune from lane reports)
One deliverable in one file family, about 150 changed lines, at most 3 probes. Split a bigger card by layer: data rows, then code that reads them, then wiring; each part has its own acceptance test.

## Write set (the ONLY files the builder may change)
- `<path>`: <what changes>
- `<path of the builder's own tests>`: optional, under other names than the acceptance test
- `<the suite's list of known failures>`: remove this card's own line, nothing else
- generated: `<built or generated files>` (rebuilt by the suite, never hand-edited)

## Decisions
- Taken: <decision> (by <who>, <provisional?>)
- Needs user: <item>, or "none"

## Behaviour contract
- Flag: `<flag or setting name>`, default **OFF** (or: why not)
- Flag OFF: behaviour is byte-identical to before (how this is proven: <digest / parity probe>)
- Flag ON: <what changes>

## Acceptance test (written by the planner, before the build)
The planner writes it, tries it on a throwaway solution in a copy (deleted afterwards), and commits it before the card is queued. The same commit adds the test's name to the suite's **list of known failures** (the allowlist), marked with the card id, so N == M still holds while cards wait. A suite with no such list keeps one text file with those names. The commit subject is `test for <ID>: ...`, never `[<ID>] ...`. Commit while no builder lane is running in the same working tree. It is **not** in the builder's write set: the builder runs it red, then green, and never edits it.

- Test: `<path and command>`, written by <planner>, committed in <commit>, listed as `<the line>`. Keep it outside `guarded_paths`.
- Shown RED on the current code: <command> → <the FAIL line>
- Passed by a throwaway trial solution (so the card can be met): <command> → <the ok line>
- Failed by a broken solution (so the test can catch one): <what was broken> → <the FAIL line>
- After the build the checker confirms it did not change: `git diff <that commit>..HEAD -- <path>` is empty. In the card's own commits the list of known failures loses this card's line and changes nothing else.
- A dropped or parked card: the planner removes its test and its line. A re-issued card (`<ID>_r2`): the planner re-marks the line, and updates the `[<PREV-ID>]` line in the following card's prompt (example: `grep -F "[A]"` becomes `grep -F "[A_r2]"`).
- If no test can be written, say why here; the card is then checked by hand against named cases.
- A card with neither a test nor that reason is not released.

## Edits this card licenses
<Every existing assert, count or snapshot the change necessarily moves. Name each one with its old and new value. If none: "none".>

## Exit criteria (each satisfiable and visible to the named instrument)
1. <instrument / command> shows <measured pair, e.g. AFTER == BEFORE + 1>
2. Acceptance test assert <name>: RED on the old code, GREEN on the new (3 standalone runs)
3. Mutations M1..Mn: each turns <assert> RED for <reason>
4. Suite gate: the suite's own line `N failing; allowlist = M`, N == M, with the same failing NAMES as the baseline (L-51), except this card's acceptance test: it goes green and its line leaves the list, so N and M both drop by one. Optional accepted-red ledger (proposed 2026-11-10, not yet measured): one line per red (test, failing part, reason, owner card, expiry at most 7 days); print green / accepted / new; gate = 0 new reds
5. Lint and hygiene: <command> = <value>

## Risks and order
- Interacts with <other cards>; must run after <ID> (precondition: `git log` shows a landing commit `[<ID>]`, not a CARD-CONFLICT one)
