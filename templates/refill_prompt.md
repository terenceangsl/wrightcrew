TASK (planner role, docs only, refill): the queue is empty. Write the next builder cards and prompts as `hold`, then STOP.

1. Read:
   - `python wrightcrew/driver.py status`;
   - the last 40 lines of `.wrightcrew/run/driver.log`;
   - `git log --oneline -30`;
   - the goal list `docs/goals.md` (start it from `templates/goals.md`).
   Never read the handoff log whole.
2. **First:** with two held cards waiting (`hold`, `maker=refill` in the status output), write no new card and stop.
   Otherwise, for each `stopped` or `failed` item: read its lane log tail and stop entry. If a card flaw caused it, write a corrected card
   (`<ID>_r2`). **Park rule:** if a family has 2 stops, do not re-issue it; `set-state <ID> parked` with the reason.
3. Pick the next 2 cards **in goal-list order**. Skip anything that landed, that already has a card waiting (`draft` or `hold`), or that needs a user taste call.
4. Write each card (`templates/card.md`) and builder prompt (`templates/builder_prompt.md`):
   - re-measure every anchor on the current disk;
   - self-verify by re-opening every file:line you cite;
   - you make no commits, so you commit no acceptance test: write `Test: waiting for the planner` in the card.
5. **Never overwrite:** `ls` every path before writing; on a collision, use a new name.
6. Register each one as **held**:
   `python wrightcrew/driver.py add <ID> builder <prompt path> --state hold --maker refill`
   It stays held until a planner has committed its acceptance test (`templates/card.md`). Do not use `--state draft`: the driver does not look for a test, and with `refill_autoqueue` on it queues every refill draft.
7. Write a 5-line summary to `.wrightcrew/run/refill_<MMDD_HHMM>.md`. No product code, no commits.
