TASK (checker role, read-only review of ONE landing): review the commit range {commit} (commits: {commits}) for card {id}; write the report, then STOP.

You did not build this. Edit nothing except the report file.

1. `git log --stat {commit}` and `git diff {commit}` on the product paths (the range covers the code commit and its record commits). Read the card it names.
2. Check:
   - (a) flag-OFF behaviour is unchanged;
   - (b) compatibility with stored data and public interfaces (saved files, configs, APIs);
   - (c) correctness: units and timing at the real call site, off-by-one, undefined reads;
   - (d) interactions with recent landings in the same functions;
   - (e) card fidelity: it did what the card says, and nothing extra;
   - (f) test honesty: the new asserts actually exercise the change;
   - (g) the card's acceptance test (`{test}`; files the driver watched: {test_files}). Run it yourself now and write its last line; red is CRITICAL. Did the change touch a helper or a setting that the test uses and that is not among those files? Is there a file that is not committed or that git ignores, and does the result depend on it (`git status --short --ignored`)? Is it a real answer, or written only to please the test? Then answer each with the command or the card line that shows it: is the test unchanged since the planner's commit (`git diff <test commit>..HEAD -- <test path>`)? was it red before the build? did it pass with the trial solution and fail with the broken one? did the card's own commits take only its own line off the list of known failures (`git log -p` on the list)? A "no" is an IMPORTANT finding. "Cannot tell" whether the work only pleases the test is IMPORTANT too; any other "cannot tell" is MINOR. A paper the card never named (a trial or broken solution, a list of known failures) is at most MINOR when it is missing; a red test, a changed test or work that a check proves false stays CRITICAL or IMPORTANT. An untrue sentence in the card's own texts (README, report, commit message) is an IMPORTANT finding; if it is true except in a rare and harmless case, it is MINOR. A card with no test: check the named cases by hand.
3. Write `{report_path}`. **Its first line must be exactly `CLEAN` or `FINDINGS (n)`**; the driver reads it, and a CLEAN review marks the card `reviewed`. MINOR findings alone are CLEAN: list them below that line all the same. Then:
   - for each finding: severity, file:line, the defect, a failure scenario, and a one-line fix.
   Mark each finding CONFIRMED or PLAUSIBLE.
4. If there is an IMPORTANT or CRITICAL finding: also write `{fix_draft_path}`, a fix card draft: the job in a few lines, and what its test must check. The mentor checks it before it is queued.
