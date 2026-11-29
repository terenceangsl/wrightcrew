# Retrieval: how a crew finds what it already knows

A crew of agents writes a great deal: rulings, hand-offs, lessons, reports. The usual failure is not that a fact was
never written. It is that the session that needs the fact cannot find it, finds a stale copy, or finds two copies that
disagree. A larger context window does not fix this: the right 300 words still have to be chosen from the rest.

This page describes the retrieval design used in the project Wrightcrew was extracted from ("the origin project"), what
it measured, and what went wrong while it was built. Every number here was measured there; dates are given where they
are known.

**Status.** This is a design with its measurements. The tools described ran in the origin project from 2026-11-23.
They are not yet shipped as code in this kit; see "What is not in the kit yet" at the end.

## 1. The failure that started it (2026-11-23)

The user asked the orchestrating session: what did I say our goal was? It answered from its notes and found only an old
sentence. Finding the real statement took five reader agents working through 313 session transcripts (1,892 MB).

Measured afterwards:

| Fact | Number |
|---|---|
| Transcripts | 313 files, 1,892 MB |
| The user's own lines in them | 1,681 lines, 0.63 MB |
| A search of the user's lines only | 4.0 s, 1 exact hit |
| Where the statement was stored | nowhere: no note, no ledger row, no ruling |

The 4.0 s search of the user's lines was written and run after the five-agent hunt; had it existed, the hunt would
not have been needed.

Two findings came out of it:

1. **Nothing was retrieving.** The project had notes, a ledger and a start text that is put in front of every session.
   That is storage plus a fixed injection. No step took a question and returned the records that answer it.
2. **The statement had been captured and then deleted.** A capture hook had saved the user's message. The user then
   asked to keep it out of the repo, the private part was cut from the captured row, and there was no private place to
   move it to. A redaction with no private store is a deletion (L-61).

An earlier review of 12 losses in the same project had found that 10 of the 12 were written down somewhere. The
shortage was never storage (compare L-53).

## 2. What "retrieval" means here

Three steps, in this order: a question arrives; a lookup driven by that question returns a few stored records; those
records are put in front of the model before it answers. The middle step is the part most projects are missing.

What this design is, in common terms:

- **A keyword core.** Exact lookup by id, then ranked keyword search (BM25) over a small set of curated records.
- **Agentic rewording.** The asking model tries up to three phrasings before it says "not found".
- **Corrective labelling.** A weak match is labelled as weak, and "nothing found" is a correct answer.
- **Modular.** Readers, index, search and the approval step are separate files; adding a source is one small
  reader plus one line of config.

What it is not: there is no vector database and no embedding model. Embeddings are held back as a measured fallback
(section 7). The reasons: results from a keyword search can be explained in one line, and they need no extra service.

## 3. Ten rules

1. **One home per fact, one writer per home.** Words in the rulings file, status in the ledger. Everything else cites
   the id. A correction replaces the old line; it never adds a second copy that "wins".
2. **Exact lookup first, search second.** Most needs are keyed facts (this ruling, this record). That is a join, not a
   search. Search is for open questions such as "did we try this before?".
3. **A record carries its proof.** Every record has a pointer to where the fact came from. A hit with no source is
   only text.
4. **The index is generated, never typed.** It is rebuilt from the home files whenever one changes. Deleting it loses
   nothing. A status page or index that a model must remember to update goes stale (L-54).
5. **Authority before freshness.** When words match equally, a ruling outranks a work row. A newer date only breaks
   an exact tie (section 6 shows why; L-60).
6. **"Nothing found" is an answer.** A confident wrong hit is worse than none. A match on only some of the words is
   printed as `PARTIAL`, and the tool's exit code says so.
7. **The asking model rewords.** It is already good at synonyms. One command takes several phrasings
   (measured with a separate session; see section 7).
8. **Memory changes pass a human gate.** A new note, a removal, or new search words are first a candidate. They are
   written only after the user has seen exactly that list and said yes (section 8).
9. **Measure with questions from real incidents.** Keep a fixed set, score it before and after every change, and
   never tune to it without saying so (section 7; L-63).
10. **Private stays out of the repo.** Private records live outside it and can be used in a session; they must never
    reach a card, a worker's prompt or a file in the repo (section 9; `--public` and the leak check enforce this by
    convention and by scan, not by construction).

## 4. The record

One record is one stored fact. Records are built by small readers from the files that own the facts.

| Field | Meaning | Example |
|---|---|---|
| `id` | the natural key of the home file | `R151`, `A-0128`, `note:<name>` |
| `kind` | ruling, ask, decision, park, statement, lesson, case, canon, role | `ruling` |
| `time` | when it was said or decided | `2026-11-17 14:02` |
| `text` | at most 600 characters, one line | |
| `src` | where the proof is: `path:line`, a session id and time, or a commit | `docs/USER_RULINGS.md:255` |
| `privacy` | `public`, `session` (usable in a session, never in a card or a worker's prompt) or `private` | |
| `status` | `live` or `superseded`, with the id that replaced it | |
| `home` | the file that owns the fact | `docs/LEDGER.md` |

Checks the tool runs on the whole set: a record with no source, a source that no longer exists, two live records with
one id, a superseded record with no replacement named.

Sources in the origin project, each a reader of 30 to 60 lines:

| Source | Kind | One record per |
|---|---|---|
| The ledger (asks, rulings, decisions, parked ideas) | ruling, ask, decision, park | line |
| The verbatim rulings file | ruling | row |
| Memory notes (outside the repo) | statement, lesson | note |
| The locked-decisions index | canon | table row |
| Lessons files | lesson | heading |
| The user's raw words in transcripts | none: a labelled last tier, never a record | |

Not indexed: code, worker logs, the whole hand-off log. Retrieval must not recreate the problem of reading everything.

## 5. The commands

| Command | Does |
|---|---|
| `get <id>` | exact lookup; prints the record and what replaced it; fails if absent |
| `find "<3 to 6 words>" ["<phrasing 2>" ...]` | ranked search; each line is `id \| kind \| date \| src \| match N/M \| snippet` |
| `find ... --public` | drops private and session records; the only form allowed in a card or a worker's prompt |
| `find ... --why` | adds how the score was calculated |
| `check` | the record checks of section 4, plus a private-term leak scan |
| `test` | runs the fixed question set and prints the score |

Behaviour that matters:

- A hit needs at least 60 % of the distinct query words. Below that it is not a hit.
- A hit on some but not all words is `PARTIAL`. Full hits always rank above partial ones.
- Exit code 0 = at least one full hit, 3 = partial hits only (treat as not found unless a line clearly answers),
  1 = nothing found.
- With no full hit, the tool searches the user's raw words and labels every line `RAW, not a record`.
- With several phrasings, a one-word phrasing is skipped unless it is an id. Otherwise one common word would turn
  every weak match into a full one.

## 6. The ranking rule, and the day it was needed

Score = keyword score x kind weight (x 0.5 if superseded).

| Kind | Weight |
|---|---|
| ruling, canon | 1.5 |
| statement, lesson | 1.25 |
| decision | 1.0 |
| ask, park | 0.8 |

Any other kind weighs 1.0. `case` and `role` are reserved kinds: no source produced them in the measured week.

The first version had no kind weight and gave newer records a 10 % boost. Within hours the ledger grew by about 40
work rows, many mentioning "checker" and "builder". The question "can the checker be the builder" stopped returning the
ruling in its top three: today's work rows outranked it. The direct score fell from 18 to 17 of 20, under its mark.

The lesson: **as memory grows, day-to-day rows crowd out the rulings they refer to.** A ruling does not become less
true with age, so freshness must not be a multiplier (L-60).

The weights were fixed before measuring. A fresh checker then tried nine other weight sets: every ordering that puts
rulings above work rows gave the same 18 of 20, and a flat or reversed ordering gave 17. So the rule matters and the
exact numbers do not. On 20 questions the checker wrote from that day's work rows, the right work row lost one rank in
2 cases and never left the top five.

## 7. What it measured

The test set: 20 direct questions (the user's own words), 10 reworded (a synonym for the user's word), 10 with no
answer. Questions came from real incidents.

| Question type | Ledger search + raw-words search | This design | Pass mark |
|---|---|---|---|
| Direct | 9 of 20 | 18 of 20 | 18 |
| Reworded, as asked | 0 of 10 | 1 of 10 | |
| Reworded, with three phrasings written by a separate session | not measured | 8 of 10 | 6 |
| No answer exists | 0 of 5 (the first set of 5) | 10 of 10 | 10 |

The no-answer mark is all 10, so a single false hit fails it.

The scores are from 2026-11-23. A search takes 0.01 to 0.04 s once the index is loaded; a cold command 0.2 s. The
index held 946 records on 2026-11-23 and 1,649 on 2026-11-29.

Three things the numbers taught:

- **Keyword search cannot find a synonym.** "Quota" and "budget" are different words to it. Three of nine reworded
  misses shared no word at all with their answer. Loosening the match would not help them, and it made a no-answer
  question return a false hit. Rewording lifted the score from 1 to 8. The phrasings were written by a separate
  session that had not seen the expected answers. Like every session in that project it did have the always-loaded
  index of note titles in view, so for facts listed there the result is realistic; for ledger rows and rulings, which
  are not in that index, rewording will help less. The asking session itself was not measured.
- **The no-answer set must be hard.** With 5 easy no-answer questions the score was 5 of 5. With 5 harder ones added,
  one returned a false hit. That is what led to the `PARTIAL` label.
- **The pass mark sits on a knife edge.** One new record can flip it. Grow the question set as the memory grows.

If rewording had scored under 6 of 10, embeddings would have been reconsidered with those numbers. It did not.

## 8. The gate for memory changes

Finding is half of it. The other half is what may be written into memory, because a wrong note misleads every later
session.

A change is first a candidate in a queue. `summary` freezes the waiting candidates into a batch and prints them. The
user answers yes, "yes except these", or no. `apply` writes only when the ledger holds the user's decision naming that
batch and a digest of exactly the candidates being written.

**One path for a batch:** waiting, then rejected; or waiting, then started, then finished.

- A no is possible only while the batch is waiting, and it is final. To ask again, propose again.
- The first apply that passes the check writes a start record before it changes anything.
- A started batch can only be finished by the same command. An interrupted run is finished by running it again.
- One batch at a time. No batch starts while another is unfinished.
- A change refused by rule (a note of that name exists) fails for good and is recorded, so a batch always finishes.
- To undo a change, finish the batch, then propose the opposite change.

This rule was reached the hard way. The work went through eleven rounds of fresh checks:

| Rounds | What the checks kept finding | What fixed it |
|---|---|---|
| 1 | the search side failed: the ledger reader lost the proof pointer on 137 of 606 lines | |
| 2 to 4 | a yes covered a batch but not which items; two runs at once wrote twice; a reset queue reused ids | the decision names a digest of the exact set; ids are never reused; an operating-system file lock |
| 5 | PASS: the gate passed | |
| 6 to 8 | round 6 passed the ranking rule and failed the gate's new reject command; in rounds 7 and 8 the gate failed: after an interrupted run, a later "no" or "yes except" made the tool say false things | nothing local: each patch opened a narrower fault beside it, and one fix caused the next finding |
| after round 8 (the user's ruling, not a round) | (the user ruled: simplify) | the one-path rule above replaced every special case |
| 9 to 10 | the simplified gate failed: an older interrupted batch undid a newer change; a withdrawn decision left a batch stuck | one batch at a time; a started batch can always finish |
| 11 | PASS: 0 critical, 0 important | first supervised real use: 4 notes, backup compared before and after |

Faults were found in rounds 1, 2, 3, 4, 6, 7, 8, 9 and 10: nine of eleven.

The ruling from round 11 stands: **supervised use, with a person reading the summary, is fine. Unattended use by
agents is not.** The tool cannot know who typed the yes, so an agent alone could approve its own batch.

## 9. Privacy

- Private records live outside the repo. So do the index and the test questions, because they contain them.
- A record is `public`, `session` or `private`. Cards and workers get `--public` only.
- A private hit is printed with a `[PRIVATE]` tag. It may be used in the conversation and never written into the repo.
- Content the user marks private is moved to the private store **first**, then cut from repo files, leaving a pointer
  that holds a label and the note's name, never the content (L-61).
- A leak check reads a list of private terms kept outside the repo and scans tracked files. It prints file, line and
  the term's line number in the list, never the term (L-58).

## 10. What went wrong while building it

These are the teething problems, with what each one cost. They are the reason for several of the rules above.

| What happened | Rule it produced |
|---|---|
| A selftest ran a writing command against the real notes folder and relied on the code under test to refuse. A checker ran that test against a deliberately broken copy; the broken copy did not refuse, and two fixture notes were written into the real folder. | A test never points at real data. Every test process gets temp folders, always, and the real folder is listed before and after (L-57). |
| Five check reports quoted a private term as their search pattern. | Never write a private term, not even as a pattern. Read the list by path; print line numbers (L-58). |
| The maker's own tests passed every round; a fresh checker found a real fault in nine of eleven rounds. | A maker never checks its own work (L-12). Ask the checker to break a copy on purpose and report which breaks the tests miss. |
| After three rounds of patching one feature (rounds 6 to 8), each fix created the next finding. | After the second failed round on the same area, stop patching and propose a simpler rule and what it costs (L-59). |
| The first private-term scan (2026-11-23) matched inside a longer word in a third-party asset: 16 false hits, all in that one asset file, and 0 true hits. | Match whole words (L-64). |
| The score fell when the data grew, with no code change. | Re-run the question set on real data after every milestone, not only after code changes (L-63). |
| A search rule added to a tool was unused until one line named it in the orchestrator's rules. | A tool nobody is told to use is not used. Put it in the start rules (L-62). |

## 11. How to apply this in your project

1. **Find your homes.** List each kind of fact your crew produces and the one file that owns it. Give each a writer.
   If a fact has two homes, fix that first; retrieval would only spread the disagreement faster.
2. **Give every line an id and a source.** A ledger line, a ruling row, a lesson. Without an id nothing can cite it.
3. **Capture the user's words by a hook, not by the model.** Then triage each captured message: an ask, a decision, a
   standing statement (goes to a note), or nothing.
4. **Write 10 questions from your own past losses** before you write any search code. Add 5 that have no answer.
5. **Build exact lookup, then keyword search over records.** The standard library was enough at 1,649 records, the
   largest index measured.
6. **Label weak matches and return "nothing found" honestly.** Score the no-answer questions as strictly as the others.
7. **Tell the sessions to use it.** One line in the start rules: search before answering "did I say", and before
   asking the user.
8. **Gate the writes.** One path per batch, a start record before any change, one batch at a time, a person reading
   the summary.
9. **Have every part checked by a session that did not build it**, with temp folders only.

## 12. What is not in the kit yet

- **The code.** The readers, the search tool and the gate ran in the origin project. Porting them here with sources,
  kinds and paths as config is planned.
- **Typed links between records** (same incident, caused by, replaced by) and following them at search time.
- **A test case per lesson**, so a lesson is promoted when its test passes and retired when the test stops earning
  its place. Without this, unattended promotion of lessons has no defence.
- **Unattended memory changes.** Not allowed today (section 8).

## Limits of this page

- One project, one machine (Windows 11), one week. Nothing here was measured on Linux or macOS.
- The question set is small (40). Treat the scores as direction, not as a benchmark.
- A fact that was never said in a captured session cannot be found by anything.
- The gate proves that a process ran the approval command against the project's ledger. It does not prove who typed it.
