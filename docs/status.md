# Status: trials, open points, the way to 1.0

## Trials with this kit

A 2026-12-26 trial drove two Claude models through a home-made bridge: three cards, one small project.

A 2026-12-27 trial drove one local model (35B) as builder and reviewer through three agent programs (pi, omp, Hermes), one run each with the same two tiny cards. All six results were right: three times the change was built and reviewed, and three times the agent saw that the card contradicted its test and changed no code. omp and Hermes each needed their own `runner` line in the config, and each run needed one manual step after `stop`, a fault fixed since ([WCSTOP-1]). Longer work with a local model from this kit is not shown yet.

## Open points and limits

- **Not done yet.** No second project uses it, and the ledger and the gate have not run on a real project's data in this form. Version 1.0 needs four things with evidence, none fully met: the driver has run real models from this kit (so far only the small trials above); the memory part is whole; someone other than the author has followed the front page from a fresh clone; the project it came from runs on the kit instead of its own copies.
- **Limits.** `--maker` and `--checker` are names that you type; the driver only checks that they differ, so keep the agents in a clone or account of their own. The driver starts the test command itself, so code that an agent wrote runs with your rights. An agent that can write to the ledger's inbox can forge your yes (`docs/ledger.md` section 5), and the memory gate stops mistakes, not a process that can write to its folders (`docs/gate.md` section 7).

The test counts stand on the [front page](../README.md#status).
