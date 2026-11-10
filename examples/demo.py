"""No-model demo: watch one card go queued -> running -> landed -> review -> reviewed. Nothing is installed; no model runs.

  python examples/demo.py [FOLDER]        # FOLDER defaults to ./wrightcrew-demo and must be missing or empty

It makes FOLDER a throwaway git repo, writes a demo config that runs examples/fake_agent.py through tools/run_lane.example.py,
queues one card (maker `maker-a`, checker `checker-b`), starts the real driver, prints each state change, and stops the driver
once the card is `reviewed`. Takes about 15 seconds. Exit code 0 only if the card reached `reviewed`.
"""
import json, os, shutil, subprocess, sys, time

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER = os.path.join(KIT, "wrightcrew", "driver.py")


def sh(cmd, cwd): return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")


def main(argv):
    d = os.path.abspath(argv[1] if len(argv) > 1 else "wrightcrew-demo")
    if os.path.exists(d) and os.listdir(d): sys.exit(f"{d} is not empty; pass an empty or missing folder")
    os.makedirs(os.path.join(d, "src")); os.makedirs(os.path.join(d, "templates")); os.makedirs(os.path.join(d, "prompts"))
    for c in (["git", "init", "-q"], ["git", "config", "user.email", "demo@example.invalid"], ["git", "config", "user.name", "demo"]): sh(c, d)
    with open(os.path.join(d, "src", "hello.txt"), "w") as f: f.write("hello\n")
    with open(os.path.join(d, ".gitignore"), "w") as f: f.write(".wrightcrew/\nwrightcrew.config.json\n")
    shutil.copy(os.path.join(KIT, "templates", "review_prompt.md"), os.path.join(d, "templates", "review_prompt.md"))
    with open(os.path.join(d, "prompts", "demo.md"), "w") as f: f.write("# Card DEMO-1\nAppend one line to src/hello.txt and commit it.\n")
    sh(["git", "add", "-A"], d); sh(["git", "commit", "-qm", "[DEMO] init"], d)
    cfg = {"repo_root": ".", "runtime_dir": ".wrightcrew/run", "guarded_paths": ["src"], "model": "none",
           "runner": [sys.executable, os.path.join(KIT, "tools", "run_lane.example.py"), "--timeout", "{timeout}", "--log", "{log}",
                      "--launch", "{launch}", "--", sys.executable, os.path.join(KIT, "examples", "fake_agent.py")],
           "lane_timeout_s": 120, "pause_between_lanes_s": 0,
           "roles": {"builder": {"tools": "x"}, "review": {"tools": "x"}, "docs": {"tools": "x"}},
           "review_after_builder": True, "review_template": "templates/review_prompt.md"}
    with open(os.path.join(d, "wrightcrew.config.json"), "w") as f: json.dump(cfg, f, indent=2)
    r = sh([sys.executable, DRIVER, "add", "DEMO-1", "builder", "prompts/demo.md", "--state", "queued", "--maker", "maker-a", "--checker", "checker-b"], d)
    if r.returncode: sys.exit(r.stdout + r.stderr)
    print(f"demo repo: {d}\nstarting the driver (it stops itself when DEMO-1 is reviewed)\n", flush=True)
    p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    qp = os.path.join(d, ".wrightcrew", "run", "queue.json"); seen = {}; ok = False; end = time.time() + 120
    try:
        while time.time() < end and p.poll() is None:
            try:
                with open(qp, encoding="utf-8") as f: items = json.load(f)["items"]
            except (OSError, ValueError): items = []
            for it in items:
                if seen.get(it["id"]) != it["state"]:
                    seen[it["id"]] = it["state"]; print(f"{time.strftime('%H:%M:%S')}  {it['id']:<10} {it['role']:<8} -> {it['state']}", flush=True)
            if seen.get("DEMO-1") == "reviewed": ok = True; break
            time.sleep(1)
    finally:
        os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        with open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w") as f: f.write("demo done")
        try: p.wait(60)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
    print("\n" + sh([sys.executable, DRIVER, "status", "--all"], d).stdout)
    print("git log in the demo repo:\n" + sh(["git", "log", "--oneline"], d).stdout)
    print(("OK: DEMO-1 went queued -> landed -> reviewed.\n" if ok else "FAILED: DEMO-1 did not reach reviewed; see driver.log\n")
          + f"Look around: {os.path.join(d, '.wrightcrew', 'run')} (driver.log, lane_*.log). Delete the folder when done.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
