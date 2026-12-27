"""Wrightcrew driver: runs queued agent lanes one at a time, with no orchestrator in the loop.

Generalised from the origin project's week driver (2026-10). See docs/pipeline.md and docs/lessons.md.
Requires Python 3.9+ and git on PATH. Run every command from the repo root.

  python wrightcrew/driver.py run                    # the USER starts this, in their own terminal (L-07)
  python wrightcrew/driver.py status [--all]
  python wrightcrew/driver.py add ID ROLE PROMPT [--state draft|queued|hold] [--maker M] [--checker C] [--front] [--order N]
  python wrightcrew/driver.py set-state ID STATE [--maker M] [--checker C] [--note TEXT] [--force]
  python wrightcrew/driver.py reset-streak           # re-enable builder lanes after the failure-streak pause
  python wrightcrew/driver.py recover                # mark orphaned `running` items failed (only when no driver runs)
  python wrightcrew/driver.py stop                   # writes the stop file; a running lane is ended too

All state lives in <runtime_dir>/queue.json, changed ONLY through this CLI; never rename files (L-16).
"""
import argparse, datetime, hashlib, json, os, re, shlex, shutil, signal, subprocess, sys, time

STATES = ["draft", "checked", "queued", "hold", "running", "landed", "reviewed", "stopped", "failed", "parked"]
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHELL_SAFETY = (
    "SHELL SAFETY (mandatory): in Git Bash NEVER put PowerShell code containing $ inside double quotes; use single "
    "quotes or a .ps1 file run with `powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File x.ps1`. "
    "ALWAYS pass -NonInteractive to powershell. Wrap any command that could hang in `timeout 600 <cmd>`. "
    "QUOTE EVERY PATH (they may contain a space) and pass arguments as a list; never open a file with start, explorer or os.startfile. "
    "Close every process you start, by PID.\n")
NO_PYC = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
READ_ONLY_NOTE = "READ-ONLY ROLE: do not edit or commit anything under the guarded paths: {paths}.\n"


# ---------- config and paths ----------
def control_key(v, key=""):
    """The key of the first string that holds a control character: a single backslash in a path (C:\\tools) is valid JSON."""
    if isinstance(v, str): return key if any(ord(c) < 32 for c in v) else ""
    for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
        found = control_key(x, f"{key}[{k}]" if isinstance(k, int) else f"{key}.{k}" if key else k)
        if found: return found
    return ""

def load_config(path):
    if not os.path.exists(path): raise SystemExit(f"no config at {path}; copy wrightcrew.config.example.json")
    try:
        with open(path, encoding="utf-8-sig") as f: cfg = json.load(f)
    except json.JSONDecodeError as e:
        raise SystemExit(f"{path} line {e.lineno}: not valid JSON ({e.msg}); in a Windows path write / instead of \\")
    bad = control_key(cfg)
    if bad: raise SystemExit(f"{path}: {bad} holds a control character (a single backslash in a Windows path?); write / instead")
    root = os.path.abspath(cfg.get("repo_root", "."))
    cfg["repo_root"] = root
    cfg["runtime_dir"] = os.path.join(root, cfg.get("runtime_dir", ".wrightcrew/run"))
    os.makedirs(cfg["runtime_dir"], exist_ok=True)
    for r in ("builder",):
        if r not in cfg.get("roles", {}): raise SystemExit(f"config.roles must define '{r}'")
    if cfg.get("deadline"):
        d = datetime.datetime.fromisoformat(cfg["deadline"])
        if d.tzinfo is not None: d = d.astimezone().replace(tzinfo=None)   # compare in local naive time
        cfg["_deadline"] = d
    return cfg

def P(cfg, name): return os.path.join(cfg["runtime_dir"], name)
def now(): return datetime.datetime.now()
def stamp(): return now().strftime("%Y-%m-%d %H:%M")

def log(cfg, msg):
    line = f"{stamp()} {msg}"
    print(line, flush=True)
    with open(P(cfg, "driver.log"), "a", encoding="utf-8") as f: f.write(line + "\n")


# ---------- processes ----------
def pid_alive(pid):
    if pid is None: return False
    if os.name == "nt":
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True)
        return re.search(rf"\b{pid}\b", r.stdout) is not None
    try: os.kill(pid, 0); return True
    except OSError: return False

def cmdline_of(pid):
    """Command line of a live pid, or None if it cannot be read (V-05)."""
    try:
        if os.name == "nt":
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                                f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"],
                               capture_output=True, text=True, timeout=30)
            out = r.stdout.strip()
        elif os.path.exists(f"/proc/{pid}/cmdline"):
            with open(f"/proc/{pid}/cmdline", "rb") as f: out = f.read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        else:
            out = subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=30).stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError, ValueError): return None

def driver_alive(pid):
    """True if pid is alive AND is a Wrightcrew driver, so a reused pid does not look like a driver (V-05).
    If the command line cannot be read, be conservative: count it as a driver."""
    if not pid_alive(pid): return False
    c = cmdline_of(pid)
    return True if c is None else "driver.py" in c.lower()   # W2-02: Windows paths are case-insensitive (DRIVER.PY)

def manual_exit(cfg, pid):
    """W2-05: suggest deleting driver.pid by hand only when the command line could not be read."""
    if cmdline_of(pid) is not None: return f"pid {pid} is a Wrightcrew driver; use `driver.py stop`."
    return f"The command line of pid {pid} cannot be read; if it is not a Wrightcrew driver, delete {P(cfg, 'driver.pid')} by hand."

def kill_tree(pid):
    """Kill a process and all its children, by PID (never by image name, L-04)."""
    if not pid_alive(pid): return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True)
    else:
        try: pgid = os.getpgid(pid)
        except OSError: return
        try: os.killpg(pgid, signal.SIGTERM)   # I6: let the runner end the agent's own session first
        except OSError: return
        time.sleep(3)
        try: os.killpg(pgid, signal.SIGKILL)
        except OSError: pass


# ---------- queue.json with a lock (driver and CLI both write) ----------
class QueueLock:
    SPINS = 300   # x 0.1 s = the 30 s wait
    def __init__(self, cfg): self.cfg = cfg; self.path = P(cfg, "queue.lock")
    def __enter__(self):
        for _ in range(self.SPINS):
            try:
                fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY); os.write(fd, str(os.getpid()).encode()); os.close(fd)
                return self
            except FileExistsError:
                try:
                    holder = open(self.path).read().strip()
                    stale = time.time() - os.path.getmtime(self.path) > 60
                    if stale and not (holder.isdigit() and pid_alive(int(holder))): self._break_stale(holder); continue
                except OSError: pass
                time.sleep(0.1)
        raise SystemExit("ABORT: queue.lock busy for 30 s")
    def _break_stale(self, holder):
        """D-1 (L-26): delete only the stale file we judged. Claim it by an atomic rename (one waiter wins), then re-read:
        if a live lock slipped in during pid_alive, put it back. Remaining window: between the rename and the put-back a third
        waiter can create queue.lock and enter; that is detected only if the put-back finds queue.lock present (LOCK ALARM in the
        log, SystemExit), and the two holders may overlap briefly. Any put-back failure keeps the claimed file and aborts."""
        claimed = f"{self.path}.stale.{os.getpid()}"
        try: os.remove(claimed)   # C3-02: only our own name, left over from an earlier alarm (Windows rename will not overwrite)
        except OSError: pass
        try: os.rename(self.path, claimed)
        except OSError: time.sleep(0.1); return   # another waiter claimed or removed it first; pause so the 30 s budget holds, then retry
        try: now = open(claimed).read().strip()
        except OSError: now = None
        if now == holder:
            try: os.remove(claimed)
            except OSError: pass
            return
        try: os.link(claimed, self.path)   # not the lock we judged: restore it, atomically, never overwriting
        except OSError as e:   # C3-01: FileExistsError or no hard links (FAT): never drop the live holder
            log(self.cfg, f"LOCK ALARM: could not put back live queue.lock ({type(e).__name__}); live holder {now!r} kept in {claimed}")
            raise SystemExit("ABORT: queue.lock race; see driver.log (LOCK ALARM)")
        try: os.remove(claimed)
        except OSError: pass
    def __exit__(self, *a):
        try: os.remove(self.path)
        except OSError: pass

def read_q(cfg):
    p = P(cfg, "queue.json")
    if not os.path.exists(p): return {"items": [], "builder_fail_streak": 0}
    for _ in range(50):
        try:
            with open(p, encoding="utf-8") as f: q = json.load(f)
            q.setdefault("builder_fail_streak", 0); return q
        except (PermissionError, json.JSONDecodeError): time.sleep(0.1)
    raise SystemExit("ABORT: cannot read queue.json")

def write_q(cfg, q):
    p = P(cfg, "queue.json"); tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f: json.dump(q, f, indent=2)
    for _ in range(50):   # Windows: os.replace fails while a reader holds the file open (I-6)
        try: os.replace(tmp, p); return
        except PermissionError: time.sleep(0.1)
    raise SystemExit("ABORT: cannot replace queue.json (held open)")

def find(q, item_id):
    for it in q["items"]:
        if it["id"] == item_id: return it
    return None

def mutate(cfg, fn):
    with QueueLock(cfg):
        q = read_q(cfg); r = fn(q); write_q(cfg, q); return r

def update_item(cfg, item_id, **fields):
    def f(q):
        it = find(q, item_id)
        if it is None: raise SystemExit(f"no item {item_id}")
        it.update(fields); it["updated"] = stamp()
    mutate(cfg, f)

def add_item(cfg, item_id, role, prompt, state="draft", maker="", checker="", front=False, order=None, extra=None):
    if not ID_RE.match(item_id): raise SystemExit(f"bad id {item_id!r}: use letters, digits, . _ - (max 64)")
    if state not in STATES or state == "running": raise SystemExit(f"bad initial state {state}")
    def f(q):
        if find(q, item_id): raise SystemExit(f"item {item_id} already exists (never overwrite, L-17)")
        orders = [it["order"] for it in q["items"]] or [0]
        o = order if order is not None else ((min(orders) - 10) if front else (max(orders) + 10))
        it = {"id": item_id, "role": role, "prompt": prompt, "state": state, "order": o, "maker": maker,
              "checker": checker, "attempts": 0, "commits": [], "lane_pid": None, "note": "",
              "added": stamp(), "updated": stamp()}
        if extra: it.update(extra)
        q["items"].append(it)
    mutate(cfg, f)


# ---------- git ----------
def git(cfg, *args):
    r = subprocess.run(["git", "-c", "i18n.logOutputEncoding=UTF-8", *args], cwd=cfg["repo_root"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")   # C-1
    return r.returncode, r.stdout

def head(cfg):
    rc, out = git(cfg, "rev-parse", "HEAD")
    return out.strip() if rc == 0 else None

def card_commits(cfg, item_id, start, end="HEAD"):
    """Commits in start..end whose subject STARTS with [ID] (I-2). Oldest first."""
    rng = f"{start}..{end}" if start else end
    rc, out = git(cfg, "log", "--reverse", "--format=%H%x09%s", rng)
    tag = f"[{item_id}]"
    return [ln.split("\t", 1) for ln in out.splitlines() if "\t" in ln and ln.split("\t", 1)[1].lstrip().startswith(tag)]

def guarded_dirty(cfg):
    paths = cfg.get("guarded_paths", [])
    if not paths: return ""
    rc, out = git(cfg, "status", "--short", "--", *paths)
    return out.strip() if rc == 0 else "git status failed"

def touched_guarded(cfg, start):
    paths = cfg.get("guarded_paths", [])
    if not paths or not start: return ""
    rc, out = git(cfg, "diff", "--name-only", f"{start}..HEAD", "--", *paths)
    return out.strip()

def model_up(cfg):
    url = cfg.get("health_url")
    if not url: return True
    try:
        import urllib.request
        urllib.request.urlopen(url, timeout=15).read(); return True
    except Exception:
        return False


# ---------- stop conditions ----------
def stop_reason(cfg):
    for s in cfg.get("stop_files", ["STOP", "USER_BACK"]):
        if os.path.exists(P(cfg, s)): return f"stop file {s}"
    if cfg.get("_deadline") and now() >= cfg["_deadline"]: return "deadline reached"
    return None

STOP_MARK = "written by `driver.py stop`"   # only a file that says so is removed by the driver

def stop_path(cfg):
    return P(cfg, cfg.get("stop_files", ["STOP"])[0])

def stop_marked(cfg):
    try:
        with open(stop_path(cfg), encoding="utf-8", errors="replace") as f: return STOP_MARK in f.read()
    except OSError:
        return False

def cmd_stop(cfg):
    pidf = P(cfg, "driver.pid"); pid = read_pid_file(pidf)
    if not os.path.exists(pidf) or (pid is not None and pid.isdigit() and not driver_alive(int(pid))):
        print("no driver is running; nothing to stop, no stop file written")
    elif os.path.exists(stop_path(cfg)) and not stop_marked(cfg):   # someone else's file keeps its words and stays
        print("a stop file is already there; the driver ends the running lane and exits, and the file stays")
    else:
        with open(stop_path(cfg), "w", encoding="utf-8") as f: f.write(f"{stamp()} {STOP_MARK}\n")
        print("stop file written; the driver ends the running lane and exits")

def nap(cfg, seconds, queue_seen=None):
    """Sleep in small steps so stop files and the deadline are noticed (I-5), and with queue_seen a changed queue too."""
    end = time.time() + seconds
    while time.time() < end:
        if stop_reason(cfg) or (queue_seen and json.dumps(read_q(cfg)) != queue_seen): return
        time.sleep(min(float(cfg.get("poll_s", 10)), max(0, end - time.time())))


# ---------- idle visibility (I7, L-46/L-47: a quiet driver must say so) ----------
def idle_path(cfg): return P(cfg, "idle.json")

def note_idle(cfg, blocked, drafts):
    """Called each time the driver finds nothing runnable. `since` is kept from the first idle moment; the rest is refreshed."""
    since = time.time()
    try:
        with open(idle_path(cfg), encoding="utf-8") as f: since = float(json.load(f).get("since", since))
    except (OSError, ValueError, TypeError, AttributeError): pass
    with open(idle_path(cfg), "w", encoding="utf-8") as f: json.dump({"since": since, "blocked": blocked, "drafts": drafts}, f)
    return int((time.time() - since) // 60)

def clear_idle(cfg):
    try: os.remove(idle_path(cfg))
    except OSError: pass

def read_idle(cfg):
    try:
        with open(idle_path(cfg), encoding="utf-8") as f: d = json.load(f)
        d["minutes"] = int((time.time() - float(d["since"])) // 60); return d
    except (OSError, ValueError, KeyError, TypeError): return None


# ---------- lanes ----------
def run_lane(cfg, it, track=True):
    """Returns (rc, note). Never raises: any error becomes rc=-1 with a note (C-2).
    track=False for synthetic lanes (refill) that are not queue items."""
    proc = None
    try:
        role_cfg = cfg["roles"][it["role"]]
        name = f"{it['id']}_a{max(1, it['attempts'])}"
        lane_log = P(cfg, f"lane_{name}.log"); launch = P(cfg, f"lane_{name}_launch.txt")
        prompt_path = os.path.join(cfg["repo_root"], it["prompt"])
        if not os.path.exists(prompt_path): return -1, f"prompt missing: {it['prompt']}"
        text = (f"TASK ({it['role']} role, card {it['id']}): follow \"{prompt_path}\" exactly; that card only, then STOP. "
                f"Every commit subject starts with [{it['id']}].\n" + SHELL_SAFETY)
        if it["role"] == "builder" and it.get("test"):
            text += f"\nThe driver runs this card's test itself, before you start and after you end: {it['test']}\nIt must pass at the end.\n"
            if it.get("test_files"):
                text += (f"Do not change, add or delete anything in: {', '.join(it['test_files'])}. "
                         "Tests of your own go somewhere else.\n")
        if it["role"] != "builder":
            text += READ_ONLY_NOTE.format(paths=", ".join(cfg.get("guarded_paths", [])) or "(none)")
        with open(launch, "w", encoding="utf-8", newline="\n") as f: f.write(text)
        tmo = int(cfg.get("lane_timeout_s", 14400))
        fill = {"tools": role_cfg["tools"], "name": name, "launch": launch, "log": lane_log,
                "timeout": str(tmo), "model": role_cfg.get("model", cfg.get("model", ""))}
        cmd = []
        for a in role_cfg.get("runner", cfg["runner"]):
            for k, v in fill.items(): a = a.replace("{" + k + "}", v)   # plain replace: braces elsewhere are safe
            cmd.append(a)
        kw = {"cwd": cfg["repo_root"], "env": NO_PYC}   # maker and reviewer run Python tests: no __pycache__ in the guarded paths
        if os.name != "nt": kw["start_new_session"] = True
        proc = subprocess.Popen(cmd, **kw)
        if track: update_item(cfg, it["id"], lane_pid=proc.pid)
        log(cfg, f"LAUNCH {it['role']} {it['id']} pid {proc.pid} -> {lane_log}")
        backstop = time.time() + tmo + 600   # if the runner ignores {timeout}
        while proc.poll() is None:
            why = stop_reason(cfg) if cfg.get("stop_kills_running_lane", True) else None
            if why or time.time() > backstop:
                note = why or "backstop timeout"
                log(cfg, f"ENDING lane {it['id']} ({note})"); kill_tree(proc.pid); proc.wait(30)
                return (-2 if why else -3), note   # -2 = ended by the user (stop file / deadline), -3 = backstop timeout (I2)
            time.sleep(float(cfg.get("poll_s", 5)))
        log(cfg, f"EXIT {it['id']} rc={proc.returncode}")
        return proc.returncode, ""
    except BaseException as e:   # noqa: BLE001 - any error must release the item and its lane
        if proc is not None and proc.poll() is None: kill_tree(proc.pid)
        if isinstance(e, KeyboardInterrupt): raise
        return -1, f"driver error: {type(e).__name__}: {e}"

# ---------- the card's own test: the driver runs it, not the maker ----------
def test_args(cmd):
    args = shlex.split(cmd.replace("\\", "\\\\") if os.name == "nt" else cmd)   # Windows: a backslash is part of a path, not an escape
    if not args: raise ValueError("the command is empty")
    if any(re.match(r"\d?(&&|\|\|?|[;&<>])", a) or a.endswith(";") for a in args):
        raise ValueError("the driver starts the test without a shell: put `&&`, `|` or `>` into a script of your own and name that")
    return args

def test_state(cfg, it):
    """{file: hash of its content now} for the test's files; a folder stands for every file in it that git does not ignore."""
    out = {}
    for t in it.get("test_files") or []:
        names = [t]
        if os.path.isdir(os.path.join(cfg["repo_root"], t)):
            names = [n for n in git(cfg, "ls-files", "-coz", "--exclude-standard", "--", ":(literal)" + t)[1].split("\0") if n] or [t]
        for n in names:
            try:
                with open(os.path.join(cfg["repo_root"], n), "rb") as f: out[n] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
            except OSError: out[n] = "gone"   # missing, an empty folder, or a folder that git does not see
    return out

def on_disk(cfg, p):
    """The name as it is spelled on disk. Windows and macOS open `Tests/T.py` for `tests/t.py`; git does not match it."""
    drive, rest = os.path.splitdrive(os.path.normpath(os.path.join(cfg["repo_root"], p)))
    full = drive.upper() + os.sep
    for part in filter(None, rest.split(os.sep)):
        try: names = os.listdir(full)
        except OSError: names = []
        if part not in names and os.path.exists(os.path.join(full, part)):
            part = next((n for n in names if n.casefold() == part.casefold()), part)
        full = os.path.join(full, part)
    if os.path.isabs(p): return full
    try: return os.path.relpath(full, cfg["repo_root"]).replace(os.sep, "/")
    except ValueError: return full   # another drive

def test_moved(was, now_): return ", ".join(sorted(n for n in {**was, **now_} if was.get(n) != now_.get(n)))[:160]
def test_gone(state): return ", ".join(sorted(n for n, h in state.items() if h == "gone"))[:160]

def run_test(cfg, it, may_stop=True):
    """(result, last line of output); result = pass | fail | cannot start | timeout | stopped. Its output: test_<id>.log."""
    args = test_args(it["test"]); out = P(cfg, f"test_{it['id']}.log"); kw = {} if os.name == "nt" else {"start_new_session": True}
    own = os.path.join(cfg["repo_root"], args[0])   # a script of the project
    own = os.path.isfile(own) and (os.path.dirname(args[0]) or os.name == "nt") and own
    # found once, before the lane: a `python.cmd` that the maker leaves in the project is not taken
    prog = it.setdefault("_test_program", own or shutil.which(args[0]) or args[0])
    with open(out, "wb") as f:
        try:
            p = subprocess.Popen([prog] + args[1:], cwd=cfg["repo_root"], stdin=subprocess.DEVNULL,
                                 stdout=f, stderr=subprocess.STDOUT, env=NO_PYC, **kw)
        except OSError as e: return "cannot start", f"{args[0]}: {type(e).__name__}"
        try:
            end = time.time() + float(cfg.get("test_timeout_s", 600))
            while p.poll() is None:
                why = "stopped" if may_stop and stop_reason(cfg) else "timeout" if time.time() > end else ""
                if why: kill_tree(p.pid); p.wait(30); return why, ""
                time.sleep(0.2)
        except BaseException: kill_tree(p.pid); raise   # Ctrl+C too: never leave the test behind
    with open(out, encoding="utf-8", errors="replace") as f: lines = [x.strip() for x in f if x.strip()]
    return ("fail" if p.returncode else "pass"), f"exit {p.returncode}: {lines[-1] if lines else 'no output'}"[:200]

def test_before(cfg, it):
    """Before the lane: '' = the test fails, as it must; else why no lane starts."""
    was = it["_test_state"] = test_state(cfg, it)
    if test_gone(was): return f"the test's files are not there: {test_gone(was)}"
    moved = ", ".join(t for t, h in (it.get("test_was") or {}).items() if was.get(t) != h)[:160]   # by another card, or by an earlier try of this one
    if moved:
        return (f"the card's test changed since the card was added: {moved}. Read the change; if it is right, "
                f"name the files again: `set-state {it['id']} queued --test-files ...`")
    res, line = run_test(cfg, it)
    if res == "fail":
        left = " ".join(guarded_dirty(cfg).split())[:160] or test_moved(was, test_state(cfg, it))
        if left: return f"the card's test leaves files behind (let it clean up, or add them to .gitignore): {left}"
        log(cfg, f"TEST {it['id']} fails before the work, as it must ({line})"); return ""
    return {"pass": "the card's test passes before the work: the work is already in, or the test does not check it",
            "timeout": "the card's test runs longer than test_timeout_s"}.get(res, f"the card's test {res} ({line})")

STOPPED = "stopped while the card's test ran after the work"
def test_after(cfg, it):
    """After the lane: '' = the claim holds; else why not."""
    bent = test_moved(it.get("_test_state", {}), test_state(cfg, it))
    if bent: return "the card's own test was changed during the work: " + bent
    res, line = run_test(cfg, it, cfg.get("stop_kills_running_lane", True))
    if res == "stopped": return f"{STOPPED}: run it by hand; if it passes, `set-state {it['id']} landed`"
    if res != "pass":
        return "claim not proven, the card's test " + {
            "fail": f"fails: {line}", "timeout": "runs longer than test_timeout_s"}.get(res, f"{res} ({line})")
    # some tests write only when they pass (cache, coverage); do not let the reviewer take the blame
    left = " ".join(guarded_dirty(cfg).split())[:160]
    return (f"the card's test passes but leaves files in the guarded paths: {left}. Add them to .gitignore, "
            f"then `set-state {it['id']} landed`") if left else ""

def decide(cfg, it, rc, note, start):
    commits = card_commits(cfg, it["id"], start)
    shas = [c[0] for c in commits]
    if rc == -2 and it["role"] == "review" and not (touched_guarded(cfg, start) or guarded_dirty(cfg)):
        return "queued", shas, note   # a stopped review runs again; one that wrote code falls through and fails
    if rc in (-2, -3) and it["role"] != "review": return "failed", shas, note
    if rc == -3: return "failed", shas, note
    if rc == 127:   # B1: the runner could not start the agent; do not let "no [ID] commit" hide the cause
        return "failed", shas, f"runner could not start the agent (rc 127); see lane_{it['id']}_a{max(1, it['attempts'])}.log"
    if it["role"] == "builder":
        conflict = any(s.lstrip()[len(it["id"]) + 2:].lstrip().upper().startswith("CARD-CONFLICT") for _, s in commits)
        if conflict:
            t = touched_guarded(cfg, start)   # I1: pipeline.md promises "0 files changed"; committed product changes are a failure
            if t or guarded_dirty(cfg): return "failed", shas, "CARD-CONFLICT but guarded paths changed (card says stop with 0 files): " + " ".join(t.split())[:200]
            return "stopped", shas, note or "CARD-CONFLICT"
        left = guarded_dirty(cfg)
        # the work is in: the card's test decides, not the agent's exit code (-1 is a driver error, not an exit code)
        if commits and not left and (rc == 0 or (it.get("test") and rc != -1)):
            note = note or (f"the agent ended with exit code {rc} after its commit" if rc else "")
            why = test_after(cfg, it) if it.get("test") else ""
            return ("failed", shas, "; ".join(x for x in (why, note) if x)) if why else ("landed", shas, note or (
                "no test named" if not it.get("test") else "" if it.get("test_files") else "no test files protected"))
        why = [f"the agent ended with exit code {rc}"] * bool(rc) + ["no [ID] commit"] * (not commits)
        why += ["guarded paths dirty: " + " ".join(left.split())[:120]] * bool(left)
        return "failed", shas, note or "; ".join(why)
    # read-only roles (I-7)
    t = touched_guarded(cfg, start)
    if t or guarded_dirty(cfg): return "failed", shas, "READ-ONLY VIOLATION: guarded paths changed by a non-builder lane"
    if it["role"] == "review":
        rp = os.path.join(cfg["repo_root"], it.get("report", ""))
        if not it.get("report") or not os.path.exists(rp) or os.path.getmtime(rp) < it.get("_lane_t0", 0):
            return "failed", shas, "review wrote no (new) report"
    return ("landed" if rc == 0 else "failed"), shas, note

def queue_review(cfg, it, shas, start):
    rid = f"{it['id']}-REV"
    if rid in [x["id"] for x in read_q(cfg)["items"]]: log(cfg, f"review {rid} exists; not re-queued"); return
    tpl_path = os.path.join(cfg["repo_root"], cfg["review_template"])
    with open(tpl_path, encoding="utf-8") as f: tpl = f.read()
    rel = os.path.relpath(cfg["runtime_dir"], cfg["repo_root"])
    prompt_rel = os.path.join(rel, "prompts", f"{rid}.md")
    report_rel = os.path.join(rel, "reviews", f"{rid}.md")
    rng = f"{start}..{shas[-1]}" if start else shas[-1]   # the lane's whole range, code + records (I-1); root-safe
    body = (tpl.replace("{commit}", rng).replace("{commits}", " ".join(shas)).replace("{id}", it["id"])
               .replace("{test}", it.get("test") or "none named")
               .replace("{test_files}", ", ".join(it.get("test_files") or []) or "none protected")
               .replace("{report_path}", report_rel).replace("{fix_draft_path}", os.path.join(rel, "reviews", f"{rid}_fixcard.md")))
    os.makedirs(os.path.dirname(os.path.join(cfg["repo_root"], prompt_rel)), exist_ok=True)
    os.makedirs(os.path.join(cfg["runtime_dir"], "reviews"), exist_ok=True)
    with open(os.path.join(cfg["repo_root"], prompt_rel), "w", encoding="utf-8") as f: f.write(body)
    add_item(cfg, rid, "review", prompt_rel, state="queued", maker="driver", checker="n/a (read-only)", front=True,
             extra={"report": report_rel, "parent": it["id"]})
    log(cfg, f"REVIEW queued {rid} for {rng}")

def close_review(cfg, it):
    """A CLEAN review marks its parent `reviewed`; findings leave the parent `landed` with a note."""
    rp = os.path.join(cfg["repo_root"], it.get("report", ""))
    first = ""
    if os.path.exists(rp):
        with open(rp, encoding="utf-8", errors="replace") as f: first = f.readline().strip().upper()
    if first == "CLEAN": update_item(cfg, it["parent"], state="reviewed")   # exact match: "UNCLEAN" / "NOT CLEAN" are findings
    else: update_item(cfg, it["parent"], note=f"review findings: {it.get('report')}")


# ---------- the loop ----------
def read_pid_file(pidf):
    """Text of driver.pid, or None if it does not exist."""
    try:
        with open(pidf) as f: return f.read().strip()
    except FileNotFoundError: return None

def acquire_driver_lock(cfg):
    """One driver per repo (W-04). The pid is written to a temp file first and linked into place, so driver.pid
    never exists empty or partial. An existing driver.pid that is empty, unparsable or dead counts as LOCKED and is
    never deleted here; `driver.py recover` is the only way to clear it."""
    pidf = P(cfg, "driver.pid")
    tmp = f"{pidf}.tmp.{os.getpid()}"
    with open(tmp, "w") as f: f.write(str(os.getpid()))
    try:
        for attempt in range(2):
            try: os.link(tmp, pidf); return pidf          # atomic: fails if driver.pid exists
            except FileExistsError: pass
            except OSError:                                # no hard links on this filesystem: O_EXCL, one write
                try:
                    fd = os.open(pidf, os.O_CREAT | os.O_EXCL | os.O_WRONLY); os.write(fd, str(os.getpid()).encode()); os.close(fd)
                    return pidf
                except FileExistsError: pass
            old = read_pid_file(pidf)
            if old is None: continue                       # vanished between the attempt and the read: retry
            if old.isdigit() and driver_alive(int(old)): raise SystemExit(f"ABORT: a driver is already running (pid {old}). {manual_exit(cfg, old)}")
            if attempt == 0: time.sleep(2); continue       # maybe a writer is mid-write: look again once
            raise SystemExit(f"ABORT: driver.pid exists but holds no live driver (contents {old!r}). If no driver is "
                             f"alive, run `python wrightcrew/driver.py recover` to clear it, then start again.")
        raise SystemExit("ABORT: cannot take driver.pid")
    finally:
        try: os.remove(tmp)
        except OSError: pass

def reconcile(cfg):
    """At startup: a `running` item whose lane is alive means a driver crashed mid-lane -> refuse to start;
    a dead one is marked failed (C-2)."""
    q = read_q(cfg)
    for it in q["items"]:
        if it["state"] == "running":
            if pid_alive(it.get("lane_pid")):
                raise SystemExit(f"ABORT: lane for {it['id']} (pid {it['lane_pid']}) is still alive; wait or kill that PID, then rerun")
            update_item(cfg, it["id"], state="failed", note="orphaned: driver ended mid-lane", lane_pid=None)
            log(cfg, f"RECOVER {it['id']} -> failed (orphaned)")

def cmd_run(cfg):
    leftover = stop_reason(cfg)
    if leftover == "deadline reached": raise SystemExit("ABORT: the configured deadline has already passed; update `deadline`")
    if leftover: raise SystemExit(f"ABORT: {leftover} present before start; remove it first: {P(cfg, leftover[len('stop file '):])}")
    pidf = acquire_driver_lock(cfg)
    max_fails = cfg.get("max_builder_fail_streak", 2)
    refilled_this_idle = False
    try:   # entered right after the lock is taken, so any later exception still releases it (V-08)
        log(cfg, f"START pid {os.getpid()} deadline {cfg.get('_deadline')}")
        for gp in cfg.get("guarded_paths", []):   # W-11: a missing path makes the dirty-tree guard pass silently
            if not os.path.exists(os.path.join(cfg["repo_root"], gp)):
                log(cfg, f"WARNING: guarded path '{gp}' does not exist; the dirty-tree guard does not cover it")
        b, c = (cfg["roles"].get(x, {}) for x in ("builder", "review"))
        if cfg.get("review_after_builder") and all(b.get(k, cfg.get(k)) == c.get(k, cfg.get(k)) for k in ("model", "runner")):
            log(cfg, f"WARNING: builder and review lanes run the same model ({cfg.get('model') or 'none named'}); "
                     "give roles.review its own `model` or `runner`")
        reconcile(cfg)
        while True:
            why = stop_reason(cfg)
            if why: log(cfg, why); break
            if not model_up(cfg): log(cfg, f"model endpoint down ({cfg.get('health_url')}); waiting 5 min"); nap(cfg, 300); continue
            blocked = []; seen = []
            dirty = guarded_dirty(cfg)
            def pick_fn(q):
                seen.append(json.dumps(q))
                cands = sorted((x for x in q["items"] if x["state"] == "queued"), key=lambda x: x["order"])
                for x in cands:
                    if x["role"] == "builder":
                        if q["builder_fail_streak"] >= max_fails: blocked.append(f"{x['id']} (fail streak)"); continue
                        if dirty: blocked.append(f"{x['id']} (guarded paths dirty)"); continue
                    x["state"] = "running"; x["attempts"] += 1; x["updated"] = stamp(); x["lane_pid"] = None
                    return dict(x)
                return None
            it = mutate(cfg, pick_fn)
            if it is None:
                if blocked: log(cfg, "BLOCKED: " + ", ".join(blocked) + "  (fix, or `driver.py reset-streak`)")
                drafts = sum(1 for x in read_q(cfg)["items"] if x["state"] == "draft")
                idle_min = note_idle(cfg, blocked, drafts)
                if cfg.get("refill_prompt") and not refilled_this_idle and drafts < cfg.get("max_open_drafts", 6):
                    run_refill(cfg); refilled_this_idle = True; continue
                log(cfg, f"nothing runnable (drafts {drafts}); idle {idle_min} min; waiting for a queue change"); nap(cfg, 1800, seen[0]); continue
            refilled_this_idle = False; clear_idle(cfg)
            if it["role"] == "builder" and it.get("test"):
                try: why = test_before(cfg, it)
                except Exception as e: why = f"test step error: {type(e).__name__}: {e}"   # noqa: BLE001 - never leave it `running`
                if why:   # no lane for a card that cannot be proven; after a stop the card goes back into the queue
                    ended = stop_reason(cfg); update_item(cfg, it["id"], state="queued" if ended else "draft", note="" if ended else why)
                    log(cfg, f"NOT STARTED {it['id']}: {ended or why}"); continue
            start = head(cfg); it["_lane_t0"] = time.time() - 2
            rc, note = run_lane(cfg, it)
            try:
                state, shas, note = decide(cfg, it, rc, note, start)
            except Exception as e:   # noqa: BLE001 - the item must never stay `running`
                state, shas, note = "failed", [], f"decide error: {type(e).__name__}: {e}"
            redo = {"attempts": it["attempts"] - 1} if state == "queued" else {}   # a stopped lane uses up no attempt
            update_item(cfg, it["id"], state=state, commits=shas, note=(note or f"rc={rc}"), lane_pid=None, **redo)
            log(cfg, f"OUTCOME {it['id']} {state} {' '.join(s[:8] for s in shas)} {note}")
            try:
                if state == "failed" and note.startswith("READ-ONLY VIOLATION"):   # I3: pipeline.md says builders pause
                    mutate(cfg, lambda q: q.__setitem__("builder_fail_streak", 99))
                    log(cfg, f"READ-ONLY VIOLATION by {it['id']}: builder lanes pause (`driver.py reset-streak` after review)")
                    if it.get("parent"): update_item(cfg, it["parent"], note=f"review findings: READ-ONLY VIOLATION by {it['id']}; builders paused")
                if it["role"] == "builder":
                    def streak(q):
                        if rc == -2 or note.startswith(STOPPED): return   # I2: a user stop is not a builder failure
                        q["builder_fail_streak"] = 0 if state in ("landed", "stopped") else q["builder_fail_streak"] + 1
                    mutate(cfg, streak)
                    if state == "landed" and cfg.get("review_after_builder") and shas: queue_review(cfg, it, shas, start)
                elif it["role"] == "review" and state == "landed" and it.get("parent"):
                    close_review(cfg, it)
            except Exception as e:   # noqa: BLE001 - keep the unattended run going
                log(cfg, f"POST-LANE ERROR {it['id']}: {type(e).__name__}: {e}")
            nap(cfg, cfg.get("pause_between_lanes_s", 60))
    finally:
        clear_idle(cfg)
        if stop_marked(cfg):   # the stop command is used up; any other stop file stays
            try: os.remove(stop_path(cfg)); log(cfg, f"removed the stop file of `driver.py stop`: {stop_path(cfg)}")
            except OSError as e: log(cfg, f"could not remove {stop_path(cfg)}: {e}")
        if read_pid_file(pidf) == str(os.getpid()):   # delete only our own lock (W-04)
            try: os.remove(pidf)
            except OSError: pass
        log(cfg, "STOP")

def run_refill(cfg):
    rid = "REFILL-" + now().strftime("%m%d%H%M%S")
    it = {"id": rid, "role": cfg.get("refill_role", "docs"), "prompt": cfg["refill_prompt"], "attempts": 1}
    start = head(cfg)
    rc, note = run_lane(cfg, it, track=False)
    if touched_guarded(cfg, start) or guarded_dirty(cfg):
        log(cfg, "REFILL READ-ONLY VIOLATION: guarded paths changed; builder lanes pause")
        mutate(cfg, lambda q: q.__setitem__("builder_fail_streak", 99))
    if cfg.get("refill_autoqueue"):   # default false: drafts wait for a checker (L-12)
        def f(q):
            for x in q["items"]:
                if x["state"] == "draft" and x.get("maker") == "refill":
                    x["state"] = "queued"; x["checker"] = "NONE (refill_autoqueue)"; x["updated"] = stamp()
        mutate(cfg, f)
    log(cfg, f"REFILL rc={rc} {note}")


# ---------- CLI ----------
def cmd_status(cfg):
    with QueueLock(cfg): q = read_q(cfg)
    pidf = P(cfg, "driver.pid")
    pid = open(pidf).read().strip() if os.path.exists(pidf) else ""
    alive = pid.isdigit() and driver_alive(int(pid))
    stale = os.path.exists(pidf) and not alive
    print(f"driver: {'RUNNING pid ' + pid + ' (' + manual_exit(cfg, pid) + ')' if alive else ('stale lock (driver.pid ' + repr(pid) + ') - run `driver.py recover`' if stale else 'not running')} - builder fail streak {q['builder_fail_streak']}"
          f" - stop: {stop_reason(cfg) or 'none'}")
    idle = read_idle(cfg) if alive else None
    if idle:
        print(f"idle: {idle['minutes']} min with nothing runnable (drafts {idle.get('drafts', 0)})"
              + (f"; blocked: {', '.join(idle['blocked'])}  (fix, or `driver.py reset-streak`)" if idle.get("blocked") else "")
              + ("; no lane runs until a card is queued" if not idle.get("blocked") else ""))
    dirty = guarded_dirty(cfg)
    if dirty:
        files = [ln.split(None, 1)[1] for ln in dirty.splitlines() if len(ln.split(None, 1)) == 2][:10]   # guarded_dirty() strips the first line's leading space
        print("guarded paths DIRTY, builder lanes are blocked: " + ", ".join(files).encode("ascii", "replace").decode()
              + "\n  fix (yours to do, the driver never cleans a tree, L-30): read `git diff`, then commit the work, or restore from the card's backup first: `git checkout -- <paths>` alone can leave the card's line removed from the list of known failures")
    counts = {}
    for it in q["items"]: counts[it["state"]] = counts.get(it["state"], 0) + 1
    print("counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for it in sorted(q["items"], key=lambda x: x["order"]):
        hidden = it["state"] == "reviewed" or (it["state"] == "landed" and "review findings" not in (it.get("note") or ""))
        if hidden and "--all" not in sys.argv: continue
        c = ",".join(s[:8] for s in it.get("commits") or [])
        rev = next((x.get("report", "") for x in q["items"] if x["id"] == f"{it['id']}-REV"), "") if it["state"] == "reviewed" else ""
        report = f"report={rev} " if rev and os.path.exists(os.path.join(cfg["repo_root"], rev)) else ""
        print(f"  {it['order']:>6} {it['state']:<8} {it['role']:<8} {it['id']:<22} maker={it['maker'] or '-'} "
              f"checker={it['checker'] or '-'} {('commits=' + c) if c else ''} {report}{it.get('note', '')}")

def check_queueable(maker, checker):
    """A queued builder item needs a named maker and a different checker (L-12, V-04)."""
    if not (maker or "").strip():
        raise SystemExit("a queued builder item needs a named maker (--maker): the checker must differ from it (L-12)")
    if same_person(maker, checker):
        raise SystemExit("a builder item's checker must not be its maker (L-12)")

def same_person(maker, checker):
    """True when both are named and equal, ignoring case and surrounding spaces (W-02)."""
    m, c = (maker or "").strip().lower(), (checker or "").strip().lower()
    return bool(m) and m == c

def test_fields(cfg, role, cmd, files):
    """The queue fields for --test and --test-files. The user names the files;
    the driver never guesses, it only refuses a list that lacks a file of the command."""
    def full(p): return os.path.normcase(os.path.abspath(os.path.join(cfg["repo_root"], p))).rstrip(os.sep) + os.sep
    try:
        if role != "builder": raise ValueError("it is for a builder card; a read-only lane proves nothing with it")
        test_args(cmd)
        if not files:
            raise ValueError("add --test-files <file or folder> ...: the test, its helpers and its settings, "
                             "which the maker must not change (`none` for a test inside the code)")
        f = {"test": cmd, "test_files": [] if files == ["none"] else [on_disk(cfg, n.replace("\\", "/") if os.name == "nt" else n) for n in files]}
        code = cfg.get("guarded_paths", [])
        if code and all(any(full(g).startswith(full(n)) for n in f["test_files"]) for g in code):
            raise ValueError("--test-files holds all the code that the maker must change; name only what belongs to the test")
        for p in (x for a in test_args(cmd) for x in re.split("::|=", a)
                  if f["test_files"] and x and os.path.isfile(os.path.join(cfg["repo_root"], x))):
            if any(full(p).startswith(full(n)) for n in f["test_files"] + code): continue
            # empty: git ignores it (a tool in .venv), or it lies elsewhere
            seen = git(cfg, "ls-files", "-coz", "--exclude-standard", "--", ":(literal)" + on_disk(cfg, p))[1].strip("\0")
            if seen:
                raise ValueError(f"the command uses {seen}: name it in --test-files too, so that the maker cannot change it. "
                                 "If the maker must change it, it belongs to guarded_paths")
        f["test_was"] = test_state(cfg, f); gone = test_gone(f["test_was"])
        if gone:
            raise ValueError(f"write the test first: not there, or git does not see it: {gone}"
                             + (". `*` is not expanded here: name a folder or each file" if "*" in gone else ""))
    except ValueError as e: raise SystemExit(f"--test refused: {e}")
    return f

def cmd_set_state(cfg, a):
    if a.state not in STATES or a.state == "running": raise SystemExit(f"bad state; one of {[s for s in STATES if s != 'running']}")
    def f(q):
        it = find(q, a.id)
        if it is None: raise SystemExit(f"no item {a.id}")
        if it["state"] == "running" and not a.force:
            raise SystemExit("item is running; wait, or use --force if its lane is dead (L-16)")
        if it["state"] == "running" and pid_alive(it.get("lane_pid")):
            raise SystemExit(f"its lane pid {it['lane_pid']} is still alive; kill that PID first")
        if a.state == "queued" and it["role"] == "builder" and not (a.checker or it.get("checker")):
            raise SystemExit("a builder item cannot be queued without a checker (L-12): pass --checker")
        if a.state == "queued" and it["role"] == "builder": check_queueable(a.maker or it.get("maker"), a.checker or it.get("checker"))
        it["state"] = a.state; it["updated"] = stamp()
        if a.checker: it["checker"] = a.checker
        if a.maker: it["maker"] = a.maker   # (V-10)
        if a.note: it["note"] = a.note
        if a.test or a.test_files: it.update(test_fields(cfg, it["role"], a.test or it.get("test") or "", a.test_files or it.get("test_files")))
    mutate(cfg, f); print(f"{a.id} -> {a.state}")

def main():
    for s in (sys.stdout, sys.stderr):   # a path with letters outside the code page must not stop a print into a pipe
        if hasattr(s, "reconfigure"): s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Wrightcrew driver")
    ap.add_argument("--config", default="wrightcrew.config.json")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("run"); s = sub.add_parser("status"); s.add_argument("--all", action="store_true")
    sub.add_parser("stop"); sub.add_parser("reset-streak"); sub.add_parser("recover")
    a = sub.add_parser("add"); a.add_argument("id"); a.add_argument("role"); a.add_argument("prompt")
    a.add_argument("--state", default="draft"); a.add_argument("--maker", default=""); a.add_argument("--checker", default="")
    a.add_argument("--front", action="store_true"); a.add_argument("--order", type=float)
    a.add_argument("--test", default="", help="the card's test: the driver runs it before the lane (must fail) and after it (must pass)")
    st = sub.add_parser("set-state"); st.add_argument("id"); st.add_argument("state")
    st.add_argument("--test", default="", help="a new test command for the card")
    st.add_argument("--checker"); st.add_argument("--maker"); st.add_argument("--note"); st.add_argument("--force", action="store_true")
    for x in (a, st):
        x.add_argument("--test-files", nargs="+", metavar="PATH",
                       help="needed with --test: the files and folders of the test (helpers and settings too), "
                            "which the maker must not change; `none` for a test inside the code")
    args = ap.parse_args()
    cfg = load_config(args.config)
    if args.cmd == "run": cmd_run(cfg)
    elif args.cmd == "status": cmd_status(cfg)
    elif args.cmd == "stop": cmd_stop(cfg)
    elif args.cmd == "reset-streak": mutate(cfg, lambda q: q.__setitem__("builder_fail_streak", 0)); print("streak reset")
    elif args.cmd == "recover":
        pidf = P(cfg, "driver.pid"); pid = read_pid_file(pidf)   # one read (V-06)
        if pid is not None and pid.isdigit() and driver_alive(int(pid)): raise SystemExit(f"a driver is running (pid {pid}); stop it first. {manual_exit(cfg, pid)}")
        reconcile(cfg)
        if pid is not None:   # delete only the value we read; a new driver may have taken the lock meanwhile (V-06)
            if read_pid_file(pidf) != pid: print(f"driver.pid changed to {read_pid_file(pidf)!r} during recover; NOT deleted"); sys.exit(2)
            try: os.remove(pidf)   # stale lock: only recover clears it (W-04)
            except FileNotFoundError: pass
        print("recovered")
    elif args.cmd == "add":
        if args.role not in cfg["roles"]: raise SystemExit(f"unknown role {args.role}; roles: {list(cfg['roles'])}")
        if args.state == "queued" and args.role == "builder" and not args.checker:
            raise SystemExit("a builder item cannot be queued without --checker (maker needs a checker, L-12)")
        if args.state == "queued" and args.role == "builder": check_queueable(args.maker, args.checker)
        extra = test_fields(cfg, args.role, args.test, args.test_files) if args.test or args.test_files else None
        if args.role == "builder" and not extra: print("note: no --test, so the driver will check only the commit, not the result")
        add_item(cfg, args.id, args.role, args.prompt, args.state, args.maker, args.checker, args.front, args.order,
                 extra=extra)
        print(f"added {args.id} as {args.state}")
    elif args.cmd == "set-state": cmd_set_state(cfg, args)

if __name__ == "__main__":
    main()
