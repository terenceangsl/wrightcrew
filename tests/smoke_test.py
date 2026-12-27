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
mode = open("mode.txt").read().strip() if os.path.exists("mode.txt") else "land"
def commit(msg, path="src/a.txt"):
    open(path, "a", encoding="utf-8").write(cid + "\n")
    subprocess.run(["git", "add", path]); subprocess.run(["git", "commit", "-qm", msg])
if len(sys.argv) > 3: open("models.txt", "a").write(cid + " " + " ".join(sys.argv[3:]) + "\n")
if mode == "exit3":          sys.exit(3)
if mode.endswith(("_exit1", "_exit124")) and not cid.endswith("-REV"):   # the agent's program ends with an error after its commit
    how, code = mode.split("_exit")
    if how == "lie": commit(f"[{cid}] done", "notes.txt")
    else: commit(f"[{cid}] landed")
    if how == "bend": open("tests/t.py", "w").write("print('ok')\n"); subprocess.run(["git", "add", "tests"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] test"])
    if how == "dirty": open("src/notes.tmp", "w").write("x")
    open(log, "w").write("ok"); sys.exit(int(code))
if cid.startswith("REFILL-"):
    pass   # a refill lane that writes nothing
elif cid.endswith("-REV"):
    t = open(re.search(r"follow \"(.+?)\" exactly;", t).group(1), encoding="utf-8").read()   # the review prompt file
    rp = re.search(r"(\.wrightcrew[\\/]run[\\/]reviews[\\/][^\s`]+-REV\.md)", t).group(1)
    os.makedirs(os.path.dirname(rp), exist_ok=True)
    if mode == "review_writes_code": commit(f"[{cid}] oops")
    if mode.startswith("rev_") and not os.path.exists("rev_started"):   # the first review hangs until it is ended
        if mode == "rev_writes_hang": commit(f"[{cid}] oops")
        open("rev_started", "w").write("x"); time.sleep(600)
    open(rp, "w").write("UNCLEAN: 2 defects\n" if mode == "review_unclean" else "CLEAN\n")
elif mode in ("land", "review_writes_code", "review_unclean", "rev_hang", "rev_writes_hang"): commit(f"[{cid}] landed")
elif mode == "unicode":        commit(f"[{cid}] landed ❌→ ok")
elif mode == "land_record":    commit(f"[{cid}] code"); commit(f"[{cid}] RECORD", "notes.txt")
elif mode == "conflict_text":  commit(f"[{cid}] landed; earlier CARD-CONFLICT resolved")
elif mode == "conflict":       open("notes.txt", "a").write("x"); subprocess.run(["git", "add", "notes.txt"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] CARD-CONFLICT: bad card"])
elif mode == "conflict_src":   commit(f"[{cid}] wip"); commit(f"[{cid}] CARD-CONFLICT: bad card", "notes.txt")
elif mode == "hang":           time.sleep(600)
elif mode == "lie":            commit(f"[{cid}] done, test 3/3 green", "notes.txt")   # says done, src unchanged
elif mode == "bend":           open("tests/t.py", "w").write("print('ok')\n"); commit(f"[{cid}] code"); subprocess.run(["git", "add", "tests"]); subprocess.run(["git", "commit", "-qm", f"[{cid}] test"])
elif mode == "new_file":       commit(f"[{cid}] code"); open("tests/skip_all.txt", "w").write("")
elif mode == "del_file":       commit(f"[{cid}] code"); os.remove("tests/helper.txt")
elif mode == "leaves_file":    commit(f"[{cid}] landed"); open("src/notes.tmp", "w").write("x")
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
        d = fn(); results.append(("ok", name))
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
    planted("examples/fake_agent.py", 'if cid.endswith("-REV"):', 'if cid.endswith("-REV"):\n    sys.exit(1)', 1, "FAILED", 20)

def t_demo_review_findings():   # a review that found something ends it at once too
    planted("examples/fake_agent.py", 'f.write("CLEAN\\n', 'f.write("FINDINGS (1)\\n', 1, "FAILED", 20)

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
for k in [k for k in os.environ if k.upper() in ("PYTHONDONTWRITEBYTECODE", "NODEFAULTCURRENTDIRECTORYINEXEPATH")]:
    del os.environ[k]   # an agent's shell may set these; a user's terminal does not, and each of them hides a fault
HEAD = "import os, subprocess, sys, time\nsys.path.insert(0, 'src')\nimport m\ndone = open('src/a.txt').read() != 'a\\n'\n"
BODY = {"plain": "sys.exit(0 if done else 'not done')\n",
        "hang": "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'])\nopen('child.pid', 'w').write(str(c.pid))\nc.wait()\n",
        "slow_before": "if not done: open('mark.txt', 'w').close(); time.sleep(90)\n",
        "slow_after": "if not done: sys.exit('not done')\nopen('mark.txt', 'w').close(); time.sleep(8)\n",
        "leaves": "open('src/left.txt', 'w').write('x')\nsys.exit('red')\n",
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

WIN_ONLY = [("test: a python.cmd left in the project folder is not taken", lambda: proven("shim", "failed", "claim not proven", cmd="python tests/t.py"))] if os.name == "nt" else []
if os.name == "nt": WIN_ONLY += [
    ("test: an unlisted script in another letter case is refused", lambda: refused("the command uses tests/t.py", cmd=f'"{sys.executable}" Tests/T.py', files=("tests/helper.txt",)))]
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

STOP_CASES = [("stop command: the driver removes its own file, the next run starts", t_stop_command_leaves_nothing),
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
            assert "reset-streak" in drv(d, "status").stdout.split("idle:")[1].splitlines()[0], "status does not name the command"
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
             *TEST_CASES, *RUN_CASES, *STOP_CASES,
             ("0 temp folders left after the run", t_nothing_left)]:
    case(n, f)
for r, n in results: print(f"{r:<4} {n}")
print(f"{sum(r == 'ok' for r, _ in results)} ok / {sum(r == 'FAIL' for r, _ in results)} FAIL")
sys.exit(0 if all(r == "ok" for r, _ in results) else 1)
