"""Smoke tests for wrightcrew/driver.py: throwaway git repos plus a fake runner. No model, no network.

  python tests/smoke_test.py          # prints one ok/FAIL line per case, exits 1 on any FAIL

Each case replays a defect a checker reproduced (C-1, C-2, I-1, I-2, I-5, I-7) or a core path.
"""
import atexit, json, os, re, shutil, stat, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
DRIVER = os.path.join(HERE, "..", "wrightcrew", "driver.py")
REVIEW_TPL = os.path.join(HERE, "..", "templates", "review_prompt.md")

FAKE = r'''
import os, re, subprocess, sys, time
launch, log = sys.argv[1], sys.argv[2]
t = open(launch, encoding="utf-8").read()
cid = re.search(r"Every commit subject starts with \[([^\]]+)\]", t).group(1)
own = f"mode_{cid}.txt"   # one card's own mode wins over the repo's
mode = open(own).read().strip() if os.path.exists(own) else open("mode.txt").read().strip() if os.path.exists("mode.txt") else "land"
is_review = bool(re.search(r"-REV\d*$", cid))
def commit(msg, path="src/a.txt"):
    open(path, "a", encoding="utf-8").write(cid + "\n")
    subprocess.run(["git", "add", path]); subprocess.run(["git", "commit", "-qm", msg])
if len(sys.argv) > 3: open("models.txt", "a").write(cid + " " + " ".join(sys.argv[3:]) + "\n")
if mode == "exit3":          sys.exit(3)
if mode.endswith(("_exit1", "_exit124")) and not is_review:   # the agent's program ends with an error after its commit
    how, code = mode.split("_exit")
    if how == "lie": commit(f"[{cid}] done", "notes.txt")
    else: commit(f"[{cid}] landed")
    if how == "bend": open("tests/t.py", "w").write("print('ok')\n"); subprocess.run(["git", "add", "tests"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] test"])
    if how == "dirty": open("src/notes.tmp", "w").write("x")
    open(log, "w").write("ok"); sys.exit(int(code))
if cid.startswith("REFILL-"):
    pass   # a refill lane that writes nothing
elif is_review:
    t = open(re.search(r"follow \"(.+?)\" exactly;", t).group(1), encoding="utf-8").read()   # the review prompt file
    rp = re.search(r"(\.wrightcrew[\\/]run[\\/]reviews[\\/][^\s`]+-REV\d*\.md)", t).group(1)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    if mode == "review_writes_code": commit(f"[{cid}] oops")
    if mode.startswith("rev_") and not os.path.exists("rev_started"):   # the first review hangs until it is ended
        if mode == "rev_writes_hang": commit(f"[{cid}] oops")
        open("rev_started", "w").write("x"); time.sleep(600)
    if mode == "r_none": sys.exit(0)
    bad_now = mode == "r_bad_once" and not os.path.exists("bad_once")
    if bad_now: open("bad_once", "w").write("x")
    open(rp, "w").write("UNCLEAN: 2 defects\n" if mode == "review_unclean" else "# CLEAN\n" if bad_now else "FINDINGS (1)\n" if mode == "r_findings" else "CLEAN\n")
    if mode == "r_exit3": sys.exit(3)
elif mode == "untagged":       commit("some work")
elif mode == "eats_template":  commit(f"[{cid}] landed"); os.remove("templates/review_prompt.md")
elif mode == "crash":          # the driver dies while the lane runs
    commit(f"[{cid}] half"); os.kill(int(open(".wrightcrew/run/driver.pid").read()), 15 if os.name == "nt" else 9)
elif mode == "settles":        # an agent that tries to answer for its own work
    commit(f"[{cid}] landed")
    drv = open("driver_path.txt", encoding="utf-8").read()
    for a in (["settle", "OLD", "--why", "x"], ["set-state", "OLD", "reviewed"], ["reset-streak"]):
        r = subprocess.run([sys.executable, drv, *a], capture_output=True, text=True)
        open("lane_cli.txt", "a").write(f"{r.returncode} {(r.stdout + r.stderr).strip()}\n")
elif mode in ("land", "review_writes_code", "review_unclean", "rev_hang", "rev_writes_hang"): commit(f"[{cid}] landed")
elif mode == "unicode":        commit(f"[{cid}] landed ❌→ ok")
elif mode == "land_record":    commit(f"[{cid}] code"); commit(f"[{cid}] RECORD", "notes.txt")
elif mode == "conflict_text":  commit(f"[{cid}] landed; earlier CARD-CONFLICT resolved")
elif mode == "conflict":       open("notes.txt", "a").write("x"); subprocess.run(["git", "add", "notes.txt"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] CARD-CONFLICT: bad card"])
elif mode == "conflict_src":   commit(f"[{cid}] wip"); commit(f"[{cid}] CARD-CONFLICT: bad card", "notes.txt")
elif mode == "hang":           time.sleep(600)
elif mode == "commit_hang":    commit(f"[{cid}] half"); open("hang_on", "w").write("x"); time.sleep(600)
elif mode == "lie":            commit(f"[{cid}] done, test 3/3 green", "notes.txt")   # says done, src unchanged
elif mode == "bend":           open("tests/t.py", "w").write("print('ok')\n"); commit(f"[{cid}] code"); subprocess.run(["git", "add", "tests"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] test"])
elif mode == "new_file":       commit(f"[{cid}] code"); open("tests/skip_all.txt", "w").write("")
elif mode == "del_file":       commit(f"[{cid}] code"); os.remove("tests/helper.txt")
elif mode == "leaves_file":    commit(f"[{cid}] landed"); open("src/notes.tmp", "w").write("x")
elif mode == "edit_left":      open("src/cov.dat", "a").write("lane")
elif mode == "drop_left":      os.remove("src/cov.dat")
elif mode == "shim":           commit(f"[{cid}] done", "notes.txt"); open("python.cmd", "w").write("@exit /b 0\n")
open(log, "w").write("ok")
'''

def rmtree(d):
    """git object files are read-only on Windows; clear the bit and retry."""
    def onerr(fn, path, _exc):
        os.chmod(path, stat.S_IWRITE); fn(path)
    shutil.rmtree(d, onerror=onerr)

# Every folder of this run, and of the processes it starts, is made in one folder that is removed at the end, pass or fail.
BASE = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
tempfile.tempdir = os.environ["TMP"] = os.environ["TEMP"] = os.environ["TMPDIR"] = BASE

def clean():
    for _ in range(50):   # Windows: a process that was just killed may hold its folder for a moment
        try: rmtree(BASE)
        except OSError: pass
        if not os.path.exists(BASE): return
        time.sleep(0.2)

atexit.register(clean)   # also after Ctrl+C or an error outside the cases

def sh(cmd, cwd, **kw):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)

def make_repo(runner=None, refill=False):
    runner = runner or sys.executable   # I10: where only `python3` exists, a bare "python" fails
    d = None
    d = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
    os.makedirs(os.path.join(d, "src")); os.makedirs(os.path.join(d, "templates")); os.makedirs(os.path.join(d, "prompts"))
    for c in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"], ["git", "config", "user.name", "t"],
              ["git", "config", "core.autocrlf", "false"]): sh(c, d)
    open(os.path.join(d, "src", "a.txt"), "w").write("a\n"); open(os.path.join(d, "notes.txt"), "w").write("n\n")
    sh(["git", "add", "-A"], d); sh(["git", "commit", "-qm", "init"], d)
    open(os.path.join(d, "fake_runner.py"), "w", encoding="utf-8").write(FAKE)
    shutil.copy(REVIEW_TPL, os.path.join(d, "templates", "review_prompt.md"))
    open(os.path.join(d, "prompts", "p.md"), "w").write("do it")
    cfg = {"repo_root": ".", "guarded_paths": ["src"], "runner": [runner, "fake_runner.py", "{launch}", "{log}"],
           "roles": {"builder": {"tools": "b"}, "review": {"tools": "r"}, "docs": {"tools": "d"}},
           "review_after_builder": True, "review_template": "templates/review_prompt.md", "pause_between_lanes_s": 0}
    if refill: cfg["refill_prompt"] = "prompts/p.md"
    json.dump(cfg, open(os.path.join(d, "wrightcrew.config.json"), "w"))
    return d

def drv(d, *args, timeout=120):
    return sh([sys.executable, DRIVER, *args], d, timeout=timeout)

def run_until_idle(d, seconds=40):
    """Start the driver, wait until it logs 'nothing runnable', then stop it."""
    p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    logf = os.path.join(d, ".wrightcrew", "run", "driver.log"); end = time.time() + seconds
    while time.time() < end and p.poll() is None:
        if os.path.exists(logf) and "nothing runnable" in open(logf, encoding="utf-8").read(): break
        time.sleep(0.5)
    open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w").write("x")
    try: p.wait(30)
    except subprocess.TimeoutExpired: p.kill()
    return json.load(open(os.path.join(d, ".wrightcrew", "run", "queue.json"), encoding="utf-8"))

def state(q, i): return next(x for x in q["items"] if x["id"] == i)

results = []
def case(name, fn):
    d = None
    try:
        d = fn(); results.append(("SKIP" if d == "SKIP" else "ok", name))
    except AssertionError as e:
        results.append(("FAIL", f"{name}: {e}"))
    except Exception as e:  # noqa: BLE001
        results.append(("FAIL", f"{name}: {type(e).__name__}: {e}"))

def with_repo(mode, setup):
    d = make_repo(); open(os.path.join(d, "mode.txt"), "w").write(mode)
    try: return setup(d)
    finally: rmtree(d)

def t_guard():
    def s(d):
        r = drv(d, "add", "A", "builder", "prompts/p.md", "--state", "queued")
        assert "without --checker" in r.stderr + r.stdout, "unchecked builder was queued"
        assert drv(d, "add", "A", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model").returncode == 0
        r = drv(d, "add", "A", "builder", "prompts/p.md")
        assert "already exists" in r.stderr + r.stdout, "duplicate id accepted"
        r = drv(d, "add", "bad id", "builder", "prompts/p.md")
        assert "bad id" in r.stderr + r.stdout, "bad id accepted"
    return with_repo("land", s)

def t_land_and_review():
    def s(d):
        drv(d, "add", "A", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        drv(d, "add", "B", "builder", "prompts/p.md", "--state", "draft")
        q = run_until_idle(d)
        assert state(q, "A")["state"] == "reviewed", f"A is {state(q, 'A')['state']}"
        assert state(q, "A-REV")["state"] == "landed", f"A-REV is {state(q, 'A-REV')['state']}"
        assert state(q, "B")["state"] == "draft", "draft ran"
    return with_repo("land", s)

def t_unicode():   # C-1
    def s(d):
        drv(d, "add", "U", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "U")["state"] in ("landed", "reviewed"), f"U is {state(q, 'U')['state']}"
    return with_repo("unicode", s)

def t_missing_runner():   # C-2
    d = make_repo(runner="no_such_runner_exe_xyz")
    try:
        drv(d, "add", "M", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "M")["state"] == "failed", f"M is {state(q, 'M')['state']} (should be failed, not stuck running)"
    finally: rmtree(d)

def t_review_range():   # I-1
    def s(d):
        drv(d, "add", "R", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert len(state(q, "R")["commits"]) == 2, f"commits {state(q, 'R')['commits']}"
        body = open(os.path.join(d, ".wrightcrew", "run", "prompts", "R-REV.md"), encoding="utf-8").read()
        shas = state(q, "R")["commits"]
        assert f"..{shas[-1]}" in body and all(c in body for c in shas), "review prompt does not carry the card's commit range"
    return with_repo("land_record", s)

def t_conflict_text():   # I-2
    def s(d):
        drv(d, "add", "C", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "C")["state"] in ("landed", "reviewed"), f"C is {state(q, 'C')['state']}"
    return with_repo("conflict_text", s)

def t_conflict():
    def s(d):
        drv(d, "add", "K", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "K")["state"] == "stopped", f"K is {state(q, 'K')['state']}"
    return with_repo("conflict", s)

def t_review_readonly():   # I-7
    def s(d):
        drv(d, "add", "W", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "W-REV")["state"] == "failed", f"W-REV is {state(q, 'W-REV')['state']}"
    return with_repo("review_writes_code", s)

def t_stop_kills_lane():   # I-5
    def s(d):
        drv(d, "add", "H", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(8); open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w").write("x")
        p.wait(60)
        q = json.load(open(os.path.join(d, ".wrightcrew", "run", "queue.json"), encoding="utf-8"))
        assert state(q, "H")["state"] == "failed", f"H is {state(q, 'H')['state']}"
        assert "stop file" in state(q, "H")["note"], state(q, "H")["note"]
    return with_repo("hang", s)

def t_refill_empty_queue():   # v0.2 CRITICAL: refill crashed the driver
    d = make_repo(refill=True)
    try:
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logf = os.path.join(d, ".wrightcrew", "run", "driver.log"); end = time.time() + 40; text = ""
        while time.time() < end:
            text = open(logf, encoding="utf-8").read() if os.path.exists(logf) else ""
            if "nothing runnable" in text: break
            time.sleep(0.5)
        alive = p.poll() is None
        open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w").write("x"); p.wait(30)
        assert "REFILL rc=0" in text, "no 'REFILL rc=0' in the log"
        assert "nothing runnable" in text and alive, "driver died after the refill lane"
    finally: rmtree(d)

def t_review_unclean():   # v0.2 IMPORTANT: substring verdict
    def s(d):
        drv(d, "add", "N", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        assert state(q, "N")["state"] == "landed", f"N is {state(q, 'N')['state']} (UNCLEAN must not mark reviewed)"
        assert "review findings" in state(q, "N")["note"], state(q, "N")["note"]
    return with_repo("review_unclean", s)

def t_self_check_refused():   # W-02
    def s(d):
        r = drv(d, "add", "SELF", "builder", "prompts/p.md", "--state", "queued", "--maker", "large-model", "--checker", "large-model")
        assert r.returncode == 1, f"maker==checker accepted (rc {r.returncode})"
        r = drv(d, "add", "SELF2", "builder", "prompts/p.md", "--state", "queued", "--maker", "Large-Model", "--checker", " large-model ")
        assert r.returncode == 1, "case/space variant accepted"
        drv(d, "add", "D", "builder", "prompts/p.md", "--maker", "large-model")
        r = drv(d, "set-state", "D", "queued", "--checker", "LARGE-MODEL")
        assert r.returncode == 1, f"set-state queued with checker==maker accepted (rc {r.returncode})"
        assert drv(d, "set-state", "D", "queued", "--checker", "small-model").returncode == 0, "a different checker was refused"
    return with_repo("land", s)

def t_lock_empty_pid():   # W-04: an empty driver.pid is LOCKED, never deleted
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(rd)
        pf = os.path.join(rd, "driver.pid"); open(pf, "w").close()
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try: out, _ = p.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill(); p.communicate(); raise AssertionError("run did not abort on an empty driver.pid")
        assert p.returncode != 0 and "ABORT" in out and "recover" in out, f"rc {p.returncode}: {out!r}"
        assert os.path.exists(pf), "the empty driver.pid was deleted"
    return with_repo("land", s)

def t_lock_not_deleted_by_other():   # W-04: finally deletes driver.pid only if it holds our pid
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); pf = os.path.join(rd, "driver.pid"); logf = os.path.join(rd, "driver.log")
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.time() + 30
        while time.time() < end and not (os.path.exists(logf) and "START" in open(logf, encoding="utf-8").read()): time.sleep(0.3)
        assert os.path.exists(pf), "driver did not start"
        open(pf, "w").write(str(os.getpid()))          # another LIVE pid (this test process) now owns the lock
        open(os.path.join(rd, "STOP"), "w").write("x")
        try: p.wait(40)
        except subprocess.TimeoutExpired: p.kill(); p.wait(); raise AssertionError("driver did not stop")
        assert os.path.exists(pf) and open(pf).read().strip() == str(os.getpid()), "driver deleted a lock it does not own"
    return with_repo("land", s)

def t_warn_missing_guarded():   # W-11
    d = make_repo()
    try:
        cfgp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cfgp))
        c["guarded_paths"] = ["src", "no_such_dir"]; json.dump(c, open(cfgp, "w"))
        run_until_idle(d, seconds=15)
        text = open(os.path.join(d, ".wrightcrew", "run", "driver.log"), encoding="utf-8").read()
        assert "WARNING: guarded path 'no_such_dir' does not exist" in text, "no warning in the log"
        assert "guarded path 'src'" not in text, "warned about an existing path"
    finally: rmtree(d)

def t_status_ascii():   # W-14
    def s(d):
        r = drv(d, "status")
        assert r.returncode == 0 and "·" not in r.stdout and all(ord(ch) < 128 for ch in r.stdout), f"non-ASCII in status: {r.stdout!r}"
    return with_repo("land", s)

def t_queue_needs_maker():   # V-04
    def s(d):
        r = drv(d, "add", "NM", "builder", "prompts/p.md", "--state", "queued", "--checker", "large-model")
        assert r.returncode == 1 and "maker" in r.stderr + r.stdout, f"queued add without --maker accepted (rc {r.returncode})"
        drv(d, "add", "NM2", "builder", "prompts/p.md")
        r = drv(d, "set-state", "NM2", "queued", "--checker", "large-model")
        assert r.returncode == 1, f"set-state queued on an item with no maker accepted (rc {r.returncode})"
        assert drv(d, "add", "NM3", "docs", "prompts/p.md", "--state", "queued").returncode == 0, "docs item wrongly needs a maker"
    return with_repo("land", s)

def t_status_stale_lock():   # V-07
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(rd)
        open(os.path.join(rd, "driver.pid"), "w").close()
        r = drv(d, "status")
        assert "stale lock" in r.stdout and "recover" in r.stdout, f"no stale-lock hint: {r.stdout!r}"
        open(os.path.join(rd, "driver.pid"), "w").write("not-a-pid")
        assert "stale lock" in drv(d, "status").stdout, "garbage pid not flagged"
    return with_repo("land", s)

def t_lock_released_on_early_error():   # V-08
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(os.path.join(rd, "driver.log"))   # log() will raise
        r = drv(d, "run", timeout=30)
        assert r.returncode != 0, "run should fail when driver.log cannot be written"
        assert not os.path.exists(os.path.join(rd, "driver.pid")), "lock left behind after an early exception"
    return with_repo("land", s)

def t_recover_foreign_pid():   # V-05: a live pid that is not a driver (reused pid) does not block recover
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(rd); pf = os.path.join(rd, "driver.pid")
        fp = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            open(pf, "w").write(str(fp.pid))
            r = drv(d, "recover")
            assert r.returncode == 0 and not os.path.exists(pf), f"recover refused a non-driver pid (rc {r.returncode}): {r.stdout!r} {r.stderr!r}"
        finally: fp.kill(); fp.wait()
    return with_repo("land", s)

def t_recover_owner_check():   # V-06: recover deletes driver.pid only if it still holds the value it read
    import contextlib, io
    drv_dir = os.path.dirname(os.path.abspath(DRIVER)); had_mod = "driver" in sys.modules; old_path = list(sys.path)   # W2-07
    sys.path.insert(0, drv_dir)
    import driver as D
    d = make_repo(); old_cwd = os.getcwd(); old_rec = D.reconcile; old_argv = sys.argv
    try:
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(rd); pf = os.path.join(rd, "driver.pid")
        open(pf, "w").write("999999999")                    # dead pid
        def racing_reconcile(cfg): open(pf, "w").write("424242")   # a new driver takes the lock during recover
        D.reconcile = racing_reconcile; os.chdir(d); sys.argv = ["driver.py", "recover"]
        try:
            with contextlib.redirect_stdout(io.StringIO()): D.main()   # W2-07: keep driver output out of the suite output
        except SystemExit as e: assert e.code not in (0, None), f"recover reported success after the lock changed (code {e.code})"
        assert os.path.exists(pf) and open(pf).read() == "424242", "recover deleted a driver.pid whose value changed"
    finally:
        D.reconcile = old_rec; sys.argv = old_argv; os.chdir(old_cwd); rmtree(d)
        sys.path[:] = old_path
        if not had_mod: sys.modules.pop("driver", None)

def t_queue_lock_stale_breaker():   # D-1: the stale breaker must not delete a live lock that replaced the one it judged
    drv_dir = os.path.dirname(os.path.abspath(DRIVER)); had_mod = "driver" in sys.modules; old_path = list(sys.path)
    sys.path.insert(0, drv_dir)
    import driver as D
    d = make_repo(); old_pa = D.pid_alive; old_spins = getattr(D.QueueLock, "SPINS", None)
    try:
        cfg = {"runtime_dir": os.path.join(d, ".wrightcrew", "run")}; os.makedirs(cfg["runtime_dir"])
        lk = os.path.join(cfg["runtime_dir"], "queue.lock"); live = str(os.getpid()) + "\n"   # newline marks waiter B's file
        open(lk, "w").write("999999999"); os.utime(lk, (time.time() - 120, time.time() - 120))   # stale, dead pid
        def racing_pid_alive(pid):   # waiter B replaces the lock while waiter C is still deciding
            os.remove(lk); open(lk, "w").write(live); return False
        D.pid_alive = racing_pid_alive; D.QueueLock.SPINS = 3
        try:
            with D.QueueLock(cfg): raise AssertionError("waiter C entered while waiter B's live lock existed")
        except SystemExit: pass   # gave up: acceptable
        assert os.path.exists(lk) and open(lk).read() == live, "the stale breaker deleted a live lock"
    finally:
        D.pid_alive = old_pa; rmtree(d)
        if old_spins is not None: D.QueueLock.SPINS = old_spins
        sys.path[:] = old_path
        if not had_mod: sys.modules.pop("driver", None)

def t_queue_lock_link_error():   # C3-01: any os.link failure while putting back a live lock must alarm and keep the live holder
    drv_dir = os.path.dirname(os.path.abspath(DRIVER)); had_mod = "driver" in sys.modules; old_path = list(sys.path)
    sys.path.insert(0, drv_dir)
    import driver as D
    d = make_repo(); old_pa = D.pid_alive; old_link = os.link; old_spins = getattr(D.QueueLock, "SPINS", None)
    try:
        cfg = {"runtime_dir": os.path.join(d, ".wrightcrew", "run")}; os.makedirs(cfg["runtime_dir"])
        lk = os.path.join(cfg["runtime_dir"], "queue.lock"); live = str(os.getpid()) + "\n"
        open(lk, "w").write("999999999"); os.utime(lk, (time.time() - 120, time.time() - 120))
        def racing_pid_alive(pid):
            os.remove(lk); open(lk, "w").write(live); return False
        def no_link(a, b): raise OSError("hard links not supported")
        D.pid_alive = racing_pid_alive; os.link = no_link; D.QueueLock.SPINS = 3
        try:
            with D.QueueLock(cfg): raise AssertionError("waiter C entered after the put-back failed")
        except SystemExit: pass
        claimed = [f for f in os.listdir(cfg["runtime_dir"]) if ".stale." in f]
        assert claimed and open(os.path.join(cfg["runtime_dir"], claimed[0])).read() == live, "the live lock content was lost"
    finally:
        D.pid_alive = old_pa; os.link = old_link; rmtree(d)
        if old_spins is not None: D.QueueLock.SPINS = old_spins
        sys.path[:] = old_path
        if not had_mod: sys.modules.pop("driver", None)

def t_live_driver_blocks():   # W2-03: a REAL live driver still blocks a second run and recover, and status says RUNNING
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run"); pf = os.path.join(rd, "driver.pid"); logf = os.path.join(rd, "driver.log")
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.time() + 30
            while time.time() < end and not (os.path.exists(logf) and "START" in open(logf, encoding="utf-8").read()): time.sleep(0.3)
            assert os.path.exists(pf), "driver did not start"
            pid = open(pf).read().strip()
            r = drv(d, "run", timeout=60)
            assert r.returncode != 0 and "already running" in r.stdout + r.stderr, f"second run not refused (rc {r.returncode}): {r.stdout!r} {r.stderr!r}"
            r = drv(d, "recover", timeout=60)
            assert r.returncode == 1, f"recover on a live driver gave rc {r.returncode}: {r.stdout!r} {r.stderr!r}"
            assert os.path.exists(pf) and open(pf).read().strip() == pid, "recover touched a live driver's driver.pid"
            assert f"RUNNING pid {pid}" in drv(d, "status", timeout=60).stdout, "status does not say RUNNING"
        finally:
            open(os.path.join(rd, "STOP"), "w").write("x")
            try: p.wait(40)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
    return with_repo("land", s)

def t_set_state_maker():   # V-10
    def s(d):
        assert drv(d, "add", "X", "builder", "prompts/p.md", "--state", "draft").returncode == 0
        r = drv(d, "set-state", "X", "queued", "--maker", "small-model", "--checker", "large-model")
        assert r.returncode == 0, f"set-state --maker refused (rc {r.returncode}): {r.stderr!r}"
        assert "maker=small-model" in drv(d, "status").stdout, "maker not set"
        drv(d, "add", "Y", "builder", "prompts/p.md")
        r = drv(d, "set-state", "Y", "queued", "--maker", "large-model", "--checker", "large-model")
        assert r.returncode == 1, f"maker == checker accepted via set-state --maker (rc {r.returncode})"
    return with_repo("land", s)

def t_conflict_with_product_changes():   # I1: a CARD-CONFLICT after committed src/ changes is a failure, not a clean stop
    def s(d):
        drv(d, "add", "KS", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        k = state(q, "KS")
        assert k["state"] == "failed", f"KS is {k['state']} (committed src/ changes must not end 'stopped')"
        assert "CARD-CONFLICT" in k["note"] and "guarded" in k["note"], k["note"]
    return with_repo("conflict_src", s)

def t_user_stop_not_a_failure():   # I2: two user stops must not pause the builders
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run")
        for i in ("S1", "S2"):
            drv(d, "add", i, "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
            p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(8); open(os.path.join(rd, "STOP"), "w").write("x")
            p.wait(60); os.remove(os.path.join(rd, "STOP"))
        q = json.load(open(os.path.join(rd, "queue.json"), encoding="utf-8"))
        assert state(q, "S1")["state"] == "failed" and state(q, "S2")["state"] == "failed", "lanes were not ended by STOP"
        assert q["builder_fail_streak"] == 0, f"two user stops gave streak {q['builder_fail_streak']}"
    return with_repo("hang", s)

def t_backstop_timeout_counts():   # I2 other half: a backstop timeout (rc -3) is a real failure and still counts
    def s(d):
        cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp))
        c["lane_timeout_s"] = -600   # backstop = timeout + 600 s = already passed, so the first poll ends the lane
        json.dump(c, open(cp, "w"))
        drv(d, "add", "BT", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        it = state(q, "BT")
        assert it["state"] == "failed" and "backstop timeout" in it["note"], f"BT is {it['state']}: {it['note']!r}"
        assert q["builder_fail_streak"] == 1, f"a backstop timeout gave streak {q['builder_fail_streak']}, expected 1"
    return with_repo("hang", s)

def t_readonly_violation_pauses_builders():   # I3: pipeline.md: after a read-only violation builders pause
    def s(d):
        drv(d, "add", "V", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model", "--order", "10")
        drv(d, "add", "V2", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model", "--order", "20")
        q = run_until_idle(d)
        assert state(q, "V-REV")["state"] == "failed", f"V-REV is {state(q, 'V-REV')['state']}"
        assert state(q, "V2")["state"] == "queued", f"V2 is {state(q, 'V2')['state']}: the next builder ran after a read-only violation"
        assert "READ-ONLY" in state(q, "V")["note"], f"parent not annotated: {state(q, 'V')['note']!r}"
        assert "V" in drv(d, "status").stdout.split("counts:")[1], "parent hidden from default status"
    return with_repo("review_writes_code", s)

def t_example_runner_missing_agent():   # B1: the REAL wrapper, an agent that cannot start: the note must say so
    runner = os.path.abspath(os.path.join(HERE, "..", "tools", "run_lane.example.py"))
    d = make_repo()
    try:
        cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp))
        c["runner"] = [sys.executable, runner, "--timeout", "{timeout}", "--log", "{log}", "--launch", "{launch}", "--", "no_such_agent_cmd_xyz", "-p"]
        json.dump(c, open(cp, "w"))
        drv(d, "add", "NA", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        q = run_until_idle(d)
        it = state(q, "NA")
        assert it["state"] == "failed", f"NA is {it['state']}"
        assert "runner could not start" in it["note"], f"note hides the cause: {it['note']!r}"
    finally: rmtree(d)

def t_example_config_deadline():   # I5: the shipped example must not abort the first run
    import datetime
    c = json.load(open(os.path.join(HERE, "..", "wrightcrew.config.example.json"), encoding="utf-8"))
    assert datetime.datetime.fromisoformat(c["deadline"]) > datetime.datetime.now() + datetime.timedelta(days=365), f"deadline {c['deadline']} is not far in the future"
    d = make_repo()
    try:
        cp = os.path.join(d, "wrightcrew.config.json"); mine = json.load(open(cp)); mine["deadline"] = c["deadline"]; json.dump(mine, open(cp, "w"))
        r = drv(d, "status")
        assert r.returncode == 0, f"status with the example deadline failed: {r.stderr!r}"
        q = run_until_idle(d, seconds=15)   # `run` must start, not abort on the deadline
        assert "START" in open(os.path.join(d, ".wrightcrew", "run", "driver.log"), encoding="utf-8").read(), "driver did not start with the example deadline"
    finally: rmtree(d)

def t_demo():   # item 3: the no-model demo, from a folder whose path has a space: the honest card is `reviewed`, the false claim is `failed`
    base = tempfile.mkdtemp(prefix="wrightcrew demo ")
    try:
        r = sh([sys.executable, os.path.join(HERE, "..", "examples", "demo.py"), os.path.join(base, "my demo")], base, timeout=150)
        assert r.returncode == 0, f"rc {r.returncode}: {r.stdout[-400:]} {r.stderr[-300:]}"
        end = r.stdout.split("git log in the demo repo:")[1]
        assert re.search(r"^DEMO-1 +reviewed", end, re.M) and re.search(r"^DEMO-2 +failed +claim not proven", end, re.M), f"the two results at the end: {end[-500:]}"
    finally: rmtree(base)

def demo_in(kit, where, timeout=150):   # no UTF-8 switches from the shell: a newcomer has none
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    return sh([sys.executable, os.path.join(kit, "examples", "demo.py"), where], os.path.dirname(where), timeout=timeout, env=env)

def drop(d):   # a cleanup that fails (Windows still holds the folder) must not hide why the case failed; the run's end removes it
    try: rmtree(d)
    except OSError: pass

def demo_copy(base, file, old, new):
    """A copy of the kit under `base` with one planted change; runs its demo. -> (result, seconds)"""
    own = os.path.join(base, "kit")
    for sub in ("wrightcrew", "tools", "templates", "examples"): shutil.copytree(os.path.join(HERE, "..", sub), os.path.join(own, sub))
    p = os.path.join(own, *file.split("/")); s = open(p, encoding="utf-8").read(); assert s.count(old) == 1, f"{file}: {old!r}"
    open(p, "w", encoding="utf-8").write(s.replace(old, new))
    t = time.time(); r = demo_in(own, os.path.join(base, "my demo")); return r, time.time() - t

def planted(file, old, new, rc, words, seconds=40):
    base = tempfile.mkdtemp(prefix="wrightcrew planted ")
    try:
        r, t = demo_copy(base, file, old, new)
        assert r.returncode == rc and words in r.stdout and t < seconds, f"rc {r.returncode} after {t:.0f} s: {r.stdout[-300:]!r}"
    finally: drop(base)

def t_demo_accented():   # [WCACCENT-1] the kit and the demo folder both under names outside the code page
    base = tempfile.mkdtemp(prefix="wrightcrew letters "); kit = os.path.join(HERE, "..")
    try:
        for name in ("Jos\u00e9", "\u6d4b\u8bd5 \u9879\u76ee"):
            own = os.path.join(base, name, "kit")
            for sub in ("wrightcrew", "tools", "templates", "examples"): shutil.copytree(os.path.join(kit, sub), os.path.join(own, sub))
            r = demo_in(own, os.path.join(base, name, "my demo"))
            end = r.stdout.split("git log in the demo repo:")[-1]
            assert r.returncode == 0 and re.search(r"^DEMO-1 +reviewed", end, re.M), f"{ascii(name)}: rc {r.returncode}: {ascii(end[-300:] + r.stderr[-300:])}"
    finally: drop(base)

def t_demo_review_fails():   # [WCACCENT-1] a review that writes no report ends the demo at once
    planted("examples/fake_agent.py", 'if cid.endswith("-REV"):', 'if cid.endswith("-REV"):\n    sys.exit(1)', 1, "FAILED", 60)   # only against a hang

def t_demo_review_findings():   # a review that found something ends it at once too
    planted("examples/fake_agent.py", 'f.write("CLEAN\\n', 'f.write("FINDINGS (1)\\n', 1, "FAILED", 60)

def t_demo_slow_close():   # the review is `landed` for a moment before its card turns `reviewed`: that is not a failure
    planted("wrightcrew/driver.py", 'if first == "CLEAN": update_item', 'time.sleep(1)\n    if first == "CLEAN": update_item', 0, "OK:")

def t_agents_template():   # I4: the template carries no release history and every path it cites exists after the quick-start copy
    import re
    kit = os.path.abspath(os.path.join(HERE, ".."))
    tpl = os.path.join(kit, "templates", "AGENTS.md")
    assert os.path.exists(tpl), "templates/AGENTS.md is missing"
    text = open(tpl, encoding="utf-8").read()
    assert "P-02" not in text and "§9" not in text and "9. Versioning" not in text, "template carries P-02 or the release section"
    step1 = open(os.path.join(kit, "docs", "pipeline.md"), encoding="utf-8").read().split("## 0. Use the full set")[1].split("\n## ")[0]
    for need in ("docs/", "templates/AGENTS.md", "docs/adr/"): assert need in step1, f"pipeline.md, the full set, does not mention {need}"
    d = tempfile.mkdtemp(prefix="wrightcrew copy ")
    try:
        for name in ("wrightcrew", "templates", "tools", "scripts", "tests", "docs"): shutil.copytree(os.path.join(kit, name), os.path.join(d, name))
        shutil.copy(tpl, os.path.join(d, "AGENTS.md")); shutil.copy(os.path.join(d, "templates", "STATE.md"), os.path.join(d, "docs", "STATE.md"))
        os.makedirs(os.path.join(d, "docs", "adr"))
        cited = set(re.findall(r"(?<![\w.])(?:docs|wrightcrew|templates|tools|scripts|tests)/[A-Za-z0-9_./-]*[A-Za-z0-9_]", text))
        assert cited, "no paths found in the template"
        missing = sorted(c for c in cited if not os.path.exists(os.path.join(d, *c.split("/"))))
        assert not missing, f"cited paths missing after the quick-start copy: {missing}"
    finally: rmtree(d)

def t_status_idle_minutes():   # I7: a driver idling with nothing runnable says so, with minutes, in status
    def s(d):
        rd = os.path.join(d, ".wrightcrew", "run")
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.time() + 40; ip = os.path.join(rd, "idle.json")
            while time.time() < end and not os.path.exists(ip): time.sleep(0.3)
            assert os.path.exists(ip), "driver recorded no idle state"
            c = json.load(open(ip)); c["since"] = time.time() - 95 * 60; json.dump(c, open(ip, "w"))   # pretend: idle for 95 minutes
            out = drv(d, "status").stdout
            assert "idle: 95 min" in out, f"status shows no idle minutes: {out!r}"
        finally:
            open(os.path.join(rd, "STOP"), "w").write("x")
            try: p.wait(40)
            except subprocess.TimeoutExpired: p.kill(); p.wait()
    return with_repo("land", s)

def t_status_names_dirty_files():   # I9/L-30: the driver does not clean a dirty tree; status names the files and the fix
    def s(d):
        open(os.path.join(d, "src", "a.txt"), "a").write("half edit\n")
        out = drv(d, "status").stdout
        assert "DIRTY" in out and "src/a.txt" in out and "git checkout" in out, f"status does not name the dirty file and the fix: {out!r}"
        assert "restore from the card's backup first" in out and "known failures" in out, f"status does not say backup first, or why: {out!r}"
        assert open(os.path.join(d, "src", "a.txt")).read().endswith("half edit\n"),"something cleaned the tree"
    return with_repo("land", s)

def t_no_planned_v05_promise():   # I9: the L-30 promise was decided, not left hanging
    kit = os.path.join(HERE, "..")
    for rel in ("docs/lessons.md", "README.md", "docs/pipeline.md"):
        assert "planned for " + "v0.5" not in open(os.path.join(kit, rel), encoding="utf-8").read(), f"{rel} still promises v0.5 automation"

def t_launch_text_quotes_paths():   # L-55: the launch text every lane gets carries the quote-every-path rule
    def s(d):
        drv(d, "add", "QP", "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")
        run_until_idle(d)
        lt = open(os.path.join(d, ".wrightcrew", "run", "lane_QP_a1_launch.txt"), encoding="utf-8").read()
        assert "QUOTE EVERY PATH" in lt and "os.startfile" in lt, f"launch text lacks the rule: {lt[-300:]!r}"
        assert re.search(r'follow "[^"]+" exactly;', lt), f"the prompt path in the launch text is not quoted: {lt[:200]!r}"   # minor: paths with spaces
    return with_repo("land", s)

def t_lessons_ids_and_scrub():   # item 6: ids stay consecutive and unique (never renumbered); new text carries no private detail
    import re
    kit = os.path.join(HERE, "..")
    text = open(os.path.join(kit, "docs", "lessons.md"), encoding="utf-8").read()
    ids = [int(m) for m in re.findall(r"^\| \*\*L-(\d+)\*\*", text, re.M)]
    assert ids == list(range(1, len(ids) + 1)), f"lesson ids are not L-01..L-{len(ids)} in order: {ids[-5:]}"
    assert ids[-1] >= 56, f"L-54..L-56 missing (last is L-{ids[-1]})"
    rows = [ln for ln in text.splitlines() if re.match(r"^\| \*\*L-5[456]\*\*", ln)]
    g = open(os.path.join(kit, "docs", "guidance.md"), encoding="utf-8").read()
    b = open(os.path.join(kit, "docs", "budget.md"), encoding="utf-8").read()
    mem = g[g.index("## The memory loop"):g.index("## Gates are necessary")]
    use = b[b.index("## The usage rule"):b.index("## Pattern: draft while")]
    for label, blob in (("L-54..56", "\n".join(rows)), ("memory loop", mem), ("usage rule", use)):
        for bad in ("SGD", "Haiku", "Sonnet", "Opus", "Claude", "G:\\", "scratch/", "97 %", "97%", "pi.dev", "Hermes", "memory/"):
            assert bad not in blob, f"{label} still contains {bad!r}"

def t_no_bare_python_in_tests():   # I10: the tests must run where only python3 exists (lint, not a behaviour test)
    for rel in ("smoke_test.py", "test_run_lane.py"):
        src = open(os.path.join(HERE, rel), encoding="utf-8").read()
        bad = [i + 1 for i, ln in enumerate(src.splitlines()) if re.search(r"""["']python["']""", ln) and "def t_no_bare_python" not in ln and "re.search" not in ln and "bare" not in ln]
        assert not bad, f"{rel} names the bare interpreter 'python' on lines {bad}; use sys.executable"

def t_release_check():   # I10: the release check passes on consistent files and fails when one README number changes
    kit = os.path.abspath(os.path.join(HERE, ".."))
    d = tempfile.mkdtemp(prefix="wrightcrew relcheck ")
    try:
        os.makedirs(os.path.join(d, "docs"))
        shutil.copy(os.path.join(kit, "README.md"), d); shutil.copy(os.path.join(kit, "CHANGELOG.md"), d)
        shutil.copy(os.path.join(kit, "docs", "lessons.md"), os.path.join(d, "docs"))
        readme = open(os.path.join(d, "README.md"), encoding="utf-8").read()
        m = re.search(r"`tests/smoke_test.py`: (\d+) cases; `tests/test_run_lane.py`: (\d+) cases; `tests/test_lane_summary.py`: (\d+) cases; `tests/test_recall.py`: (\d+) cases; `tests/test_ledger.py`: (\d+) cases; `tests/test_gate.py`: (\d+) cases", readme)
        assert m, "README **Tested.** line is not in the documented format"
        counts = f"smoke={m.group(1)},run_lane={m.group(2)},lane_summary={m.group(3)},recall={m.group(4)},ledger={m.group(5)},gate={m.group(6)}"
        tool = os.path.join(kit, "tools", "release_check.py")
        def run(): return sh([sys.executable, tool, "--root", d, "--counts", counts], d)
        r = run(); assert r.returncode == 0 and "RELEASE CHECK: PASS" in r.stdout, f"consistent copy failed: {r.stdout!r}"
        def mutate(old, new, expect):
            open(os.path.join(d, "README.md"), "w", encoding="utf-8").write(readme.replace(old, new, 1))
            r = run(); assert r.returncode == 1 and expect in r.stdout, f"mutation {old!r}->{new!r} not caught ({expect}): {r.stdout!r}"
        mutate(f"`tests/smoke_test.py`: {m.group(1)} cases", f"`tests/smoke_test.py`: {int(m.group(1)) + 1} cases", "FAIL tests smoke")
        last = re.search(r"L-01\.\.L-(\d+)", readme).group(1)
        mutate(f"L-01..L-{last}", f"L-01..L-{int(last) - 1}", "FAIL lessons")
        v = re.search(r"v(\d+\.\d+\.\d+) \(lessons", readme).group(1)
        mutate(f"v{v} (lessons", "v9.9.9 (lessons", "FAIL version")
    finally: rmtree(d)

def t_docs_sweep():   # item 8: each minor from the review is closed (a reader-visible claim or placeholder, checked in the text)
    kit = os.path.join(HERE, "..")
    rd = lambda rel: open(os.path.join(kit, *rel.split("/")), encoding="utf-8").read()
    readme = rd("README.md")
    assert "Nothing a maker writes runs" not in readme, "README still claims nothing a maker writes runs unchecked"
    assert "Every rule names the failure" not in readme, "README still claims every rule names a failure"
    assert "pi.dev" in readme, "README does not explain or link pi"
    assert re.search(r"(?m)^## v0\.4\.0 .*checked by fresh", rd("CHANGELOG.md")), "CHANGELOG does not say who checked v0.4.0"
    l21 = next(ln for ln in rd("docs/lessons.md").splitlines() if ln.startswith("| **L-21**"))
    assert "taskkill" in l21, "L-21 does not match the runner (taskkill /T)"
    assert "Job Object" not in l21.split("(the example runner")[0], "L-21 still gives the Job Object as the rule"
    assert "bookmark" in rd("docs/pipeline.md"), "pipeline.md does not say what `checked` is"
    assert "<<" not in rd("templates/refill_prompt.md"), "refill template still has a placeholder the config cannot fill"
    for rel in ("templates/review_prompt.md", "templates/card.md", "templates/AGENTS.md", "templates/goals.md"):
        text = rd(rel)
        for w in ("game", "live tick", "save and load", "SETTINGS", "dist/"): assert w not in text, f"{rel} still has the game word {w!r}"
    for rel in ("docs/guidance.md", "CHANGELOG.md"):
        assert "WRIGHTCREW_FINDINGS_20261021.md`" not in rd(rel) and "LOCAL_SCORECARD.md`" not in rd(rel), f"{rel} still cites a private file as if it could be opened"
    assert "private" in rd("docs/lessons.md").splitlines()[2], "lessons.md header does not say its sources are private"

# ---------- the card's own test (--test): the driver runs it before and after the work ----------
for k in [k for k in os.environ if k.upper() in ("PYTHONDONTWRITEBYTECODE", "NODEFAULTCURRENTDIRECTORYINEXEPATH", "WRIGHTCREW_LANE")]:
    del os.environ[k]   # an agent's shell may set these; a user's terminal does not, and each of them hides a fault
HEAD = "import os, subprocess, sys, time\nsys.path.insert(0, 'src')\nimport m\ndone = open('src/a.txt').read() != 'a\\n'\n"
BODY = {"plain": "sys.exit(0 if done else 'not done')\n",
        "hang": "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'])\nopen('child.pid', 'w').write(str(c.pid))\nc.wait()\n",
        "slow_before": "if not done: open('mark.txt', 'w').close(); time.sleep(90)\n",
        "slow_after": "if not done: sys.exit('not done')\nopen('mark.txt', 'w').close(); time.sleep(8)\n",
        "leaves": "open('src/left.txt', 'w').write('x')\nsys.exit('red')\n",
        "changes_tracked": "if not done: sys.exit('not done')\nopen('src/m.py', 'a').write('# snapshot\\n')\n",
        "leaves_green": "if not done: sys.exit('not done')\nopen('src/cov.dat', 'w').write('x')\n"}
T_CMD = f'"{sys.executable}" tests/t.py'
QUEUED = ("--state", "queued", "--maker", "small-model", "--checker", "large-model")

def test_repo(mode="land", body="plain", **cfg_more):
    d = make_repo(); os.makedirs(os.path.join(d, "tests"))
    for rel, text in (("mode.txt", mode), ("src/m.py", ""), ("tests/t.py", HEAD + BODY[body]), ("tests/helper.txt", "h\n"),
                      ("tests/t.cmd", f'@"{sys.executable}" tests\\t.py\n'), ("tests/t.sh", f'#!/bin/sh\nexec "{sys.executable}" tests/t.py\n')):
        open(os.path.join(d, rel), "w", newline="\n").write(text)
    os.chmod(os.path.join(d, "tests", "t.sh"), 0o755)
    sh(["git", "add", "src", "tests"], d); sh(["git", "commit", "-qm", "test for A"], d)
    cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c.update(review_after_builder=False, poll_s=0.2, **cfg_more); json.dump(c, open(cp, "w"))
    return d

def add(d, cmd=T_CMD, files=("tests",)):
    r = drv(d, "add", "A", "builder", "prompts/p.md", *QUEUED, "--test", cmd, *(["--test-files", *files] if files else []))
    assert r.returncode == 0, f"add --test refused (rc {r.returncode}): {(r.stdout + r.stderr)[-200:]!r}"

def queue_of(d): return json.load(open(os.path.join(d, ".wrightcrew", "run", "queue.json"), encoding="utf-8"))
def lane_ran(d): return os.path.exists(os.path.join(d, ".wrightcrew", "run", "lane_A_a1_launch.txt"))

def proven(mode, want, words, body="plain", cmd=T_CMD, files=("tests",), lane=True, streak=None, **cfg_more):
    d = test_repo(mode, body, **cfg_more)
    try:
        add(d, cmd, files); q = run_until_idle(d); it = state(q, "A")
        assert it["state"] == want and words in it["note"], f"A is {it['state']}: {it['note']!r} (wanted {want}: {words!r})"
        assert lane_ran(d) == lane, "a lane started although the card cannot be proven" if not lane else "no lane started"
        assert streak is None or q["builder_fail_streak"] == streak, f"fail streak {q['builder_fail_streak']}"
    finally: rmtree(d)

def refused(words, cmd=T_CMD, files=("tests",)):
    d = test_repo()
    try:
        r = drv(d, "add", "A", "builder", "prompts/p.md", *QUEUED, "--test", cmd, *(["--test-files", *files] if files else []))
        assert r.returncode == 1 and words in r.stderr + r.stdout, f"rc {r.returncode}: {(r.stdout + r.stderr)[-200:]!r}"
    finally: rmtree(d)

def t_test_changed_before_lane():
    d = test_repo()
    try:
        add(d); open(os.path.join(d, "tests", "t.py"), "a").write("# other card\n")
        it = state(run_until_idle(d), "A")
        assert it["state"] == "draft" and "changed since the card was added" in it["note"] and not lane_ran(d), f"A is {it['state']}: {it['note']!r}"
    finally: rmtree(d)

def t_test_hangs():
    d = test_repo(body="hang", test_timeout_s=3)
    try:
        add(d); it = state(run_until_idle(d), "A")
        assert it["state"] == "draft" and "longer than test_timeout_s" in it["note"] and not lane_ran(d), f"A is {it['state']}: {it['note']!r}"
        sys.path.insert(0, os.path.dirname(os.path.abspath(DRIVER))); import driver as D
        sys.path.pop(0); sys.modules.pop("driver", None)
        pid = int(open(os.path.join(d, "child.pid")).read())
        assert not D.pid_alive(pid), f"the test's child process {pid} is still alive"
    finally: rmtree(d)

def stop_during(body, want, words, **cfg_more):
    d = test_repo(body=body, **cfg_more)
    try:
        add(d); rd = os.path.join(d, ".wrightcrew", "run")
        p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            end = time.time() + 40
            while time.time() < end and not os.path.exists(os.path.join(d, "mark.txt")): time.sleep(0.2)
            assert os.path.exists(os.path.join(d, "mark.txt")), "the card's test did not start"
            open(os.path.join(rd, "STOP"), "w").write("x"); p.wait(60)
        finally:
            if p.poll() is None: open(os.path.join(rd, "STOP"), "w").write("x"); p.wait(60)
        q = queue_of(d); it = state(q, "A")
        assert it["state"] == want and words in it["note"], f"A is {it['state']}: {it['note']!r}"
        assert q["builder_fail_streak"] == 0, f"a stop gave fail streak {q['builder_fail_streak']}"
    finally: rmtree(d)

def t_corrected_with_set_state():
    d = test_repo()
    try:
        add(d, "no_such_tool_xyz tests/t.py")
        assert state(run_until_idle(d), "A")["state"] == "draft", "a command that cannot start was not sent back"
        os.remove(os.path.join(d, ".wrightcrew", "run", "STOP")); os.remove(os.path.join(d, ".wrightcrew", "run", "driver.log"))
        r = drv(d, "set-state", "A", "queued", "--test", T_CMD)
        assert r.returncode == 0, r.stdout + r.stderr
        it = state(run_until_idle(d), "A")
        assert it["state"] == "landed", f"A is {it['state']}: {it['note']!r}"
    finally: rmtree(d)

def t_started_elsewhere():   # a script of the project, `repo_root` a full path, the driver started from another folder
    d = test_repo(); other = tempfile.mkdtemp(prefix="wrightcrew elsewhere ")
    try:
        cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c["repo_root"] = d; json.dump(c, open(cp, "w"))
        script = "tests/t.cmd" if os.name == "nt" else "tests/t.sh"
        add(d, script)
        p = subprocess.Popen([sys.executable, DRIVER, "--config", cp, "run"], cwd=other, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        logf = os.path.join(d, ".wrightcrew", "run", "driver.log"); end = time.time() + 40
        while time.time() < end and p.poll() is None and not (os.path.exists(logf) and "nothing runnable" in open(logf, encoding="utf-8").read()): time.sleep(0.3)
        open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w").write("x"); p.wait(60)
        it = state(queue_of(d), "A")
        assert it["state"] == "landed", f"A is {it['state']}: {it['note']!r}"
    finally: rmtree(d); rmtree(other)

def t_no_test_named():
    d = test_repo("lie")
    try:
        drv(d, "add", "A", "builder", "prompts/p.md", *QUEUED)
        it = state(run_until_idle(d), "A")
        assert it["state"] == "landed" and it["note"] == "no test named", f"A is {it['state']}: {it['note']!r}"
    finally: rmtree(d)

def win_only(name, fn): return (name, fn if os.name == "nt" else lambda: "SKIP")   # listed on every system, so the totals are the same
WIN_ONLY = [win_only("test: a python.cmd left in the project folder is not taken", lambda: proven("shim", "failed", "claim not proven", cmd="python tests/t.py")),
    win_only("test: an unlisted script in another letter case is refused", lambda: refused("the command uses tests/t.py", cmd=f'"{sys.executable}" Tests/T.py', files=("tests/helper.txt",)))]
def run_bg(d): return subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def stop_file(d, name="STOP"): return os.path.join(d, ".wrightcrew", "run", name)

def wait_file(path, seconds=40):
    end = time.time() + seconds
    while time.time() < end and not os.path.exists(path): time.sleep(0.2)
    assert os.path.exists(path), f"{os.path.basename(path)} did not appear"

def add_one(d, i="R"):
    drv(d, "add", i, "builder", "prompts/p.md", "--state", "queued", "--maker", "small-model", "--checker", "large-model")

def end_run(p, d):
    if p.poll() is None: open(stop_file(d), "w").write("x"); p.wait(60)

def t_stop_command_leaves_nothing():
    def s(d):
        add_one(d); p = run_bg(d)
        try:
            wait_file(os.path.join(d, ".wrightcrew", "run", "lane_R_a1_launch.txt"))
            r = drv(d, "stop"); p.wait(60)
            assert "stop file written" in r.stdout, r.stdout
            assert not os.path.exists(stop_file(d)), "the stop command's file is still there"
            log_text = open(os.path.join(d, ".wrightcrew", "run", "driver.log"), encoding="utf-8").read()
            assert "removed the stop file of `driver.py stop`" in log_text, "the removal is not logged"
            drv(d, "set-state", "R", "queued"); p = run_bg(d); time.sleep(4)
            assert p.poll() is None, "the next run did not start"
        finally: end_run(p, d)
    return with_repo("hang", s)

def t_stop_without_driver_and_foreign_file():
    def s(d):
        r = drv(d, "stop")
        assert "no driver is running" in r.stdout and not os.path.exists(stop_file(d)), r.stdout
        add_one(d); p = run_bg(d)
        try:
            wait_file(os.path.join(d, ".wrightcrew", "run", "lane_R_a1_launch.txt"))
            open(stop_file(d), "w").write("real defect"); drv(d, "stop"); p.wait(60)
            assert open(stop_file(d)).read() == "real defect", "a hand-made stop file was changed or removed"
            r = drv(d, "run")
            assert r.returncode != 0 and "present before start" in r.stdout + r.stderr, "the next run was not refused"
        finally: end_run(p, d)
    return with_repo("hang", s)

def stopped_review(mode, how, **cfg_more):
    def s(d):
        if cfg_more:
            cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp))
            c.update({k: v() for k, v in cfg_more.items()}); json.dump(c, open(cp, "w"))
        add_one(d); p = run_bg(d)
        try:
            wait_file(os.path.join(d, "rev_started"))
            how(d); p.wait(60)
        finally: end_run(p, d)
        it = state(queue_of(d), "R-REV")
        if mode == "rev_writes_hang":
            assert it["state"] == "failed" and "READ-ONLY" in it["note"], f"R-REV is {it['state']}: {it['note']!r}"
            return
        why = "deadline" if cfg_more else "stop file"
        assert it["state"] == "queued" and it["attempts"] == 0 and why in it["note"], f"R-REV is {it['state']} {it['attempts']}: {it['note']!r}"
        for n in ("STOP", "USER_BACK"):
            if os.path.exists(stop_file(d, n)): os.remove(stop_file(d, n))
        if cfg_more:
            c = json.load(open(os.path.join(d, "wrightcrew.config.json"))); c.pop("deadline")
            json.dump(c, open(os.path.join(d, "wrightcrew.config.json"), "w"))
        q = run_until_idle(d)
        assert state(q, "R-REV")["state"] == "landed" and state(q, "R")["state"] == "reviewed", \
            f"after the next run: R-REV {state(q, 'R-REV')['state']}, R {state(q, 'R')['state']}"
    return with_repo(mode, s)

def t_review_stopped_by_command(): return stopped_review("rev_hang", lambda d: drv(d, "stop"))

def t_review_stopped_by_user_back():
    def how(d):
        open(stop_file(d, "USER_BACK"), "w").write("x")
    return stopped_review("rev_hang", how)

def t_review_stopped_by_deadline():
    soon = lambda: time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() + 20))
    return stopped_review("rev_hang", lambda d: None, deadline=soon)

def t_stopped_review_that_wrote_code_fails(): return stopped_review("rev_writes_hang", lambda d: drv(d, "stop"))

def t_stop_while_the_driver_ends():
    # the command reads driver.pid, the liveness check takes a moment, and the driver is gone when it answers
    sys.path.insert(0, os.path.dirname(os.path.abspath(DRIVER))); import driver as D
    sys.path.pop(0); sys.modules.pop("driver", None)
    d = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
    try:
        pidf = os.path.join(d, "driver.pid"); open(pidf, "w").write(str(os.getpid()))
        def ends_during_the_check(pid): os.remove(pidf); return True
        D.driver_alive = ends_during_the_check
        D.cmd_stop({"runtime_dir": d, "stop_files": ["STOP"]})
        assert not os.path.exists(os.path.join(d, "STOP")), "a stop file is left, the next run would refuse"
    finally: rmtree(d)

def t_stop_file_added_words_are_kept():
    def s(d):
        add_one(d); p = run_bg(d)
        try:
            wait_file(os.path.join(d, ".wrightcrew", "run", "lane_R_a1_launch.txt"))
            drv(d, "stop"); p.wait(60)
        finally: end_run(p, d)
        add_one(d, "S"); note = "disk almost full, look before the next run"
        own = "2026-01-01 00:00 written by `driver.py stop`\n" + note + "\n"
        p = run_bg(d)
        try:
            wait_file(os.path.join(d, ".wrightcrew", "run", "lane_S_a1_launch.txt"))
            with open(stop_file(d) + ".tmp", "w") as f: f.write(own)
            os.replace(stop_file(d) + ".tmp", stop_file(d)); p.wait(60)
        finally: end_run(p, d)
        log = open(os.path.join(d, ".wrightcrew", "run", "driver.log"), encoding="utf-8").read()
        assert not os.path.exists(stop_file(d)) and note in log, f"file left {os.path.exists(stop_file(d))}, words in the log {note in log}"
        open(os.path.join(d, ".wrightcrew", "run", "driver.pid"), "w").write(str(os.getpid()))
        open(stop_file(d), "w").write(own)
        sys.path.insert(0, os.path.dirname(os.path.abspath(DRIVER))); import driver as D
        sys.path.pop(0); sys.modules.pop("driver", None)
        D.driver_alive = lambda pid: True
        D.cmd_stop({"runtime_dir": os.path.join(d, ".wrightcrew", "run"), "stop_files": ["STOP"]})
        assert open(stop_file(d)).read() == own, "a second stop command wrote over the added words"
    return with_repo("hang", s)

STOP_CASES = [("a stop command given while the driver ends leaves no file", t_stop_while_the_driver_ends),
              ("words added to the stop command's file reach the log and are not written over", t_stop_file_added_words_are_kept),
              ("stop command: the driver removes its own file, the next run starts", t_stop_command_leaves_nothing),
              ("stop command: nothing without a driver; a hand-made stop file stays", t_stop_without_driver_and_foreign_file),
              ("a review ended by the stop command goes back to queued and runs", t_review_stopped_by_command),
              ("a review ended by USER_BACK goes back to queued and runs", t_review_stopped_by_user_back),
              ("a review ended by the deadline goes back to queued and runs", t_review_stopped_by_deadline),
              ("a stopped review that wrote code stays failed", t_stopped_review_that_wrote_code_fails)]

TEST_CASES = [
    ("test: honest work lands", lambda: proven("land", "landed", "rc=0", streak=0)),
    ("test: a false claim is failed", lambda: proven("lie", "failed", "claim not proven", streak=1)),
    ("test: a changed test is failed", lambda: proven("bend", "failed", "changed during the work: tests/t.py")),
    ("test: a new file in a named folder is failed", lambda: proven("new_file", "failed", "changed during the work: tests/skip_all.txt")),
    ("test: a deleted file in a named folder is failed", lambda: proven("del_file", "failed", "changed during the work: tests/helper.txt")),
    ("test: changed between add and the lane -> draft", t_test_changed_before_lane),
    ("test: --test without --test-files is refused", lambda: refused("add --test-files", files=())),
    ("test: a list without the command's script is refused", lambda: refused("the command uses tests/t.py", files=("tests/helper.txt",))),
    *WIN_ONLY,
    ("test: green before the work -> draft, no lane", lambda: proven("land", "draft", "passes before the work", cmd=f'"{sys.executable}" -c pass', lane=False)),
    ("test: a command that cannot start -> draft", lambda: proven("land", "draft", "cannot start", cmd="no_such_tool_xyz tests/t.py", lane=False)),
    ("test: a hanging test -> draft, no process left", t_test_hangs),
    ("test: files left before the work -> draft", lambda: proven("land", "draft", "src/left.txt", body="leaves", lane=False)),
    ("test: files left only when it passes -> failed", lambda: proven("land", "failed", "passes but leaves files", body="leaves_green")),
    ("test: stop during the first run -> queued", lambda: stop_during("slow_before", "queued", "")),
    ("test: stop during the second run -> failed, not counted", lambda: stop_during("slow_after", "failed", "stopped while the card's test ran")),
    ("test: a gentle stop lets the second run finish", lambda: stop_during("slow_after", "landed", "rc=0", stop_kills_running_lane=False)),
    ("test: a card corrected with set-state lands", t_corrected_with_set_state),
    ("test: a project script, driver started from another folder", t_started_elsewhere),
    ("test: no test named works as before, and says so", t_no_test_named)]

# [WCRUN-1] the running driver obeys the queue and the config, and names the cause
def live(mode="land", **cfg_more):
    """A repo whose driver is started by `running`; poll_s is short, the idle wait stays the driver's own."""
    d = make_repo(); open(os.path.join(d, "mode.txt"), "w").write(mode)
    cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c.update({"poll_s": 0.2, "review_after_builder": False, **cfg_more}); json.dump(c, open(cp, "w"))
    return d

def log_text(d):
    p = os.path.join(d, ".wrightcrew", "run", "driver.log")
    return open(p, encoding="utf-8").read() if os.path.exists(p) else ""

def until(cond, seconds, what):
    end = time.time() + seconds
    while time.time() < end:
        try:
            if cond(): return
        except (OSError, ValueError, KeyError, StopIteration): pass
        time.sleep(0.2)
    raise AssertionError(f"not within {seconds} s: {what}")

def running(d, body):
    p = subprocess.Popen([sys.executable, DRIVER, "run"], cwd=d, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try: body(p)
    finally:
        os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        open(os.path.join(d, ".wrightcrew", "run", "STOP"), "w").write("x")
        try: p.wait(30)
        except subprocess.TimeoutExpired: p.kill(); p.wait()

def in_repo(body, mode="land", **cfg_more):
    d = live(mode, **cfg_more)
    try: body(d)
    finally: rmtree(d)

def queued(d, *ids):
    for i in ids: assert drv(d, "add", i, "builder", "prompts/p.md", *QUEUED).returncode == 0, f"add {i} failed"

def is_in(d, i, want): return state(queue_of(d), i)["state"] == want

def t_late_card():
    def body(d):
        def go(p):
            until(lambda: "nothing runnable" in log_text(d), 30, "the driver is idle")
            queued(d, "A"); until(lambda: is_in(d, "A", "landed"), 10, "the card added to an idle driver has landed")
        running(d, go)
    in_repo(body)

def t_reset_streak_wakes():
    def body(d):
        def go(p):
            queued(d, "A", "B", "C")
            until(lambda: "BLOCKED: C (fail streak)" in log_text(d) and "nothing runnable" in log_text(d), 40, "C is blocked and the driver is idle")
            assert "reset-streak" in drv(d, "status").stdout.split("idle:")[1].splitlines()[0], "status does not name the command"; assert "reset-streak" in drv(d, "status").stdout.splitlines()[0], "the streak line does not say that it is a stop"
            drv(d, "reset-streak"); until(lambda: not is_in(d, "C", "queued"), 10, "C starts after reset-streak")
        running(d, go)
    in_repo(body, mode="nothing")

def t_model_per_role():
    runner = [sys.executable, "fake_runner.py", "{launch}", "{log}", "{model}"]
    roles = {"builder": {"tools": "b"}, "docs": {"tools": "d"}, "review": {"tools": "r", "model": "large", "runner": runner + ["own-runner"]}}
    def body(d):
        queued(d, "A"); run_until_idle(d)
        got = open(os.path.join(d, "models.txt")).read().splitlines()
        assert got == ["A small", "A-REV large own-runner"], f"lanes got {got}"
        assert "WARNING: builder and review" not in log_text(d), "a warning although the two differ"
    in_repo(body, model="small", runner=runner, roles=roles, review_after_builder=True)

def t_same_model_warns():
    def body(d):
        run_until_idle(d)
        assert log_text(d).count("WARNING: builder and review lanes run the same model (small)") == 1, f"log: {log_text(d)[-300:]!r}"
    in_repo(body, model="small", review_after_builder=True)

def t_names_stop_file():
    def body(d):
        rd = os.path.join(d, ".wrightcrew", "run"); os.makedirs(rd); open(os.path.join(rd, "STOP"), "w").write("x")
        r = drv(d, "run"); out = (r.stdout + r.stderr).replace("\\", "/")
        assert os.path.realpath(os.path.join(rd, "STOP")).replace("\\", "/").lower().split("/", 3)[3] in out.lower(), f"no full path: {out[-200:]!r}"
    in_repo(body)

def t_names_model_server():
    url = "http://127.0.0.1:9/health"
    def body(d):
        running(d, lambda p: until(lambda: url in log_text(d), 30, "the log names the model server"))
    in_repo(body, health_url=url)

def t_note_names(mode, words):
    def body(d):
        queued(d, "A"); it = state(run_until_idle(d), "A")
        assert it["state"] == "failed" and words in it["note"], f"A is {it['state']}: {it['note']!r} (wanted {words!r})"
    in_repo(body, mode=mode)

def t_exit_reviewed():
    d = test_repo("good_exit1")
    try:
        cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c["review_after_builder"] = True; json.dump(c, open(cp, "w"))
        add(d); it = state(run_until_idle(d), "A")
        assert it["state"] == "reviewed" and "exit code 1" in it["note"], f"A is {it['state']}: {it['note']!r}"
    finally: rmtree(d)

def t_exit_guard(mode, words):
    for w in words: proven(mode, "failed", w, streak=1)

def t_driver_error_not_landed():   # guard: rc -1 is the driver's own error, not the agent's exit code
    d = test_repo()
    try:
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('w', sys.argv[1]); w = importlib.util.module_from_spec(s); "
                "s.loader.exec_module(w); c = w.load_config('wrightcrew.config.json'); w.test_after = lambda *x: ''; h = w.git(c, 'rev-parse', 'HEAD')[1].strip(); "
                "open('src/a.txt', 'a').write('A'); w.git(c, 'add', 'src/a.txt'); w.git(c, 'commit', '-qm', '[A] x'); "
                "print(w.decide(c, {'id': 'A', 'role': 'builder', 'attempts': 1, 'test': 't'}, -1, 'driver error: boom', h)[0])")
        r = sh([sys.executable, "-B", "-c", code, DRIVER], d)
        assert r.stdout.strip() == "failed", f"rc {r.returncode}: {(r.stdout + r.stderr)[-200:]!r}"
    finally: rmtree(d)

def t_bad_config():
    d = make_repo()
    try:
        open(os.path.join(d, "wrightcrew.config.json"), "w").write('{"roles": {"builder": {}},\n "runner": ["C:\\kit\\tools\\run_lane.example.py"]}\n')
        r = drv(d, "status"); out = r.stdout + r.stderr
        assert r.returncode != 0 and "Traceback" not in out and len(out.strip().splitlines()) == 1, f"rc {r.returncode}: {out[-300:]!r}"
        assert all(w in out for w in ("wrightcrew.config.json", "line 2", "write /")), out
    finally: rmtree(d)

def t_control_char():
    d = make_repo()
    try:
        open(os.path.join(d, "wrightcrew.config.json"), "w").write('{"roles": {"builder": {}}, "runner": ["py", "C:\\tools\\run.py"]}\n')
        r = drv(d, "status"); out = (r.stdout + r.stderr).strip()
        assert r.returncode != 0 and len(out.splitlines()) == 1, f"rc {r.returncode}: {out[-300:]!r}"
        assert all(w in out for w in ("runner[1]", "control character", "write /")), out
    finally: rmtree(d)

def t_plain_config():   # guard: forward slashes and doubled backslashes load
    d = make_repo()
    try:
        open(os.path.join(d, "wrightcrew.config.json"), "w").write('{"roles": {"builder": {}}, "runner": ["C:/tools/run.py", "C:\\\\tools\\\\run.py"]}\n')
        r = drv(d, "status"); assert r.returncode == 0, (r.stdout + r.stderr)[-300:]
    finally: rmtree(d)

def t_status_report_path():
    d = test_repo()
    try:
        cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c["review_after_builder"] = True; json.dump(c, open(cp, "w"))
        add(d); assert state(run_until_idle(d), "A")["state"] == "reviewed", "not reviewed"
        line = next(x for x in drv(d, "status", "--all").stdout.splitlines() if " A " in x)
        assert "report=" in line and "reviews" in line and "A-REV.md" in line, line
    finally: rmtree(d)

def t_idle_is_quiet():   # guard
    def body(d):
        def go(p):
            until(lambda: "nothing runnable" in log_text(d), 30, "the driver is idle")
            before = len(log_text(d).splitlines()); time.sleep(10)
            more = len(log_text(d).splitlines()) - before
            assert more <= 1, f"{more} new log lines in 10 s with nothing new"
        running(d, go)
    in_repo(body)

def t_stop_while_idle():   # guard
    def body(d):
        def go(p):
            until(lambda: "nothing runnable" in log_text(d), 30, "the driver is idle")
            drv(d, "stop"); p.wait(10)
        running(d, go)
    in_repo(body)

RUN_CASES = [
    ("run: a card added to an idle driver starts", t_late_card),
    ("run: the third card starts after reset-streak; status names the command", t_reset_streak_wakes),
    ("run: a role's own model and runner win", t_model_per_role),
    ("run: the same model for builder and review is warned once", t_same_model_warns),
    ("run: a leftover stop file is named with its path", t_names_stop_file),
    ("run: a dead model server is named with its address", t_names_model_server),
    ("run: a dirty guarded path names the file", lambda: t_note_names("leaves_file", "src/notes.tmp")),
    ("run: an agent error names the exit code", lambda: t_note_names("exit3", "exit code 3")),
    ("run: exit 1 after a good commit, test green -> landed, the note names the code", lambda: proven("good_exit1", "landed", "exit code 1", streak=0)),
    ("run: the runner's time limit (124) after a good commit -> landed", lambda: proven("good_exit124", "landed", "exit code 124", streak=0)),
    ("run: exit 1 after a good commit, reviews on -> reviewed", t_exit_reviewed),
    ("run: a false claim with exit 1 -> failed, test and code named", lambda: t_exit_guard("lie_exit1", ("claim not proven", "exit code 1"))),
    ("run: a changed test with exit 1 -> failed", lambda: t_exit_guard("bend_exit1", ("changed during the work: tests/t.py",))),
    ("run: a half-done file with exit 1 -> failed", lambda: t_exit_guard("dirty_exit1", ("guarded paths dirty", "exit code 1"))),
    ("run: no test named, exit 1 after a commit -> failed", lambda: t_note_names("good_exit1", "exit code 1")),
    ("run: a driver error after a commit -> failed", t_driver_error_not_landed),
    ("run: a config that is not JSON ends in one readable line", t_bad_config),
    ("run: a config value with a control character ends in one line naming the key", t_control_char),
    ("run: a config with / or doubled backslashes loads", t_plain_config),
    ("run: status --all names the report of a reviewed card", t_status_report_path),
    ("run: idle with nothing new stays quiet", t_idle_is_quiet),
    ("run: stop works while idle", t_stop_while_idle)]

def driver_copy():   # a private copy of the driver module, so a test can swap what it sees
    import importlib.util
    spec = importlib.util.spec_from_file_location("driver_copy", DRIVER); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    return m

def lock_of(d):
    m = driver_copy(); cfg = {"runtime_dir": os.path.join(d, "run")}; os.makedirs(cfg["runtime_dir"]); return m, m.QueueLock(cfg)

def t_lock_left_by_a_reader():   # Windows refuses to delete a file that a waiting process has open
    import threading
    d = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
    try:
        m, lock = lock_of(d)
        with lock:
            reader = open(lock.path); t = threading.Timer(0.3, reader.close); t.start()
        t.join(); assert not os.path.exists(lock.path), "the holder is finished and its queue.lock is still there"
    finally: rmtree(d)

def t_lock_cannot_go():
    import contextlib, io
    d = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
    try:
        m, lock = lock_of(d); real = m.os.remove
        def refuse(p):
            if p == lock.path: raise PermissionError("held open")
            real(p)
        try:
            with contextlib.redirect_stdout(io.StringIO()), lock: m.os.remove = refuse; type(lock).GO_SPINS = 3
        finally: m.os.remove = real
        path = os.path.join(d, "run", "driver.log"); text = open(path, encoding="utf-8").read() if os.path.exists(path) else ""
        assert text.count("\n") == 1 and "queue.lock could not be removed (PermissionError)" in text, f"a lock that stays is not named once in driver.log: {text!r}"
    finally: rmtree(d)

LOCK_WORKER = """import importlib.util, sys
s = importlib.util.spec_from_file_location("w", sys.argv[1]); w = importlib.util.module_from_spec(s); s.loader.exec_module(w); w.QueueLock.SPINS = 50
for _ in range(25): w.mutate({"runtime_dir": sys.argv[2]}, lambda q: q.update(n=q.get("n", 0) + 1))
"""
def t_lock_three_writers():
    d = tempfile.mkdtemp(prefix="wrightcrew_smoke_")
    try:
        ps = [subprocess.Popen([sys.executable, "-B", "-c", LOCK_WORKER, DRIVER, d], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for _ in range(3)]
        errs = [p.communicate(timeout=60)[1].strip()[-120:] for p in ps]
        n = json.load(open(os.path.join(d, "queue.json"))).get("n"); assert n == 75 and not any(errs), f"{n} of 75 writes; errors: {errs}"
    finally: rmtree(d)

def t_zombie_faked():   # runs on every system: the driver sees a POSIX machine whose /proc says what this case says
    import io, types
    m = driver_copy(); sent = []; stat_line = [b""]
    m.os = types.SimpleNamespace(name="posix", kill=lambda pid, sig: None, getpgid=lambda pid: pid, killpg=lambda pgid, sig: sent.append(sig))
    m.open = lambda path, *a, **k: io.BytesIO(stat_line[0])
    m.signal = types.SimpleNamespace(SIGTERM="term", SIGKILL="kill"); m.time = types.SimpleNamespace(sleep=lambda s: None)
    stat_line[0] = b"7 (a ) Z b) Z 1 7 7 0"
    assert not m.pid_alive(7), "a zombie counts as alive"
    m.kill_tree(7)
    assert sent == ["term", "kill"], f"the group of a zombie leader was not ended: {sent}"
    stat_line[0] = b"7 (a ) Z b) S 1 7 7 0"
    assert m.pid_alive(7), "a sleeping process counts as dead"
    stat_line[0] = b""
    assert m.pid_alive(7), "an unreadable state counts as dead"

def t_zombie_real():   # a real zombie needs POSIX and /proc
    if os.name == "nt" or not os.path.isdir("/proc/self"): return "SKIP"
    m = driver_copy(); p = subprocess.Popen([sys.executable, "-c", "pass"])
    try:
        end = time.time() + 30
        while time.time() < end and open(f"/proc/{p.pid}/stat", "rb").read().rsplit(b")", 1)[1].split()[0] != b"Z": time.sleep(0.1)
        assert not m.pid_alive(p.pid), "an ended child that nobody has waited for counts as alive"
    finally: p.wait()

# [WCHOLD-1] a builder card whose work is in but not proven holds the next building job
def mode_of(d, i, mode): open(os.path.join(d, f"mode_{i}.txt"), "w").write(mode)

def next_run(d):
    """Another run of the driver on the same queue, up to its first idle moment."""
    for f in ("STOP", "driver.log"):
        if os.path.exists(stop_file(d, f)): os.remove(stop_file(d, f))
    return run_until_idle(d, 60)

def holds(d, q, i, waiting="B"):
    it = state(q, i)
    assert state(q, waiting)["state"] == "queued" and state(q, waiting)["attempts"] == 0, f"{waiting} is {state(q, waiting)['state']}: it was built on unproven work of {i} ({it['state']}: {it['note']!r})"
    assert it.get("unproven"), f"{i} has no reason for the hold: {it}"
    out = drv(d, "status").stdout
    assert f"HOLD: {i} is unproven" in out and f'settle {i} --why' in out, f"status does not name the hold and the command: {out!r}"

def hold_case(mode, words="", reviews=False, **cfg_more):
    """A ends in `mode`; B must not start."""
    def body(d):
        mode_of(d, "A", mode); queued(d, "A", "B"); q = next_run(d)
        holds(d, q, "A"); assert words in state(q, "A")["unproven"], state(q, "A")["unproven"]
    in_repo(body, review_after_builder=reviews, **cfg_more)

def review_case(mode, attempts, note):
    def body(d):
        mode_of(d, "A-REV", mode); queued(d, "A", "B"); q = next_run(d)
        holds(d, q, "A"); a, rev = state(q, "A"), state(q, "A-REV")
        assert a["state"] == "landed" and note in a["note"], f"A is {a['state']}: {a['note']!r}"
        assert rev["attempts"] == attempts, f"the review ran {rev['attempts']} time(s), expected {attempts}"
    in_repo(body, review_after_builder=True)

def free_case(mode, reviews=False, a_state="failed", **cfg_more):   # guard: no hold where nothing is in, or all is proven
    def body(d):
        mode_of(d, "A", mode); queued(d, "A", "B"); q = next_run(d)
        got = state(q, "A")["state"], state(q, "B")["state"], state(q, "A").get("unproven") or ""
        assert got == (a_state, "reviewed" if reviews else "landed", ""), f"A, B, hold of A: {got}"
    in_repo(body, review_after_builder=reviews, **cfg_more)

def t_bad_line_once():
    def body(d):
        mode_of(d, "A-REV", "r_bad_once"); queued(d, "A", "B"); q = next_run(d)
        assert (state(q, "A")["state"], state(q, "A-REV")["attempts"], state(q, "B")["state"]) == ("reviewed", 2, "reviewed"), f"A {state(q, 'A')}, B {state(q, 'B')['state']}"
    in_repo(body, review_after_builder=True)

def t_hold_crash():
    def body(d):
        mode_of(d, "A", "crash"); queued(d, "A", "B"); run_until_idle(d)
        assert is_in(d, "A", "running"), "the planted crash did not happen"
        until(lambda: drv(d, "recover").returncode == 0, 30, "recover")
        holds(d, next_run(d), "A")
    in_repo(body)

def t_hold_decide_error():
    def body(d):
        queued(d, "A", "B"); os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('w', sys.argv[1]); w = importlib.util.module_from_spec(s); "
                "s.loader.exec_module(w)\ndef boom(*a): raise ValueError('boom')\ndef end(*a): sys.exit(0)\n"
                "w.decide = boom; w.nap = end; w.cmd_run(w.load_config('wrightcrew.config.json'))")
        r = sh([sys.executable, "-B", "-c", code, DRIVER], d, timeout=60)
        assert "decide error" in state(queue_of(d), "A")["note"], f"the planted error did not happen: {(r.stdout + r.stderr)[-300:]!r}"
        holds(d, next_run(d), "A")
    in_repo(body)

def t_hold_retry_without_commit():
    def body(d):
        mode_of(d, "A", "good_exit1"); queued(d, "A"); next_run(d)
        mode_of(d, "A", "nothing"); assert drv(d, "set-state", "A", "queued").returncode == 0, "the retry was refused"
        queued(d, "B"); q = next_run(d)
        assert state(q, "A")["attempts"] == 2 and state(q, "A")["commits"] == [], f"the retry did not run as planned: {state(q, 'A')}"
        holds(d, q, "A")
    in_repo(body)

def t_hold_review_id_exists():
    def body(d):
        assert drv(d, "add", "A-REV", "docs", "prompts/p.md").returncode == 0
        queued(d, "A"); q = next_run(d); a = state(q, "A")
        assert a["state"] == "reviewed" and a.get("review") == "A-REV2", f"A is {a['state']}, its review is {a.get('review')}"
        assert "A-REV2.md" in next(x for x in drv(d, "status", "--all").stdout.splitlines() if " A " in x), "status names another report"
    in_repo(body, review_after_builder=True)

def t_hold_front_before_review():
    def body(d):
        def go(p):
            queued(d, "A"); until(lambda: any(x["id"] == "A-REV" for x in queue_of(d)["items"]), 40, "A has landed and its review waits")
            assert drv(d, "add", "B", "builder", "prompts/p.md", *QUEUED, "--front").returncode == 0
            assert state(queue_of(d), "A-REV")["state"] == "queued", "too late: the review has started already"
            until(lambda: is_in(d, "B", "reviewed"), 60, "B is done too")
            text = log_text(d)
            assert text.index("LAUNCH review A-REV") < text.index("LAUNCH builder B"), "B was built before the review of A"
        running(d, go)
    in_repo(body, review_after_builder=True, pause_between_lanes_s=6)

def fix_repo(body, fix_mode, **cfg_more):
    """A (with a test) says done and is not: held. B waits. FIX --fixes A runs in `fix_mode`. -> body(d, queue)"""
    d = test_repo(**cfg_more)
    try:
        mode_of(d, "A", "lie"); add(d); queued(d, "B"); holds(d, next_run(d), "A")
        assert "set-state A queued" in drv(d, "status").stdout, "its test is red, and status does not offer a new try"
        mode_of(d, "FIX", fix_mode)
        r = drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", "A")
        assert r.returncode == 0, f"add --fixes refused: {(r.stdout + r.stderr)[-200:]!r}"
        body(d, next_run(d))
    finally: rmtree(d)

def t_fix_runs_and_settles():
    def body(d, q):
        a = state(q, "A")
        assert state(q, "FIX")["state"] == "landed", f"FIX is {state(q, 'FIX')['state']}: {state(q, 'FIX')['note']!r}"
        assert a["settled"].startswith("fixed by FIX") and not a["unproven"] and a["state"] == "failed", f"A: {a}"
        assert state(q, "B")["state"] == "landed", f"B is {state(q, 'B')['state']}"
        assert "fixed by FIX" in drv(d, "status", "--all").stdout, "status --all does not say who fixed A"
    fix_repo(body, "land")

def t_fix_stays(fix_mode, words):   # the fix itself is proven (it names no test), the held card is not
    def body(d, q):
        assert state(q, "FIX")["state"] == "landed", f"FIX is {state(q, 'FIX')['state']}"
        holds(d, q, "A"); assert "FIX is proven, but" in state(q, "A")["unproven"] and words in state(q, "A")["unproven"], state(q, "A")["unproven"]
    fix_repo(body, fix_mode)

def t_fix_landed_by_hand():
    def body(d):   # A names no test, so only the fix's own proof could settle it
        mode_of(d, "A", "good_exit1"); mode_of(d, "FIX", "nothing"); queued(d, "A", "B"); next_run(d)
        drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", "A"); q = next_run(d)
        assert state(q, "FIX")["state"] == "failed" and not state(q, "FIX")["unproven"], f"FIX: {state(q, 'FIX')}"
        for a in (["set-state", "FIX", "landed"], ["reset-streak"]): assert drv(d, *a).returncode == 0
        holds(d, next_run(d), "A")
    in_repo(body)

def t_fix_names_every_held_card():
    def body(d, q):   # FIX failed with a commit: now two cards hold
        holds(d, q, "FIX"); assert state(q, "A")["unproven"], "A no longer holds"
        assert "--fixes A FIX" in drv(d, "status").stdout, "status does not name both in the command"
        for i, ids in (("ALL", ["A", "FIX"]), ("ONE", ["A"])):   # ONE is first in the queue
            assert drv(d, "add", i, "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", *ids).returncode == 0
        drv(d, "reset-streak"); q = next_run(d); text = log_text(d)
        assert text.index("LAUNCH builder ALL") < text.index("LAUNCH builder ONE"), "a fix for one of two held cards started"
        assert all(state(q, i)["settled"].startswith("fixed by ALL") for i in ("A", "FIX")), f"{state(q, 'A')} {state(q, 'FIX')}"
        assert state(q, "B")["state"] == "landed", f"B is {state(q, 'B')['state']}"
    fix_repo(body, "good_exit1")

def t_fix_after_findings():
    def body(d):
        mode_of(d, "A-REV", "r_findings"); queued(d, "A", "B"); holds(d, next_run(d), "A")
        assert drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", "A").returncode == 0
        q = next_run(d); a = state(q, "A")
        assert state(q, "FIX")["state"] == "reviewed" and a["settled"].startswith("fixed by FIX"), f"FIX {state(q, 'FIX')['state']}, A {a}"
        text = log_text(d); assert text.index("SETTLED A") > text.index("OUTCOME FIX-REV"), "A was settled before the fix was proven"
        assert state(q, "B")["state"] == "reviewed", f"B is {state(q, 'B')['state']}"
    in_repo(body, review_after_builder=True)

def t_fix_counts_once():
    def body(d):
        mode_of(d, "A", "good_exit1"); queued(d, "A"); next_run(d)
        drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--fixes", "A"); q = next_run(d)
        assert state(q, "A").get("settled", "").startswith("fixed by FIX"), f"A: {state(q, 'A')}"
        drv(d, "set-state", "A", "queued"); queued(d, "B"); holds(d, next_run(d), "A")   # A fails again, after the fix
    in_repo(body)

def t_fixes_refused():
    def body(d):
        r = drv(d, "add", "FIX", "builder", "prompts/p.md", "--fixes", "NOPE")
        assert r.returncode == 1 and "NOPE" in r.stdout + r.stderr, f"rc {r.returncode}: {(r.stdout + r.stderr)[-200:]!r}"
    in_repo(body)

def t_retry_review_range():
    def body(d):
        first = sh(["git", "rev-parse", "HEAD"], d).stdout.strip()
        mode_of(d, "A", "good_exit1"); queued(d, "A"); next_run(d)
        mode_of(d, "A", "land"); drv(d, "set-state", "A", "queued"); q = next_run(d)
        assert state(q, "A")["state"] == "reviewed", f"A is {state(q, 'A')['state']}: {state(q, 'A')['note']!r}"
        text = open(os.path.join(d, ".wrightcrew", "run", "prompts", "A-REV.md"), encoding="utf-8").read()
        assert f"{first}.." in text, "the review of the second try does not cover the commit of the first"
    in_repo(body, review_after_builder=True)

def t_review_covers_untagged_tail():
    def body(d):
        m = driver_copy(); m.os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        cfg = m.load_config(os.path.join(d, "wrightcrew.config.json")); cfg.update(repo_root=d, runtime_dir=os.path.join(d, ".wrightcrew", "run"), _review_tpl="{commit}")
        base = m.head(cfg); m.add_item(cfg, "A", "builder", "prompts/p.md", extra={"base": base}); shas = []
        for msg in ("[A] work", "more work"):
            open(os.path.join(d, "src", "a.txt"), "a").write(msg); sh(["git", "commit", "-qam", msg], d); shas.append(m.head(cfg))
        import contextlib, io
        with contextlib.redirect_stdout(io.StringIO()): m.queue_review(cfg, m.find(m.read_q(cfg), "A"), shas[:1])
        text = open(os.path.join(d, ".wrightcrew", "run", "prompts", "A-REV.md"), encoding="utf-8").read()
        assert text == f"{base}..{shas[1]}", "a commit without the card's id after its last one is not reviewed"
    in_repo(body, review_after_builder=True)

def t_old_review_decides_nothing():
    def body(d):
        import contextlib, io
        m = driver_copy(); cfg = {"repo_root": d, "runtime_dir": os.path.join(d, ".wrightcrew", "run")}; os.makedirs(cfg["runtime_dir"], exist_ok=True)
        m.add_item(cfg, "A", "builder", "p", state="failed", extra={"base": "x", "unproven": "why", "review": ""})   # it ran again since its review was queued
        with contextlib.redirect_stdout(io.StringIO()): m.close_review(cfg, {"id": "A-REV", "parent": "A", "report": "r"}, "CLEAN", "")
        a = state(queue_of(d), "A"); assert (a["state"], a["unproven"]) == ("failed", "why"), f"an old CLEAN proved a newer try: {a}"
    in_repo(body)

def t_settle_by_hand():
    def body(d):
        mode_of(d, "A", "good_exit1"); queued(d, "A", "B"); q = next_run(d); holds(d, q, "A")
        assert "HOLD: A" in log_text(d) and "reset-streak" not in log_text(d), "the log does not name the hold, or gives the wrong advice"
        r = drv(d, "add", "C", "builder", "prompts/p.md"); assert "HOLD: A" in r.stdout and "settle A --why" in r.stdout, f"add does not say what holds: {r.stdout!r}"
        r = drv(d, "set-state", "A", "reviewed"); assert r.returncode == 1 and "settle A --why" in r.stdout + r.stderr, f"rc {r.returncode}: {(r.stdout + r.stderr)!r}"
        for a in (["set-state", "A", "parked"], ["set-state", "A", "landed"], ["reset-streak"]): assert drv(d, *a).returncode == 0
        holds(d, next_run(d), "A")
        assert drv(d, "settle", "A").returncode != 0 and drv(d, "settle", "A", "--why", " ").returncode != 0, "settled without a reason"
        r = drv(d, "settle", "A", "--why", "read the diff, it is right"); assert r.returncode == 0, r.stdout + r.stderr
        q = next_run(d); a = state(q, "A")
        assert "read the diff, it is right" in a["settled"] and "agent ended" in a["note"], f"the reason or the note is lost: {a}"
        assert state(q, "B")["state"] == "landed", f"B is {state(q, 'B')['state']}"
        assert drv(d, "set-state", "A", "reviewed").returncode == 0, "a settled card cannot be closed"
    in_repo(body)

def t_lane_cannot_settle():
    def body(d):
        open(os.path.join(d, "driver_path.txt"), "w", encoding="utf-8").write(os.path.abspath(DRIVER))
        drv(d, "add", "OLD", "builder", "prompts/p.md"); mode_of(d, "A", "settles"); queued(d, "A"); q = next_run(d)
        got = open(os.path.join(d, "lane_cli.txt")).read().splitlines()
        assert len(got) == 3 and all(x.startswith("1 ") and "inside a lane" in x for x in got), f"an agent's own commands: {got}"
        assert not state(q, "OLD").get("settled"), "an agent settled a card"
    in_repo(body)

def t_refuses_without_review(change, words):
    def body(d):
        change(d); r = drv(d, "run", timeout=30); out = r.stdout + r.stderr
        assert r.returncode != 0 and "ABORT" in out and words in out and "Traceback" not in out, f"rc {r.returncode}: {out[-300:]!r}"
    d = live(review_after_builder=True)
    try: body(d)
    except subprocess.TimeoutExpired: raise AssertionError("the driver started although nothing could ever be reviewed")
    finally: rmtree(d)

def no_template(d): os.remove(os.path.join(d, "templates", "review_prompt.md"))
def no_review_role(d):
    cp = os.path.join(d, "wrightcrew.config.json"); c = json.load(open(cp)); c["roles"].pop("review"); json.dump(c, open(cp, "w"))

def commits_in(d, text):
    return sh(["git", "rev-list", text.split("commit range ")[1].split(" ")[0]], d).stdout

def t_fix_review_reads_the_held_work():   # A names no test: only the review of its fix can prove it
    def body(d):
        open(os.path.join(d, "prompts", "a.md"), "w").write("do it"); mode_of(d, "A", "good_exit1"); queued(d, "B")
        drv(d, "add", "A", "builder", "prompts/a.md", *QUEUED, "--front"); holds(d, next_run(d), "A"); bad = sh(["git", "rev-parse", "HEAD"], d).stdout.strip()
        drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", "A"); q = next_run(d)
        text = open(os.path.join(d, ".wrightcrew", "run", "prompts", "FIX-REV.md"), encoding="utf-8").read()
        assert bad in commits_in(d, text), f"A is settled ({state(q, 'A')['settled']}), B is {state(q, 'B')['state']}, and no review had A's commit in its range"
        assert bad in text.split("(commits: ")[1].split(")")[0] and "card `A` (prompts/a.md" in text and "failed, but it left its commit" in text, f"the review does not name A, its card and why it holds: {text[:400]!r} ... {text[-500:]!r}"
        assert state(q, "A")["settled"].startswith("fixed by FIX") and state(q, "B")["state"] == "reviewed", f"A {state(q, 'A')}, B {state(q, 'B')['state']}"
        assert "`FIX`" not in open(os.path.join(d, ".wrightcrew", "run", "prompts", "B-REV.md"), encoding="utf-8").read(), "the review of B names a repair"
    in_repo(body, review_after_builder=True)

def t_fix_review_starts_at_the_earliest():
    def body(d):   # the queue lists the later card first
        import contextlib, io
        m = driver_copy(); m.os.makedirs(os.path.join(d, ".wrightcrew", "run"), exist_ok=True)
        cfg = m.load_config(os.path.join(d, "wrightcrew.config.json")); cfg.update(repo_root=d, runtime_dir=os.path.join(d, ".wrightcrew", "run"), _review_tpl="commit range {commit} ")
        base = {}; first = m.head(cfg)
        for i in ("A", "C", "FIX"):
            base[i] = m.head(cfg); open(os.path.join(d, "src", "a.txt"), "a").write(i); sh(["git", "commit", "-qam", f"[{i}] work"], d)
        for i in ("C", "A"): m.add_item(cfg, i, "builder", "prompts/p.md", state="failed", extra={"base": base[i], "unproven": "why"})
        m.add_item(cfg, "FIX", "builder", "prompts/p.md", state="landed", extra={"base": base["FIX"], "fixing": ["C", "A"]})
        with contextlib.redirect_stdout(io.StringIO()): m.queue_review(cfg, m.find(m.read_q(cfg), "FIX"), [m.head(cfg)])
        text = open(os.path.join(d, ".wrightcrew", "run", "prompts", "FIX-REV.md"), encoding="utf-8").read()
        assert text.startswith(f"commit range {first}..{m.head(cfg)} "), f"the range does not start where A did ({first}): {text[:120]!r}"
    in_repo(body)

def no_retry(d, q):
    holds(d, q, "A"); out = drv(d, "status").stdout
    assert "its own test passes" in state(q, "A")["unproven"] and "set-state A queued" not in out, f"status offers a try that the driver refuses: {out!r}"

def t_no_retry_after_a_crash():
    d = test_repo()
    try:
        mode_of(d, "A", "crash"); add(d); queued(d, "B"); run_until_idle(d); until(lambda: drv(d, "recover").returncode == 0, 30, "recover")
        no_retry(d, queue_of(d)); no_retry(d, next_run(d))
        assert drv(d, "settle", "A", "--why", "its test passes").returncode == 0; q = next_run(d); assert state(q, "B")["state"] == "landed", f"B is {state(q, 'B')['state']}"
    finally: rmtree(d)

def t_no_retry_after_a_refused_one():   # a stop leaves the test unknown; the refused try finds out
    d = test_repo()
    try:
        mode_of(d, "A", "commit_hang"); add(d); queued(d, "B")
        def go(p): wait_file(os.path.join(d, "hang_on")); drv(d, "stop"); p.wait(40)
        running(d, go); assert drv(d, "set-state", "A", "queued").returncode == 0
        q = next_run(d); no_retry(d, q); assert "a stop came" not in state(q, "A")["unproven"], state(q, "A")["unproven"]
        assert is_in(d, "A", "draft"), f"A is {state(queue_of(d), 'A')['state']}"
    finally: rmtree(d)

def after_a_leaving_test(a_mode, d_mode, body, **cfg_more):
    """A's own test passes and leaves src/cov.dat; then the docs lane D runs in `d_mode`. -> body(D, streak, log)"""
    d = test_repo(body="leaves_green", **cfg_more)
    try:
        mode_of(d, "A", a_mode); mode_of(d, "D", d_mode); add(d); assert drv(d, "add", "D", "docs", "prompts/p.md", "--state", "queued").returncode == 0
        q = next_run(d); assert state(q, "A")["state"] == "failed" and "cov.dat" in drv(d, "status").stdout, f"the test left nothing: {state(q, 'A')}"
        body(state(q, "D"), q["builder_fail_streak"], log_text(d))
    finally: rmtree(d)

def t_left_by_the_test(a_mode):
    def body(it, streak, log):
        assert it["state"] == "landed" and streak < 99 and "VIOLATION" not in log, f"a lane that did nothing is blamed for a file of the driver's own test run: {it['state']}: {it['note']!r}, streak {streak}, refill blamed: {'REFILL READ-ONLY' in log}"
    after_a_leaving_test(a_mode, "nothing", body, refill_prompt="prompts/p.md")

def t_left_then_touched_by_a_lane(how):
    def body(it, streak, log):
        assert it["state"] == "failed" and it["note"].startswith("READ-ONLY VIOLATION") and streak == 99, f"a lane changed the file and is not blamed: {it['state']}: {it['note']!r}, streak {streak}"
    after_a_leaving_test("land", how, body)

def t_own_test_not_on_a_dirty_tree():
    d = test_repo("leaves_file")
    try:
        add(d); queued(d, "B"); q = next_run(d); holds(d, q, "A")
        assert "own test passes" not in state(q, "A")["unproven"], f"a pass with files that are not committed counts: {state(q, 'A')['unproven']!r}"
    finally: rmtree(d)

def t_own_test_named_once():
    d = test_repo()
    try:
        mode_of(d, "A", "crash"); add(d); queued(d, "B"); run_until_idle(d); until(lambda: drv(d, "recover").returncode == 0, 30, "recover")
        assert drv(d, "set-state", "A", "queued").returncode == 0; q = next_run(d); a = state(q, "A")
        assert a["state"] == "draft" and a["unproven"].count("its own test passes") == 1, f"{a['state']}: {a['unproven']!r}"
    finally: rmtree(d)

def names_the_leaver(d):
    """`status` names the dirty file, the card whose test left it, and the way out; not a restore from git."""
    out = drv(d, "status").stdout; line = out[out.index("DIRTY"):].split("counts:")[0]
    assert "src/cov.dat: left by the test of A" in line and ".gitignore" in line and "git checkout" not in line, f"status does not say who left the file: {line!r}"

def t_leaver_after_a_fix():   # the driver runs the held card's test before it settles the card
    d = test_repo(body="leaves_green")
    try:
        mode_of(d, "A", "lie"); add(d); queued(d, "B"); holds(d, next_run(d), "A")
        assert drv(d, "add", "FIX", "builder", "prompts/p.md", *QUEUED, "--front", "--fixes", "A").returncode == 0
        q = next_run(d); assert state(q, "A")["settled"].startswith("fixed by FIX") and state(q, "B")["state"] == "queued", f"another path than planned: {q['items']}"
        stop = [x for x in log_text(d).splitlines() if "BLOCKED: B" in x][-1]
        assert "src/cov.dat: left by the test of A" in stop and ".gitignore" in stop, f"the stop does not say who left the file: {stop!r}"
        names_the_leaver(d)
        open(os.path.join(d, ".gitignore"), "a").write("\ncov.dat\n"); q = next_run(d); assert state(q, "B")["state"] == "landed", f"the advice does not end the stop: B is {state(q, 'B')['state']}"
    finally: rmtree(d)

def t_leaver_after_recover():
    d = test_repo(body="leaves_green")
    try:
        mode_of(d, "A", "crash"); add(d); run_until_idle(d); until(lambda: drv(d, "recover").returncode == 0, 30, "recover"); names_the_leaver(d)
    finally: rmtree(d)

def t_leaver_and_other_work():   # guard: a file of the person beside it keeps the old advice
    d = test_repo(body="leaves_green")
    try:
        add(d); next_run(d); open(os.path.join(d, "src", "mine.txt"), "w").write("x"); out = drv(d, "status").stdout
        assert "src/mine.txt" in out and "git checkout" in out and "mine.txt: left by" not in out, f"the other file is blamed on the test, or has no advice: {out!r}"
        for f in ("mine.txt", "cov.dat"): os.remove(os.path.join(d, "src", f))   # cleaned, and the idle driver has not looked again
        m = driver_copy(); cfg = m.load_config(os.path.join(d, "wrightcrew.config.json")); cfg["repo_root"] = d
        text = m.block_advice(cfg, queue_of(d), ["B (guarded paths dirty)"]); assert "commit or restore" in text, f"an empty advice: {text!r}"
    finally: rmtree(d)

def t_leaver_of_a_tracked_file():   # .gitignore does nothing for a file that git tracks
    d = test_repo(body="changes_tracked")
    try:
        add(d); queued(d, "B"); next_run(d); stop = [x for x in log_text(d).splitlines() if "BLOCKED: B" in x][-1]; out = drv(d, "status").stdout
        for text, old in ((stop, "commit or restore the dirty files"), (out, "git checkout")):
            assert "src/m.py: left by the test of A" in text and old in text and "add to .gitignore" not in text, f"advice that cannot help, or no card: {text!r}"
    finally: rmtree(d)

def t_leaver_names():
    d = test_repo(body="leaves_green")
    try:
        add(d); m = driver_copy(); cfg = m.load_config(os.path.join(d, "wrightcrew.config.json")); cfg.update(repo_root=d, runtime_dir=os.path.join(d, ".wrightcrew", "run"))
        def ran(): m.run_test(cfg, dict(state(queue_of(d), "A"))); return state(queue_of(d), "A").get("test_left")
        for f, t in (("a.txt", "done"), ("mine.txt", "x")): open(os.path.join(d, "src", f), "w").write(t)
        real, calls = m.dirty_state, []
        def once(c): calls.append(1); return {"git status failed": 1} if len(calls) == 1 else real(c)
        m.dirty_state = once; assert not ran(), "git gave no state before the test, and files are blamed on it"
        m.dirty_state = real; os.remove(os.path.join(d, "src", "cov.dat")); assert ran() == ["src/cov.dat"], f"files that were dirty before are blamed on the test: {ran()}"
        m.update_item(cfg, "A", test_left=["src/old.dat"]); os.remove(os.path.join(d, "src", "cov.dat")); assert ran() == ["src/cov.dat", "src/old.dat"], "the names of an earlier run are lost"
    finally: rmtree(d)

def t_no_retry_after_a_leftover():
    d = test_repo(body="leaves_green")
    try: add(d); queued(d, "B"); no_retry(d, next_run(d))
    finally: rmtree(d)

def t_retry_after_a_stop():
    d = test_repo("commit_hang")
    try:
        add(d)
        def go(p): wait_file(os.path.join(d, "hang_on")); drv(d, "stop"); p.wait(40)
        running(d, go); out = drv(d, "status").stdout
        assert "try it again" not in out and T_CMD in out and "if it fails, `driver.py set-state A queued`" in out, f"status offers a new try although nobody knows whether the test passes: {out!r}"
    finally: rmtree(d)

def t_settle_waits_for_the_review():
    def body(d):
        def refused(when):
            r = drv(d, "settle", "A", "--why", "mine"); text = r.stdout + r.stderr
            assert r.returncode == 1 and "A-REV" in text and when in text, f"settle while the review is {when}: rc {r.returncode}: {text!r}"
            assert state(queue_of(d), "A")["unproven"], "the hold went although settle was refused"
        def go(p): wait_file(os.path.join(d, "rev_started")); refused("running"); drv(d, "stop"); p.wait(40)
        mode_of(d, "A-REV", "rev_hang"); queued(d, "A"); running(d, go); refused("queued")
        assert drv(d, "set-state", "A-REV", "parked").returncode == 0; r = drv(d, "settle", "A", "--why", "mine"); assert r.returncode == 0, f"the named way out does not work: {r.stdout + r.stderr}"
        assert "mine" in state(next_run(d), "A")["settled"], "the reason is lost"
    in_repo(body, review_after_builder=True)

def t_holds_when_git_cannot_be_read(how):
    def body(d):
        import contextlib, io
        def boom(*a): raise OSError("git is gone")
        m = driver_copy(); m.git = boom if how == "raises" else lambda *a: (128, "")
        cfg = {"repo_root": d, "runtime_dir": os.path.join(d, ".wrightcrew", "run"), "guarded_paths": ["src"]}; os.makedirs(cfg["runtime_dir"], exist_ok=True)
        m.add_item(cfg, "A", "builder", "p", extra={"base": "0" * 40, "unproven": "its lane has not ended"}); m.update_item(cfg, "A", state="running")
        with contextlib.redirect_stdout(io.StringIO()): m.reconcile(cfg)
        queued(d, "B"); q = queue_of(d); assert state(q, "A")["state"] == "failed", state(q, "A")
        assert state(q, "A")["unproven"] and m.held_for(q, state(q, "B")) == ["A"], f"nobody knows what A left, and it does not hold: {state(q, 'A')}"
    in_repo(body)

def t_old_queue_does_not_hold():   # guard: a queue file of an older driver
    def body(d):
        queued(d, "A", "B"); q = queue_of(d); a = state(q, "A")
        a.update(state="failed", commits=["0" * 40], note="claim not proven", attempts=1); json.dump(q, open(os.path.join(d, ".wrightcrew", "run", "queue.json"), "w"))
        q = next_run(d); assert state(q, "B")["state"] == "landed", f"B is {state(q, 'B')['state']}"
    in_repo(body)

HOLD_CASES = [
    ("hold: a failed card with a commit without its [ID]", lambda: hold_case("untagged", "without [A], perhaps your own")),
    ("hold: the same with no guarded paths set", lambda: hold_case("untagged", "without [A]", guarded_paths=[])),
    ("hold: a failed card with its [ID] commit", lambda: hold_case("good_exit1", "its commit")),
    ("hold: a crash of the driver after a commit", t_hold_crash),
    ("hold: a decide error after a commit", t_hold_decide_error),
    ("hold: a retry without a new commit still holds", t_hold_retry_without_commit),
    ("hold: a review without a report runs once more, then holds", lambda: review_case("r_none", 2, "not readable")),
    ("hold: a review that ends with an error runs once more, then holds", lambda: review_case("r_exit3", 2, "not readable")),
    ("hold: findings hold at once", lambda: review_case("r_findings", 1, "review findings: ")),
    ("hold: a bad first line once, then CLEAN -> reviewed, the next card runs", t_bad_line_once),
    ("hold: a review whose id exists gets a new id", t_hold_review_id_exists),
    ("hold: add --front does not pass the waiting review", t_hold_front_before_review),
    ("fix: it runs under the hold, settles the card, the next one starts", t_fix_runs_and_settles),
    ("fix: proven, but the held card's test is still red", lambda: t_fix_stays("lie", "its own test: fail")),
    ("fix: proven, but it changed the held card's test", lambda: t_fix_stays("bend", "files of its test changed: tests/t.py")),
    ("fix: `landed` typed by hand settles nothing", t_fix_landed_by_hand),
    ("fix: it must name every held card", t_fix_names_every_held_card),
    ("fix: after findings, only a reviewed fix settles", t_fix_after_findings),
    ("fix: one proof settles once", t_fix_counts_once),
    ("fix: --fixes with an unknown card is refused", t_fixes_refused),
    ("review of a retry starts at the first try's start", t_retry_review_range),
    ("review covers a commit without [ID] after the last one", t_review_covers_untagged_tail),
    ("review of an earlier try decides nothing", t_old_review_decides_nothing),
    ("review of a fix covers the held card's commits and names it", t_fix_review_reads_the_held_work),
    ("review of a fix starts at the earliest of its cards", t_fix_review_starts_at_the_earliest),
    ("status: no new try after a crash when the card's own test passes", t_no_retry_after_a_crash),
    ("status: no new try after one was refused for a passing test", t_no_retry_after_a_refused_one),
    ("test leaves a file after a failed lane: the next lane is not blamed", lambda: t_left_by_the_test("untagged")),
    ("test leaves a file after a normal lane: the next lane is not blamed", lambda: t_left_by_the_test("land")),
    ("test left a file: a lane that changes it is blamed", lambda: t_left_then_touched_by_a_lane("edit_left")),
    ("test left a file: a lane that deletes it is blamed", lambda: t_left_then_touched_by_a_lane("drop_left")),
    ("own test: a pass on a dirty tree does not count", t_own_test_not_on_a_dirty_tree),
    ("own test: its pass is named once", t_own_test_named_once),
    ("dirty: a file left by the test of a card just fixed is named, with the card", t_leaver_after_a_fix),
    ("dirty: the same after recover", t_leaver_after_recover),
    ("guard: dirty: another file keeps its own advice", t_leaver_and_other_work),
    ("dirty: a tracked file that the test changed gets advice that helps", t_leaver_of_a_tracked_file),
    ("dirty: only what the test itself left is put on its card", t_leaver_names),
    ("status: no new try when the passing test left a file", t_no_retry_after_a_leftover),
    ("status: after a stop the test comes before a new try", t_retry_after_a_stop),
    ("settle: refused while the card's review waits or runs", t_settle_waits_for_the_review),
    ("hold: git gives an error -> it holds", lambda: t_holds_when_git_cannot_be_read("fails")),
    ("hold: git cannot be started -> it holds", lambda: t_holds_when_git_cannot_be_read("raises")),
    ("settle: the only way by hand; status, add and set-state name it", t_settle_by_hand),
    ("settle: refused inside a lane, like reset-streak and set-state reviewed", t_lane_cannot_settle),
    ("run: reviews on without the template is refused", lambda: t_refuses_without_review(no_template, "review_prompt.md")),
    ("run: reviews on without roles.review is refused", lambda: t_refuses_without_review(no_review_role, "no 'review'")),
    ("run: a template deleted during the run is still used", lambda: free_case("eats_template", reviews=True, a_state="reviewed")),
    ("guard: a failed card without a commit does not hold", lambda: free_case("nothing")),
    ("guard: CARD-CONFLICT with nothing changed does not hold", lambda: free_case("conflict", a_state="stopped")),
    ("guard: a card of an older queue file does not hold", t_old_queue_does_not_hold)]

def t_nothing_left():   # runs last: no temp folder of this run stays behind, and each case removed its own
    own = os.listdir(BASE)
    clean()
    left = own + [x for x in os.listdir(os.path.dirname(BASE)) if x == os.path.basename(BASE)]
    assert len(left) == 0, f"{len(left)} temp folder(s) left: {left}"

for n, f in [("checker guard / duplicate / bad id", t_guard), ("land -> review -> reviewed; draft held", t_land_and_review),
             ("C-1 unicode subject", t_unicode), ("C-2 missing runner -> failed", t_missing_runner),
             ("I-1 review covers the card range", t_review_range), ("I-2 CARD-CONFLICT text mid-subject", t_conflict_text),
             ("CARD-CONFLICT prefix -> stopped", t_conflict), ("I-7 review lane writing code -> failed", t_review_readonly),
             ("I-5 stop file ends a running lane", t_stop_kills_lane),
             ("v0.2 refill on an empty queue keeps the driver alive", t_refill_empty_queue),
             ("v0.2 UNCLEAN review keeps the card landed", t_review_unclean),
             ("W-02 checker == maker refused (add, set-state)", t_self_check_refused),
             ("W-04 empty driver.pid is LOCKED; run aborts", t_lock_empty_pid),
             ("W-04 driver does not delete a lock it does not own", t_lock_not_deleted_by_other),
             ("W-11 missing guarded path warns", t_warn_missing_guarded),
             ("W-14 status output is ASCII", t_status_ascii),
             ("V-04 queued builder item needs a maker", t_queue_needs_maker),
             ("V-07 status flags a stale driver.pid", t_status_stale_lock),
             ("V-08 lock released after an early exception", t_lock_released_on_early_error),
             ("V-05 recover clears a driver.pid held by a non-driver process", t_recover_foreign_pid),
             ("V-06 recover does not delete a driver.pid that changed", t_recover_owner_check),
             ("D-1 queue.lock stale breaker keeps a live lock", t_queue_lock_stale_breaker),
             ("C3-01 queue.lock put-back failure keeps the live holder", t_queue_lock_link_error),
             win_only("queue.lock goes although a waiting process has it open", t_lock_left_by_a_reader),
             ("queue.lock that cannot be removed is named in driver.log", t_lock_cannot_go),
             ("queue.lock: three processes write the queue at once", t_lock_three_writers),
             ("V-10 set-state --maker; maker == checker refused", t_set_state_maker),
             ("W2-03 a live real driver blocks run and recover; status RUNNING", t_live_driver_blocks),
             ("I1 CARD-CONFLICT after src/ commits -> failed", t_conflict_with_product_changes),
             ("I2 two user stops leave the builder streak at 0", t_user_stop_not_a_failure),
             ("I2 a backstop timeout (rc -3) still counts: streak 1", t_backstop_timeout_counts),
             ("I3 read-only violation pauses builders and flags the parent", t_readonly_violation_pauses_builders),
             ("B1 example runner, agent cannot start -> note says so", t_example_runner_missing_agent),
             ("I5 example config deadline is in the future; run starts", t_example_config_deadline),
             ("demo: one card reviewed, one false claim failed, from a path with a space", t_demo),
             ("demo: the kit and the demo in folders with accented and Chinese names", t_demo_accented),
             ("demo: a failed review ends it at once", t_demo_review_fails),
             ("demo: a review with findings ends it at once", t_demo_review_findings),
             ("demo: a slow write after the review is not a failure", t_demo_slow_close),
             ("I4 AGENTS template: no P-02/section 9; cited paths exist after the copy", t_agents_template),
             ("I7 status shows idle minutes", t_status_idle_minutes),
             ("I9 status names dirty guarded files and the fix; nothing cleans them", t_status_names_dirty_files),
             ("I9 L-30 no longer promises v0.5 automation", t_no_planned_v05_promise),
             ("L-55 every lane's launch text carries the quote-every-path rule", t_launch_text_quotes_paths),
             ("lessons: ids consecutive, L-54..L-56 present, no private detail in new text", t_lessons_ids_and_scrub),
             ("I10 tests never name the bare interpreter 'python'", t_no_bare_python_in_tests),
             ("I10 release_check passes on a consistent copy, fails on a changed README number", t_release_check),
             ("I8 docs sweep: claims scoped, minors closed, launch path quoted", t_docs_sweep),
             *TEST_CASES, *RUN_CASES, *STOP_CASES, *HOLD_CASES,
             ("a zombie counts as dead, and its group is still ended (faked /proc)", t_zombie_faked),
             ("a real zombie counts as dead (POSIX)", t_zombie_real),
             ("0 temp folders left after the run", t_nothing_left)]:
    case(n, f)
for r, n in results: print(f"{r:<4} {n}")
print(f"{sum(r == 'ok' for r, _ in results)} ok / {sum(r == 'FAIL' for r, _ in results)} FAIL / {sum(r == 'SKIP' for r, _ in results)} SKIP")
sys.exit(1 if any(r == "FAIL" for r, _ in results) else 0)
