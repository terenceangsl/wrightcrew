# The memory gate: agents propose changes to memory, the user approves them

> **v0.6.0 ([RECALL-PORT-4]).** The gate is in the kit: `wrightcrew/gate/`, standard library only, config-driven,
> with an example and tests. The origin project has used its own version since November 2026; this generic form has been run
> on the example and the tests only. Why it is built this way: `docs/retrieval.md` section 8.

## 1. What it is for

Agents write notes for later sessions. A wrong note misleads every one of them, and nobody sees it happen. So a change to
memory is first a **candidate** in a queue. The user reads the candidates as one list, a **batch**, and says yes, "yes
except these", or no. `apply` writes only what the yes names. It is a guard against mistakes, not a lock: section 7 says what
it does not stop.

Three kinds of change go through it:

| Change | What it writes after the yes |
|---|---|
| `add` | one new note file in the notes folder; with `--pin` also a line in the index file |
| `aka` | search phrases for a record, in the phrase file that the look-up reads (`docs/retrieval.md` section 13) |
| `remove` | nothing new: the note is **moved** to `<home>/removed/<date>/`, its index line and its phrases leave with it |

It uses the two other parts of the memory tools: the ledger (`docs/ledger.md`) proves the yes, and the look-up
(`wrightcrew/recall/`) finds what was written.

The steps as a drawing: `docs/retrieval.md` section 8.

## 2. Try it

From the folder that holds this kit (Python 3.9+). It makes one new folder, `gate-demo`, beside the kit; read it and
delete it. The project is the invented tide clock of the ledger example.

Copy the example files and create the ledger. The gate needs no `init`: the first proposal creates its folders.

```
python -c "import shutil; shutil.copytree('examples/ledger', '../gate-demo/tide-clock')"
python -c "import shutil; [shutil.copy('examples/gate/' + f, '../gate-demo/tide-clock') for f in ('gate.config.json', 'lookup.config.json')]"
python -m wrightcrew.ledger.cli --config "../gate-demo/tide-clock/config.json" init
```

An agent proposes a note and the words people will search for. Nothing is in memory yet:

```
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" propose add --name kitchen-time --kind lesson --text "High tide is shown in kitchen time, never in harbour time" --src "s1@2026-05-04 09:30" --pin
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" propose aka --id note:kitchen-time --aka "summer clock offset, one hour wrong"
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" list
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" summary
```

`summary` prints the list for the user, a batch id with its **digest** (a short hash of exactly these changes), and the
commands to run next, ready to copy. In the next block put the two values it printed in place of `<B-ID>` and `<DIGEST>`. The
question goes into the ledger **before** the user is asked: an answer that is older than its question proves nothing. The
user's answer goes into the inbox as it was said; with the ledger's hook that happens by itself.

```
python -m wrightcrew.ledger.cli --config "../gate-demo/tide-clock/config.json" add decision --text "Memory batch <B-ID>/<DIGEST>: 2 change(s), list shown to the user" --default "no change" --veto "no"
python -m wrightcrew.ledger.cli --config "../gate-demo/tide-clock/config.json" inbox add "Yes, keep both the note and the words."
python -m wrightcrew.ledger.cli --config "../gate-demo/tide-clock/config.json" decide V-0001 --by user --answer yes --inbox 1 --quote "keep both the note" --text "Both memory changes approved"
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" apply --batch <B-ID> --decision V-0001
```

Now a later session finds the note by words that are not in it. The last command checks the store:

```
python -m wrightcrew.recall.cli --config "../gate-demo/tide-clock/lookup.config.json" find "one hour wrong"
python -m wrightcrew.gate.cli --config "../gate-demo/tide-clock/gate.config.json" summary --batch <B-ID>
python -m wrightcrew.recall.cli --config "../gate-demo/tide-clock/lookup.config.json" check
```

The look-up prints `SKIPPED` for the index file: it is a list, not a note.

## 3. The commands

All take `--config PATH` before the command.

| Command | What it does | Refused when |
|---|---|---|
| `propose add --name --kind --text --src [--private] [--pin]` | a new note; kind is `statement` or `lesson` | the name is taken or waits already; a value breaks a rule (section 5) |
| `propose aka --id --aka "phrase, phrase"` | search phrases for a record id | the id would have more than 3; a phrase is there already; `note:<name>` does not exist |
| `propose remove --id note:<name>` | a removal | there is no such note |
| `list` | every candidate: id, state, batch, kind, target | |
| `drop C-ID` | takes back a candidate | it is in a batch already |
| `summary` | freezes what is pending into a batch and prints it | a candidate in the queue file is damaged |
| `summary --batch B-ID` | prints a batch again, or how far it got | |
| `summary --batch B-ID --except C-ID,C-ID` | after "yes except these": a new question with its own digest. Add it as a new decision, show it, and get a second answer | an id is not in the batch |
| `reject --batch B-ID` | the user's no. No command takes it back. On a started batch it closes what is not written yet | the batch is finished |
| `apply --batch B-ID --decision V-ID [--except ...]` | writes the approved changes | the yes is not proven **now**, or is not for exactly these changes; the batch was rejected (section 4) |
| `rebind` | after you **moved** the home, the notes folder or the ledger's home: writes the new paths down and prints old and new | the old folder is still there (then it is a copy); a batch is not finished; the config names another ledger, or the notes of another gate home |

Exit codes: 0 done, or nothing to do; 1 refused (`REFUSED:`), stopped half way (`STOPPED:`), or a change failed for good;
2 wrong usage or a refused config.

`--private` marks the note `private: true`: the look-up's `--public` form, the one for cards and workers, never shows it, and
its index line does not show its text. (Other notes show there only if the look-up's config says `"privacy": "public"` for
them.) Private notes are still plain files.

## 4. The proof rule

`apply` asks the ledger's own function, `user_said_yes` (`docs/ledger.md` section 5), and then compares. All of this must hold
**each time it runs**, also when it finishes a batch that was cut short:

- the decision is in the live ledger and the ledger's seal is unbroken. A decision that was edited (a no made a yes, another batch
  id, superseded set back to decided) is refused, and the ledger's `reseal` does not accept it;
- it is owned and decided by the user, with the answer yes; a default, another role or an open question is no yes;
- its quote stands in a message of the inbox, in the part the user typed (nothing inside `<name> ... </name>` tags), looked up
  at that moment;
- that message was saved after the question, and proves no other decision: each batch needs its own answer;
- it is not superseded, and the batch is not rejected. To withdraw a yes, supersede it or `reject` the batch: every `apply` that
  starts after that is refused, whether or not the log says that the batch was started. A run that is already going is not
  stopped: it asks for the yes once, at its start;
- its text names exactly one batch and digest, and they are the ones that would be written **now**. So a yes for one batch never
  opens another, a yes for all never opens a part, and a candidate that was changed after the yes is refused.

**One path for a batch:** waiting, then rejected; or waiting, then started, then finished; or started, then the rest rejected.

- The start is logged before the first change. From then on only the same command can go on with the batch.
- If a run is cut short (a crash, a file held open, a full disk), run the same command again. While the yes still holds, it does what
  is missing and writes nothing twice. `STOPPED:` prints the command; so does `summary --batch B-ID`.
- If the yes was withdrawn half way, the same command is refused. It names the changes that the log has as applied and those it has
  not. Nothing is taken back. Run `reject` to close the batch.
- One log line of `reject` is a no to the whole batch, also when that command was cut short after it. Run it again to finish it.
- `reject` on a started batch gives each change that has no result yet one line in `apply.log`: `rejected` (not applied), or `partly`
  (a cut run had already written some or all of it).
- One batch at a time: no other batch starts, and nothing the started one changes can be proposed, before it is finished or rejected.
- A change that a rule stops fails for good, is logged, and the batch still finishes: `EXISTS` (another note has the name; it is
  never overwritten), `GONE` (the note is not there), `FULL` (the id has its 3 phrases), `NOADD` (the phrases belong to a note that
  this batch was to add, and that `add` failed or was excepted).
- The notes of a batch are added first, whatever the order of the proposals. An old index line for a new note's name is
  replaced by its line, or taken out when the note is not pinned.
- To undo a change, also a partly written one, propose the opposite one. A removed note is in `<home>/removed`; its file name starts with the candidate's id.

## 5. What a value may hold

| Value | Rule |
|---|---|
| `--name` | 3 to 61 lowercase letters, digits and hyphens; not the index file's name, not a Windows device name. So no `..`, no path and no drive letter |
| `--id` | at most 81 letters, digits and `_ . : # -` |
| `--text` | at most 600 characters, one line: a note is one fact |
| `--src` | at most 200 characters, one line; where the proof is. A `path:line` is looked up from the root of the look-up's config |
| `--aka` | at most 250 characters: 3 phrases, each at most 6 words and 80 characters |

No value may hold a tab, a line break, NUL, another control character, a mark that changes the reading direction, or an
invisible or blank character (the list is in `docs/ledger.md` section 3). The refusal names the code point. A
value that breaks a rule is refused with the reason and never cut. The queue is a text file that a hand can edit, so the same
rules are checked again before a batch is shown and before it is written.

## 6. Set it up for your project

1. Set up the ledger first (`docs/ledger.md` section 7) and feed its inbox.
2. Copy `examples/gate/gate.config.json` beside the ledger's config and edit it. Every key is optional:

   | Key | Meaning | Default |
   |---|---|---|
   | `ledger_config` | the ledger's config file | `ledger.config.json` |
   | `home` | the queue, the log `apply.log`, the phrase file `aka.tsv`, the removed notes | the ledger's home plus `-memory` |
   | `notes` | the folder of notes; it may hold notes already, one `<name>.md` each | `<home>/notes` |
   | `index` | the index file in the notes folder | `MEMORY.md` |

   Both folders must be **outside** the project, the config folders and any git repo, and apart from the ledger's home.
   The gate refuses any other place: a commit would publish private notes.
3. The first proposal binds the home, the notes folder and the ledger to each other: an id and the paths in `gate.json`, the same id
   and the home's path in `.gate.json` beside the notes. After that a config with another ledger, another notes folder, or a
   **copy** of the home (a backup) is refused. After you moved a folder, change the config and run `rebind`.
4. Copy `examples/gate/lookup.config.json` too and set `root` to the gate's home: the phrase file must be inside the root.
5. Tell your agents: "never write to the notes folder; propose, show the user the `summary`, and wait". Deny them direct writes to
   both folders, to the ledger's home and to the config files (`docs/permissions.md`). The process that runs `apply` needs write access to the three folders. Use the project's own config for `decide`
   and `apply`. Back the folders up. A restored backup is as old as it is: a `reject` given since is not in it.

## 7. What it does not protect against

**The gate guards against honest mistakes and confused agents. It does not guard against a hand that can write its folders or
build its own config.** The limits, as far as they are known:

- It cannot know who is typing. An agent that can run `inbox add` or the hook, or write to any file in the ledger's home (the inbox,
  the seal), can forge a yes (`docs/ledger.md` section 5).
- A yes is judged with the config of the command that runs. Another config for the same ledger can, for example, leave out a
  `not_user` entry, and then a machine text counts. `apply` with the project's config checks again and refuses that yes.
- It matches words, not meaning. An agent can quote a "go ahead" that was about something else, if it came after the question and
  proves no other decision. The batch id in the decision is the agent's text, not the user's. `inbox show N` shows what the user wrote.
- The rule about tagged text knows paired angle-bracket tags only. Comments, CDATA, encoded brackets (`&lt;`), square-bracket
  tags, code fences and self-closing tags (of names no harness is known to use) in a message the user really sent count as typed.
- Whoever can write to the notes folder can change a note without the gate, and the gate does not notice: notes have no seal.
- Whoever builds a whole new ledger, inbox and gate config on purpose, and copies the ids and paths into them, can make the gate
  write notes that the user never saw. The binding stops a wrong path in a config, not a forger.
- It trusts its own home. No line in `apply.log` replaces the yes. But a hand that edits `apply.log` and the queue can make a finished
  change run again or a batch look finished, and can wipe out a `reject`: a yes that was not superseded then counts again.
  Putting an old backup in the home's place does the same. A `removed` folder that links elsewhere is followed.
- An old ledger file that is put back never brings a withdrawn yes back, also after a `supersede` that was cut short. An old ledger and an
  old ledger home put back together do (`docs/ledger.md` sections 4 and 5).
- `rebind` believes that a folder was moved when nothing is left at its old path.
- It does not judge a note. A false note with a yes is written.
- It asks for the yes once per run. A yes that is withdrawn while `apply` is running does not stop that run.
- A yes to remove names the note, not its content: a note edited after the yes is moved as it is then.
- It refuses the invisible characters listed in `docs/ledger.md` section 3, not every character that shows nothing.
- The leak scan (the look-up's `check`) reads the files on disk, not the staged copy: a private term that is staged and then taken out
  of the file on disk is still committed.
- Phrases cannot be removed by a command. Edit `aka.tsv` by hand.
- One person, one machine. Tested on Windows 11 with temp folders only; CI is set up to run the same tests on Linux and
  has not run on them yet.
