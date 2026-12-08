"""Tests for tools/run_lane.example.py, run as a real process. No model, no network.   python tests/test_run_lane.py

Every case runs from a temp folder whose path contains a space (L-25). Cases that need POSIX or Windows print SKIP
on the other system; a SKIP is not a pass and is not counted as one.
"""
import atexit, os, shutil, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "..", "tools", "run_lane.example.py")
sys.path.insert(0, os.path.join(HERE, "..", "wrightcrew"))
import driver as D

CHILD = r'''
import subprocess, sys, time
c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
open(sys.argv[1], "w").write(str(c.pid))
time.sleep(120)
'''


# Every folder of this run, and of the processes it starts, is made in one folder that is removed at the end, pass or fail.
BASE = tempfile.mkdtemp(prefix="wrightcrew run lane ")   # a space in the path
tempfile.tempdir = os.environ["TMP"] = os.environ["TEMP"] = os.environ["TMPDIR"] = BASE


def clean():
    for _ in range(50):   # Windows: a process that was just killed may hold its folder for a moment
        shutil.rmtree(BASE, ignore_errors=True)
        if not os.path.exists(BASE): return
        time.sleep(0.2)


atexit.register(clean)   # also after Ctrl+C or an error outside the cases


def sandbox():
    return tempfile.mkdtemp(prefix="lane ")


def run_runner(d, cmd, timeout_s=60, env=None, wait=90):
    launch = os.path.join(d, "launch text.txt"); log = os.path.join(d, "lane log.txt")
    open(launch, "w", encoding="utf-8").write("TASK x\n")
    r = subprocess.run([sys.executable, RUNNER, "--timeout", str(timeout_s), "--log", log, "--launch", launch, "--", *cmd],
                       cwd=d, capture_output=True, text=True, env=env, timeout=wait)
    return r, (open(log, encoding="utf-8", errors="replace").read() if os.path.exists(log) else "")


def wait_dead(pid, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if not D.pid_alive(pid): return True
        time.sleep(0.3)
    return False


def t_cmd_shim():   # B1: a name that only resolves through PATHEXT (pi.cmd) must start
    if os.name != "nt": return "SKIP"
    d = sandbox()
    open(os.path.join(d, "fakepi.py"), "w").write("import sys; print('AGENT-RAN', sys.stdin.read().strip())\n")
    open(os.path.join(d, "fakepi.cmd"), "w").write(f'@"{sys.executable}" "%~dp0fakepi.py" %*\r\n')
    env = dict(os.environ, PATH=d + os.pathsep + os.environ["PATH"])
    r, log = run_runner(d, ["fakepi", "-p"], env=env)
    assert r.returncode == 0, f"rc {r.returncode}: {r.stderr[-300:]} / {log[-300:]}"
    assert "AGENT-RAN TASK x" in log, f"agent did not run: {log!r}"


def t_missing_command():   # B1: the reason lands in the log, rc 127
    d = sandbox()
    r, log = run_runner(d, ["no_such_agent_cmd_xyz", "-p"])
    assert r.returncode == 127, f"rc {r.returncode}: {r.stderr[-300:]}"
    assert "RUNNER ERROR" in log and "no_such_agent_cmd_xyz" in log, f"log lacks the reason: {log!r}"
    assert "Traceback" not in r.stderr, "traceback instead of a clean message"


def t_timeout_kills_tree():   # L-21: the child of the agent dies too
    d = sandbox(); pidf = os.path.join(d, "child.pid")
    open(os.path.join(d, "agent.py"), "w").write(CHILD)
    r, log = run_runner(d, [sys.executable, os.path.join(d, "agent.py"), pidf], timeout_s=4)
    assert r.returncode == 124, f"rc {r.returncode}: {log[-300:]}"
    assert "TIMEOUT" in log, log
    assert os.path.exists(pidf), "child never started"
    cpid = int(open(pidf).read())
    try: assert wait_dead(cpid), f"child pid {cpid} survived the timeout kill"
    finally:
        if D.pid_alive(cpid): D.kill_tree(cpid)


def t_space_in_paths():   # L-25: launch, log and script paths with spaces
    d = sandbox()
    open(os.path.join(d, "agent one.py"), "w").write("import sys; print('SPACES-OK', sys.stdin.read().strip())\n")
    r, log = run_runner(d, [sys.executable, os.path.join(d, "agent one.py")])
    assert r.returncode == 0 and "SPACES-OK TASK x" in log, f"rc {r.returncode}: {log!r}"


def t_agent_rc_passes_through():
    d = sandbox()
    r, log = run_runner(d, [sys.executable, "-c", "import sys; sys.exit(7)"])
    assert r.returncode == 7, f"rc {r.returncode}"
    assert "lane end rc=7" in log, log


def t_stop_kills_agent():   # I6 (POSIX): the driver's kill of the runner must also end the agent
    if os.name == "nt": return "SKIP"
    d = sandbox(); pidf = os.path.join(d, "child.pid")
    open(os.path.join(d, "agent.py"), "w").write(CHILD)
    launch = os.path.join(d, "l.txt"); open(launch, "w").write("x")
    p = subprocess.Popen([sys.executable, RUNNER, "--timeout", "600", "--log", os.path.join(d, "log"), "--launch", launch, "--",
                          sys.executable, os.path.join(d, "agent.py"), pidf], cwd=d, start_new_session=True)   # as the driver does
    end = time.time() + 15
    while time.time() < end and not os.path.exists(pidf): time.sleep(0.2)
    assert os.path.exists(pidf), "agent never started"
    time.sleep(0.5); cpid = int(open(pidf).read())
    D.kill_tree(p.pid); p.wait(30)
    try: assert wait_dead(cpid), f"agent child {cpid} survived the driver's stop"
    finally:
        if D.pid_alive(cpid): os.kill(cpid, 9)


def t_nothing_left():   # runs last: no temp folder of this run stays behind
    assert os.listdir(BASE), "the cases did not use the folder of this run"
    clean()
    left = [x for x in os.listdir(os.path.dirname(BASE)) if x == os.path.basename(BASE)]
    assert len(left) == 0, f"{len(left)} temp folder(s) left: {left}"


results = []
for name, f in [("B1 .cmd shim starts via PATHEXT (Windows)", t_cmd_shim),
                ("B1 missing command: rc 127 and the reason in the log", t_missing_command),
                ("L-21 timeout kills the agent's child (rc 124)", t_timeout_kills_tree),
                ("L-25 paths with spaces", t_space_in_paths),
                ("agent exit code passes through", t_agent_rc_passes_through),
                ("I6 driver stop ends the agent too (POSIX)", t_stop_kills_agent),
                ("0 temp folders left after the run", t_nothing_left)]:
    try:
        r = f(); results.append((r or "ok", name))
    except AssertionError as e: results.append(("FAIL", f"{name}: {e}"))
    except Exception as e: results.append(("FAIL", f"{name}: {type(e).__name__}: {e}"))   # noqa: BLE001
for r, n in results: print(f"{r:<4} {n}")
print(f"{sum(r == 'ok' for r, _ in results)} ok / {sum(r == 'FAIL' for r, _ in results)} FAIL / {sum(r == 'SKIP' for r, _ in results)} SKIP")
sys.exit(0 if not any(r == "FAIL" for r, _ in results) else 1)
