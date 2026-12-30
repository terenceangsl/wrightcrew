# Start: your first card, step by step

The short form is on the [front page](../README.md#start-with-one-card). In this page `<kit>` is the folder of the kit.

## Set up and run

The kit stays in its own folder; two files go into your project. Work in a clone that holds no secrets (`docs/permissions.md`).

1. Copy `wrightcrew.config.example.json` to your project as `wrightcrew.config.json`, and `templates/review_prompt.md` to `templates/`. Add `.wrightcrew/`, `wrightcrew.config.json` and whatever your tests leave behind (Python: `__pycache__/`) to `.gitignore`: leftover files in your code folder fail a card.
2. Edit the config:
   - `guarded_paths`: your code, without the tests.
   - `runner`: the full path of the kit's `tools/run_lane.example.py`, as `"C:/wrightcrew/tools/run_lane.example.py"`, `/` even on Windows; after the `--`, your agent's command line, which gets the job on standard input. The example is for [`pi`](https://pi.dev).
   - `health_url`: your model server, or delete the line.
   - `model` and `roles.review.model`: set both before your first card, or delete the second to use one for both.
3. Write the code to start from, the test and the job, and commit them. A small example:

   `src/greet.py`

   ```python
   def greet(name):
       return "Hello, " + name
   ```

   `tests/test_fix1.py` (red today, because `shout` does not exist)

   ```python
   import pathlib, sys
   sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
   from greet import shout
   assert shout("Ann") == "HELLO, ANN!"
   ```

   `prompts/fix-1.md`

   ```text
   Add shout(name) to src/greet.py: what greet(name) returns, in capitals, with "!" at the end.
   The test is tests/test_fix1.py.
   ```

4. Queue the card and start the driver, in your project's folder and in your own terminal, never through an agent:

```
python "<kit>/wrightcrew/driver.py" add FIX-1 builder "prompts/fix-1.md" --state queued --maker small-model --checker large-model --test "python tests/test_fix1.py" --test-files "tests/test_fix1.py"
python "<kit>/wrightcrew/driver.py" run
```

`--test-files` names what the agent must not change: the test, its helpers and settings.

In a second terminal, `python "<kit>/wrightcrew/driver.py" status --all` shows each card, the `add` line with a new id queues the next, and `python "<kit>/wrightcrew/driver.py" stop` ends the run (if a stop file of your own is in the way, `run` names it). Between two jobs the driver waits a minute (`pause_between_lanes_s`). Two failed cards in a row stop the building even if they left no commit: read their notes, then run `python "<kit>/wrightcrew/driver.py" reset-streak`.

**One failed card that left a commit, or one review with findings, stops all further building until a person acts**, so ten cards queued for the night can end after the first; `status` says why and what to do.

A card that stays `landed` with `review findings: <file>`: read that file; a draft of the fix card lies beside it. Write the fix card as in step 3 under a new id and add it with `--fixes FIX-1`. When it is `reviewed` and the first card's test still passes, the driver settles the first. Did you check the work yourself, or take it back with `git revert`? Then say so:

```
python "<kit>/wrightcrew/driver.py" settle FIX-1 --why "<what you saw>"
```

## What each state tells you

| State | What it tells you |
|---|---|
| `landed` | the agent committed under the card's id, left no half-done files, did not touch the files of the test, and the test passes; if its program ended with an error, the note says so |
| `reviewed` | the same, and the second run found nothing important; small remarks stand in its report, in `.wrightcrew/run/reviews/` |
| `failed` | not done; the reason stands beside it. A false claim leaves its commit, and no other card starts on top of it: `status` names the ways out |
| `stopped` | the agent said that the card cannot be met, and changed nothing |
| `draft` | not started: its test already passes, or the card waits for you |

None of this proves that your test asks the right question: an answer written only to please the test passes too. That is why the strong side writes the card and the test. A card without a test still runs, but then only its commit is checked, and `status --all` says `no test named`.
