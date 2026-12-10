# The memory hook: a start page for every session, and no lost asks

This page describes a small hook that the origin project runs around its agent sessions, so that you can build the same
for your own harness. **The kit has one part of it: the hook that saves each user message and names the ones not logged
yet, with its ledger and inbox (`docs/ledger.md`). The start page and the other events are not in the kit** (section 8).
The design needs no Claude: section 6 shows the same steps for any agent loop and for a person working by hand.

Words used here. The **ledger** is the file of asks and decisions, one line each, every line with an id. The **inbox**
is the store of the user's own messages. To **triage** a message is to mark which ledger line it belongs to, or
`none`. **Compaction** is the moment a harness replaces a long conversation with a summary.

## 1. The problem

A session forgets. After a restart it knows nothing, and after a compaction it knows only what the summary kept. It
then works from old status, asks again, or drops a promise that lived only in the chat (compare L-53). The first half of
the answer is a **start page**: a short text, under a fixed size, put in front of a session when it starts, when it is
resumed and after a compaction. Its status part is read from files at that moment; nobody has to remember to update it.

The second half is **capture**. A session can also forget what the user asked. So the hook saves each user message before
the model answers, and keeps naming the ones that nobody has logged. Saving does not depend on the model; logging does.

## 2. The events

A hook is a command that the harness runs at a fixed moment, with a small JSON text on standard input. At session start
and at a user message, what it prints is meant for the model. The origin project uses four moments:

| Event (Claude Code name) | What the hook does | What it prints or writes | Time budget | When it fails |
|---|---|---|---|---|
| Session start, resume, and start after compaction (`SessionStart`) | refreshes the measured status, reads the ledger, builds the start page | prints the start page, at most 9,000 bytes | harness limit 10 s; the hook ends itself at 8.5 s | what is already printed stays, plus a line saying the text was cut |
| User message (`UserPromptSubmit`) | saves the message to the inbox, looks for earlier unlogged ones | writes one inbox row; prints nothing, or short reminder lines | harness limit 5 s; waits at most 0.5 s for the inbox lock | a busy lock leaves the message in the spool for the next call |
| End of a turn (`Stop`) | numbers waiting messages, lists unlogged ones | writes the list to a file; prints nothing | harness limit 5 s; waits at most 0.5 s for the lock | a busy lock: the list is written without the messages still in the spool; a crash or time-out: the old list stays |
| Before compaction (`PreCompact`) | refreshes the measured status | writes the status block and one line in a compaction log | harness limit 30 s; the status script is ended at 23 s | the old block stays, with its old time on it |

**One rule covers every row: a failing hook must never block the user.** The program logs its own errors and exits 0.
The settings line adds `; exit 0` behind it, so the result is still 0 when Python itself does not start.
The price of that rule is silence: a broken hook looks like a quiet one. So each real call also writes one line to a
"fired" log (time, event, session). Look there and in the error log to see whether the hook works.

The four moments in order. Only the user-message step is in the kit (section 8).

```mermaid
sequenceDiagram
    participant H as Harness
    participant K as Hook
    participant D as Files on disk
    participant S as Session
    H->>K: session start, resume, or start after compaction
    K->>D: refresh the measured status, read the open ledger lines
    K-->>S: the start page, at most 9,000 bytes
    Note over K,S: not in the kit
    H->>K: user message
    K->>D: save the message to the inbox
    K-->>S: a reminder of earlier messages not logged yet
    Note over K,S: in the kit
    H->>K: end of a turn
    K->>D: write the list of unlogged messages
    Note over K,D: not in the kit
    H->>K: before compaction
    K->>D: refresh the measured status, log the compaction
    Note over K,D: not in the kit
```

### 2.1 Session start, and start after compaction

1. Arm a timer first, before anything is read. At 8.5 s it ends the helpers, prints the "cut" line and exits 0.
2. Print the fixed first part of the page at once, before anything slow runs. If the rest fails, this part is out.
3. Refresh the status block. The script gets 4 s and is ended at 5 s. If the last complete block is under 2 minutes
   old, skip the script: when several sessions start together, usually only the first one pays.
4. Read the open ledger lines (each call of the ledger tool is ended at 2.5 s and replaced by a `MISSING` line), then
   print the rest, cut to the size limit.

A start after compaction gets the same page. The hook also forgets which hints it gave that session (section 2.2).

### 2.2 User message

1. Remove the text blocks that the harness itself put into the message. If nothing is left, or the message is only a
   harness event (a finished background task, a timer), stop here.
2. Save the message to a **spool**: one small file per message, written without any lock.
3. Move spooled messages into the inbox and number them, if the inbox lock is free within 0.5 s.
4. If earlier messages of this session are not triaged, print one reminder: their count, up to three quotes, the
   command that logs them and, where enough words overlap with an open ledger line, a guess at the id.
5. If the message contains a key word of the **reference library** (a list of finished work that later work must build
   on), print one line naming that entry. Once per entry per session.

Not everything that arrives as a "user message" is the user's words. A subagent's hand-back and a system notice are
saved as already triaged `none`. A message relayed from another session is marked as a relay. A brief whose first line
carries a ledger id counts as logged to that id, if the id exists in the ledger. None of these counts as unlogged.

Limits: a saved message is cut at 4,000 characters; one sent while the hook is off is not saved. `sweep` repairs that, from
transcripts changed in the last 10 minutes. The kit's message hook is simpler than this: `docs/ledger.md` section 6.

### 2.3 End of a turn

The hook writes the list of unlogged messages to a file. A strict mode, off by default, refuses to let the session
stop while it has any. That is the one place where the hook can hold a session up on purpose, and it never refuses
twice in a row: it lets go when the harness says a stop hook is already active. The origin project only warns.

### 2.4 Before compaction

The hook refreshes the status block and logs the compaction. It does not try to save the conversation. What must
survive is already on disk (inbox, ledger, state file), and the start page after the compaction reads it back.

## 3. The start page

The order is by importance, because the end is what gets cut:

| # | Block | Where it comes from | Size limit |
|---|---|---|---|
| 1 | Start here: what to read, how to search, how to log, what wins | a short hand-written page that rarely changes | 1,600 bytes |
| 2 | Current plan: a pointer of one to three lines | one file that the planner keeps | 300 bytes |
| 3 | Status now | **measured** by a script | 2,100 bytes |
| 4 | Counts: messages not triaged, messages not numbered yet, age of block 3 | **measured** | one or two lines |
| 5 | Open ledger lines for this session's role (every owner if it has no role) | **read** from the ledger | 2,000 bytes |
| 6 | Handed out by you: work this role gave away and has not got back (only with a role) | **read** from the ledger | 600 bytes |
| 7 | Reference library | **read** from its file; a path that is gone says `MISSING` | 600 bytes |
| 8 | The hand-written part of the state file | typed by a person or an agent | what is left |

**Size.** The whole page is at most 9,000 bytes, about 2,500 tokens. The reason is a measurement: the app showed only a
2 KB preview when a hook printed more than about 10 KB. When block 8 is cut, the page says how many lines are missing.

Two smaller pages exist. `lane` (2,400 bytes), for a worker with one card: short rules, plan pointer, library, its own
open lines. `lead` (3,600 bytes), for a session that hands out work: also what waits on the user, hand-outs and status.

### Why status is measured, not typed

Typed status is right on the day it is typed. After that it depends on someone remembering (L-54). So a script writes
block 3 between two marker lines, and nobody types there. It reads:

- the result line of the newest test report, with the file's path and age;
- git (commit, count of changed or untracked files, last commit date) and each work queue (state, backlog, age);
- the ledger: decisions waiting on the user, and counts of open, old and unlogged items.

What keeps it honest:

1. **It carries its own time.** The first line is `gen <date> <time>`.
2. **A gap is printed, not hidden.** A missing queue file prints `MISSING` and its path. A report or queue file over 24
   hours old prints `STALE`. A ledger that cannot be read prints `BROKEN`, with "counts are unknown, not zero".
3. **A half-finished block is not reused.** If a source was cut by the time limit, the next start measures again.
4. **Typed parts are watched too.** The plan pointer is marked `STALE` when its file has not changed for more than 8
   days. The hand-written state is marked stale when it is over 48 hours old and git or a queue changed after it.

### What wins when copies disagree

The start page states one fixed order, so no session has to guess: **the user's newest words, then the ledger, then the
project's spec, then the state file, then the handoff log, then memory notes, then the chat.**

When a newer fact replaces an older one, mark the old ledger line as superseded and delete the old copy. Do not add a
note that says "this one wins". If two status blocks exist, the one with the newer `gen` time is shown.

## 4. What it takes to run

- **Python 3.9 or newer** (the kit's minimum), standard library only, and **git** for the git row of the status block.
- **A harness that can run a command** at the moments in section 2, or a loop or person that does it (section 6).

| What | Where to keep it | Why |
|---|---|---|
| Start page, plan pointer, state file, ledger, reference library | inside the repo | the crew reads and reviews them |
| Status block | inside the state file, between its markers; a side file if the markers are missing | one place to read |
| Logs, time stamps, role register | a run folder that git ignores | they belong to one machine and hold no decisions |
| Inbox, spool, list of unlogged messages | **outside the repo** | they hold the user's own words |

The last row is how the kit's inbox works. The origin project's hook keeps its inbox in a git-ignored folder inside the
repo. Have a private place from the first day; content that is cut with nowhere to go is lost (L-61).

## 5. Wiring it into Claude Code

**Saving messages** is in the kit: copy the `hooks` block of `examples/ledger/claude_settings.example.json` into
`.claude/settings.json` (`docs/ledger.md` section 6). **The other three events are not.** These are the origin project's
entries for the same block, with generic paths; `tools/memory_hook.py` (not in the kit) stands for your own program:

```json
{
  "hooks": {
    "SessionStart": [{"matcher": "startup|resume|compact", "hooks": [{"type": "command", "timeout": 10,
      "command": "python \"$CLAUDE_PROJECT_DIR/tools/memory_hook.py\" inject; exit 0"}]}],
    "Stop": [{"hooks": [{"type": "command", "timeout": 5,
      "command": "python \"$CLAUDE_PROJECT_DIR/tools/memory_hook.py\" stop; exit 0"}]}],
    "PreCompact": [{"hooks": [{"type": "command", "timeout": 30,
      "command": "python \"$CLAUDE_PROJECT_DIR/tools/memory_hook.py\" precompact; exit 0"}]}]
  }
}
```

Keep the quotes around the path; it may contain a space (L-55). Keep the program's own limit below the harness limit (in
seconds), so that your program decides what is printed when time runs out. Keep `; exit 0`: exit code 2 from a hook blocks
the user's message. The matcher names three kinds of start: a session that was cleared (`clear`) or forked (`fork`) gets no
start page unless you add it there.

## 6. Without Claude

Any agent loop has the same three moments: it starts, it receives a message, and at some point its context is reset.

### A command-line agent

The kit's message hook takes JSON on standard input. `session_id` can be any text that stays the same for one session.
Set up the ledger first (`docs/ledger.md` section 7), then, from your project's root:

```
echo '{"session_id": "run-0001", "prompt": "please add a search box"}' | python wrightcrew/ledger/hook.py --config ledger.config.json
# NOT IN THE KIT: tools/memory_hook.py stands for your own program (the origin project's calls)
python tools/memory_hook.py start --size lane --role builder
echo '{"session_id": "run-0001", "trigger": "manual"}' | python tools/memory_hook.py precompact
```

Your loop puts the output of `start` in front of the first prompt, and again after a reset. It puts what the message hook
prints in front of that message. Build the JSON with a JSON library: a real message has quotes and line breaks.

### By hand, or from any script

With the kit's ledger set up: save a message, list what is not logged, and mark one with its ledger id or `none`:

```
python -m wrightcrew.ledger.cli --config "ledger.config.json" inbox add "please add a search box"
python -m wrightcrew.ledger.cli --config "ledger.config.json" inbox list --new
python -m wrightcrew.ledger.cli --config "ledger.config.json" triage 1 none
```

Without the ledger, a text file will do. These commands need git, a POSIX shell (on Windows, Git Bash) and a
`docs/STATE.md` (README quick start). Run them from your project's root; `crew-private` is outside the repo.

**On each user message**, save it first, then act. Put the message between the two `END` lines. **Its first line must
start with `open:`**, or the lists below will not show it; of a longer message they show only that first line. When the
ask is logged in your project, change `open:` to its id, or to `none:` if there was nothing to log.

```
mkdir -p "$HOME/crew-private"
{ date '+%Y-%m-%d %H:%M'; cat; } >> "$HOME/crew-private/inbox.txt" <<'END'
open: please add a search box to the list page
END
```

**At the start of a session**, build a start page and give it to the agent as its first text, or read it yourself:

```
{ echo "# Start page, built $(date '+%Y-%m-%d %H:%M')"
  echo "## Measured"; git log -1 --format='%h %cd %s'; git status --short | head -n 20
  echo "## Messages not logged yet"; grep -n '^open:' "$HOME/crew-private/inbox.txt" | cut -c1-200
  echo "## State file (typed)"; cat docs/STATE.md
} | head -c 9000 > "$HOME/crew-private/start.txt"
```

**Before a context reset**, list what is not logged, with `inbox list --new` above or, for the text file, with
`grep -n '^open:' "$HOME/crew-private/inbox.txt"`. Log it, update the typed state, reset, and build the start page again.

The text file has no numbers, locks or reminder; the kit's ledger has them. Neither builds the measured status block. To
search what is already decided, use the kit's look-up (`docs/retrieval.md` section 13).

## 7. What went wrong or was found in a check, and the rule it produced

| What happened or was found | Rule |
|---|---|
| A time limit was not a limit. A helper had 3.5 s; the call took 25 s, because a process started by the helper kept the output pipe open. | Send helper output to a temp file and end the whole process tree at the limit. Test it with a helper that starts its own slow child. |
| Output over about 10 KB was shown to the model as a 2 KB preview. | Set a size limit under the harness limit. Most important first. Say what was cut. |
| An old status block could pass as fresh when the refresh did not finish. | Print the age. Say on the page that the refresh failed. Never reuse a block that was cut short. If one slow number could not be read, show the last known one with its age. |
| A lock held by another process could delay or drop a message (found by a checker, not seen as a loss). | Save without a lock first; number later. Never remove a lock that is not yours, unless it is old enough to be a crash leftover. |
| A half-written inbox line could block logging or swallow the next message (found by a checker, not seen as a loss). | Keep the bad line, skip it, start the next message on its own line, and never reuse its number. |
| A reminder quoted a character that the Windows code page does not have, and the whole line was lost. | Always write UTF-8 from a hook. |
| A subagent's hand-back was counted as an unlogged user message. | Save text that is not the user's, but mark it so. |
| Sessions rewrote finished work because nothing told them it existed. | The reference library block, and one hint when a message touches that area. |
| Tests about content failed on a busy machine, so a test-only way to raise the time limit was added. A checker then found that a bad value there switched the limit off. | Test content and time limits in separate cases. Check every override, and ignore one that makes no sense. |
| A test of the retrieval tools wrote two made-up notes into the real notes folder (L-57). | Tests get temp folders, always. The hook's tests pass a temp project root to every call. |

## 8. Status

| Part | In the kit today? |
|---|---|
| Memory look-up: `get`, `find`, `check`, `test` | yes, in `wrightcrew/recall/` (v0.6.0); see `docs/retrieval.md` |
| Ledger and inbox, with `inbox add`, `inbox list --new` and `triage` | yes, in `wrightcrew/ledger/` (v0.6.0); see `docs/ledger.md` |
| The gate for changes to the memory notes | yes, in `wrightcrew/gate/` (v0.6.0); see `docs/gate.md` |
| The message hook with the not-logged reminder, and its settings example | yes, `wrightcrew/ledger/hook.py` and `examples/ledger/claude_settings.example.json` |
| The guess at a ledger id, the reference library hint, the hooks at session start, end of turn and before compaction, `sweep` | no |
| The start page in all three sizes, the status script, the plan pointer, the reference library | no |

Check the README for a newer state. This page describes the origin project's hook as read on 2026-12-08: one project, on
Windows, under Claude Code. Its `start` command is made for any harness; nothing here measures it under another one.
