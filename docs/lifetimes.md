# Lifetimes: every record gets an end when it is born

A crew of agents writes much more than it reads back: logs, reports, open items, handoff notes. If nothing has a way out, every look-up, start and clean-up pays for the whole history, and the old items hide the live ones.

In the project this comes from, lane and run logs reached 78 GB (the lead session's own figure, not measured again), and 709 of 995 open items were old. Clean-ups done by hand did not last (seen once).

**Rule:** when you add a new kind of record, write in the same change when it leaves and who decides.

**State of this page:** the rules are a proposal under trial. The kit does **one row** of the table, "Closed items": `python -m wrightcrew.ledger.cli --config <file> archive` moves ledger lines that are done, dropped or superseded to an archive folder `archive_days` (14) after they ended, and `show <id>` still finds them (`docs/ledger.md`). You run it yourself. Rulings in force, decisions and parked ideas stay at any age. No tool in the kit applies the other rows. (`check` and `open` warn `AGED` about some old open lines, counted from the day they were added; that is a warning, not the 30-day rule below.)

## The table

Start values, not measured. Change them to fit your project.

| Kind of record | May leave when | Who decides |
|---|---|---|
| Run and lane logs | 14 days old | the script lists, the user says yes once |
| Card work folders | 30 days after the commit that names the card; the report stays | the same |
| Open asks with no change | 30 days: put in front of the user, not removed | the user |
| Closed items | 14 days after closing: moved to an archive that search still reads | the mentor |
| Handoff log | over a size limit: older entries move to an archive file | the mentor |
| Temp folders of a test | at the end of the test | the test itself |
| **User rulings and decisions** | **never by age** | only the user, by replacing one with a newer one |

## List first, delete only after a yes

1. A listing step walks the folders and **only lists**. It has no delete or move command, and no flag that adds one.
2. Each line gives: path, kind, size, age, why it may leave, or why it is kept.
3. **Kept** whenever something still points to it: tracked by git, named in an open item, an open card or a ruling, quoted as evidence, or held open by a running process.
4. Not certain means kept. Unreadable, dated in the future or gone during the walk: kept, or reported as not read.
5. A walk that hits its time limit says PARTIAL and names what it did not reach. A partial list is never read as "that is all".
6. The user reads the list and says yes or no. Only then does a separate step remove things, preferably by moving them aside first.

## Why age alone is not enough

A rule or a ruling stays true however old it is. A report that proves a closed item is still needed. Age only puts a record on the list; the pointers to it decide whether it may go.

## How to test a listing step, if you write one

- One test per reason to keep: a file with that link is never listed as leaving. Break that reason in the code: the test must fail.
- Compare names, sizes and times of the walked folders before and after: nothing changed.
- Run it on an empty repo whose folders have other names: you should have to change only what you tell it, not its code.

**A better harness would make this unnecessary if** it gave every log and scratch file it creates its own expiry, and could tell which of them your records still point to.
