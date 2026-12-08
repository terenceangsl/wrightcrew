# The ledger: what was asked, what was decided, and who said so

> **Unreleased ([RECALL-PORT-3]).** The ledger and the inbox are in the kit: `wrightcrew/ledger/`, standard library
> only, config-driven, with a synthetic example and tests. The origin project has used its own version since November
> 2026; this generic form has been run on the example and the tests only. The gate for memory changes
> asks this ledger for the user's yes (`docs/gate.md`).

## 1. What it is for

A crew of agents loses three things between sessions: what the user asked for, what was decided, and whether the user
or an agent decided it. The ledger keeps each of them as one line in one text file:

```
A-0001 | done | ask | 2026-05-04 09:12 | builder | Compare two ways to show high tide | ev=notes/tide_report.md closed=2026-05-04 from=planner gate=user
```

| Line | Kind | Starts as | Ends as |
|---|---|---|---|
| `A-` | ask: work somebody wants | open | done (with evidence), superseded, or parked when its giver drops it |
| `R-` | ruling: a rule that now holds | decided | superseded |
| `V-` | user decision: a question only the user can settle | open | decided by the user (with proof), or by default after its due date; superseded when the answer is withdrawn or the question reworded |
| `P-` | park: a good idea, not now | parked | superseded |

Nothing is deleted. A line changes its status, and every change goes to a log as old line -> new line.

Next to it is the **inbox**: the user's own messages, numbered, in a file outside the repo. A decision counts as the
user's only when it points at one of those messages and quotes it (section 5).

## 2. Try it

From the folder that holds this kit (Python 3.9+). It makes one new folder, `ledger-demo`, beside the kit; read it and
delete it. The project is invented: a kitchen clock that shows the tide.

Copy the example and create the ledger:

```
python -c "import shutil; shutil.copytree('examples/ledger', '../ledger-demo/tide-clock')"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" init
```

The planner hands the builder an ask. `--gate user` means: look, report, and let nothing follow until the user says yes.
The builder takes it and closes it with the report as evidence:

```
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" add ask --owner builder --from planner --gate user --text "Compare two ways to show high tide"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" take A-0001 --role builder
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" close A-0001 --role builder --ev notes/tide_report.md
```

The planner raises the question. The user answers, and the answer goes into the inbox as it was said:

```
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" add decision --parent A-0001 --text "Show high tide in kitchen time?" --default "no change" --veto "keep harbour time"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" inbox add "Yes, show it in kitchen time. And make the digits bigger some day."
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" inbox list
```

Record the decision with the message's number and a few of its words, then ask for the proof:

```
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" decide V-0001 --by user --answer yes --inbox 1 --quote "show it in kitchen time" --text "The clock shows high tide in kitchen time"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" proof V-0001
```

Now work may follow from the decision. Log the rest of the message too, and say where the message went:

```
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" add ask --owner builder --parent V-0001 --text "Change the clock face to kitchen time"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" add park --owner user --src "inbox 1" --text "Bigger digits on the clock"
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" triage 1 V-0001
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" close A-0002 --ev notes/face_check.md
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" check
python -m wrightcrew.ledger.cli --config "../ledger-demo/tide-clock/config.json" open
```

`check` ends with `check: 0 errors, 0 warnings` and `open` says `(nothing open)`. The ledger now looks like
`examples/ledger/sample_ledger.md`, with your dates. A test runs these commands from this page.

## 3. The commands

Every command is `python -m wrightcrew.ledger.cli --config PATH <command>`. `--help` after a command lists its options.

| Command | What it does | Refused when |
|---|---|---|
| `init` | creates an empty ledger and binds it to its home | either exists already |
| `add ask\|ruling\|park --owner ROLE --text "..."` | adds a line; the tool picks the id and the time | the text is over 240 characters, the role name over 40 or another value over 500; a line break or an invisible character (nothing is cut to fit) |
| `add decision --text "..." --default "..." --veto "..."` | a question for the user: what happens with no answer, and the words that stop it | `--default` or `--veto` is missing |
| `show ID` | the line, what replaced it, what hangs under it | |
| `open [--role ROLE]` | open lines, oldest first, then warnings; with a role, its lines and what waits on the user | |
| `close ID --ev FILE or COMMIT` | open to done | the evidence does not exist; open work hangs under it; a hand-off and you are not its holder; a decision (only `decide` ends it) |
| `supersede OLD --by NEW` | OLD is replaced by NEW | NEW does not exist or is itself replaced; OLD is in the archive; open work hangs under OLD; OLD is gated and NEW is not; OLD is an open decision and NEW is not another open one under the same parent |
| `decide ID --by user ...` | records the user's answer, and a ruling line with the same proof | no proof; the message is older than the question; the message already proves another decision (section 5) |
| `decide ID --by default --text "..."` | applies the default | the due date has not passed, or the decision is on gated work |
| `proof ID` | exit 0 only if the line is the user's yes, checked now | |
| `inbox add`, `inbox list [--new]`, `inbox show N` | the user's messages (section 6) | |
| `triage N ID` or `triage N none` | says where message N was logged | there is no such message or id |
| `take`, `back`, `drop`, `handed` | hand-offs (below) | you are not the holder, or not the giver |
| `check` | the seal, the format, evidence, proof, gaps, what is late; exit 1 on an ERROR | |
| `archive` | moves finished lines (done, dropped, superseded) to the archive folder, `archive_days` after they ended; they cannot be changed there. A ruling in force, a decision and a parked idea stay, at any age | the seal is broken |
| `reseal --reason "..."` | accepts the files as they are, except decisions (section 4) | any user decision (`V-` line) was changed, removed or written by hand; a line claims the user's words without proof |

Exit codes: 0 done; 1 refused (the reason is on stderr, after `REFUSED:`), `check` found an error, or `proof` says no;
2 wrong usage or a refused config.

No text or value may hold an invisible character of this list. Refused are the Unicode categories Cf, Co, Cn and Cs (zero-width and other
format characters, the soft hyphen, private and unassigned ones), and U+034F, U+115F, U+1160, U+17B4, U+17B5, U+180B to U+180F,
U+2800, U+3164, U+FE00 to U+FE0F, U+FFA0 and U+E0100 to U+E01EF. The refusal names the code point. Many emoji contain
U+200D or U+FE0F and are refused too. Wide spaces and a few rare blank symbols are not in the list. A message in the inbox may hold any of them; quote other words of it.

Useful options of `add`: `--due YYYY-MM-DD`, `--when "after the release"`, `--src`, `--spec`, `--parent ID` (hangs the
line under another), and `--lands FILE,FILE` (the files a ruling must reach; `check` warns `UNLANDED` while they are older than
the line).

**Hand-offs.** An ask with `--from ROLE` is handed to its owner. The holder says `take`, then `close` with evidence, or
`back --text "why"`, which returns it to the giver. Only the giver can `drop` it. `handed --role ROLE` shows a giver
what it handed out, worst first: given back, not taken within `untaken_minutes`, overdue, the rest. Your role is
`--role`, or the environment variable `WRIGHTCREW_ROLE`.

**Gated work.** An ask with `--gate user` allows looking and reporting. Under it only a decision can be added, and
under that decision nothing can be added until it is the user's yes. A no, a default, a decision that was replaced and
silence all keep it shut.

## 4. The seal

The ledger is a text file, so anyone can read it and anyone can edit it. The seal makes an edit visible, as long as the home is left alone: the home holds
one SHA-256 hash for each line, one for the comment lines, one for each archive file, and one for each decision by its id. Before each write the tool
compares them. If the ledger file differs, every write is refused and `proof` refuses too, until the file is put right. If
an archive file differs, `archive` and every rule that looks up a parent or a replacement there are refused; an ordinary
`add` still works and does not accept the change.

- `check` names the line. Put it back (`git diff` shows what it was), or fix what you meant to fix.
- `reseal --reason "..."` accepts asks, rulings, parked ideas and comment lines as they are now, and logs every accepted
  line. Read its output; it is the list of what you just approved.
- **`reseal` never re-seals a user decision.** If one decision line (open, decided or superseded, here or in the archive) is not
  exactly as the tool wrote it, is missing, or was added by hand, `reseal` refuses the whole run and names the line. Put
  the line back as it was last written: the last entry for it in `changes.log` in the home has it. If the decision itself is wrong, put it
  back first, then `supersede` it and ask the user again.
- It also never accepts another line that claims the user's words without a matching message in the inbox.
- **A write that was cut short** (the process was killed, or a program holds a file open) is finished by the next command that reads the
  ledger, such as `check`. The tool first writes the whole change to `seal.next` in the home. From then on the change counts, and
  the ledger as it was before does not pass any more. If the old ledger file is still there, or was put back (git, a backup), the next
  command replaces it with the new one. If the file holds anything else, it is left alone and refused; `check` names the lines, and the last
  entries of `changes.log` have the changed ones. Two commands are different, `archive` and `init`:
- **An `archive` that was cut short** is not finished by the next command. It writes the archive files before `seal.next`, so when it stops there,
  or cannot replace the ledger file, the archive differs from its seal: `check` reports errors, and `archive` and every rule that looks
  up a line there are refused. Nothing is lost. Run `reseal --reason "..."`, then `archive` again, then `check`. (Only when it was cut after
  `seal.next` was written does the next command finish it.)
- **An `init` that was cut short** can leave a `LEDGER.md` with no lines and a home that belongs to no ledger. The refusal says so: remove that
  `LEDGER.md` and run `init` again.
- `seal.next` is taken away unused in one case: the command itself could not replace the ledger file. It then says that the ledger was not
  changed. If it cannot take it away either, it says that the change will be made. "Do not repeat the change" means that: run `check`.
- So at no moment do two versions of the ledger pass, and a withdrawn yes stays withdrawn, whatever older version of the **ledger file** is
  put back. An older **home**, or files of one, is another matter (section 5, the last list). If `seal.next` is there and it, or `seal.json`, is
  damaged or of another time, these are refused until the whole home is put back from a backup: `check`, `open`, `show`, `handed`, `proof`,
  `triage`, every command that writes the ledger, and the gate's `apply`. `inbox add`, `inbox list` and `inbox show` still work.
- Every command that reads the ledger can need to finish a write, so `proof`, `check` and `supersede`, and the gate's `apply`, need write
  access to the ledger's home (they take `ledger.lock` there). With a read-only home they are refused.
- A limit: if another program makes `seal.json` unreadable in the very moment of a write, the new seal loses its entries for the archive. No
  yes is gained: `check` then reports the archive, and `reseal` refuses if a decision is in it. Restore the home from its backup.
- If `seal.json` is lost, `reseal` refuses as soon as the ledger has a decision. Restore the home from its backup.
- Line ends do not matter: git may turn LF into CRLF and back. A write keeps the line ends it finds.
- A merge or a checkout that brings another version of the ledger breaks the seal, as it should. Use one ledger in one
  checkout, written on one machine.

**One home, one ledger.** `init` writes a random id into the ledger's header and binds the home to that id and to the
ledger's path. A config that names another ledger with this home is refused, and so is a config that names this ledger
with a home that was made for another one. So a test ledger cannot open this one by mistake. A copy of the home is not told from the
home: never point a config at a backup. When you move the
project folder, change `ledger` in `binding.json` in the home yourself. On a new machine, copy the home over first.

## 5. The user's yes, and its limit

`decide --by user` needs `--inbox N` and `--quote "..."`. It is refused unless all of this holds:

- there is exactly one message with the number N;
- **the message was saved after the question.** `add decision` writes the newest inbox number of that moment on the line
  (`inbox_at=`), and N must be higher. So add the decision first, then ask. (The number decides, not the text. When the same
  words were saved before the question and again after it, with another message between, the second row counts);
- **the message proves no other decision yet,** also when the other decision is superseded or in the archive. Two rows with exactly
  the same text, under 60 seconds apart, can prove only one decision between them. For two questions, get two messages, or ask
  both as one decision;
- the message does not start like a system, task or agent text;
- the quote has at least three words (a word has a letter or a digit), and they stand in that message, in that order, as
  whole words, in the part the user typed. Capital letters and spacing do not matter.

**Text in tags does not count as typed.** A harness puts pastes, reminders, command output and other agents' messages into a
message as blocks: `<name ...> ... </name>`. There is no list of the bad names, because a harness adds new ones. The rule:

- Any paired block is left out, wherever it stands, when its name is letters, digits, `-`, `_` or `:`. Capitals do not matter.
- It runs from the first opening tag of that name to the **last** closing tag of that name, because a block can itself
  contain such tags. Blocks may nest or overlap; all of each is left out.
- An opening tag with no closing tag is ordinary text (`a <b and c`), unless a harness is known to use the name
  (`pasted_content`, `system-reminder`, `agent-message` and others, `MACHINE_TAGS` in `wrightcrew/ledger/config.py`): then
  everything to the end is left out.
- In a message over 20,000 characters, whose end is not saved, everything after the first opening tag is left out.

The cost: a user who types such a tag, for example `<b>go ahead</b>`, cannot be quoted from inside it, nor between two blocks of
one name. Quote words before or after them. No config key changes this rule. Text pasted without tags looks typed to the tool,
unless it starts like a machine text (the built-in list, and `not_user` in the config).

The number and the quote stay on the line, and the check is made again each time somebody asks. `proof ID`, the gate
rule and `check` all look the message up in the inbox at that moment, and compare its number with the question's. A line that only says `decided_by=user` is worth
nothing. `proof` also needs `--answer yes`, the status decided, and an unbroken seal of the ledger file.
To withdraw a yes, `supersede` it, and look whether the command printed the changed line: then `proof` refuses it. A yes never goes to the
archive, so that works at any age.

**Use the project's own config for `decide` and for everything that asks for the yes.** A yes is judged with the config of the command
that runs. A config without the project's `not_user` entries lets more texts count as the user's.

Other tools call the same check: `from wrightcrew.ledger.cli import user_said_yes`, then
`user_said_yes("path/to/config.json", "V-0001")`, which returns the line or raises `Refuse`. Ask each time, also before going on with
work that was cut short.

**What it does not prove.** The tool cannot know who is typing.

- Any process that can run `inbox add`, run the hook by hand or write to the home can put words in the user's mouth.
  The proof stops a careless or confused agent, and a forged line in the repo. It does not stop an agent that forges the
  inbox on purpose. To raise the bar, deny agents write access to the home and the `inbox add` command
  (`docs/permissions.md`), and let only the hook feed it.
- It matches words, not meaning. "go ahead with it" also stands in "do not go ahead with it", and a message about something
  else can be quoted, if it came after the question and proves no other decision. A person or a fresh checker reads the
  message (`inbox show N`) for anything that matters.
- The tag rule knows paired angle-bracket tags only. Comments, CDATA, encoded brackets (`&lt;`), square-bracket
  tags, code fences and self-closing tags (unless a harness is known to use the name) in a message the user really sent count as
  typed.
- The seal is a plain hash, not a secret. Whoever can write to the home can make a new one. Whoever puts an old ledger and an old home
  back together has an old state that passes, with a yes that was withdrawn since.
- `--role` is a claim, not a login. It stops mistakes between agents, not lies.
- The due date is the agent's word. A question added with a date in the past can be settled by default at once (never on
  gated work, and never as a yes).
- A bare "yes" is too short to quote. Ask so that the answer names the thing, or let the user say it in three words.

## 6. Feeding the inbox

The inbox is `inbox.jsonl` in the home: one numbered row per message, with its time, session and way in (`hook` or
`cli`). Rows are only ever added. A message with the same text as the newest row, under 60 seconds later, gets no second
row: it is one message that was captured twice. (So the same words, meant as a second answer, must wait a minute or be
put differently.) Triage marks go to a second file, `triage.jsonl`.

**With Claude Code.** Copy the `hooks` block of `examples/ledger/claude_settings.example.json` into your project's
`.claude/settings.json`, and change the two paths if yours differ. **Wire it in one place only**, not in your user settings as well:
the hook would run twice for each message. On each message you send (the `UserPromptSubmit`
event) `wrightcrew/ledger/hook.py` saves the text. It leaves out messages that tasks or other agents
sent, and a reminder when it is the only tagged block (a message with any other tag is saved whole, and section 5 decides
what counts). It prints one line into the session when earlier messages of that session are not triaged, and one line when a message
could not be saved. It always exits 0, so it never blocks you. **Keep the `; exit 0` at the end of the command:** with
a wrong path the hook never starts, python itself exits 2, and Claude Code takes exit 2 as "block this message". In a second git worktree `$CLAUDE_PROJECT_DIR` is another folder: write the
full path of the one project config there. Try the hook once by hand, from your project's root:

```
echo {"session_id": "try", "prompt": "a first test message"} | python wrightcrew/ledger/hook.py --config ledger.config.json
```

(That line is for cmd; in bash and PowerShell put single quotes around the JSON.) Silence is success; `inbox list` shows the message.

The hook was tested by feeding it the event's JSON, not inside a running Claude Code session.

**With any other agent, or by hand.** `inbox add "the message"` saves one message, and `inbox add -` reads it from
stdin, which is the safe way for long text, quotes and a message that starts with a dash:

```
python -m wrightcrew.ledger.cli --config "ledger.config.json" inbox add - < message.txt
```

(PowerShell has no `<`: use `Get-Content -Raw message.txt | python ...`.) If your agent has an event for a new user message, call this
command from it. If not, the person pastes the messages that decide something.

**Then triage.** `inbox list --new` shows what nobody has logged. For each: `add` the ask or decision if there is one,
then `triage N ID`, or `triage N none` for small talk. `check` warns while any are left.

## 7. Set it up for your project

1. Copy `examples/ledger/config.json` to your project's root as `ledger.config.json` and edit it. Every key is optional:

   | Key | Meaning | Default |
   |---|---|---|
   | `root` | the project folder, relative to the config file | `.` |
   | `ledger`, `archive` | the file and the folder for old lines, relative to `root` | `LEDGER.md`, `ledger_archive` |
   | `home` | the folder for the inbox, the seal and the change log, relative to the config file; `~` works | `~/.wrightcrew/<root name>-<8 digits of its path>` |
   | `user` | the role name of the person whose yes counts | `user` |
   | `roles` | the other role names allowed; leave it out to allow any one word | any |
   | `prefixes` | the id prefix of each kind | `A`, `R`, `V`, `P` |
   | `not_user` | more text starts that mark a message as machine-written | none |
   | `untaken_minutes`, `aged_days`, `archive_days` | when `check` and `open` warn, and when `archive` moves a line | 30 minutes, 7 days, 14 days (days: at most 36500) |

   The example's `home` is beside its folder, so that a try-out stays in one place. For a real project use something
   like `~/.wrightcrew/my-project`.
2. The home must be **outside** the root, the config folder and any git repo. It holds the user's own words, and the
   tool refuses any other place. Back it up: without it no yes can be proven and nothing can be written.
3. Run `init`, wire the inbox (section 6), and name the ledger in your agents' start rules: a tool nobody is told to use
   is not used (L-62). One line is enough: "read `open --role <you>` first; log each ask and decision with `add`; close
   with evidence".
4. The ledger file itself can be committed. **It holds the quotes** (up to 160 characters each) and the texts you write.
   If the repo is public, quote neutral words, or point `ledger` and `archive` at a private folder.
5. To search old lines with the look-up tool, add this source to its config (`docs/retrieval.md` section 13):

```
{"name": "ledger", "path": "LEDGER.md", "reader": "pipe_lines", "id_pattern": "[ARVP]-[0-9]+",
 "columns": ["status", "kind", "time", "owner", "text", "keys"],
 "kind_map": {"A-": "ask", "R-": "ruling", "V-": "decision", "P-": "park"}}
```

## 8. Not ported

The origin project's version also has these. They are left out because they are tied to that project or because the kit
has something simpler:

- the start page generator and the text it puts in front of each session;
- the memory-usage counter;
- lane wiring: ids carried in lane briefs, and a registry of which session has which role (here: `--role`);
- the other hooks (at session start, at stop, before compaction) and the sweep of old transcripts into the inbox;
- bulk import of old lines, and the one-time list that let decisions from before the proof rule count;
- the separate rulings file, marks for memory notes, the "needs a look" flag on a line, size budgets, and the scan for files that cite a replaced line;
- its own word search (here: the look-up tool, section 7 step 5).

Changed on the way: the seal, the inbox and the log live outside the repo (there: in an ignored folder inside it); a home is bound to one ledger;
all ids have the form `X-0001`; only finished lines are
archived, and `close` does not end a decision; the inbox is never rewritten; the locks are operating-system locks, so a crash leaves
none behind; `check` fails a line whose proof no longer holds.

## Limits of this page

- The generic form has been tested on Windows 11 with temp folders only. CI is set up to run the same tests on Linux; it has not run on them yet.
- One person, one machine. Two people, or two machines that both write, are not supported.
- Nothing but `proof` and the gate for memory changes (`docs/gate.md`) calls the proof today.
