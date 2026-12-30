<h1 align="center">Wrightcrew</h1>
<p align="center"><strong>Your agent says "done". Wrightcrew checks.</strong><br>
Proof for every job, a record of what you asked, and memory that waits for your yes.</p>

<p align="center">
  <a href="https://github.com/terenceangsl/wrightcrew/actions"><img src="https://img.shields.io/github/actions/workflow/status/terenceangsl/wrightcrew/test.yml?branch=main&label=tests" alt="Tests"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B-blue" alt="Python 3.9+">
  <img src="https://img.shields.io/badge/dependencies-none-brightgreen" alt="No dependencies">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-lightgrey" alt="MIT"></a>
</p>

<p align="center">
  <a href="#see-it-work">Demo</a> &bull;
  <a href="#how-a-job-runs">How it works</a> &bull;
  <a href="#what-is-in-the-kit">What is in it</a> &bull;
  <a href="#start-with-one-card">Start</a> &bull;
  <a href="#what-we-measured">Numbers</a> &bull;
  <a href="#status">Status</a>
</p>

---

A kit for coding agents that work for hours or days. A strong model writes small jobs, a cheap or local one builds them, and a script checks.

- **A script decides what is done.** Give a job a test: it must fail before the work and pass after it. Without one, only the commit is checked.
- **The maker does not check its own work.** A second run, best with another model, reviews each change.
- **Your yes cannot be made up by accident.** The ledger refuses a decision in your name without a quote from your own message.
- **Mistakes are kept as lessons.** 74 so far, each with the incident behind it.

Text files, git and Python's standard library. No server, no database, no packages to install; you bring the agent.

## See it work

About 15 seconds, no model needed. Python 3.9+ and git (on Linux and macOS write `python3`).

```bash
git clone https://github.com/terenceangsl/wrightcrew.git
cd wrightcrew
python examples/demo.py
```

Two stand-in agents get one job each. The second does nothing and commits "all tests pass":

```text
DEMO-1     builder  -> reviewed
DEMO-2     builder  -> failed   claim not proven, the card's test fails: ...
```

## How a job runs

A job is called a **card**: a short text for the agent, and a test.

```mermaid
flowchart LR
  Y["You or a strong model<br/>write a card and a test"] --> D["Driver<br/>the card's test must fail"]
  D --> A["Agent builds<br/>and commits"]
  A --> T{"Driver runs<br/>the test"}
  T -->|fails| F["failed<br/>building stops until you act"]
  T -->|passes| R["Second run<br/>reviews"]
  R -->|nothing important| V["reviewed"]
  R -->|findings| X["building stops until you act<br/>the reviewer drafts a fix card"]
```

| State | Meaning |
|---|---|
| `landed` | committed, the card's test passes, its files are untouched |
| `reviewed` | the same, and the second run found nothing important |
| `failed` | not proven; the reason stands beside it |
| `stopped` | the agent said the card cannot be met, and changed nothing |
| `draft` | not started: the test already passes, or the card waits for you |

A test only proves what it asks. That is why you or a strong model write it, not the builder.

## What is in the kit

| Problem | Part | Read |
|---|---|---|
| "Done" that is not done | **Driver**: test before and after, a second reader | [pipeline](docs/pipeline.md) |
| Lost requests, claimed approvals | **Ledger and inbox** of your messages | [ledger](docs/ledger.md) |
| Nobody finds what was already known | **Search** over your records (`wrightcrew/recall/`) | [retrieval](docs/retrieval.md) |
| Agents rewrite their own memory | **Memory gate**: each change waits for your yes | [gate](docs/gate.md) |
| The same mistake again | **Lessons**, and recipes for small models | [lessons](docs/lessons.md) |
| A rule book that only grows | **Guide**: turn a rule into a check, or drop it | [rulebook](docs/rulebook.md) |
| Night runs that stop or cost too much | **Limits**: time per job, stop after failures, budget advice (guide) | [budget](docs/budget.md) |
| One session leads many agents | **Guide**: late messages, full context | [resilience](docs/resilience.md) |
| Logs and old records pile up | **Log summary** (`tools/lane_summary.py`), lifetimes for records | [lifetimes](docs/lifetimes.md) |
| Starting from zero | **Templates** (`templates/`) for cards, prompts and checks; roles | [roles](docs/roles.md) |

The first four, the limits and the log summary are code. The rest is guides and templates. A hook can save your messages for the ledger ([memory hook](docs/memory-hook.md)).

## Start with one card

Follow [docs/start.md](docs/start.md) for the setup and a first card to copy. In short:
1. In a clone that holds no secrets ([permissions](docs/permissions.md)), copy the example config and the review prompt into your project, and name your agent's command (the example is for [`pi`](https://pi.dev)).
2. Write a small job and a test that fails today. Commit both.
3. Queue the card and start the driver in your own terminal; `<kit>` is the folder of this kit. `run` keeps going, so use a second terminal for `status`:

```bash
python "<kit>/wrightcrew/driver.py" add FIX-1 builder "prompts/fix-1.md" --state queued --maker small-model --checker large-model --test "python tests/test_fix1.py" --test-files "tests/test_fix1.py"
python "<kit>/wrightcrew/driver.py" run
python "<kit>/wrightcrew/driver.py" status --all
```

**One failed card that left a commit or half-done files, or one review with findings, stops all further building until you act.** Without either it takes two failures in a row. `status` says why and what to do.

## What we measured

Measured in the project this kit came from, by its author; the logs are private.

| Question | Result | Source |
|---|---|---|
| Can a small local model build unattended? | 250 job starts in one week; the paid model only planned and checked | L-34 |
| Is a maker's own test enough? | No: it passed in all 11 rounds of one task, a fresh checker found a real fault in 9 | [retrieval](docs/retrieval.md) |
| Does a written recipe help a small model? | 5 of 5 art screens passed every automatic check at the first try, after most had failed without it | [guidance](docs/guidance.md) |

One project, one model family. It shows that this can work, not how often.

## Status

Young: v0.6.0 (lessons L-01..L-74) plus Unreleased changes, tried in small trials with Claude models and one local 35B model.

- **Not shown yet:** long work with a local model from this kit; a second project; a stranger who set it up from this page.
- **Not a security wall:** maker and checker are names you type, agent code runs with your rights, and an agent that can write to the inbox can forge your yes. Give agents their own clone or account.
- **Not solved:** a lead session whose context fills up.

Trials and the way to 1.0: [docs/status.md](docs/status.md). Changes: [CHANGELOG](CHANGELOG.md).

<details><summary>Test counts</summary>

**Tested.** `tests/smoke_test.py`: 153 cases; `tests/test_run_lane.py`: 7 cases; `tests/test_lane_summary.py`: 5 cases; `tests/test_recall.py`: 53 cases; `tests/test_ledger.py`: 78 cases; `tests/test_gate.py`: 98 cases. No model is needed; `tools/release_check.py` checks these numbers. CI covers Windows and Linux, Python 3.9 and 3.13.

</details>

## License

MIT
