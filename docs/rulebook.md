# The rule book: how a lesson leaves it again

`docs/lessons.md` says how a failure becomes a rule. This page says how a rule leaves again: as a check, as one short line, or for good. Without a way out a rule book only grows, and every session pays for its length.

## Small book? Do only this
Under about 6 KB of standing text (what every session reads), do not shorten and do not run a trial. It costs more than it saves. Instead:
1. Mark the protected rules (below).
2. Take out doubles. Where two rules disagree, keep one.
3. Let a person read the old and the new text side by side.

Changing rules without that last step is the harmful half of this page.

A large book but only one agent: do these three, then steps 1, 4, 5 and 6 of the full cycle with a person as the second reader, and no trial. One reading by that person is enough.

## Protected rules
Some rules guard against something rare and severe: money, deleting, publishing, private data, permissions, "ask a person first". Mark them. They stay in the standing text, also when a check exists, until a person says otherwise.
- Quiet is no reason to remove one. It may be quiet because it works.
- No score removes one. Zero failures in 27 runs still leaves room for a true failure rate of about 11 % (three divided by the number of runs).
- An agent that is about to delete something does not search for a rule it has never seen. So look-up is not a place for them.

## Where a lesson belongs
Protected rule? It stays a standing rule. Add row 1 or 2 as well if you can; the text stays. For the others take the first row that fits, and ask one question before rows 1 and 2: does the fault cost more than the upkeep of the check?

| | Place | Fits when | Cost |
|---|---|---|---|
| 1 | **Design**: the wrong action is no longer possible | the tool or the layout can change | building it |
| 2 | **Check**: a script goes red | a script can see the fault | no reading, but upkeep: in one month 119 of 171 test-only commits only repaired old tests (L-72) |
| 3 | **Task card**: a field that must be filled in | it matters for one kind of task | only for that task |
| 4 | **Look-up**: a page found by search, with a pointer | a fact or a rare, harmless case | one line |
| 5 | **Standing rule**: every session reads it | it needs judgement and comes up in most sessions | every session, for ever |
| 6 | **Nowhere**: the incident stays in the log | nobody can name the failure it prevents | none |

Before a check replaces a text, show that it goes red on the old fault and green on the repair (L-38), and that it runs without anybody remembering it. A check that is blind is worse than the rule it replaced.

The person or session that owns the rules file (L-42) decides where a lesson goes and installs the result. A person decides about protected rules.

## When a fault comes back
Do not write the same rule again, only louder. Find out which case it is:

| The rule was... | Then |
|---|---|
| not there | choose a place from the table above |
| there, but this session never got it | repair the way it is delivered |
| there and read, and it failed all the same | move the lesson up to row 1, 2 or 3 |
| there twice, in two versions | remove one |
| right, but the task card was wrong | repair how cards are written, not the worker's rules |

## The full cycle, for a large book
For a book over about 6 KB. Start it when the text is over the size you set, when rules contradict each other, when the same class of fault (faults of one kind) came back three times, or when you change the model: a rule for a weak model may be dead weight for a strong one, and the reverse. (A single new fault still gets its place at once, from the table above. Three is the number for a clean-up.) Never in the middle of a delivery.

1. **Freeze the old text**, with a one-command way back.
2. **Write the cases**: real situations from real failures, with the good answer written down before any run. Write them from the old text, and after step 4 add cases for the gaps you filled. A case must ask for something that the mended text says. If the short text no longer says it, that is a loss, not an unfair case. To claim a gain over the old text, count only the cases that the old text can answer. The session that shortens does not see the cases.
3. **Look for dead rules.** Run a rule's case at least three times with the rule and three times without. If nothing changes, the text was probably not doing the work: end it, write "no effect in n runs" in its row, and look again when the model changes. Not for protected rules.
4. **Mend**: contradictions, doubles, gaps. Do not shorten yet.
5. **Shorten**, from the mended text and the incidents, never from the last summary. A summary of a summary loses a little each time, and nobody sees it. Use your strongest model: a good reader cannot bring back what a weak writer left out.
6. **Walk the text rule by rule.** A rule is one sentence that orders, forbids or limits something. Each gets a row with the old words and the new words side by side, or the reason why it ended and who said so. "Kept" with only a place is not enough. Walk from old to mended, from mended to short, and once back from new to old, because a rule that is new or wider cannot be seen from the old side. Another session does this. Repeat with a new reader until one round finds nothing.
7. **Run the trial**: mended against short, same cases, same prompt, a fresh session per run, a judge who does not know which is which. Look in the logs that each side really read only its own text. Add the old text as a third side only if you want to claim that the change made the work better.
8. **Decide** by the rule you wrote down before:
   - short fails a case that mended passes: use mended;
   - whether mending did harm, this trial does not show; the walk from old to mended must;
   - a run made you change the text: it counts as failed, and the change is tested with a new case;
   - both have full marks: the cases could not tell them apart. Say so, and rely on the walk;
   - a rule without a row, or a protected rule that got weaker without a person's yes: not installed.
9. **Watch real work**: first-check pass rate and failure classes before and after, with the number of tasks. If a class rises, go back first and look for the reason second.

Worksheet: `templates/rule_trial.md`.

## What we measured, and where we did it wrong
One project, the author's private files, few runs. The steps above are what we would do now, not what we did.

| Question | Result |
|---|---|
| Does showing old lessons stop repeats? | Not shown. A small model passed all hidden checks in 3 of 12 runs with lessons and 2 of 12 without. `docs/guidance.md` reports a gain for a local model, together with a recipe and gates and without a control group; so lessons may help as part of a set |
| Why did faults come back? | Of 20 repeats the lesson itself was not shown in at least 16. In 17 the card or the role text did say it in other words. In 8 the card was at fault |
| Does the book help a reviewer? | Not here. A mid-size model named the deciding fault in 5 and 6 of 16 failed builds without our long rule list (two runs), in 4 with them |
| Text or script? | The one failure class with a script fell from 25 % to 6 % of failures. A class that got a lesson text rose from 4 % to 25 %. Not a clean experiment (L-72) |
| Is a short text as good as a long one? | No difference seen: 24 of 24 good answers each, eight cases with three runs. The cases were too easy to tell them apart |
| What does it save? | About 14,000 of 95,000 tokens of reading in the one case measured, for the longest role text |
| Did the score show what was lost? | **No.** The short texts had full marks while four protections were missing or weaker in them. Four more turned up, three of them on pages that no case tested. Four checks did not find everything, and none of them had walked every sentence. A fifth reading of one page found four more rules lost, weaker, contradicted or moved |

Our own mistakes, each of which became a step:
- The old text scored 6 of 24, and we first called the difference a gain. But six of the eight cases asked for rules that were new or changed. It shows that agents follow a changed page, not that they work better (step 2).
- One early run missed the good answer. We added the missing words to the page, ran the case again and did not count the first run (step 8).
- The short text ran with the old general rules still loaded beside it (step 7).
- The sides ran in two sessions with two prompts and two judges, and both judges knew the side (step 7).
- After the runs we put lost lines back and did not run the cases again (step 8).

Not known: whether a shorter book lowers the number of failed tasks. Until somebody measures that, it is a cheaper book, not a better crew.
