# Long runs with many agents: keeping the lead session right

One **lead session** hands out work, hears back from the workers and decides what happens next. In a long run it is the weak point:

- Its context fills up and is compacted. In one day, one lead session was compacted 11 times. What it only "remembers" is gone or half right.
- Every message wakes it, and each wake-up re-reads everything it carries. In one 26-hour stretch, three quarters of what was re-read was the fixed start, the same every time.
- It waits for workers that have died, and believes results that nobody proved.

The six ideas below are **patterns, not code**. The kit does not ship them. Each says what went wrong, what to do, how to test it, and what would make it unnecessary.

| Pattern | State |
|---|---|
| 1. State in files | writing state to files: **proven**, in use for months, the kit relies on it. The generated status page: being tried |
| 2. A start only reads | being tried |
| 3. Results go to an event box | being tried; the waiting rule below helped in one project, two days |
| 4. One digest for the lead | being tried |
| 5. An alarm that does not depend on what it guards | being tried |
| 6. Repair only what can be rebuilt | being tried |

"Being tried" means: built or partly built in the project this comes from, and not yet measured over a long run. Do not take it as shown to work.

## The whole flow

```mermaid
flowchart TD
    U["User"]
    W["Workers: build and check"]
    B["Event box: one line per result"]
    R["Fixed rules: sort and count"]
    D["One digest of what needs a decision"]
    L["Lead session"]
    F[("State files")]
    A["Alarm that stands outside"]
    W --> B --> R --> D --> L
    L -->|"hands out work"| W
    L <-->|"reads and writes"| F
    W -->|"write"| F
    L -->|"only what the user can decide"| U
    A -.->|"watches from outside"| F
    A -.->|"tells"| U
```

## 1. State in files

- **Fault seen:** after a compaction the lead stated things from memory that were no longer true. A hand-written status page stayed unchanged for weeks and was still read as current.
- **Pattern:** chat is a cache. Whoever changes something writes it to a file. Better still, a status page is generated, never typed, and carries the time it was built; this part is being tried (the kit's own `templates/STATE.md` is typed by hand).
- **Test:** clear the context in the middle of a task, then ask ten fixed questions about the state. Count right answers, and confident wrong ones (target: none).
- **Unnecessary if:** the harness kept exact, checkable state across compaction and across sessions.

## 2. A start only reads

- **Fault seen:** the session start ran live tools under a time limit of 2.5 seconds. The data grew, one tool took 5.8 seconds, and 133 of 138 starts came up without the list of open work. No one noticed for two days.
- **Pattern:** a start reads small files written earlier. It computes nothing. If a file is old, show it **with its age**; never show "missing" when there is a last good value. Refresh in the background.
- **Test:** make the data 10 and 100 times larger, and make the refresh tool hang. The start still shows the last good state and says how old it is.
- **Unnecessary if:** the harness loaded project state for you, fast, and said when it was stale.

## 3. Results go to an event box

- **Fault seen:** workers reported by message. A worker that ended or died sent none, and the lead went on waiting. Separately, a run once sat idle for 7 hours because the lead did nothing between messages.
- **Pattern:** every worker writes a result as one small record into one folder or append-only file. Starting a worker writes a record too, with an age limit: no result within it is itself a case. A record says at least which card, who, pass or fail, and when. A "pass" counts only with a stamp of the files that were checked and a checker who is not the builder.
- **Test:** kill a worker silently; post a pass with no stamp; post the same result twice; let two workers take one card. Nothing is lost, and nothing is marked ready.
- **Measured:** the lead stopped waiting inside a turn; a small script waits, results lie in files. Messages over 10 minutes late: worst day before, 9 of 74 (longest 5.6 hours); on the day of the change and the day after, 1 of 243. Limits: delivery, not reaction; one project, two days; other changes at the same time.
- **Unnecessary if:** the harness reported every child's end, including a death, in a form a script can check.

## 4. One digest for the lead

- **Fault seen:** the lead was woken for every message and timer. In 26 hours, 59 wake-ups ended with nothing to do, about an eighth of all the re-reading.
- **Pattern:** fixed rules turn events into cases. The lead gets one short list of cases that need a decision. Many equal events are one case with a count. A case stays listed until its state changes, not until it was shown. The user's own messages come first.
- **Test:** send 1,000 copies of one event and one different, important one: two cases, both listed, the digest still short.
- **Unnecessary if:** the harness could hold and merge notifications, or run your rules before the model is woken.

## 5. An alarm that does not depend on what it guards

- **Fault seen:** starts came up without the open work for two days and nothing raised it. In another case a commit check existed and was run 0 times for 56 commits. Nothing said so: a check nobody runs stops nothing.
- **Pattern:** the watcher is a separate, very small script that reads timestamps and counters, not the tool it watches. Put a count of failed starts in the start text itself. A gate that was not run is a failure, not a pass.
- **Test:** stop the guarded tool, then stop the lead. The alarm still shows within its time limit.
- **Unnecessary if:** the harness watched your hooks and tools and told you when one stopped answering.

## 6. Repair only what can be rebuilt

- **Fault seen:** an automatic repair "fixed" a file and deleted lines a person had typed into it.
- **Pattern:** a script may repair a file only if the whole file is generated from other files, by building it again. Anything typed by a person, or that cannot be told apart for certain, is left alone and reported.
- **Test:** put a hand-written line into every file the repair touches, run it, and compare: the line is still there.
- **Unnecessary if:** never. This one protects your data whatever the harness does.

## Before you build any of these

- Fill in `templates/plan_check.md`. In one project, cards with rules failed mostly because of the card, not the build; that rests on a small log of about a dozen rows.
- Old records make every start and look-up slower: see `docs/lifetimes.md`.
- Build only what your own measured faults ask for. Better harnesses will make some of this unnecessary.
