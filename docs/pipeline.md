# The pipeline

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> checked: check
    checked --> draft: must-fixes
    checked --> queued: release
    queued --> running: driver
    queued --> draft: its test passes before the work, or cannot run
    running --> landed: clean end, and for a builder a commit for the card
    running --> stopped: CARD-CONFLICT, 0 files changed
    running --> failed: lane error, timeout, dirty tree or a red test
    landed --> reviewed: review says CLEAN
    state "hold: paused by the mentor (from any state but running), or a refill card waiting for its acceptance test" as hold
    state "parked: set aside for the user" as parked
```

`checked` in the diagram is a bookmark, not a gate: the driver never reads it, and `set-state X checked` needs no proof. The proof of a check is the check report (`templates/check_report.md`). The driver's only gate is on `queued`: a builder item needs a named maker and a different named checker (L-12).

All state lives in **one file**, `.wrightcrew/run/queue.json`, and it is changed only through `wrightcrew/driver.py`
(`add`, `set-state`, `status`). Nobody renames files to signal state. (L-16: renaming a running item would have crashed the driver.)

## 0. Use the full set
One card needs only the config and `templates/review_prompt.md` (`docs/start.md`). For the whole way of working, copy `wrightcrew/`, `templates/`, `tools/`, `scripts/`, `tests/` and the whole `docs/` folder into your project. Copy `templates/AGENTS.md` to `AGENTS.md` in your project root and fill in its `<<like this>>` parts (the kit's own root `AGENTS.md` carries Wrightcrew's release rules; leave it behind). Start `docs/STATE.md` and `docs/goals.md` from the templates, and create an empty `docs/adr/` folder.
Before you trust a change to the driver, run `python tests/smoke_test.py` (15 to 20 minutes on a Windows PC) and `python tests/test_run_lane.py`.

## 1. Make (planner)
- For a card with rules in it, first fill in `templates/plan_check.md`: the problem and its root before any solution.
- Write the card (`templates/card.md`): what, why, write set, and decisions taken (or "needs user").
- Write the acceptance test, outside the builder's write set: it fails now, passes with a throwaway solution and fails with a broken one. Commit it before the card is queued, together with its name on the list of known failures, marked with the card id (commit subject `test for <ID>: ...`); the builder runs the test, never edits it, and removes only its own line.
- Write the builder prompt (`templates/builder_prompt.md`), with every anchor re-measured.
- A card re-issued as `<ID>_r2` lands as `[<ID>_r2]`. Update the `[<PREV-ID>]` line in the following card's prompt, or that card stops. Example: `grep -F "[A]"` becomes `grep -F "[A_r2]"`.
- Add it as `draft`:
  ```
  driver.py add <ID> builder <prompt.md> --state draft --maker small-model --test "python tests/<test file>" --test-files tests/<test file>
  ```

## 2. Check (a fresh session, never the maker)
- Produce `templates/check_report.md`, with a verdict per item. It names the checker, who did not build the work.
- **RELEASE**: `driver.py set-state <ID> queued --checker large-model`.
- **MUST-FIXES**: they go back to the *maker*, who applies them, then a re-check of the changed lines.
- **HOLD**: the item stays `draft` or goes to `hold`, with a note.

## 3. Build (the driver plus a local lane)
- The driver takes the first `queued` item in `order`, writes a launch file (the task line first, plus a shell-safety
  block), and runs the runner with the role's tool set and a timeout.
- **Preconditions** for builder items: the guarded paths are clean, the builder-failure streak is below the limit, and no other builder card holds
  unproven work (section 4b). With `review_after_builder` on, `run` refuses to start without `roles.review` or without the file that
  `review_template` names; it reads that file once, at the start.
- **The card's test** (`--test`) is run by the driver itself, never by the maker, and without a shell. Before the lane it must fail; if it passes,
  cannot start or runs longer than `test_timeout_s` (default 600), the card goes back to `draft` and no lane starts. After the lane it must pass.
  Its output is in `test_<ID>.log` beside the queue file. Every exit code but 0 counts as a failure, a typing error in the test too: the last line
  of the first run stands in `driver.log`, so look once that it fails for the reason you expect. Best is a command that runs the older tests too:
  then a card that breaks an earlier one fails as well. Leave out the tests of cards that still wait, because those are red. A card without
  `--test` lands on its commit alone, with the note `no test named`.
- **The maker must not change the test.** With `--test-files` you name what the driver watches: the test, its helpers and its settings, as files or
  whole folders, for example `--test-files tests package.json`. A file that the command itself names must be among them (or in `guarded_paths`, if
  the maker must change it), and all must be there before you add the card, so write the test first. If one of them changes during the lane, the
  card fails. In a named folder a new file is a change too: keep the list of known failures outside it, and add no test there yourself while a lane
  runs. If one changed after `add` but before the lane (another card did it, or an earlier try), the card goes to `draft`: read the change, then
  name the files again. For a test inside the code itself, such as a doctest, use `--test-files none`: the card then keeps the note `no test files
  protected`.
- **What the driver cannot see:**
  - a changed helper or setting that you did not name, also the file that says what the command runs (`package.json`, `Makefile`, `pytest.ini`);
  - a new file that git ignores;
  - code left uncommitted outside the guarded paths;
  - an answer written only to please the test;
  - a weaker test that was committed and then put back on disk: the driver watches the files, not the commits;
  - what the agent changes outside the project, for example a program on your PATH: it runs with your rights (`docs/permissions.md`).

  The review prompt asks about all but the last.
- To add or correct a card's test later: `driver.py set-state <ID> queued --test "<command>" --test-files <files>`.
- **Outcome** is decided from the commits made during the lane (`<HEAD at start>..HEAD`) whose subject **starts with** `[ID]`:

  | lane result | state |
  |---|---|
  | a `[ID] CARD-CONFLICT...` commit, guarded paths untouched | `stopped` |
  | a `[ID] CARD-CONFLICT...` commit, but the lane changed guarded paths | `failed` (the card said stop with 0 files) |
  | at least one `[ID]` commit, guarded paths clean, and exit 0 (with a test: any exit code) | `landed` (all its commit hashes recorded; an exit code other than 0 is in the note) |
  | the same, but the card's test fails, or one of its files was changed | `failed`: `claim not proven, ...` or `the card's own test was changed during the work: ...`. The commit stays in the history and holds the next builder card (section 4b) |
  | the same, but the passing test left files in the guarded paths, or a STOP ended it | `failed`, although the work may be good: the note says what to do. A STOP here does not count toward the builder fail streak |
  | no `[ID]` commit, non-zero exit of a card without a test, dirty guarded paths, a driver error, or ended by STOP / deadline / backstop | `failed`, with the reason in `note`. A STOP or deadline end does not count toward the builder fail streak; a backstop timeout does. A review ended by STOP, `USER_BACK` or the deadline goes back to `queued` and uses up no attempt, unless it broke the read-only rule |
  | review/docs lane that changed guarded paths (compared with the state just before the lane) | `failed`: READ-ONLY VIOLATION; builders pause (streak set to 99) and the parent card is annotated `review findings: ...` |
  | review lane with no report file, with another first line than `CLEAN` or `FINDINGS`, or with an exit code other than 0 | it runs once more; if that gives no verdict either, the parent card holds (section 4b) with the note `review findings not readable: ...` |

- An item never stays `running` after an error. A driver that crashed mid-lane is reconciled at the next start: a dead lane → `failed`;
  a live lane PID → the driver refuses to start until you deal with that PID. `driver.py recover` does the same by hand.

## 4. Review (per landing, automatic)
- If `review_after_builder` is on, every `landed` item gets a **review item** queued at the front: a read-only
  checker lane that looks at that card's commits (`templates/review_prompt.md`). Give `roles.review` its own `model` or `runner` in the config, so
  that the checker is not the maker's model; if both are the same, the driver says so once at the start.
- The review covers the card's **whole commit range** (code plus record commits). A report whose first line is `CLEAN` marks
  the card `reviewed`; `FINDINGS (n)` leaves it `landed` with a note pointing at the report, and it holds the next builder card (section 4b).
- After a retry the range starts at the first try's start, and the review gets a new id (`<ID>-REV2`). Only the newest review decides.
- The review of a fix card (`--fixes`) starts at the earliest start of the cards it repairs, and its prompt names them, their cards and why they
  hold. So a held card is never settled on code that no review had in its range.
- Turning a finding into a fix card is done **by hand** (mentor or planner, then a checker), with `--fixes <ID>`. Fixing within the hour beats an
  end-of-week audit of 20 stacked landings. (L-19)

## 4b. The hold: nothing is built on unproven work
A builder card that left something in the history is **unproven** until its proof is there: a `CLEAN` review when reviews are on, `landed` when
they are off. While one is unproven, no other builder card starts; review and docs lanes go on. What counts as "left something": an `[ID]` commit,
or any committed change in the guarded paths since the card's first try, also without its id and also after a crash. Without guarded paths, any new
commit counts. A `CARD-CONFLICT` that changed nothing does not hold.

`driver.py status` names the card, the reason and the commands. Go in this order: read the card's note; then the review report, or
`git show <commit>`; then choose. Leave the driver running: unless a second stop is there too (see the end of this list), it goes on within seconds.
- **The test is red, or the fault is small: a fix card.** `driver.py add <NEW-ID> builder <prompt.md> --fixes <ID> ...`. It must name every held
  card. When it is proven itself, the driver runs the test of each card it names; if that passes, with its files unchanged, the card is settled
  ("fixed by <NEW-ID>"). A named card without a test is settled by the fix alone.
- **The try broke off halfway: try it again.** `driver.py set-state <ID> queued`. The held card itself may start, unless another card holds too. If
  its own test passes already, a new try cannot start, and `status` does not offer it. After a stop nobody knows that yet: run the test first.
- **The work is useless: take it back** with `git revert`, then `settle`. **The work is right: `settle`** alone. `driver.py settle <ID> --why
  "<what you saw>"` means that you answer for it. The reason stays with the card and in `status --all`. This is the only way by hand: no other
  state and no `reset-streak` ends a hold, and `set-state <ID> reviewed` is refused before it.
- **Its review waits or runs: wait.** `CLEAN` ends the hold. `settle` is refused until then; to decide without the review, stop the driver, set the
  review to `parked`, settle, and start the driver again.

**Two failures in a row are a separate stop:** `driver.py reset-streak` ends it. **So is a dirty tree:** `settle` does not end it. `status` names
the files. A file that a card's own test left (the driver runs that test after the lane, after a failed lane, in `recover` and before a fix settles
the card) is named with its card: add it to `.gitignore`, or restore it if git tracks it, and let the test clean up. The driver sees a cleaned
tree at the next change of the queue, or after 30 minutes at most, and at once after a restart.

Every lane carries the environment variable `WRIGHTCREW_LANE`. Under it `settle`, `reset-streak` and `set-state ... reviewed` are refused, so an
agent cannot answer for its own work by an honest mistake. It is no lock: an agent that wants to can remove the variable or edit the queue file.

Cards from the queue file of an older driver do not hold.

## 5. Refill (when the queue is empty)
- With `"refill_prompt": "templates/refill_prompt.md"` in the config, the driver runs that planner refill lane **once per idle period**, and only while fewer than
  `max_open_drafts` (default 6) drafts are open. It registers new cards as **`hold`**,
  priority-ordered by the project's plan, and obeys the park rule and the never-overwrite rule.
- A refill card stays held until a planner has committed its acceptance test (the refill lane makes no commits); then the planner
  sets it to `draft` for a checker. Held cards do not count toward `max_open_drafts`,
  so they can pile up. One rule: a refill writes no new card while two held ones wait.
- Drafts still need a checker before they are `queued`. `refill_autoqueue` in `wrightcrew.config.json` queues every refill item
  still in `draft`, unchecked, and the driver does not look for a test: a refill card registered as `draft` would run without one.
  The default is false. (L-12)

## 6. Pauses and stops
- After `max_builder_fail_streak` failed builder lanes in a row, builder items are skipped (the log names them as BLOCKED) until
  `driver.py reset-streak`. Docs and review lanes keep running. A hold (section 4b) is a pause of its own, and `reset-streak` does not end it.
- A STOP file, `USER_BACK` or the deadline also **ends the running lane** (its process tree, by PID), unless
  `stop_kills_running_lane` is false. Sleeps check for them every 10 s. The driver removes the file that `driver.py stop` wrote when it ends; a stop file made by anyone else stays and refuses the next start.

### Recovering after a lane is ended mid-edit
STOP, `USER_BACK`, the deadline or a timeout can kill a builder lane mid-edit. Before the next run:
1. `git status`: if the guarded paths are dirty, inspect the changes, then restore from the card's backup first (it holds every write-set file, the list of known failures too). `git checkout -- <paths>` alone can leave the card's line removed from that list.
2. If `.git/index.lock` exists and no git process is running, delete it.
3. `driver.py status`: the item is `failed`, with the reason in its note. Re-queue it (`set-state <ID> queued`) once the tree is clean. If its commit is already in, the driver refuses: run its test by hand, then `settle <ID> --why "<what you saw>"`; no review comes by itself.

**One driver per repo** is enforced by the `driver.pid` lock: the pid is written atomically, and only its owner deletes it. An empty, unparsable or dead `driver.pid` counts as LOCKED and `run` aborts. If no driver is alive, `driver.py recover` is the only way to clear it. (L-26)

## 6b. Lane hygiene (L-40, L-42)
- **Log format.** Run `pi` with `--mode json` and a closed stdin. The log then shows progress while the lane runs, keeps partial work
  after a timeout, and says why a run ended (`stopReason`, `agent_settled`). Measured on one model: a run cut at 25 s kept 354,378 B in
  JSON mode and 0 B in text mode (`pi_mode_test_20261020.md`, findings file item 6).
- **Never read a lane log whole.** `python tools/lane_summary.py <lane.log>` prints event counts, whether the run settled, the last
  stopReason, tool calls by name, errors and the tail of the final text. Exit code 0 = settled, 2 = not settled, 1 = unreadable file.
- **Cap each lane.** Set `lane_timeout_s` well below the 14400 s default for a local lane (the author's cap is 90 min = 5400 s). One lane looped
  424 turns over 2.5 h (findings file item 8).
- **Fix cycles.** The driver does not count them: the cap of 3 per card is the builder's in-lane rule (`AGENTS.md` §4), with no "it is a new failure" exception; across lanes only `max_builder_fail_streak` applies.
- **Lanes do not edit the orchestrator's files.** The lessons file, state file and queue belong to the orchestrator (L-42); a lane proposes a lesson in its handoff entry. Listing them in `guarded_paths` makes a docs or review lane that touches them fail (READ-ONLY VIOLATION), but does not stop a builder lane, and an uncommitted orchestrator edit there blocks all builder lanes until it is committed. Keep them outside the builder's clone, or check every builder diff for them.

## 6c. Long runs and old records
What a long run does to the session that leads it: [resilience.md](resilience.md). When records may leave: [lifetimes.md](lifetimes.md).

## 7. Park rule
A card family (same id stem) with **2 CARD-CONFLICT stops** in a row is `parked` for the user, not re-issued. (L-11)

## 8. Priorities
Keep the refill's priority list tied to the project's **actual goal** (for example, the v1 scope list). When it was
missing, the refill drifted to low-value items. (L-20)
