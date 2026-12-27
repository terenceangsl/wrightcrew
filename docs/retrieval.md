# Retrieval: how a crew finds what it already knows

A crew of agents writes a great deal: rulings, hand-offs, lessons, reports. The usual failure is not that a fact was
never written. It is that the session that needs the fact cannot find it, finds a stale copy, or finds two copies that
disagree. A larger context window does not fix this: the right 300 words still have to be chosen from the rest.

This page describes the retrieval design used in the project Wrightcrew was extracted from ("the origin project"), what
it measured, and what went wrong while it was built. Every number here was measured there; dates are given where they
are known.

**Status.** This is a design with its measurements. The tools described ran in the origin project from 2026-11-23.
The read side (records, readers, get/find/check/test) and the gate are now in this kit as config-driven code.
See sections 12 and 13. Section 14 describes a gap found later: nothing tracked whether stored decisions were carried out.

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
- **Agentic rewording.** On a weak result the asking model tries again with five short phrasings (2 to 3 words
  each) before it says "not found"; the tool prints one line on stderr asking for them (section 7).
- **Stored "also called" phrases.** Each record may carry up to three everyday phrases a newcomer might search by;
  they are searched like the record's own words (section 7).
- **Corrective labelling.** A weak match is labelled as weak: `PARTIAL`, or `CLOSEST` when it holds too few of the words to count. "Nothing found" is the answer when no word is shared.
- **Modular.** Readers, index, search and the approval step are separate files; adding a source is one small
  reader plus one line of config.

What it is not: there is no vector database and no embedding model. Embeddings are held back as a measured fallback
(section 7). The reasons: results from a keyword search can be explained in one line, and they need no extra service.

**Three tiers, by cost.** A session always has the first, searches the second, and falls back to the third.

```mermaid
flowchart TD
    subgraph T1["1. Always in front of the session (design, not in the kit)"]
        SP["Start page: how to search, the plan, measured status, open ledger lines"]
    end
    subgraph T2["2. Searched on demand (in the kit)"]
        LG["Ledger: asks and decisions"]
        RU["Rulings: the user's words"]
        LS["Lessons"]
        NT["Notes, written through the gate"]
        AK["Each record may carry up to 3 also-called phrases"]
    end
    subgraph T3["3. Raw fallback (in the kit)"]
        RW["The user's raw words, labelled RAW, not a record"]
    end
    T1 -->|"a question comes up"| T2
    T2 -->|"no full hit"| T3
```

**The path of one question.**

```mermaid
flowchart TD
    Q["A question arrives"] --> K{"Is the id known?"}
    K -->|yes| G["get: exact look-up"]
    K -->|no| S1["find: 3 to 6 words"]
    S1 --> R1{"A full hit?"}
    G --> F{"Is the id found?"}
    F -->|yes| A["Answer with the id and its source"]
    F -->|"no"| S1
    R1 -->|yes| A
    R1 -->|"partial or nothing"| W["Partial hits are labelled PARTIAL. Raw user words, if configured, are labelled RAW"]
    W --> S2["find again with five short phrasings"]
    S2 --> R2{"A full hit?"}
    R2 -->|yes| A
    R2 -->|no| N["Say that nothing was found. That is an answer. The exception: a PARTIAL or RAW line that clearly answers"]
```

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
   printed as `PARTIAL`, and the tool's exit code says so. Records with fewer words are listed as `CLOSEST`.
7. **The asking model rewords.** It is already good at synonyms. One command takes several phrasings
   (measured with a separate session; see section 7).
8. **Memory changes pass a human gate.** A new note, a removal, or new search words are first a candidate. They are
   written only after the user has seen exactly that list and said yes (section 8).
9. **Measure with questions from real incidents.** Keep a fixed set, score it before and after every change, and
   never tune to it without saying so (section 7; L-63).
10. **Private stays out of the repo.** Private records live outside it and can be used in a session; they must never
    reach a card, a worker's prompt or a file in the repo (section 9). `--public` never loads them; that a card gets
    `--public` output, and that no file in the repo holds a private term, rest on convention and on the leak scan.

## 4. The record

One record is one stored fact. Records are built by small readers from the files that own the facts.

| Field | Meaning | Example |
|---|---|---|
| `id` | the natural key of the home file | `R-0001`, `A-0001`, `note:<name>` |
| `kind` | ruling, ask, decision, park, statement, lesson, case, canon, role | `ruling` |
| `time` | when it was said or decided | `2026-11-17 14:02` |
| `text` | at most 600 characters, one line | |
| `src` | where the proof is: `path:line`, a session id and time, or a commit | `notes/rulings.md:12` |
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
| `find ... --why` | adds how the score was calculated, and `aka N` when N matched words came only from stored phrases |
| `find` on a weak result | one line on stderr: little or nothing found in the records; run `find` again with five short phrasings (2 to 3 words each, other everyday words) |
| `check` | the record checks of section 4, the phrase-file checks (`AKA-*`), plus a private-term leak scan |
| `test` | runs the fixed question set and prints the score, with how many reworded rows were found only by a stored phrase |

Behaviour that matters:

- A hit needs at least 60 % of the distinct query words. Below that it is not a hit.
- A hit on some but not all words is `PARTIAL`. Full hits always rank above partial ones.
- Exit code 0 = at least one full hit, 3 = partial hits only (treat as not found unless a line clearly answers),
  1 = nothing found with most of the words. The closest records are then listed, labelled `CLOSEST`; read them as hints, not as an answer.
- With no full hit, the tool searches the user's raw words and labels every line `RAW, not a record`.
- With several phrasings, a one-word phrasing is skipped unless it is an id. Otherwise one common word would turn
  every weak match into a full one.
- With no full hit and fewer than five phrasings, one line on stderr asks for five short rewordings. Stdout and the
  exit code are the same with or without it; a refused run (exit 2) never prints it.
- A record's stored phrases count as its words for matching and scoring; the printed snippet is always the record's
  own text.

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

### A harder test a week later (2026-11-30), and the lightweight answer

The 8 of 10 above did not survive a stricter test. A separate session wrote 15 new reworded questions without
seeing the search code or the earlier phrasings. Scored on the origin project's store (about 1,800 records):

| Step | Reworded found (of 15) | Unanswerable still unanswered (of 5) |
|---|---|---|
| As asked | 0 | 5 |
| Three longer rewordings per question (3 to 8 words each) | 5 | 5 |
| Five short rewordings per question (2 to 3 words each) | 7 | 5 |
| The same, plus three "also called" phrases stored on each record | 11 | 5 |

Embeddings were the obvious next step. The owner ruled them out: no extra model to download, no server to keep
running, nothing to install. What was built instead has two halves, and it needs both:

- **The asker rewords short.** When a search finds little or nothing, the tool prints one line on stderr: run it
  again with five rewordings of 2 to 3 words each. Short phrasings pass the coverage rule; long ones do not.
- **The record carries other words for itself.** Each record gets three short phrases a newcomer might search by,
  using words that are not already in its text. They are stored beside the index, outside the repo, and searched
  like the record's own text.

**Who writes those phrases: the smallest model.** They were written by a small model, the smallest of its
family, from its own general knowledge of how people name things. No embedding model, no vector store and no
fine-tuning is involved; the search is still plain keyword matching. The model's knowledge of synonyms is used once,
when a record is stored, and not on every query. Say this plainly to anyone who uses the result: the vocabulary is
model-written, and a model can name a thing wrongly.

What it cost and what guarded it:

- One pass of the small model per batch of about 200 records (about 100 thousand tokens a batch), once. A query
  costs nothing extra: the slowest of the test's queries took under 0.2 s.
- Every phrase went through the gate (section 8): the owner read a random sample, then approved each batch by its
  digest. 653 records carry phrases; day-to-day task records were left out, because phrases on them made results
  noisier and slower for no gain.
- A temp copy of the store was scored before the real one was touched. That caught one regression: generic phrases
  ("apply review fixes") on two one-off records pushed the right answer of an old direct question out of the top
  three. Those two lines were dropped. Phrases on narrow, one-off records are the risk to watch.
- Limits: one question set of 15, written by one session; 4 of 15 are still missed; the rewording prompt was
  changed once, from long to short, after the first result was seen, which favours the score; the short rewordings in the test
  were written by a separate small-model session, and whether a working agent follows the stderr line was not
  measured.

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

**The order of the steps is the guard.** The question is in the ledger before the user answers, and `apply` checks the yes again each time it runs.

```mermaid
sequenceDiagram
    actor User
    participant Agent
    participant Gate
    participant Ledger
    participant Memory as Notes and phrases
    Agent->>Gate: propose add, aka or remove
    Note over Gate: candidates wait, nothing is written
    Agent->>Gate: summary
    Gate-->>Agent: the list, a batch id and its digest
    Agent->>Ledger: add decision, naming the batch and digest
    Agent-->>User: shows the list and asks
    User->>Ledger: types the answer, the inbox saves it
    Note over User,Gate: on a no the agent rejects the batch and nothing is written.<br/>On a yes except, the agent runs summary again with the except list and asks again.<br/>The steps below are for a yes
    Agent->>Ledger: decide, quoting the user's words
    Agent->>Gate: apply, with the batch and the decision
    Gate->>Ledger: is the yes proven now, for exactly this list?
    alt proven
        Gate->>Memory: write the approved changes
    else not proven
        Gate-->>Agent: REFUSED, nothing written
    end
```

## 9. Privacy

- Private records live outside the repo. So do the index and the test questions, because they contain them.
- A record is `public`, `session` or `private`. Cards and workers get `--public` only. With `--public`, private and
  session records are dropped when the records are loaded, before indexing, chains or output; a replacement that was
  dropped prints as `replaced (not public)`, with no id.
- A public record must not cite a private or session id in its text or `by`: `check` fails it as `PRIV-REF`, printing
  the public record's id and the position only. It matches whole ids, so one glued to letters or digits is not
  flagged (section 12).
- A private hit is printed with a `[PRIVATE]` tag. It may be used in the conversation and never written into the repo.
- Content the user marks private is moved to the private store **first**, then cut from repo files, leaving a pointer
  that holds a label and the note's name, never the content (L-61).
- A leak check reads a list of private terms kept outside the repo and scans the repo's files: in git, tracked files
  and untracked files that git does not ignore (section 12). It prints file, line and the term's line number in the
  list, never the term (L-58).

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
6. **Label weak matches, and say it when only the closest records are shown.** Score the no-answer questions as strictly as the others.
7. **Tell the sessions to use it.** One line in the start rules: search before answering "did I say", and before
   asking the user.
8. **Gate the writes.** One path per batch, a start record before any change, one batch at a time, a person reading
   the summary.
9. **Have every part checked by a session that did not build it**, with temp folders only.

## 12. What is in the kit, and what is not yet

**In the kit (v0.6.0, [RECALL-PORT-1]): the read side.** `wrightcrew/recall/` holds the record and its checks
(section 4), four readers chosen by config, and `get`, `find`, `check` and `test` with the exit codes, the 60 % rule,
`PARTIAL` and the ranking rule of sections 5 and 6. Sources, id patterns, kinds, privacy, the private-term list and
the question set are config; no path or id of the origin project is in the code. Standard library only. Two
synthetic example profiles show it on a crew's own files and on alert-triage. It has not yet been run on a real
project's data in this form.

**Also in the kit (v0.6.0, [RECALL-PORT-2]): stored phrases and the reword line** (section 7, the 2026-11-30
test). An optional phrase file (config key `aka`) gives records up to three "also called" phrases that are searched
like their own words; `find` prints the reword line on a weak result; `check` checks the phrase file; `test` counts
the reworded rows found only by a phrase. In each example, three reworded questions share no word with their answer:
both examples fail `test` without their phrase file and pass with it. The example phrases were written blind by
a small model from the record texts only and used as is; the questions and their phrasings were
written by the maker, who had seen the records. The kit does not write the phrases: a model
or a person writes the file, and a person reads its diff (section 13).

**Also in the kit (v0.6.0, [RECALL-PORT-4]): the gate for memory changes** (section 8): `wrightcrew/gate/`, described
in `docs/gate.md`. The user's yes comes from the kit's ledger (`docs/ledger.md`). The read side itself never writes a
record.

Not in the kit yet:

- **A completeness check**: every decision has an outcome, and what has none is printed (section 14).
- **A stored index.** Records are rebuilt from the home files on every run, which is quick at example size; an index
  file (outside the repo, since it holds private records) is for when that gets slow.
- **Typed links between records** (same incident, caused by, replaced by) and following them at search time.
- **A test case per lesson**, so a lesson is promoted when its test passes and retired when the test stops earning
  its place (not a protected rule, `docs/rulebook.md`). Without this, unattended promotion of lessons has no defence.
- **Unattended memory changes.** Not allowed today (section 8).

Known limits and choices of the read side:

- **Big or binary sources.** Readers and the dead-source check load each source file whole, with no size cap, and a
  binary file is read as garbage text, not skipped. Keep sources to text files of a sensible size.
- **What the leak scan covers.** In a git repo it reads tracked files and untracked files that git does not ignore;
  git-ignored files are neither scanned nor listed (outside git it walks the whole root). Each file is read whole. A
  file it cannot open is listed as `NOT SCANNED (cannot be read)` and fails `check`; a file it takes for binary (a
  NUL byte that is not UTF-16) is listed as `NOT SCANNED (binary)` and counted, but `check` still passes, so a text
  file holding one NUL is not searched for terms. Read the "not scanned" count.
- **One terms-file test, at start-up.** Before any source is read, the tool lists every file the config names (each
  source of every reader, the `raw` globs, `questions`) and exits 2 if one is the terms file: the same real path or
  the same file (`os.path.samefile`, so a hard link or junction counts); if a comparison raises, it refuses too. For
  `check`, the files that records' `src` pointers name are tested the same way before `check` opens them. There is no
  second guard on the reads themselves. Only the leak scan reads the terms file.
- **`--public` by construction.** With `--public`, private and session records are never loaded into the index, the
  chain or the id list, and the reading warnings (`MISSING`, `SKIPPED`) are not printed, so no line, warning or count
  can depend on whether one exists; run without `--public` to see those warnings. A public record whose own text
  names a private id would still print it; `check` fails that record as `PRIV-REF`. `PRIV-REF` matches whole ids
  only (L-64): an id glued to letters or digits (`seeK-9`, `K-9x`) is not flagged, and `--public` prints it.
- **One pass mark for direct and reworded.** `test` counts direct and reworded questions together (at least 90 %),
  where section 7 gives each class its own mark. Read the two counts on the result line separately.
- **One-word phrasings are skipped.** `find roof drains cleared` without quotes is three one-word phrasings; each is
  skipped (unless it is an id) and nothing is found, with a warning on stderr. Quote a phrasing that
  has spaces.
- **DUP counts across homes.** `check` reports one live id that appears in two sources as `DUP`, as section 4 says;
  the earlier tool grouped ids by home file, so the same id in two homes (even of one source) was not a `DUP`.
- **The whole id is a token.** An id such as `RUL-5` is searchable whole as well as in its parts, as in the earlier
  tool.

## 13. Use it

1. Copy `examples/recall/crew/config.json` next to your files and list your sources. Each entry names a `path` (a
   file, a folder of `*.md` files or a glob, relative to `root`), a `reader` and an `id_pattern`:
   - `pipe_lines`: one record per line `<id> | <cell> | ...`; `columns` names the cells (`status`, `time`, `text`,
     `by`, `keys`; a `keys` cell holds `src=...` and `by=...`).
   - `headings`: one record per markdown heading (`level`, default 2); the id is found in the heading.
   - `notes`: one file per note with a front-matter block; `private: true`, `status: superseded` and `by:` are read.
   - `table_rows`: one record per markdown table row whose id cell matches.
   `kind`, `kind_map` (by id prefix or front-matter value) and `privacy` set what each record is. `kinds` and
   `kind_weights` add kinds of your own (the triage example adds `runbook` at 1.5).
2. Write the question set (`questions`): `direct|reworded|none<TAB>question<TAB>expected ids<TAB>more phrasings`.
   Ten from your past losses and five with no answer (section 11.4). Keep it outside the repo when it names private
   records.
3. Put the private-term list (`terms_file`) outside the repo. The tool refuses one inside `root`, the config folder or
   their git repo, and at start-up, before reading, refuses (exit 2) any file the config names (a source, `raw`,
   `questions`, `aka`) or a record's `src` names for `check` that is the same file.
4. Optionally, add a phrase file (`"aka": "aka.tsv"`, relative to `root`; a file outside `root` is refused, exit 2):
   one line per record, `id<TAB>phrase, phrase, phrase`; `#` and blank lines are skipped and later lines for one id
   add to earlier ones. `check` fails on a line with no tab (`AKA-FORMAT`), an id no record has (`AKA-NOID`), more
   than three phrases for one id (`AKA-MANY`), a phrase over six words (`AKA-LONG`), and a phrase on a private or
   session record while git would publish the file, that is, it sits in a git work tree and is not git-ignored
   (`AKA-PRIV`, printed by line number only; outside git it is not judged). The leak scan reads the phrase file even
   when git ignores it. Writing the phrases is below.
5. Run, from the kit folder:

```
python -m wrightcrew.recall.cli --config "path/to/config.json" check
python -m wrightcrew.recall.cli --config "path/to/config.json" test
python -m wrightcrew.recall.cli --config "path/to/config.json" find "three to six words" "another phrasing" --public
python -m wrightcrew.recall.cli --config "path/to/config.json" get RUL-5
```

6. Put one line in your start rules (section 11.7): search with `find` before answering "did I say", and give cards
   and workers `find --public` output only. When `find` finds little or nothing it prints one line on stderr:

```
recall: little or nothing found in the records. Before you say it is not recorded, run find again with five short phrasings, 2 to 3 words each, in other everyday words for the same thing: find "<2-3 words>" "<2-3 words>" "<2-3 words>" "<2-3 words>" "<2-3 words>"
```

   It is printed when there is no full hit (partial hits, raw-words lines only, or nothing) and fewer than five
   phrasings were used (distinct ones, after one-word phrasings are skipped); never after a full hit or a
   refused run. The asker follows it; the tool never rewords.

### Writing the phrases

The kit does not write phrases; a small model does it once per record, when the record is stored (section 7). A
prompt to start from (the prompt used in section 7 is not quoted there, so this one is unmeasured):

> For each record below, write three short phrases a newcomer might type to find it: at most six words each,
> everyday words, and words the record does not already use. One line per record: `id<TAB>phrase, phrase, phrase`.

- The writer sees the records only, never the test questions; otherwise `test` measures the writer's memory.
- A person reads the phrase file's diff before it is committed, as for any memory change (section 8). For phrases kept
  outside the repo, use the gate (`docs/gate.md`). The words are
  model-written, and a model can name a thing wrongly.
- Leave phrases off one-off task lines. In section 7, generic phrases on two one-off records pushed the right answer
  of an old direct question out of the top three.
- Re-run `test` with and without the phrase file: the score line says how many reworded rows were found only by a
  phrase, and the no-answer count must not drop.

## 14. Stored is not the same as done (2026-12-13)

The look-up was tested with one kind of question: does it return the right record when asked? It was never tested
with the other kind: is there a decision that nobody has acted on? A search cannot answer that, because nobody
searches for what they have forgotten.

Until 2026-12-13 the origin project had no single list of all promised work for its current milestone. The first list
was made that evening from the spec and the newest decisions. The same evening it was compared with all recorded
decisions, and after that with the user's own words (typed messages, and quotes of them in the records):

| Fact | Number |
|---|---|
| Recorded decisions read | 652 |
| About the product and valid for the current milestone | 174 |
| Of these, with at least one part missing from the list | 128 |
| Single items missing from the list | 148: 138 parts of those decisions and 10 requests or fault reports (6 open, 4 closed as done) |
| Their state in the first count | 107 built, 17 partly built, 24 not built |
| Their state after a second session checked that count | about 114 built, 15 partly built, 19 not built |
| Found afterwards by a search of the user's own words | 76 more features: 59 built, 7 partly built, 10 not built |
| Blind sample after that, 100 random messages | 22 wishes; the search had missed 2 (9 %; on a sample this small, roughly 1 to 29 %) |

"Built" means that the code was found, not that somebody watched it work. Not every item is a promise: some of the last
group are loose ideas. The sample was read by the same session that did the search, so it was not fully blind. Not
covered: 96 early decisions that have no line in the ledger, and 53 possible wishes that stayed unclear. The weakest
spot: 1,145 messages that were already marked as logged were covered only through their ledger lines, not read again.

What went wrong:

1. **No link from a decision to its result.** A decision counted as settled once it was written down. The one
   automatic report covered only decisions entered with the name of a file to change.
2. **A conflict was settled without the user.** The user accepted that a feature should be on by default. It had been built as
   off, and it stayed off. A later spec noticed the conflict and settled it as "off", citing a user decision that does not mention the
   feature. Nobody asked the user. When it came up again, the user decided "on"; on 2026-12-14 that change was planned,
   not yet built.
3. **The first search was too narrow.** It read the spec, but only the decisions of the last few days, as its instructions
   said. It failed three check rounds for other reasons and passed the fourth; no checker named that limit. The wider
   search came after a remark by the user.
4. **Too many open items.** About 750 lines were open. A warning about one of them is easy to overlook; that effect was
   not measured.

In the kit today: the ledger's `check` counts the user messages that nobody has logged and prints the first 20 numbers
(`UNTRIAGED`), and it prints each decision whose named file is missing or was not changed since (`UNLANDED`; only for decisions entered with `--lands`). Planned,
not in the kit yet:

- **A completeness check.** Every decision has one outcome: in the work list, later, replaced by a newer decision, or
  not about the product. Everything else is printed as unplaced, at every session start and before a release.
- **Only the user removes an item.** A row dropped without a decision by the user is reported.
- **Unreadable input is an error.** If a file is locked or damaged, the check says so and never reports "all clear".
- **A blind sample.** Each week a fresh session reads random user messages again and counts the lost wishes. That gives
  a miss rate instead of a feeling.

What this will not solve: a wish that was never captured cannot be found, and a program cannot always tell a wish from a
remark. The sample measures that error; it does not remove it.

## 15. From a list of decisions to a comparison of features (2026-12-14)

After section 14 the recorded decisions were sorted: about 1,200 of 1,300 got an outcome and about 110 were still without one.
That made a long list, and the user could not use it and did not trust it. The user's question was another one: is the product better or worse than
the first plan, and what is missing from which plan? A list of decisions does not answer that.

So the origin project compared three sources per feature: the old plans (from before a redesign and from the redesign itself), the
current plan, and the running product. Three sessions wrote the rows, a fourth session that had written none of them checked:

| Result | Features |
|---|---|
| Compared, after removing 22 that two sessions had both counted | 275 |
| Built as the old plan said / built another way / partly built | 68 / 51 / 29 |
| Not built, still in the plan | 54 |
| Lost: decided once, in no plan today, ended by nobody | 13, all but one from the plans before the redesign |
| Parked in writing / ended by a decision / only an idea | 5 / 6 / 12 |
| In the plan, but the product does not do it | 2 |
| New since the old plan (15 of them not built yet) | 35 |
| Better / worse / the same / only use can tell, of the 88 that differ | 18 / 9 / 3 / 58 |

What the checks found:

1. **"Lost" is easily said too often.** The makers called 20 features lost. The checker found 13; 5 were parked in
   writing, and for at least 3 of these the makers had named the parking place themselves and still counted them as lost; 1 had been ended by a later choice of the user, and 1 had never been decided.
2. **A part left out on purpose looked like a fault.** Two rows called a screen broken because its editor is missing.
   The user had left that editor out of this milestone. Such a row would have put unwanted work into the plan.
3. **"Done" was often said without good proof.** 240 decisions marked as done were read again: 124 had good proof, 103 were done but
   needed a better proof, 11 were reported with a part missing (the check found 1 of these 11 complete after all, so 10)
   and 2 were not done. In a new sample after that, 2 of 40 were still wrong.
4. **A proof can come true too early.** A feature was split over four work cards, and its proof was a test file that the first
   card creates. The progress list would have shown the whole feature as built after one card of four.

Limits: one project, one day, rows written and checked by models. "Built" was mostly read in the code, not used by a
person. In the blind sample 2 of 60 rows were in the wrong group. Of 25 random headings from the old documents 4 had no row.

## Limits of this page

- One project, one machine (Windows 11), one week; sections 14 and 15 were measured later, on one evening and one day. Nothing here was measured on Linux or macOS.
- The question set is small (40). Treat the scores as direction, not as a benchmark.
- A fact that was never said in a captured session cannot be found by anything.
- The gate proves that a process ran the approval command against the project's ledger. It does not prove who typed it.
