# Wrightcrew

**Keep AI agents honest over days of work: proof for each job, a record of what you asked, and memory that waits for your yes.**

Wrightcrew is a kit for agents that work for days: finished work is checked by a script, asks and decisions are kept, and what is known can be found again. A strong model is the mentor: it writes small, exact jobs and judges the results. A cheap or local model is the student: it builds, and what it gets wrong is written down as a lesson for its next run. Only text files, git and Python's standard library: no server, no database, nothing to install. It is young: so far only small trials, with Claude models and with a local one ([Status](#status)).

## See it work (about 15 seconds, no model)

You need Python 3.9 or newer and git. On Linux and macOS write `python3` for `python`, in the config too.

```
git clone https://github.com/terenceangsl/wrightcrew.git
cd "wrightcrew"
python "examples/demo.py"
```

Two stand-in agents get one job each. The first does it. The second does not, and commits "all tests pass":

```text
DEMO-1     builder  -> reviewed
DEMO-2     builder  -> failed   claim not proven, the card's test fails: ...
```

The demo writes into its own folder, `wrightcrew-demo`. Delete it when done.

## What is in the kit

| Problem | What the kit gives you | Kind | Read |
|---|---|---|---|
| "Done" that is not done | A driver that runs the card's test before and after, adds a second reader and drafts a fix card | code | `wrightcrew/driver.py`, `docs/pipeline.md` |
| A request or decision gets lost, or an agent claims your yes | A ledger and an inbox of your messages: your yes needs a quote from one; a hook saves them | code | `wrightcrew/ledger/`, `docs/ledger.md`, `docs/memory-hook.md` |
| Nobody finds what was already known | A search over your records | code | `wrightcrew/recall/`, `docs/retrieval.md` |
| Agents change their own memory | A memory gate: each change waits for your yes | code | `wrightcrew/gate/`, `docs/gate.md` |
| The same mistake again | 74 lessons, each with its incident; written recipes for a small model | guide | `docs/lessons.md`, `docs/guidance.md` |
| The rule book only grows, or rules disagree | How a lesson becomes a check or leaves, and how to shorten without losing a protection | guide | `docs/rulebook.md`, `templates/rule_trial.md` |
| A night run stops, runs dry or costs too much | A time limit per job, no further building after one unproven job or two failures in a row, recovery after a crash, an optional planner run that drafts new cards when the queue is empty (held for review); permission and pacing advice, a health check script | code, template, guide | `tools/run_lane.example.py`, `docs/pipeline.md` (after a crash, the refill), `templates/refill_prompt.md`, `docs/permissions.md`, `docs/budget.md`, `scripts/checks.example.sh` |
| Logs and old records pile up | A log summary tool; record lifetimes | code, guide | `tools/lane_summary.py`, `docs/lifetimes.md` |
| One session leads many agents | Ideas, not code (below) | guide | `docs/resilience.md` |
| Starting from zero | Templates for cards, prompts, checks and rules; roles | template, guide | `templates/`, `docs/roles.md` |

The search and the ledger on the invented examples (the second after the setup in `docs/ledger.md`):

```text
> python -m wrightcrew.recall.cli --config "examples/recall/crew/config.json" find "when do releases ship"
RUL-5 | ruling | 2026-02-02 | rulings.md:9 | match 2/2 | Releases ship on any weekday, ...
> python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" decide V-0001 --by user --answer yes --text "x"
REFUSED: --by user needs the user's own words: ...
```

## What happens to a job

1. You, or a strong model, write a **card**: a small job and a test that fails today.
2. The **driver** runs your agent on the cards in turn and waits until you stop it.
3. It runs the test itself: it must fail before the work and pass after, its files unchanged.
4. A second run, best with another model, reviews the change.

| State | What it tells you |
|---|---|
| `landed` | the agent committed under the card's id, left no half-done files, did not touch the files of the test, and the test passes; if its program ended with an error, the note says so |
| `reviewed` | the same, and the second run found nothing important; small remarks stand in its report, in `.wrightcrew/run/reviews/` |
| `failed` | not done; the reason stands beside it. A false claim leaves its commit, and no other card starts on top of it: `status` names the ways out |
| `stopped` | the agent said that the card cannot be met, and changed nothing |

None of this proves that your test asks the right question: an answer written only to please the test passes too. That is why the strong side writes the card and the test. A card without a test still runs, but then only its commit is checked, and `status --all` says `no test named`.

## Use it on your project: start with one card

The kit stays in its own folder; two files go into your project. Work in a clone that holds no secrets (`docs/permissions.md`).

1. Copy `wrightcrew.config.example.json` to your project as `wrightcrew.config.json`, and `templates/review_prompt.md` to `templates/`. Add `.wrightcrew/`, `wrightcrew.config.json` and whatever your tests leave behind (Python: `__pycache__/`) to `.gitignore`: leftover files in your code folder fail a card.
2. Edit the config:
   - `guarded_paths`: your code, without the tests.
   - `runner`: the full path of the kit's `tools/run_lane.example.py`, as `"C:/wrightcrew/tools/run_lane.example.py"`, `/` even on Windows; after the `--`, your agent's command line, which gets the job on standard input. The example is for [`pi`](https://pi.dev).
   - `health_url`: your model server, or delete the line.
   - `model` and `roles.review.model`: set both before your first card, or delete the second to use one for both.
3. Write a test and the job, say `prompts/fix-1.md`, and commit them:

   > Add `shout(name)` to `src/greet.py`: the greeting in capitals with "!" at the end. The test is `tests/test_fix1.py`.

4. Queue the card and start the driver in your own terminal, never through an agent:

In your project's folder, with the kit's path for `<kit>`:

```
python "<kit>/wrightcrew/driver.py" add FIX-1 builder "prompts/fix-1.md" --state queued --maker small-model --checker large-model --test "python tests/test_fix1.py" --test-files "tests/test_fix1.py"
python "<kit>/wrightcrew/driver.py" run
```

`--test-files` names what the agent must not change: the test, its helpers and settings.

In a second terminal, `python "<kit>/wrightcrew/driver.py" status --all` shows each card, the `add` line with a new id queues the next, and `python "<kit>/wrightcrew/driver.py" stop` ends the run (`run` names the stop file to delete first). Between two runs the driver waits a minute (`pause_between_lanes_s`). Two failed cards in a row stop the building even if they left no commit: read their notes, then run `python "<kit>/wrightcrew/driver.py" reset-streak`.

**One failed card that left a commit, or one review with findings, stops all further building until a person acts**, so ten cards queued for the night can end after the first; `status` says why and what to do.

A card that stays `landed` with `review findings: <file>`: read that file; a draft of the fix card lies beside it. Write the fix card as in step 3 under a new id and add it with `--fixes FIX-1`. When it is `reviewed` and the first card's test still passes, the driver settles the first. Did you check the work yourself, or take it back with `git revert`? Then say so:

```
python "<kit>/wrightcrew/driver.py" settle FIX-1 --why "<what you saw>"
```

## What it gave us, in numbers

A *wright* is a maker, and here every maker has a checker. The kit comes from a project with a small local model (`docs/lessons.md`, L-01..L-74):

- **Work.** First unattended week, October 2026: 250 free lane starts by the local model; the paid model's tokens went on plans and checks (L-34).
- **Checking.** A fresh checker found a real flaw in every maker-written prompt (L-12). In one measured task the maker's own tests passed in all eleven rounds, and a fresh checker found a real fault in nine of them (`docs/retrieval.md`).
- **Teaching.** Hand-drawn art screens mostly failed. After a strong model wrote a recipe, 5 of 5 zone screens passed all checks first try (`docs/guidance.md`).

One project, one model family: it shows that this can work, not how often.

## When one session leads many agents

A **lead session** (a hub) is the one you talk to: it hands out work and hears back. In our project:

- **Every finished job wakes it.** The driver hands out and tests cards: a script has no context to fill.
- **Its context fills up and is compacted:** 21 times in three days. Keep state in files, not in the chat.
- **Messages come late:** on the worst day 9 of 74 waited over 10 minutes, the longest 5.6 hours; then the lead stopped waiting inside a turn: that day and the next, 1 of 243, probably for that reason. Results go into files.

In the kit as code: the driver and its queue file. The rest is only described in [docs/resilience.md](docs/resilience.md). Full context is not solved: fewer wake-ups and shorter results help on paper.

## Status

v0.6.0 (lessons L-01..L-74), 2026-12-09, plus Unreleased changes. A 2026-12-26 trial drove two Claude models through a home-made bridge: three cards, one small project. A 2026-12-27 trial drove one local model (35B) as builder and reviewer through three agent programs (pi, omp, Hermes), one run each with the same two tiny cards. All six results were right: three times the change was built and reviewed, and three times the agent saw that the card contradicted its test and changed no code. omp and Hermes each needed their own `runner` line in the config, and each run needed one manual step after `stop`, a fault fixed since ([WCSTOP-1]). Longer work with a local model from this kit is not shown yet. `CHANGELOG.md` has every version.

- **Tested.** `tests/smoke_test.py`: 153 cases; `tests/test_run_lane.py`: 7 cases; `tests/test_lane_summary.py`: 5 cases; `tests/test_recall.py`: 53 cases; `tests/test_ledger.py`: 78 cases; `tests/test_gate.py`: 98 cases. No model is needed; `tools/release_check.py` checks these numbers. CI covers Windows and Linux, Python 3.9 and 3.13.
- **Not done yet.** No second project uses it, and the ledger and the gate have not run on a real project's data in this form. Version 1.0 needs four things with evidence, none fully met: the driver has run real models from this kit (so far only the small trials above); the memory part is whole; someone other than the author has followed this page from a fresh clone; the project it came from runs on the kit instead of its own copies.
- **Limits.** `--maker` and `--checker` are names that you type; the driver only checks that they differ, so keep the agents in a clone or account of their own. The driver starts the test command itself, so code that an agent wrote runs with your rights. An agent that can write to the ledger's inbox can forge your yes (`docs/ledger.md` section 5), and the memory gate stops mistakes, not a process that can write to its folders (`docs/gate.md` section 7).

## License

MIT, see LICENSE.
