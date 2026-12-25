# Plan check: <what is planned> · <date, clock> · written by <who>

The planner fills this in before a card goes to a builder, if the card adds or changes a rule that something else must obey (a check, a format, a limit). Save it next to the card, for example `<ID>_plan_check.md`. One open line: the card waits.

In a new project with no records yet, say so in questions 1 and 4, and for question 4 make up a few realistic cases.

## The problem, before any solution
- **The problem in one sentence:** <who is hurt, and how you know>
- **Its root:** <why it happens. Common ones: things come in and never leave; claims are believed without proof; everything passes through one point. If none fits, define the problem again.>
- **Solution:** write it only after the mentor or the user has agreed the two lines above.

## Twelve questions
Each answer is a pasted fact or `file:line`. "Yes" alone does not count.

1. **Done before?** What you searched (records, the user's earlier words) and what you found.
2. **Goal:** which root, why the fix you already have for that root does not cover it, and which measured number this card moves. No number, no lost work, nothing blocked: put it on the backlog ("Not now" in `docs/goals.md`) and do not build it.
3. **Readers:** every reader of a name, field or file that changes, found by a search. Each one is in the write set or shown to need no change.
4. **Real data:** a new rule was tried on all the real items it will meet: how many, how many wrongly refused, how many wrongly let in.
5. **Proven good:** it says "good" only when a chain of proof is complete, never because no fault was found.
6. **Unknown input:** unreadable, cut, empty, future-dated or garbage. It leaves things as they are and says so. It never guesses or deletes. It repairs only files that are wholly generated, by rebuilding them.
7. **Dead or stuck:** every lock, wait and child process has an age or time limit.
8. **No conflict:** every pair of rules in the card can be true at once; "X stays unchanged" does not clash with a new rule.
9. **Test first:** the acceptance test exists, fails now (red), passed with a trial solution, and failed with a broken one.
10. **End to end:** at least one test step goes through the real tools, with no stand-ins.
11. **The user's words** cannot be lost or held back.
12. **Way back:** how to switch it off in one step if it goes wrong when live.

A check fails for a reason that is not on this list? Add a line or sharpen one. Keep at most twelve.

## It is live and it failed: why?
Imagine it is a month from now. At most ten lines.

- <most likely cause, and what would show it early>
