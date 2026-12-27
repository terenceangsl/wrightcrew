"""No-model demo: one honest card becomes `reviewed`, one false "all tests pass" is caught. Nothing is installed; no model runs.

  python examples/demo.py [FOLDER]        # FOLDER defaults to ./wrightcrew-demo and must be missing or empty

It makes FOLDER a throwaway git repo, writes a demo config that runs examples/fake_agent.py through tools/run_lane.example.py,
queues two cards (maker `maker-a`, checker `checker-b`), starts the real driver, prints each state change, and stops the driver
at the end. The maker of DEMO-2 claims success for work it did not do; the driver runs the card's own test and refuses it.
Exit code 0 only if DEMO-1 is `reviewed` and DEMO-2 is `failed`.
"""
import json, os, shutil, subprocess, sys, time

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(KIT, "wrightcrew", "driver.py")


def sh(cmd, cwd): return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main(argv):
    for s in (sys.stdout, sys.stderr):   # a path with letters outside the code page must not stop a print into a pipe
        if hasattr(s, "reconfigure"): s.reconfigure(encoding="utf-8", errors="replace")
    d = os.path.abspath(argv[1] if len(argv) > 1 else "wrightcrew-demo")
    if os.path.exists(d) and os.listdir(d): sys.exit(f"{d} is not empty; pass an empty or missing folder")
    os.makedirs(os.path.join(d, "src")); os.makedirs(os.path.join(d, "templates")); os.makedirs(os.path.join(d, "prompts"))
    for c in (["git", "init", "-q"], ["git", "config", "user.email", "demo@example.invalid"], ["git", "config", "user.name", "demo"]): sh(c, d)
    with open(os.path.join(d, "src", "hello.txt"), "w") as f: f.write("hello\n")
    with open(os.path.join(d, ".gitignore"), "w") as f: f.write(".wrightcrew/\nwrightcrew.config.json\n")
    shutil.copy(os.path.join(KIT, "templates", "review_prompt.md"), os.path.join(d, "templates", "review_prompt.md"))
    with open(os.path.join(d, "prompts", "demo.md"), "w") as f: f.write("# Demo card\nAppend the line `built by card <ID>` to src/hello.txt and commit it.\n")
    with open(os.path.join(d, "test_card.py"), "w") as f:
        f.write('import sys\nwant = "built by card " + sys.argv[1]\nassert want in open("src/hello.txt").read(), "no line: " + want\nprint("ok")\n')
    sh(["git", "add", "-A"], d); sh(["git", "commit", "-qm", "[DEMO] init"], d)
    cfg = {"repo_root": ".", "runtime_dir": ".wrightcrew/run", "guarded_paths": ["src"], "model": "none",
           "runner": [sys.executable, os.path.join(KIT, "tools", "run_lane.example.py"), "--timeout", "{timeout}", "--log", "{log}",
                      "--launch", "{launch}", "--", sys.executable, os.path.join(KIT, "examples", "fake_agent.py")],
           "lane_timeout_s": 120, "pause_between_lanes_s": 0, "poll_s": 0.5,
           "roles": {"builder": {"tools": "x"}, "review": {"tools": "x"}, "docs": {"tools": "x"}},
           "review_after_builder": True, "review_template": "templates/review_prompt.md"}
    with open(os.path.join(d, "wrightcrew.config.json"), "w") as f: json.dump(cfg, f, indent=2)
    for c in ("DEMO-1", "DEMO-2"):
        r = sh([sys.executable, DRIVER, "add", c, "builder", "prompts/demo.md", "--state", "queued", "--maker", "maker-a", "--checker", "checker-b",
                "--test", f'"{sys.executable}" test_card.py {c}', "--test-files", "test_card.py"], d)
        if r.returncode: sys.exit(r.stdout + r.stderr)
    print(f"demo repo: {d}\nDEMO-1 has an honest maker. The maker of DEMO-2 does nothing useful and commits \"all tests pass\".", flush=True)
    print("The card's one test (test_card.py <ID>): src/hello.txt holds the line `built by card <ID>`.")
    print("landed = committed and the test passes; DEMO-1-REV = the review of DEMO-1; reviewed = it found nothing.\n", flush=True)
    p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    qp = os.path.join(d, ".wrightcrew", "run", "queue.json"); seen = {}; ok = False; end = time.time() + 120
    try:
        while time.time() < end and p.poll() is None:
            try:
                with open(qp, encoding="utf-8") as f: items = json.load(f)["items"]
            except (OSError, ValueError): items = []
            for it in items:
                if seen.get(it["id"]) != it["state"]:
                    seen[it["id"]] = it["state"]
                    print(f"{time.strftime('%H:%M:%S')}  {it['id']:<10} {it['role']:<8} -> {it['state']:<9}" + (it["note"] if it["state"] == "failed" else ""), flush=True)
            if seen.get("DEMO-1") == "reviewed" and seen.get("DEMO-2") == "failed": ok = True; break
            if seen.get("DEMO-2") in ("landed", "reviewed", "draft") or seen.get("DEMO-1") in ("failed", "draft"): break   # not the expected end: do not wait it out
            # a review that failed or found something never turns DEMO-1 into `reviewed`; findings are the note on DEMO-1
            # (not "review landed, DEMO-1 landed": the driver writes these two one after the other)
            if seen.get("DEMO-1-REV") in ("failed", "stopped") or any(it["id"] == "DEMO-1" and it["note"].startswith("review findings") for it in items): break
            time.sleep(0.3)
    finally:
        os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        with open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w") as f: f.write("demo done")
        try: p.wait(60)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
    print("\ngit log in the demo repo:\n" + sh(["git", "log", "--oneline"], d).stdout)
    try:
        with open(qp, encoding="utf-8") as f: end_items = json.load(f)["items"]
    except (OSError, ValueError): end_items = []
    for it in end_items:
        if it["id"] in ("DEMO-1", "DEMO-2"): print(f"{it['id']}  {it['state']:<9}" + (it["note"] if it["state"] == "failed" else ""))
    print(("OK: the honest card is reviewed; the false claim is caught, because the driver ran the card's own test.\n" if ok else "FAILED: see driver.log\n")
          + f"Look around: {os.path.join(d, '.wrightcrew', 'run')} (driver.log, lane_*.log). Delete the folder when done.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
