# Pacing paid models

Facts from the origin project's unattended week (see L-31, L-33, L-34 in `docs/lessons.md`).

## The two windows
- Subscription limits have a short window (5 hours) and a long one (weekly).
- Paid overflow happens when the short window overflows, even when the weekly figure is low.
  Measured: paid extra usage grew while the weekly figure was 53% (L-31).

## Guards
- Check usage before every wave.
- Waves stop at 60-80% of the short window.
- Scheduled checks only review above 60%.
- A hard tripwire on paid spend.
- Dispatchers wait in one blocking command, not one wake per poll (L-56).

## Watch both windows (L-43)
Extra paid usage also grew when the weekly figure reached 98-100 % (findings file item 9). Read the short window and the weekly figure before every wave.
When either is high: draft, don't launch. Whenever the local model is idle, give it the work (it costs no paid usage, L-34).

## The usage rule (the author's, reconciled 2026-11-10)
- The weekly allowance expires at its reset, so spend it fully; never hoard. Unused allowance is the waste.
- The only margin below 100% of the weekly figure exists because paid overflow is switched on. It guards against paying; it is not a saving rule. If paid overflow is off, there is no margin.
- Never overflow the short window. That is where paid spend came from (L-31).
- Check usage before each heavy job.

## Pattern: draft while the window is full, launch after the reset
- Cheap work (briefs, prompts, reading via a small model) runs at any time.
- Heavy agents (the maker, the fresh checker) wait for the reset.
- Unused weekly allowance expires at the reset, so plan heavy waves for the days before it.

## Routing
| Model | Does |
|---|---|
| Small (Haiku) | bulk reading |
| Mid (Sonnet) | prompts, reviews, drafts, routine fresh checks (L-39) |
| Top (Opus) | the orchestrator; fresh checks of tricky items |
| Local model | all building, suites and long runs (free, one lane at a time) |
