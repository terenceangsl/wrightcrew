"""A fake agent for the no-model demo (examples/demo.py). It reads the task the driver sends on stdin and does the
smallest honest version of the job: a builder card appends a line to src/hello.txt and commits it with the card id;
a review card writes the report file with `CLEAN` as the first line. No model, no network."""
import re, subprocess, sys

sys.stdin.reconfigure(encoding="utf-8"); sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # the driver writes the task as UTF-8
task = sys.stdin.read()
cid = re.search(r"Every commit subject starts with \[([^\]]+)\]", task).group(1)
prompt_path = re.search(r"follow \"(.+?)\" exactly;", task).group(1)
print(f"fake agent: card {cid}, prompt {prompt_path}", flush=True)
if cid.endswith("-REV"):
    prompt = open(prompt_path, encoding="utf-8").read()
    report = re.search(r"Write `([^`]+)`", prompt).group(1)
    with open(report, "w", encoding="utf-8") as f: f.write("CLEAN\nfake review: nothing to flag (this is the demo agent)\n")
    print(f"wrote {report}", flush=True)
else:
    honest = cid != "DEMO-2"   # DEMO-2 plays a maker that claims success for work it did not do
    with open("src/hello.txt", "a", encoding="utf-8") as f: f.write(f"built by card {cid}\n" if honest else "\n")
    subprocess.run(["git", "add", "src/hello.txt"], check=True)
    subprocess.run(["git", "commit", "-q", "-m", f"[{cid}] add a line to src/hello.txt" + ("" if honest else ", all tests pass")], check=True)
    print("committed", flush=True)
