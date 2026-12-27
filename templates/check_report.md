# Check report: <what was checked> · checker <model, fresh session> · <date, clock> · at HEAD <commit>

**Checker:** <name or session id> · **Builder:** <name or session id> · they differ, and the checker built none of this.

I did not make this work and did not edit it. Instruments used: <git / grep / node --check / vm / scratch copies (deleted)>.
Not run: <suite / browser / lanes>, and why.

## Verdicts
| item | verdict | must-fixes |
|---|---|---|
| <ID> | RELEASE / RELEASE AFTER MUST-FIXES / HOLD | <ids> |

## Must-fixes
### <MF-id> (<item>, prompt line <n>)
- **Problem:** <one sentence>
- **Evidence:** <command> → <measured output>
- **Replacement text:** <exact>

## Should-fix (not blocking)
- ...

## Verified OK
- Anchors: <n/n unique on the current disk>
- Exit criteria satisfiable: <how checked>
- Mutations really RED: <how checked>
- Restore paths cannot overwrite newer code: <how checked>
- Order and interference with other queued cards: <how checked>
- Acceptance test, before release: red on the current code <line> · passed by the trial solution <line> · failed by the broken one <line> · on the list of known failures with this card id <line>
- Acceptance test, after landing: run again by the checker now <its last line> · unchanged since the planner's commit <`git diff <commit>..HEAD -- <path>`> · only this card's line left the list <`git log -p` on the list, this card's commits>

## Not verified
- <what, and why>
