# Changelog

## Unreleased
Docs, CI config and the new read-side retrieval package; no behaviour change to `wrightcrew/driver.py` (one comment line). Not yet checked; it rides along in the next release (AGENTS.md section 9 rules 1 and 2).
- **New doc ([DOCS-RAG-1]):** `docs/retrieval.md`: the retrieval design used in the project Wrightcrew was extracted from (records with a source, exact lookup, keyword search, the ranking rule, a gate for memory changes, privacy), with its measurements. Written as a design; its read side arrived with [RECALL-PORT-1] below.
- **Retrieval, read side ([RECALL-PORT-1]):** `wrightcrew/recall/` (record and checks, four config-chosen readers, `get` / `find` / `check` / `test`; standard library only), two synthetic example profiles in `examples/recall/` (crew, triage; each 10 answerable + 5 no-answer questions), `tests/test_recall.py` (36 cases, run by CI), `docs/retrieval.md` sections 12 and 13. The gate for memory changes is not in it.
- **Retrieval doc ([DOCS-RAG-2]):** `docs/retrieval.md` section 7 gains the 2026-11-30 held-out test and the lightweight answer (short rewordings by the asker, stored "also called" phrases written by the smallest model, no embedding model); section 12 lists both as not yet in the kit.
- **Retrieval: stored phrases and the reword line ([RECALL-PORT-2]):** optional phrase file (config key `aka`, inside `root`: up to three "also called" phrases per record, searched like its own words, never shown in the snippet; `--why` says `aka N`); `find` prints one line on stderr asking for five short rewordings when it finds little or nothing; `check` gains AKA-FORMAT / AKA-NOID / AKA-MANY / AKA-LONG / AKA-PRIV and scans the phrase file for private terms; `test` counts reworded rows found only by a phrase; both examples gain an `aka.tsv` and three reworded rows that fail without it; the example phrases written blind by a small model from the record texts only; the shared reader drops a leading UTF-8 BOM; the reword line counts the phrasings really used; `tests/test_recall.py` 36 -> 47 cases, now run by `tools/release_check.py`; `docs/retrieval.md` sections 2, 5, 12 and 13.
- **Lessons:** L-57 tests never touch real data; L-58 never write a private term; L-59 simplify after the second failed round; L-60 authority before freshness; L-61 a redaction with no private store is a deletion; L-62 name a tool in the start rules; L-63 a fixed question set, re-run on real data; L-64 match whole words.
- **README:** What's in the box, Read next and Status name the new doc; lesson range L-01..L-64. `docs/guidance.md`: the memory loop points to it.
- **CI ([CI-FIX-1]):** the Linux Python 3.9 test job runs on `ubuntu-24.04`, because the first run (2026-11-29) found no Python 3.9 for the `ubuntu-latest` image; lesson L-65 pin the image for the oldest supported version; README range L-01..L-65. The run on 665ff95 (2026-11-29) passed all five jobs, Linux 3.9 on `ubuntu-24.04` included ([CI-FIX-1b]).
- **README rewritten ([DOCS-README-1]):** leads with what the kit is (mentor and student, every maker has a checker, a searchable memory), a memory section, a table of what improved since October 2026, a shorter Status that points here for history. The kit's files no longer name the origin project The README's local-model-server section, the upgrade note for the kit's first name, the dashboard item under Planned next and the per-version history were removed from the README (the history is in this file). Files changed: README, this file, `docs/budget.md`, `docs/guidance.md`, `docs/lessons.md`, `docs/roles.md`, one comment line in `wrightcrew/driver.py`.
- **Versioning ([DOCS-VERSION-1]):** `AGENTS.md` section 9 gains rule 7 (a minor number is for one whole, named capability; v0.6.0 is the whole memory part) and rule 8 (the four conditions for v1.0). The README Status names both.

## v0.5.0 (2026-11-11; checked by a fresh Sonnet checker on 2026-11-11, PASS WITH FIXES, fixes in [V0.5-9]; report `Wrightcrew_v05_release_check.md`, a private file not shipped)
From the independent Fable review of v0.4.0 (2026-11-10). Items 1 to 8; the release check was item 9.
- **Driver (I1-I3):** a CARD-CONFLICT after committed product changes is `failed`, not `stopped`; a user stop (rc -2) no longer counts toward the builder fail streak (the backstop timeout is rc -3 and still counts); a read-only violation by a review/docs lane now pauses the builders and annotates the parent card.
- **Runner (B1, I6):** `tools/run_lane.example.py` resolves the agent with `shutil.which`, so `pi.cmd` starts on Windows; a launch failure is written to the lane log and shown as "runner could not start the agent" (rc 127). On POSIX a stop ends the agent too (SIGTERM, then SIGKILL; unverified on Linux/macOS). New `tests/test_run_lane.py`.
- **Quick start (I5):** the example deadline is 2099-12-31; `examples/demo.py` runs a no-model demo, queued to reviewed.
- **Template (I4):** `templates/AGENTS.md` is the user template without Wrightcrew's release section; the README copy list includes `docs/`.
- **Idle visibility (I7, I9):** `status` shows idle minutes and names dirty guarded files and the fix; the driver never cleans a tree (L-30 decided).
- **Lessons:** L-54 automate, don't remind; L-55 quote every path; L-56 dispatcher blocking wait; L-47 and L-51 extended; memory loop in `docs/guidance.md`; usage rule in `docs/budget.md`.
- **Tools and CI (I10):** `tools/release_check.py` (README version, test counts and lesson range against the CHANGELOG, the tests and the tag); `.github/workflows/test.yml` (not yet run).
- **Docs sweep (I8 and the minors):** README claims scoped (builder cards, lessons); `pi` explained and linked; README Checked line covers v0.4.0; L-21 matches the runner; `checked` explained in `docs/pipeline.md`; the launch text quotes the prompt path; the refill template has no placeholder; game words removed from the templates; private sources named once as private.
- **Release-check fixes ([V0.5-9]):** L-51 states the 84-from-119 count with its source and date; a smoke case shows a backstop timeout (rc -3) still counts toward the builder streak.
- **Tests:** smoke 25 -> 41 cases; `tests/test_run_lane.py` (6 cases, one skipped per OS); `tests/test_lane_summary.py` unchanged (5).
- **Not measured:** Linux, macOS, Python 3.9, CI, and a real model lane.

## v0.4.0 (2026-11-08; drafted 2026-10-21, checked by fresh Opus checkers on 2026-11-01, 2026-11-07 and 2026-11-08)
Folds in the ten findings from the origin project's work of 2026-10-19..21 (the author's private findings file; not shipped).
- **Lessons:** L-35..L-44 in `docs/lessons.md`, one per finding; L-45..L-53 added 2026-11-07 from the origin project's local-model work (about 60 lanes in 36 h; figures re-measured against its lane logs, suite logs and code, L-52 and L-47 limited to what the logs show).
- **Versioning:** section 9 of `AGENTS.md` (six rules: one version = one checked, tagged entry; no stacked drafts).
- **New doc:** `docs/guidance.md`: lessons-as-memory, recipe from a strong model, gates, the self-look step for vision models, the scorecard.
- **Docs:** `docs/pipeline.md` §6b lane hygiene (JSON logs, lane cap, fix-cycle cap, lanes never edit the orchestrator's files);
  `docs/roles.md` (art director, maker/checker evidence); `docs/budget.md` (watch both windows, L-43).
- **Tools:** `tools/lane_summary.py` (JSONL lane-log summariser), `templates/lessons_file.md` (lessons-file template).
- **Config:** the example runner now uses `pi -p --mode json` (L-40).
- **Tests:** `tests/test_lane_summary.py` (5 cases).
- Not part of this entry: the v0.3.2 work (V-05, V-06, V-10); it is its own entry below.
- **Checked** (L-23): fresh re-checks of the post-check fixes and the 2026-11-07 additions passed on 2026-11-07 and 2026-11-08; the release-prep diff was checked on 2026-11-08.

## v0.3.3 (2026-10-21)
Three defects found by challenging seven outside reviews against the code.
- **D-1 (important):** the `queue.lock` stale breaker could delete a live lock another waiter had just created. It now claims the stale file by atomic rename, re-reads it, and restores a live lock with `os.link`; any put-back failure (lock already present, or no hard links) logs `LOCK ALARM`, keeps the claimed file and aborts. One window remains (rename to put-back): a third waiter can take the lock there, and it is detected only if the put-back finds `queue.lock` present, so two writers may briefly overlap (round 2: C3-01 any link error, C3-02 stale-claim cleanup and 0.1 s pause).
- **D-2 (docs):** L-30 now says what the driver does: no `[ID]` commit means `failed`; a lane that leaves guarded files dirty blocks all builder lanes until a human cleans up.
- **D-3 (docs):** the README stop note names `stop_kills_running_lane`.
- **Tests:** `tests/smoke_test.py` now has 25 cases (the D-1 case fails on v0.3.2; the C3-01 link-error case fails on 2c01ac6; a no-re-check mutant turns D-1 RED).

## v0.3.2 (2026-10-21)
Driver lock owner checks and `set-state --maker` (re-check findings V-05, V-06, V-10).
- **V-05:** a live pid in `driver.pid` counts as a driver only if its command line contains `driver.py` (case-insensitive); a reused pid is stale.
- **V-06:** `recover` reads `driver.pid` once and deletes it only if the value is unchanged after reconcile.
- **V-10:** `set-state --maker`.
- **README:** new "Runs on a local model server" section (any OpenAI-style endpoint; the author runs Strata); v0.3.2 status.
- **Tests:** `tests/smoke_test.py` now has 23 cases (4 new; 3 fail on v0.3.1, 1 kills an always-False `driver_alive` mutant).
- **Checked** by a fresh Opus checker in two rounds; final verdict RELEASE.

## v0.3.1 (2026-10-19)
Fixes from the re-check of the v0.3 rename and README (W-01..W-14, V-01..V-11).
- **Changed since v0.3:** a checker equal to the maker is refused; the driver lock is written atomically and deleted only by its owner (an empty or dead `driver.pid` is LOCKED until `recover`); a WARNING is logged for each missing `guarded_paths` entry; `status` prints ASCII and flags a stale lock; a queued builder card needs a named maker; the health script reports MODEL DOWN correctly; the README claims are measured and the quick start covers the runner, isolation and gitignore; lessons L-23..L-34 and `docs/budget.md` are new; MIT license.
- **Checked** on 2026-10-19 by a fresh checker in two rounds; final verdict RELEASE (round 1 findings V-01..V-09, round 2 findings V-10..V-11; V-05, V-06 and V-10 were fixed in v0.3.2).

## Before v0.3.1: v0.1 to v0.3 (2026-10-19, untagged)
The kit's first day, under its first name, Cadre. Recorded here from the commit subjects and the old README status section, so the README no longer carries it.
- **v0.1:** role charter, maker/checker pipeline, lane driver, templates, lessons. A fresh Opus checker found 2 critical and 10 important problems.
- **v0.2:** those findings fixed; tests and examples added. The re-check found 1 new critical and 1 important problem.
- **v0.3:** the re-check findings fixed; 11 smoke tests.
- **Rename:** Cadre became Wrightcrew the same day. The fresh check of the rename and the new README found 14 problems (W-01..W-14), fixed in v0.3.1.
- **Upgrading from Cadre:** move `.cadre/run` to `.wrightcrew/run`, or the driver starts with an empty queue.
