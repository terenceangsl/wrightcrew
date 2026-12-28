"""Wrightcrew driver: runs queued agent lanes one at a time, with no orchestrator in the loop.

Generalised from the origin project's week driver (2026-10). See docs/pipeline.md and docs/lessons.md.
Requires Python 3.9+ and git on PATH. Run every command from the repo root.

  python wrightcrew/driver.py run                    # the USER starts this, in their own terminal (L-07)
  python wrightcrew/driver.py status [--all]
  python wrightcrew/driver.py add ID ROLE PROMPT [--state draft|queued|hold] [--maker M] [--checker C] [--front] [--order N] [--fixes ID ...]
  python wrightcrew/driver.py set-state ID STATE [--maker M] [--checker C] [--note TEXT] [--force]
  python wrightcrew/driver.py settle ID --why TEXT   # the owner answers for an unproven card, so the next one may start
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
LANE_MARK = "WRIGHTCREW_LANE"   # set for every lane: an agent cannot settle its own work by an honest mistake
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
    try: os.kill(pid, 0)
    except OSError: return False
    try:   # a zombie has ended and only waits to be collected (in a container maybe for ever); the name before ")" may hold spaces and brackets
        with open(f"/proc/{pid}/stat", "rb") as f: return f.read().rsplit(b")", 1)[1].split()[0] != b"Z"
    except (OSError, IndexError): return True   # no /proc (macOS): the signal test is all there is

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
    if os.name == "nt":   # not on POSIX: a zombie leader can still have live processes in its group
        if not pid_alive(pid): return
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
    GO_SPINS = 200   # x 0.02 s = 4 s to remove it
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
        for _ in range(self.GO_SPINS):   # Windows: a waiter that reads the holder blocks the delete for a moment
            try: os.remove(self.path); return
            except FileNotFoundError: return
            except OSError as e: err = e; time.sleep(0.02)
        log(self.cfg, f"WARNING: queue.lock could not be removed ({type(err).__name__}): {self.path}; other commands wait for it. Remove it when no command runs")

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

def dirty_state(cfg):
    """{git's line for a file that is not committed: hash of its content} in the guarded paths. Taken before each lane, so a
    lane answers only for what it changed itself, not for what the driver's own test run or an earlier lane left there."""
    paths = cfg.get("guarded_paths", [])
    if not paths: return {}
    rc, out = git(cfg, "status", "--porcelain", "-z", "-uall", "--no-renames", "--", *paths)
    if rc: return {"git status failed": time.time()}   # equals no other state
    up = git(cfg, "rev-parse", "--show-cdup")[1].strip()   # git names the files from the top of the repo
    files = {x: up + x[3:] for x in out.split("\0") if x}; now_ = test_state(cfg, {"test_files": list(files.values())})
    return {x: now_.get(f) for x, f in files.items()}

def lane_wrote(cfg, it, start): return touched_guarded(cfg, start) or dirty_state(cfg) != it.get("_dirty", {})

def is_conflict(item_id, subject):
    return subject.lstrip()[len(item_id) + 2:].lstrip().upper().startswith("CARD-CONFLICT")

def work_since(cfg, item_id, base):
    """What a card left in the history since `base`: '' = nothing that counts. Its [ID] commits and every change in the
    guarded paths count (no guarded paths: any commit). A CARD-CONFLICT commit alone does not: that maker changed nothing."""
    at = head(cfg)
    if at == base: return ""
    if not at or not base: return "a commit"   # git cannot say, or the repo had no commit before
    own = card_commits(cfg, item_id, base); work = [c for c in own if not is_conflict(item_id, c[1])]
    if work: return f"its commit {work[-1][0][:8]}"
    if cfg.get("guarded_paths"):
        rc, out = git(cfg, "diff", "--name-only", f"{base}..HEAD", "--", *cfg["guarded_paths"])
        if rc: return "something that git cannot compare"
        return f"a commit without [{item_id}], perhaps your own ({' '.join(out.split())[:120]})" if out.strip() else ""
    rc, out = git(cfg, "rev-list", "--count", f"{base}..HEAD")
    return "" if own and out.strip() == str(len(own)) else f"a commit without [{item_id}], perhaps your own"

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

def stop_remove(cfg):   # the stop command's own file is used up; words somebody added to it go into the log first
    if not stop_marked(cfg): return
    try:
        with open(stop_path(cfg), encoding="utf-8", errors="replace") as f: text = f.read()
        text = re.sub(r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d " + re.escape(STOP_MARK), "", text)
        added = " / ".join(x.strip() for x in text.splitlines() if x.strip())
        if added: log(cfg, f"the stop file also held: {added}")
        os.remove(stop_path(cfg)); log(cfg, f"removed the stop file of `driver.py stop`: {stop_path(cfg)}")
    except FileNotFoundError: pass
    except OSError as e: log(cfg, f"could not remove {stop_path(cfg)}: {e}")

def cmd_stop(cfg):
    pidf = P(cfg, "driver.pid"); pid = read_pid_file(pidf)
    if not os.path.exists(pidf) or (pid is not None and pid.isdigit() and not driver_alive(int(pid))):
        print("no driver is running; nothing to stop, no stop file written")
    elif os.path.exists(stop_path(cfg)) and not stop_marked(cfg):   # someone else's file keeps its words and stays
        print("a stop file is already there; the driver ends the running lane and exits, and the file stays")
    else:
        if not os.path.exists(stop_path(cfg)):   # an earlier stop command's file stays as it is, added words included
            with open(stop_path(cfg), "w", encoding="utf-8") as f: f.write(f"{stamp()} {STOP_MARK}\n")
        if read_pid_file(pidf) != pid:   # the driver ended while we looked: nobody is left to use the file up
            stop_remove(cfg); print("the driver ended meanwhile; no stop file left")
        else:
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
        kw = {"cwd": cfg["repo_root"], "env": {**NO_PYC, LANE_MARK: it["id"]}}   # maker and reviewer run Python tests: no __pycache__ in the guarded paths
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
def test_edited(it, now_):   # a new file in a named folder does not count here: the planner adds the next card's test there
    return ", ".join(t for t, h in (it.get("test_was") or {}).items() if now_.get(t) != h)[:160]
def test_gone(state): return ", ".join(sorted(n for n, h in state.items() if h == "gone"))[:160]

def run_test(cfg, it, may_stop=True):   # the card keeps the names of the files that its test left in the guarded paths
    was = dirty_state(cfg)
    try: return run_program(cfg, it, may_stop)
    finally:
        new = {x[3:] for x, h in dirty_state(cfg).items() if was.get(x) != h and not x.startswith("git ")}
        if new and "git status failed" not in was: update_item(cfg, it["id"], test_left=sorted(new | set((find(read_q(cfg), it["id"]) or {}).get("test_left") or [])))

def left_by_tests(cfg, q):
    """(what to do about dirty files that the driver's own test runs left, True if that does not cover every dirty file); now_: True = git does not track it"""
    now_ = {x[3:]: x[:2] == "??" for x in dirty_state(cfg)}; by = [(x["id"], new, sorted(n for n in x.get("test_left") or [] if now_.get(n) is new)) for x in q["items"] for new in (True, False)]
    text = "; ".join(f"{', '.join(f[:5])}: left by the test of {i}, which the driver ran: " + ("add to .gitignore, or" if new else "git tracks it, so .gitignore does not help;") + " let the test clean up" for i, new, f in by if f)
    return text.encode("ascii", "replace").decode(), not set(now_) <= {n for _, new, f in by if new for n in f}

def run_program(cfg, it, may_stop):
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
    moved = test_edited(it, was)   # by another card, or by an earlier try of this one
    if moved:
        return (f"the card's test changed since the card was added: {moved}. Read the change; if it is right, "
                f"name the files again: `set-state {it['id']} queued --test-files ...`")
    res, line = run_test(cfg, it)
    if res == "fail":
        left = " ".join(guarded_dirty(cfg).split())[:160] or test_moved(was, test_state(cfg, it))
        if left: return f"the card's test leaves files behind (let it clean up, or add them to .gitignore): {left}"
        log(cfg, f"TEST {it['id']} fails before the work, as it must ({line})"); return ""
    if res == "pass" and it.get("unproven"): update_item(cfg, it["id"], unproven=it["unproven"].replace(OWN_OK, "").replace(NOT_KNOWN, "") + OWN_OK)
    return {"pass": "the card's test passes before the work: the work is already in, or the test does not check it",
            "timeout": "the card's test runs longer than test_timeout_s"}.get(res, f"the card's test {res} ({line})")

STOPPED = "stopped while the card's test ran after the work"
def test_after(cfg, it):
    """After the lane: '' = the claim holds; else why not."""
    bent = test_moved(it.get("_test_state", {}), test_state(cfg, it))
    if bent: return "the card's own test was changed during the work: " + bent
    res, line = run_test(cfg, it, cfg.get("stop_kills_running_lane", True))
    if res == "stopped": return f"{STOPPED}: run it by hand; if it passes, `settle {it['id']} --why \"<what you saw>\"`"
    if res != "pass":
        it["_red"] = True   # still_unproven need not run it again
        return "claim not proven, the card's test " + {
            "fail": f"fails: {line}", "timeout": "runs longer than test_timeout_s"}.get(res, f"{res} ({line})")
    it["_green"] = True
    # some tests write only when they pass (cache, coverage); do not let the reviewer take the blame
    left = " ".join(guarded_dirty(cfg).split())[:160]
    return (f"the card's test passes but leaves files in the guarded paths: {left}. Add new ones to .gitignore, restore changed ones, "
            f"then `settle {it['id']} --why \"<what you saw>\"`") if left else ""

def decide(cfg, it, rc, note, start):
    commits = card_commits(cfg, it["id"], start)
    shas = [c[0] for c in commits]
    if rc == -2 and it["role"] == "review" and not lane_wrote(cfg, it, start):
        return "queued", shas, note   # a stopped review runs again; one that wrote code falls through and fails
    if rc in (-2, -3) and it["role"] != "review": return "failed", shas, note
    if rc == -3: return "failed", shas, note
    if rc == 127:   # B1: the runner could not start the agent; do not let "no [ID] commit" hide the cause
        return "failed", shas, f"runner could not start the agent (rc 127); see lane_{it['id']}_a{max(1, it['attempts'])}.log"
    if it["role"] == "builder":
        if any(is_conflict(it["id"], s) for _, s in commits):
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
    if lane_wrote(cfg, it, start): return "failed", shas, "READ-ONLY VIOLATION: guarded paths changed by a non-builder lane"
    if it["role"] == "review":
        rp = os.path.join(cfg["repo_root"], it.get("report", ""))
        if not it.get("report") or not os.path.exists(rp) or os.path.getmtime(rp) < it.get("_lane_t0", 0):
            return "failed", shas, "review wrote no (new) report"
    return ("landed" if rc == 0 else "failed"), shas, note

def queue_review(cfg, it, shas):
    items = read_q(cfg)["items"]; ids = [x["id"] for x in items]; rid = f"{it['id']}-REV"; n = 1
    while rid in ids: n += 1; rid = f"{it['id']}-REV{n}"   # the card ran again: a new review, never an old answer
    rel = os.path.relpath(cfg["runtime_dir"], cfg["repo_root"])
    fixed = [x for x in items if x["id"] in (it.get("fixing") or [])]   # held cards that this one repairs: no CLEAN review has read their work
    bases = [x.get("base") for x in [it] + fixed]   # each the start of a first try; the earliest one, so that every commit of these cards is in
    start = max(bases, key=lambda b: int(git(cfg, "rev-list", "--count", f"{b}..HEAD")[1])) if all(bases) else None
    prompt_rel = os.path.join(rel, "prompts", f"{rid}.md")
    report_rel = os.path.join(rel, "reviews", f"{rid}.md")
    end = head(cfg) if touched_guarded(cfg, shas[-1]) else shas[-1]   # a commit without [ID] after the last one is reviewed too
    rng = f"{start}..{end}" if start else end   # the whole range, code + records (I-1); root-safe
    shas = [c[0] for x in fixed + [it] for c in card_commits(cfg, x["id"], start)]
    body = (cfg["_review_tpl"].replace("{commit}", rng).replace("{commits}", " ".join(shas)).replace("{id}", it["id"])
               .replace("{test}", it.get("test") or "none named")
               .replace("{test_files}", ", ".join(it.get("test_files") or []) or "none protected")
               .replace("{report_path}", report_rel).replace("{fix_draft_path}", os.path.join(rel, "reviews", f"{rid}_fixcard.md")))
    for x in fixed:
        body += (f"\n\nCard `{it['id']}` repairs card `{x['id']}` ({x['prompt']}; its test: `{x.get('test') or 'none named'}`), which is not proven: {x['unproven']}. "
                 f"The range holds its commits too. Review them as part of this landing: your CLEAN counts for both, and what is still wrong with `{x['id']}` is a finding here.")
    os.makedirs(os.path.dirname(os.path.join(cfg["repo_root"], prompt_rel)), exist_ok=True)
    os.makedirs(os.path.join(cfg["runtime_dir"], "reviews"), exist_ok=True)
    with open(os.path.join(cfg["repo_root"], prompt_rel), "w", encoding="utf-8") as f: f.write(body)
    update_item(cfg, it["id"], review=rid)   # only this review decides about the card
    add_item(cfg, rid, "review", prompt_rel, state="queued", maker="driver", checker="n/a (read-only)", front=True,
             extra={"report": report_rel, "parent": it["id"]})
    log(cfg, f"REVIEW queued {rid} for {rng}")

def review_verdict(cfg, it, state, note):
    """(verdict, detail); verdict = CLEAN | FINDINGS | READ-ONLY | '' = none that can be read."""
    if note.startswith("READ-ONLY"): return "READ-ONLY", note
    if state != "landed": return "", note or "the lane failed"
    try:
        with open(os.path.join(cfg["repo_root"], it["report"]), encoding="utf-8", errors="replace") as f: line = f.readline().strip()
    except OSError as e: return "", f"report not readable: {type(e).__name__}"
    word = line.upper()   # exact match: "UNCLEAN" / "NOT CLEAN" are not CLEAN
    return ("CLEAN" if word == "CLEAN" else "FINDINGS" if re.match(r"FINDINGS\b", word) else ""), f"first line {line[:60]!r}"

def close_review(cfg, it, first, detail):
    """CLEAN proves the parent; everything else holds it, with a note."""
    x = find(read_q(cfg), it["parent"]); rid = it["id"]; rep = it.get("report")
    if x is None or x.get("review", rid) != rid: log(cfg, f"{rid} decides nothing: {it['parent']} ran again since"); return
    if first == "CLEAN": update_item(cfg, x["id"], unproven="", **({"state": "reviewed"} if x["state"] == "landed" else {})); return
    note, why = {"FINDINGS": (f"review findings: {rep}", f"review findings in {rep}"),
                 "READ-ONLY": (f"review findings: READ-ONLY VIOLATION by {rid}; builders paused", f"its review {rid} changed the code itself"),
                 }.get(first, (f"review findings not readable: {detail}", f"its review {rid} ran again and still gave no readable verdict ({detail})"))
    update_item(cfg, x["id"], note=note, **({"unproven": why, "settled": ""} if "base" in x else {}))   # no base: a card of an older driver


# ---------- the hold: no builder card starts on work that is not proven ----------
# A card's own fields: `base` = HEAD before its first try; `unproven` = why it holds the others ('' = it does not), cleared only by
# a proof, a proven fix or `settle`; `settled` = who answered for it; `fixes` = the ids a fix card names; `fixing` = those it started for.
def held(q): return [x for x in q["items"] if x["role"] == "builder" and x.get("unproven")]

def held_for(q, it):
    """The ids that stop `it`: every held card but itself (a retry) and those it was added to fix."""
    return [x["id"] for x in held(q) if x["id"] != it["id"] and x["id"] not in (it.get("fixes") or [])]

def hold_lines(q):
    out = []; ids = " ".join(x["id"] for x in held(q))
    for x in held(q):
        i = x["id"]; rev = find(q, x.get("review") or "")
        if x["state"] == "running": continue
        if rev and rev["state"] in ("queued", "running"): out.append(f"hold: {i} waits for its review {rev['id']}; no other builder card starts before that"); continue
        ways = [f"a fix card: `driver.py add <NEW-ID> builder <prompt.md> --fixes {ids} ...`"]
        if x["state"] != "landed" and not held_for(q, x) and OWN_OK not in x["unproven"]:
            ways.append(f"run its test: `{x['test']}`; if it fails, `driver.py set-state {i} queued` for a new try" if NOT_KNOWN in x["unproven"] else f"try it again: `driver.py set-state {i} queued`")
        elif rev and not x["unproven"].startswith("review findings"): ways.append(f"review it again: `driver.py set-state {rev['id']} queued`")
        ways.append(f"you checked it yourself, or took it back: `driver.py settle {i} --why \"<what you saw>\"`")
        out.append(f"HOLD: {i} is unproven ({x['unproven']}); no other builder card starts\n  " + "\n  ".join(ways))
    return out

def block_advice(cfg, q, blocked):
    text = ", ".join(blocked); ways = ["read the notes, then `driver.py reset-streak`"] * ("fail streak" in text)
    dirt = "guarded paths dirty" in text; left, more = left_by_tests(cfg, q) if dirt else ("", False)
    ways += [left] * bool(left) + ["commit or restore the dirty files"] * (more or dirt and not left) + ["`driver.py status` names the ways out of the hold"] * ("unproven: " in text)
    return f"  ({'; '.join(ways)})"

OWN_OK, NOT_KNOWN = ", and its own test passes", ", and a stop came before its own test"   # then a new try cannot start (test_before), and status does not offer one
def own_test(cfg, x):
    """'' = the card's own test passes, with its files unchanged; else why not. 'stopped' = not known."""
    try:
        why = test_edited(x, test_state(cfg, x))
        if why: return f"files of its test changed: {why}"
        if x.get("test_program"): x["_test_program"] = x["test_program"]
        res, line = run_test(cfg, x)
        return {"pass": "", "stopped": res}.get(res, f"its own test: {res} ({line})")
    except Exception as e: return f"its own test: {type(e).__name__}: {e}"   # noqa: BLE001 - keep the run going

def still_unproven(cfg, it, state):
    """'' = proven, or nothing of the card is in; else why it holds the next one."""
    if state == "landed": return "landed, but no review has said CLEAN; see driver.log" if cfg.get("review_after_builder") else ""
    try:
        work = work_since(cfg, it["id"], it.get("base"))
        if work and it.get("_green"): work += OWN_OK   # test_after saw it; the only dirt is what that run left
        elif work and it.get("test") and not it.get("_red") and not guarded_dirty(cfg): work += {"": OWN_OK, "stopped": NOT_KNOWN}.get(own_test(cfg, it), "")
    except Exception as e: work = f"something that cannot be read ({type(e).__name__})"   # noqa: BLE001 - in doubt it holds
    return work and f"{state}, but it left {work}"

def settle_fixed(cfg):
    """A proven fix settles each card it was started for, if that card's own test passes too. Runs before every pick, so
    neither a stop nor a crash loses it; each proof is used once."""
    for fix in read_q(cfg)["items"]:
        if fix["state"] not in ("landed", "reviewed") or fix.get("unproven") or fix.get("settled"): continue
        for xid in fix.get("fixing") or []:
            x = find(read_q(cfg), xid); why = ""; same = bool(x and x.get("unproven"))
            if same and x.get("test"):
                why = own_test(cfg, x)
                if why == "stopped": return
            done = {"unproven": f"{fix['id']} is proven, but {why}"} if why else {"unproven": "", "settled": f"fixed by {fix['id']}" + ("" if x and x.get("test") else " (no test named)")}
            def f(q):
                find(q, fix["id"])["fixing"].remove(xid)
                if same: find(q, xid).update(done, updated=stamp())
            mutate(cfg, f)
            if same: log(cfg, f"HOLD stays: {xid}: {done['unproven']}" if why else f"SETTLED {xid}: {done['settled']}")

def owner_only(what):
    if os.environ.get(LANE_MARK): raise SystemExit(f"{what} refused inside a lane (card {os.environ[LANE_MARK]}): only the owner answers for work, not an agent. Write what you found into your report")

def cmd_settle(cfg, a):
    owner_only("settle")
    if not a.why.strip(): raise SystemExit("settle needs a reason: --why \"<what you saw>\"")
    def f(q):
        it = find(q, a.id)
        if it is None: raise SystemExit(f"no item {a.id}")
        if it["role"] != "builder": raise SystemExit("only a builder card can be settled")
        if it["state"] == "running": raise SystemExit("item is running; wait for its end")
        rev = find(q, it.get("review") or "")   # its verdict would undo this and lose the reason
        if rev and rev["state"] in ("queued", "running"): raise SystemExit(f"its review {rev['id']} is {rev['state']}: wait for the verdict, or stop the driver (if it died: `driver.py recover`), `driver.py set-state {rev['id']} parked`, then settle")
        it.update(unproven="", settled=f"{stamp()} by hand: {a.why.strip()}", updated=stamp()); return hold_lines(q)
    left = mutate(cfg, f); print("\n".join([f"{a.id} settled"] + left))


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
            more = {"unproven": still_unproven(cfg, it, "failed")} if it.get("unproven") else {}   # set before each builder lane
            update_item(cfg, it["id"], state="failed", note="orphaned: driver ended mid-lane", lane_pid=None, fixing=[], **more)
            log(cfg, f"RECOVER {it['id']} -> failed (orphaned)")

def cmd_run(cfg):
    leftover = stop_reason(cfg)
    if leftover == "deadline reached": raise SystemExit("ABORT: the configured deadline has already passed; update `deadline`")
    if leftover: raise SystemExit(f"ABORT: {leftover} present before start; remove it first: {P(cfg, leftover[len('stop file '):])}")
    if cfg.get("review_after_builder"):   # without them nothing is ever proven: say it now, not after the first card
        tpl = os.path.join(cfg["repo_root"], cfg.get("review_template") or "")
        off = "or set `review_after_builder` to false"
        if "review" not in cfg["roles"]: raise SystemExit(f"ABORT: reviews are on, but config.roles has no 'review'; add it, {off}")
        if not os.path.isfile(tpl): raise SystemExit(f"ABORT: reviews are on, but `review_template` is not a file: {tpl}; copy templates/review_prompt.md from the kit, {off}")
        with open(tpl, encoding="utf-8") as f: cfg["_review_tpl"] = f.read()   # kept for the whole run: a lane can write to the file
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
            settle_fixed(cfg)
            blocked = []; seen = []
            dirty = guarded_dirty(cfg)
            def pick_fn(q):
                seen.append(json.dumps(q))
                cands = sorted((x for x in q["items"] if x["state"] == "queued"), key=lambda x: x["order"])
                for x in cands:
                    if x["role"] == "builder":
                        rest = held_for(q, x)
                        why = (["fail streak"] * (q["builder_fail_streak"] >= max_fails) + ["guarded paths dirty"] * bool(dirty)
                               + ["unproven: " + " ".join(rest)] * bool(rest))
                        if why: blocked.append(f"{x['id']} ({', '.join(why)})"); continue
                        if x.get("fixes"): x["fixing"] = [h["id"] for h in held(q) if h["id"] in x["fixes"]]
                    x["state"] = "running"; x["attempts"] += 1; x["updated"] = stamp(); x["lane_pid"] = None
                    return dict(x)
                return None
            it = mutate(cfg, pick_fn)
            if it is None:
                if blocked: log(cfg, "BLOCKED: " + ", ".join(blocked) + block_advice(cfg, read_q(cfg), blocked))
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
                    ended = stop_reason(cfg); update_item(cfg, it["id"], state="queued" if ended else "draft", note="" if ended else why, fixing=[])
                    log(cfg, f"NOT STARTED {it['id']}: {ended or why}"); continue
            start = head(cfg); it["_dirty"] = dirty_state(cfg); it["_lane_t0"] = time.time() - 2
            if it["role"] == "builder":   # held from here on: a crash or a forced state cannot lose it
                if not it.get("unproven"): it["base"] = start; it["unproven"] = "its lane has not ended"
                update_item(cfg, it["id"], base=it["base"], unproven=it["unproven"], settled="", review="", test_program=it.get("_test_program", ""))
            rc, note = run_lane(cfg, it)
            try:
                state, shas, note = decide(cfg, it, rc, note, start)
            except Exception as e:   # noqa: BLE001 - the item must never stay `running`
                state, shas, note = "failed", [], f"decide error: {type(e).__name__}: {e}"
            redo = {"attempts": it["attempts"] - 1} if state == "queued" else {}   # a stopped lane uses up no attempt
            verdict = detail = ""
            if it["role"] == "builder": redo.update(unproven=still_unproven(cfg, it, state), fixing=(it.get("fixing") or []) if state == "landed" else [])
            elif it.get("parent") and state != "queued":
                verdict, detail = review_verdict(cfg, it, state, note)
                if not verdict and not it.get("again"):
                    state = "queued"; redo["again"] = True; note = f"no readable verdict ({detail}); runs once more"
                    rp = os.path.join(cfg["repo_root"], it.get("report", ""))
                    try: os.replace(rp, rp + ".unreadable")   # the second run must not be judged by this one
                    except OSError: pass
            update_item(cfg, it["id"], state=state, commits=shas, note=(note or f"rc={rc}"), lane_pid=None, **redo)
            log(cfg, f"OUTCOME {it['id']} {state} {' '.join(s[:8] for s in shas)} {note}")
            if redo.get("unproven") and state != "landed": log(cfg, f"HOLD: {it['id']} is unproven ({redo['unproven']}); `driver.py status` names the ways out")
            try:
                if state == "failed" and note.startswith("READ-ONLY VIOLATION"):   # I3: pipeline.md says builders pause
                    mutate(cfg, lambda q: q.__setitem__("builder_fail_streak", 99))
                    log(cfg, f"READ-ONLY VIOLATION by {it['id']}: builder lanes pause (`driver.py reset-streak` after review)")
                if it["role"] == "builder":
                    def streak(q):
                        if rc == -2 or note.startswith(STOPPED): return   # I2: a user stop is not a builder failure
                        q["builder_fail_streak"] = 0 if state in ("landed", "stopped") else q["builder_fail_streak"] + 1
                    mutate(cfg, streak)
                    if state == "landed" and cfg.get("review_after_builder") and shas: queue_review(cfg, it, shas)
                elif it.get("parent") and state != "queued": close_review(cfg, it, verdict, detail)
            except (Exception, SystemExit) as e:   # noqa: BLE001 - keep the unattended run going
                log(cfg, f"POST-LANE ERROR {it['id']}: {type(e).__name__}: {e}")
            nap(cfg, cfg.get("pause_between_lanes_s", 60))
    finally:
        clear_idle(cfg)
        if read_pid_file(pidf) == str(os.getpid()):   # delete only our own lock (W-04)
            try: os.remove(pidf)
            except OSError: pass
        stop_remove(cfg)   # after the lock: a stop command that wrote too late for this sees the lock gone
        log(cfg, "STOP")

def run_refill(cfg):
    rid = "REFILL-" + now().strftime("%m%d%H%M%S")
    it = {"id": rid, "role": cfg.get("refill_role", "docs"), "prompt": cfg["refill_prompt"], "attempts": 1, "_dirty": dirty_state(cfg)}
    start = head(cfg)
    rc, note = run_lane(cfg, it, track=False)
    if lane_wrote(cfg, it, start):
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
    print(f"driver: {'RUNNING pid ' + pid + ' (' + manual_exit(cfg, pid) + ')' if alive else ('stale lock (driver.pid ' + repr(pid) + ') - run `driver.py recover`' if stale else 'not running')} - builder fail streak {q['builder_fail_streak']}" + " (a stop of its own: read the notes, then `driver.py reset-streak`)" * (q["builder_fail_streak"] >= cfg.get("max_builder_fail_streak", 2))
          + f" - stop: {stop_reason(cfg) or 'none'}")
    idle = read_idle(cfg) if alive else None
    if idle:
        print(f"idle: {idle['minutes']} min with nothing runnable (drafts {idle.get('drafts', 0)})"
              + (f"; blocked: {', '.join(idle['blocked'])}{block_advice(cfg, q, idle['blocked'])}" if idle.get("blocked") else "")
              + ("; no lane runs until a card is queued" if not idle.get("blocked") else ""))
    dirty = guarded_dirty(cfg)
    if dirty:
        files = [ln.split(None, 1)[1] for ln in dirty.splitlines() if len(ln.split(None, 1)) == 2][:10]   # guarded_dirty() strips the first line's leading space
        left, more = left_by_tests(cfg, q)
        print("guarded paths DIRTY, builder lanes are blocked: " + ", ".join(files).encode("ascii", "replace").decode()
              + f"\n  {left}" * bool(left) + "\n  fix (yours to do, the driver never cleans a tree, L-30): read `git diff`, then commit the work, or restore from the card's backup first: `git checkout -- <paths>` alone can leave the card's line removed from the list of known failures" * (more or not left))
    for line in hold_lines(q): print(line)
    counts = {}
    for it in q["items"]: counts[it["state"]] = counts.get(it["state"], 0) + 1
    print("counts: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for it in sorted(q["items"], key=lambda x: x["order"]):
        hidden = it["state"] == "reviewed" or (it["state"] == "landed" and "review findings" not in (it.get("note") or ""))
        hidden = hidden or bool(it.get("settled") and it["state"] in ("landed", "failed", "stopped"))
        if hidden and "--all" not in sys.argv: continue
        c = ",".join(s[:8] for s in it.get("commits") or [])
        rev = (find(q, it.get("review") or f"{it['id']}-REV") or {}).get("report", "") if it["state"] == "reviewed" else ""
        report = f"report={rev} " if rev and os.path.exists(os.path.join(cfg["repo_root"], rev)) else ""
        print(f"  {it['order']:>6} {it['state']:<8} {it['role']:<8} {it['id']:<22} maker={it['maker'] or '-'} "
              f"checker={it['checker'] or '-'} {('commits=' + c) if c else ''} {report}{it.get('note', '')}" + (f" [settled: {it['settled']}]" if it.get("settled") else ""))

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
        f["test_program"] = ""; f["test_was"] = test_state(cfg, f); gone = test_gone(f["test_was"])
        if gone:
            raise ValueError(f"write the test first: not there, or git does not see it: {gone}"
                             + (". `*` is not expanded here: name a folder or each file" if "*" in gone else ""))
    except ValueError as e: raise SystemExit(f"--test refused: {e}")
    return f

def cmd_set_state(cfg, a):
    if a.state == "reviewed": owner_only("set-state ... reviewed")
    if a.state not in STATES or a.state == "running": raise SystemExit(f"bad state; one of {[s for s in STATES if s != 'running']}")
    def f(q):
        it = find(q, a.id)
        if it is None: raise SystemExit(f"no item {a.id}")
        if it["state"] == "running" and not a.force:
            raise SystemExit("item is running; wait, or use --force if its lane is dead (L-16)")
        if it["state"] == "running" and pid_alive(it.get("lane_pid")):
            raise SystemExit(f"its lane pid {it['lane_pid']} is still alive; kill that PID first")
        if a.state == "reviewed" and it["role"] == "builder" and (it.get("unproven") or not it.get("settled")):
            raise SystemExit(f"only a CLEAN review makes a card `reviewed`. If you answer for it yourself: `driver.py settle {a.id} --why \"<what you saw>\"`")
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
    a.add_argument("--fixes", nargs="+", metavar="ID", help="the unproven cards this one repairs; it may start although they hold the others")
    se = sub.add_parser("settle"); se.add_argument("id"); se.add_argument("--why", required=True, help="what you saw or did, in your own words")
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
    elif args.cmd == "settle": cmd_settle(cfg, args)
    elif args.cmd == "reset-streak": owner_only("reset-streak"); mutate(cfg, lambda q: q.__setitem__("builder_fail_streak", 0)); print("streak reset")
    elif args.cmd == "recover":
        pidf = P(cfg, "driver.pid"); pid = read_pid_file(pidf)   # one read (V-06)
        if pid is not None and pid.isdigit() and driver_alive(int(pid)): raise SystemExit(f"a driver is running (pid {pid}); stop it first. {manual_exit(cfg, pid)}")
        cfg.update(stop_files=[], _deadline=None); reconcile(cfg)   # no run: an old stop file must not end the tests of the held cards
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
        if args.fixes:
            wrong = [i for i in args.fixes if (find(read_q(cfg), i) or {}).get("role") != "builder"]
            if args.role != "builder" or wrong: raise SystemExit("--fixes is for a builder card and names builder cards" + (f"; not one: {', '.join(wrong)}" if wrong else ""))
            extra = {**(extra or {}), "fixes": args.fixes}
        add_item(cfg, args.id, args.role, args.prompt, args.state, args.maker, args.checker, args.front, args.order,
                 extra=extra)
        print(f"added {args.id} as {args.state}")
        q = read_q(cfg)
        if args.role == "builder" and held_for(q, find(q, args.id)): print("\n".join(hold_lines(q)))
    elif args.cmd == "set-state": cmd_set_state(cfg, args)

if __name__ == "__main__":
    main()
