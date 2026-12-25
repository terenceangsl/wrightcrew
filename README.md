# Wrightcrew

**A small kit for running a crew of AI agents on one project: strong models mentor and check, cheaper models build, and the crew keeps a memory it can search.**

Wrightcrew comes out of a real software project built since September 2026 by a mixed crew: large, mid-size and small paid models, and local LLMs. Every rule in it comes from something that actually broke there.

**Where it stands.** The driver, the example runner, the lane-log summariser, and the memory part (look-up, ledger and gate) are tested without a model (see Status). The driver has not yet driven a real model lane in this packaged form, so point it at a throwaway repo first.

**The kit on one picture.**

```mermaid
flowchart TD
    U["User: taste calls and the final say"]
    M["Mentor: decides what changes and what must stay true"]
    P["Planner: problem first, then a small card and a test that fails"]
    C1["Checker, fresh session: checks the card"]
    B["Builder, a cheaper model: builds from the card"]
    C2["Checker, fresh session: reviews what landed"]
    MEM[("Crew memory: ledger, searchable records, gate")]
    U --> M --> P --> C1 --> B --> C2
    C1 -->|must-fixes| P
    C2 -->|findings| M
    M <-->|"look up, write down"| MEM
    U -->|"approves memory changes"| MEM
```

## The idea: mentor and student

A *wright* is a maker: a shipwright, a playwright, a wheelwright. Wrightcrew is a crew of makers where **every maker has a checker**.

Most multi-agent kits assume the agents are good. Ours were not. And a session that checks its own work tends to agree with it: a fresh checker found at least one real flaw in every maker-written prompt (L-12), and in one measured run the maker's own tests passed every round while a fresh checker found a real fault in nine of eleven (`docs/retrieval.md`). A small local model built unattended for a week and got things wrong in every way a weak model can: unsatisfiable cards, stale restores, hung lanes, approval prompts that stalled overnight. Instead of a smarter agent, we built a stricter crew around it:

1. **The mentor judges, the student builds.** A strong model decides what changes, where, and what must stay true. A cheaper model carries it out from a small, exact card.
2. **The maker never checks itself.** A builder card is queued only with a named maker and a different named checker.
3. **A student does not remember. The crew does.** A lesson counts only when it is written where the next session reads it: the lessons file, the card, the searchable records.
4. **Failing safely counts as success.** A model that cannot meet a card stops cleanly (CARD-CONFLICT) with nothing changed.
5. **No server, no database.** One JSON file plus git is the whole state; a `[CARD-ID]` in a commit subject is the status update. Standard-library Python only.
6. **Honest about permissions.** Agents never start their own loops or widen their own access; the user does, and reverts.

In the origin project's first unattended week (October 2026) a local model ran 250 lane starts over 7 calendar days, 19 to 69 a day; about 30% were refill/docs lanes (L-22, L-34). Before the lane driver, the scheduled orchestrator did about 1 hour of model work in 7.5 hours (L-02). Most mistakes were stopped by a checker before a lane ran; some slipped through and were found by review afterwards (L-19). The project kept running unattended lanes after that week, for example about 60 lanes in 36 hours in November (L-46).

**Four habits you can use without any of the code:** write the problem before the solution (`templates/plan_check.md`); have the planner write the test before the build, and do not let the builder edit it; let another session prove the result; give every record a lifetime (`docs/lifetimes.md`).

## What's in the box

| Part | Where | State |
|---|---|---|
| Role charter: who plans, builds, checks, reads, and what each role never does | `docs/roles.md`, `templates/AGENTS.md` | released |
| Pipeline: maker → checker → queue → build → review → landed or stopped | `docs/pipeline.md` | released |
| Driver: runs queued lanes one at a time with no paid model in the loop | `wrightcrew/driver.py` | released, tested, not yet run on a real model |
| Templates: cards, builder prompts, check reports, handoff entries, refill | `templates/` | released |
| Lessons: each incident and the rule it produced | `docs/lessons.md` | L-01..L-72 |
| Guidance: training a local model with lessons, a recipe, gates and a scorecard | `docs/guidance.md` | released |
| Memory, look-up side: records with a source, exact `get`, ranked `find`, `check`, `test` | `wrightcrew/recall/`, `docs/retrieval.md`, `examples/recall/` | v0.6.0 |
| Memory, ledger: asks, rulings and user decisions as sealed lines; an inbox of the user's own messages that proves a yes | `wrightcrew/ledger/`, `docs/ledger.md`, `examples/ledger/` | v0.6.0 |
| Memory, gate: a new note, a removal or new search phrases wait in a queue until the user has said yes to exactly that list | `wrightcrew/gate/`, `docs/gate.md`, `examples/gate/` | v0.6.0 |

These three make up the memory part: look-up, ledger and gate. It has been run on its examples and tests only. It does not yet check that every stored decision was carried out (`docs/retrieval.md` section 14).

**Not in the kit yet** (see `docs/retrieval.md` section 12):
- a stored index (records are rebuilt each run), typed links between records, a test case per lesson;
- a check that every decision has an outcome (section 14);
- unattended memory changes.

The origin project's session start page and its memory-usage counter are not ported either; `docs/memory-hook.md` describes the start page.

## Memory: finding what the crew already knows

Agents kept redoing work because they could not find what was already decided. The answer here is deliberately light: no vector database, no embedding model, nothing to install.

- Records are plain text lines with an id, a kind, a date and a source file. They are rebuilt from the sources on every run; there is no index to keep in step.
- `get <id>` is an exact look-up. `find "<3 to 6 words>"` is a ranked keyword search; when it has no full hit it asks the caller for short rewordings.
- Up to three stored "also called" phrases per record help a search land. They can be written by the smallest model.
- `--public` returns only records safe to quote in a public file. `check` scans for private terms.

```
python -m wrightcrew.recall.cli --config "examples/recall/crew/config.json" find "checker is never the maker" --public
```

How it was measured, where it failed, and what is still missing: `docs/retrieval.md`.

What was asked and decided has its own home, the ledger: one sealed line per ask, ruling and user decision. Work closes only with evidence that exists, and a decision counts as the user's yes only when it quotes a message that the user typed after the question; one message proves one decision. A two-minute walk-through, and what this does not prove: `docs/ledger.md`.

Writing into memory has a gate. An agent proposes a note, a removal or new search phrases; `summary` prints the list for you; `apply` writes only when the ledger holds your yes for exactly that list. A removed note is moved, never deleted, and a run that was cut short is finished by the same command while your yes still holds. The commands, the proof rule and what the gate does not protect against: `docs/gate.md`.

## The crew

| Role | Usually played by | Does | Never does |
|---|---|---|---|
| **User** | you | taste calls, final say, one-line vetoes | (nothing is off-limits) |
| **Mentor / orchestrator** | a large model (interactive) | routes work, makes or approves decisions, runs the maker/checker loop | builds product code; checks its own deliverables |
| **Planner** | a mid-size or large model, or a local docs lane | writes specs, cards, builder prompts and each card's acceptance test | writes product code |
| **Builder** | a local LLM lane, or a small paid model | the ONLY writer of product code; backup → edit → verify → commit | adds features with no card; relitigates locked decisions |
| **Checker** | a *fresh* session of a reviewer model | read-only verification of a maker's prompt or landing | edits what it checks; checks its own work |
| **Auditor** | a *fresh* session of a reviewer model | read-only review of landed code → findings register | builds |
| **Reader** | a small model | cheap bulk reading → numbers-only summaries | judges or decides |

More roles (art director, storyteller, UX reviewer) and the model routing that worked: `docs/roles.md`.

## What improved since October 2026

| When | What changed |
|---|---|
| 19 Oct 2026 | First version: role charter, maker/checker pipeline, lane driver, templates, lessons. Checked and fixed three times the same day (v0.2, v0.3, v0.3.1). |
| 21 Oct (v0.3.2, v0.3.3) | Driver safety: a reused process id no longer counts as a live driver; the queue lock's stale breaker puts a live lock back instead of deleting it. |
| 8 Nov (v0.4.0) | `docs/guidance.md` (training a local model with lessons, a recipe, gates and a scorecard); a lane-log summariser; lane hygiene rules; versioning rules; lessons L-35 to L-53. |
| 11 Nov (v0.5.0) | The no-model demo; `tools/release_check.py` and a CI workflow (first run 29 Nov); the driver tells `failed` from `stopped` correctly; the example runner starts on Windows; smoke tests 25 to 41; lessons L-54 to L-56. |
| 9 Dec (v0.6.0) | Memory: `docs/retrieval.md`, the look-up package `wrightcrew/recall/`, stored "also called" phrases, the ledger and the gate; a CI fix (first green run on all five jobs); lessons L-57 to L-65. |

The direction over these weeks: from "keep a weak builder safe" (October) to "teach it" (guidance, November) to "let the whole crew find what it already knows" (memory, late November).

## Try it first (no model, about 15 seconds)

From the folder that holds this kit (needs Python 3.9+ and git), run:

```
python examples/demo.py "my wrightcrew demo"
```

It builds a throwaway repo in that new folder, queues one card, and starts the real driver with a fake agent. You watch `DEMO-1` go `queued` → `running` → `landed`, a review card do the same, and then `DEMO-1` become `reviewed`. No model runs, nothing is installed, and the folder is yours to read and delete.

## Quick start

Requires Python 3.9+ and git. Run every command from **your project's root**. If your project is not a git repository yet, run `git init` and make a first commit.

1. Copy `wrightcrew/`, `templates/`, `tools/`, `scripts/`, `tests/` and the whole `docs/` folder into your project. Copy `templates/AGENTS.md` to `AGENTS.md` in your project root and fill in its `<<like this>>` parts (the kit's own root `AGENTS.md` carries Wrightcrew's release rules; leave it behind). Start `docs/STATE.md` and `docs/goals.md` from the templates, and create an empty `docs/adr/` folder.
2. Copy `wrightcrew.config.example.json` to `wrightcrew.config.json`. Set `guarded_paths` (your product code), the `runner` command (start from `tools/run_lane.example.py`), `health_url` (an address your model server answers when it is up; the driver waits while it is down and never starts a lane against a dead server), and `deadline`. Add `.wrightcrew/` and `wrightcrew.config.json` to your `.gitignore`.
3. For a card with rules in it, first fill in `templates/plan_check.md`. Write the card (`templates/card.md`), its acceptance test and the builder prompt (`templates/builder_prompt.md`); keep them in plain files, for example under `cards/` and `prompts/`, with the filled plan check next to its card. Get each one checked by a fresh session: a new chat or agent session that did not write it, given the files and `templates/check_report.md`.
4. Queue a checked prompt. A builder card needs a named maker AND a different named checker:
   ```
   python wrightcrew/driver.py add FIX-S02 builder prompts/fix_s02.md --state queued --maker small-model --checker large-model
   ```
5. **Isolate the lanes.** Builder lanes get read/edit/write/bash. Run them in a separate clone or under a low-privilege account with no secrets (`docs/permissions.md` §A), not in your real working repo.
6. Start the driver yourself, in your own terminal (never an agent):
   ```
   python wrightcrew/driver.py run
   ```
7. Watch it with `driver.py status`; end it with `driver.py stop`. After a crash: `driver.py recover`. After a builder failure streak: `driver.py reset-streak`. With `review_after_builder` on, every landing also gets a review lane (`docs/pipeline.md` section 4). Before trusting any change to the driver, run `python tests/smoke_test.py` and `python tests/test_run_lane.py`.

The local model server can be any that exposes an OpenAI-style endpoint (llama.cpp's server, Ollama, LM Studio and vLLM are examples, not a tested list). The example runner and config are written for the [`pi`](https://pi.dev) agent's command line; change the `runner` command for another agent. Details, the driver lock and draft cards: `docs/pipeline.md` and `docs/permissions.md`.

## Read next

- `docs/lessons.md`: every incident and the rule it produced. **Read this before your first unattended run.**
- `docs/pipeline.md`: the lifecycle of a piece of work and the queue states.
- `docs/roles.md`: each role's charter in detail.
- [docs/resilience.md](docs/resilience.md): keeping the lead session right in a long run; patterns, mostly still being tried.
- [docs/lifetimes.md](docs/lifetimes.md): when records may leave, and who says yes.
- `docs/permissions.md`: an unattended run without stalls and without a blanket bypass.
- `docs/budget.md`: pacing paid models.
- `docs/guidance.md`: training a local model with guidance.
- `docs/retrieval.md`: the memory design, its measurements and its limits.
- `docs/ledger.md`: the ledger, the seal, the proof of the user's yes, and how to feed the inbox.
- `docs/gate.md`: the gate for memory changes, its commands and its limits.
- `docs/memory-hook.md`: the origin project's session hooks: the start page, and saving every user message.
- `CHANGELOG.md`: what changed in each version, and who checked it.

## Status

v0.6.0 (lessons up to L-65), 2026-12-09, is the newest release: the driver, the templates, the demo and the memory part (look-up, ledger and gate). Unreleased since then: one CI fix, one inbox fix, diagrams in the docs, two write-ups of what the memory part missed in the origin project, and the plan check, test-first, lifetime and long-run pages (CHANGELOG).

- **New in v0.6.0:** the memory look-up package `wrightcrew/recall/` with two synthetic example profiles, `docs/retrieval.md`, the ledger package `wrightcrew/ledger/` with an example and `docs/ledger.md`, the gate package `wrightcrew/gate/` with an example and `docs/gate.md`, `docs/memory-hook.md`, lessons L-57 and later, and a CI fix. No behaviour change to `wrightcrew/driver.py` (one comment line).
- **Checked.** v0.4.0 was checked by fresh sessions of a large reviewer model on 2026-11-01, 2026-11-07 and 2026-11-08; v0.5.0 was checked by a fresh session of a mid-size reviewer model on 2026-11-11, PASS WITH FIXES (CHANGELOG). The parts of v0.6.0 were checked by fresh sessions of a large reviewer model from 2026-11-29 to 2026-12-08 (the gate in five rounds; the last found 0 Critical, 1 Important, 6 Minor); the fixes for that last round were read by the lead and not checked again by a fresh session (CHANGELOG).
- **Tested.** `tests/smoke_test.py`: 42 cases; `tests/test_run_lane.py`: 7 cases; `tests/test_lane_summary.py`: 5 cases; `tests/test_recall.py`: 49 cases; `tests/test_ledger.py`: 78 cases; `tests/test_gate.py`: 98 cases. No model is needed. `python tools/release_check.py` re-measures these numbers, the version and the lesson range; GitHub Actions runs the tests on Windows and Linux, Python 3.9 and 3.13.
- **Not yet run for real.** The driver has not driven a real model lane in this generic form. The kit has not yet been used on a second project.
- **Known gap, found 2026-12-13.** The memory answers questions; it does not check that every decision was carried out. When the origin project first made a full list of promised work, 148 older items that were in the records were not on it, and no tool had reported that. About three quarters were already built; the others were partly built or not built. The numbers and the planned check: `docs/retrieval.md` section 14.
- **Limits.** The `--checker` guard is free text, so lanes are isolated by OS means (`docs/permissions.md`). Review findings become fix cards by hand. The ledger cannot know who is typing: an agent that writes to the inbox can forge a yes (`docs/ledger.md` section 5), and with it open the memory gate. The gate guards against mistakes, not against a hand that can write its folders or build its own config: a process that can write to the notes folder goes around it, and the gate does not judge whether a note is true (`docs/gate.md` section 7). The ledger and the gate have not been run on a real project's data in this form, and their tests have not run on Linux yet. The start page and the usage counter are not ported.

**Planned next:** resume a lane's agent session when retrying a stopped card (L-22).

**What v1.0 needs** (it is a decision, not the number after v0.9): the driver has run real model lanes from this kit; memory is whole; someone other than the author has followed the quick start from a fresh clone; the origin project runs on the kit instead of its own copies. Each needs its evidence named in the CHANGELOG. None of the four is met today: memory is in the kit, but not yet checked as a release.

Full version history and check records: `CHANGELOG.md`.

## License

MIT, see LICENSE.
