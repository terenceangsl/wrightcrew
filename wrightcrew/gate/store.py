"""The gate's files, and the rules for what a candidate may hold.

Home (outside the repo, see config.py):
  gate.json         a random id, this home's own path, and which ledger and notes folder it belongs to. The notes folder holds
                    the same id and the home's path in .gate.json
  proposals.jsonl   the queue, one candidate per line
  apply.log         time | batch | decision | candidate | op | target | started, applied, rejected, partly or failed:<REASON>
  aka.tsv           the approved search phrases, in the form the look-up reads: id<TAB>phrase, phrase
  removed/<date>/   removed notes, as <candidate>.<name>.md, and their phrases as <candidate>.<name>.aka.tsv
  gate.lock         an operating-system file lock; a crashed process leaves nothing to clean up
"""
import hashlib, json, os, re, secrets, time

from wrightcrew.ledger import store as ledger_store
from wrightcrew.ledger.config import Refuse
from wrightcrew.ledger.store import Book, hidden, make_home, replace_file
from wrightcrew.recall.cli import AKA_MAX, AKA_WORDS
from wrightcrew.recall.record import TEXT_MAX

OPS, KINDS = ("add", "aka", "remove"), ("statement", "lesson")
CORE = ("cid", "op", "kind", "name", "id", "text", "src", "private", "pin", "aka")  # what the user approves
LIMITS = {"name": 61, "kind": 20, "id": 81, "text": TEXT_MAX, "src": 200, "aka": 250}
PHRASE_MAX = 80
NAME = re.compile(r"[a-z0-9][a-z0-9-]{2,60}")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:#-]{0,80}")
CID, BID = re.compile(r"C-[0-9a-f]{12}"), re.compile(r"B-[0-9a-f]{8}")
PAIR = re.compile(r"(?<![\w-])(B-[0-9a-f]{8})/([0-9a-f]{16})(?![\w-])")
STATE = re.compile(r"pending|batched|applied|rejected|failed:[A-Z]+")
DEVICE = re.compile(r"con|prn|aux|nul|com[0-9]|lpt[0-9]")  # on Windows con.md is a device, not a file
NO = ("rejected", "partly")  # words in the log that mean: the user's no
# Control characters (tab, CR, LF and NUL too) and everything some reader takes for a line end. The ledger's hidden() finds the
# characters nobody sees: with those the user would approve something else than what they read.
BAD_CHAR = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]")


# ---------------------------------------------------------------- one candidate
def clean(v, what):
    """An argument as it will be stored: refused, never cut. Only runs of plain spaces are made one."""
    v = v or ""
    if len(v) > LIMITS[what]:
        raise Refuse("--%s is %d characters; the limit is %d. Shorten it: it is never cut for you" % (what, len(v), LIMITS[what]))
    bad = BAD_CHAR.search(v)
    bad = bad.group() if bad else hidden(v)
    if bad:
        raise Refuse("--%s holds a character that is not allowed (U+%04X at place %d): no tab, line break, NUL, other control "
                     "character, direction mark or invisible character" % (what, ord(bad), v.index(bad) + 1))
    return re.sub(" +", " ", v).strip(" ")


def phrases(s):
    return [p.strip() for p in s.split(",") if p.strip()]


def problem(c, index):
    """Why a candidate is not well formed, or None. The one set of rules, used by `propose` and again for every candidate
    before it is shown or written: the queue is a file, and a hand can edit it."""
    if not isinstance(c, dict) or set(c) != set(CORE) | {"state", "batch", "time"}:
        return "it does not have the fields of a candidate"
    if not all(isinstance(c[k], bool) for k in ("private", "pin")) or not all(isinstance(c[k], str) for k in c if k not in ("private", "pin")):
        return "a field has the wrong type"
    if not CID.fullmatch(c["cid"]) or c["op"] not in OPS or not STATE.fullmatch(c["state"]) or (c["batch"] and not BID.fullmatch(c["batch"])):
        return "its id, op, state or batch is not one this tool writes"
    for k in LIMITS:
        try:
            if clean(c[k], k) != c[k]:
                return "--%s has extra spaces" % k
        except Refuse as e:
            return str(e)
    used = {"add": ("name", "kind", "text", "src"), "aka": ("id", "aka"), "remove": ("id", "name")}[c["op"]]
    if any(c[k] for k in LIMITS if k not in used) or (c["op"] != "add" and (c["private"] or c["pin"])):
        return "it has a field that `%s` does not use" % c["op"]
    if c["op"] == "remove" and c["id"] != "note:" + c["name"]:
        return "remove needs --id note:<name>; only notes can be removed here"
    if c["op"] != "aka":
        if not NAME.fullmatch(c["name"]):
            return ("the name of a note is 3 to 61 lowercase letters, digits and hyphens, and starts with a letter or a digit "
                    "(no path, no dot, no drive letter)")
        if c["name"] + ".md" == index.lower() or DEVICE.fullmatch(c["name"]):
            return "the name %s is reserved (the index file, or a device name on Windows)" % c["name"]
    if c["op"] == "remove":
        return None
    if c["op"] == "add":
        if c["kind"] not in KINDS:
            return "--kind must be %s" % " or ".join(KINDS)
        if not c["text"]:
            return "--text is empty"
        if not c["src"]:
            return "--src is empty: a note needs a pointer to its proof (path:line, a commit, or session@date time)"
        if c["src"][0] in "\"'" or c["src"][-1] in "\"'":
            return "--src may not start or end with a quote mark (the look-up would drop it)"
        return None
    if not ID.fullmatch(c["id"]):
        return "--id must be a record id: at most 81 letters, digits and _ . : # -, no spaces"
    words = phrases(c["aka"])
    if not words or ", ".join(words) != c["aka"]:
        return "--aka must be \"phrase, phrase\""
    if len(words) > AKA_MAX or len(set(p.casefold() for p in words)) != len(words):
        return "--aka takes at most %d different phrases for one id" % AKA_MAX
    for p in words:
        if len(p) > PHRASE_MAX or len(p.split()) > AKA_WORDS or not any(ch.isalnum() for ch in p):
            return "a phrase has at most %d words and %d characters, and a letter or a digit" % (AKA_WORDS, PHRASE_MAX)
    return None


def target(c):
    return c["name"] or c["id"]


def digest(cands):
    """What the user approved: every field that decides what is written, for exactly these candidates, in id order."""
    rows = [[c[k] for k in CORE] for c in sorted(cands, key=lambda c: c["cid"])]
    return hashlib.sha256(json.dumps(rows).encode("ascii")).hexdigest()[:16]


def new_cid():
    return "C-" + secrets.token_hex(6)  # random, so a queue that was deleted cannot bring an old id back


def batch_id(cands):
    return "B-" + hashlib.sha256("\n".join(sorted(c["cid"] for c in cands)).encode("ascii")).hexdigest()[:8]


def stamp():
    return ledger_store.now().strftime(ledger_store.DATE_FMT)


def read_text(path, what):
    """(text with LF line ends, the file's line end). Refused when it is not UTF-8: it would be damaged by writing it back."""
    try:
        s = path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError:
        return "", "\n"
    except UnicodeDecodeError:
        raise Refuse("%s is not UTF-8 text (%s). Repair it by hand; this command did not change it." % (what, path))
    return s.replace("\r\n", "\n"), "\r\n" if "\r\n" in s else "\n"


# ---------------------------------------------------------------- the queue and the log
class Store:
    """The files of one gate. Opening it checks that home, notes folder and ledger belong together."""

    def __init__(self, cfg):
        self.cfg, self.home, self.notes = cfg, cfg.home, cfg.notes
        self.queue, self.logfile, self.aka = self.home / "proposals.jsonl", self.home / "apply.log", self.home / "aka.tsv"
        self.binding, self.mark = self.home / "gate.json", self.notes / ".gate.json"
        self.index = self.notes / cfg.index

    def lock(self, wait=10.0):
        return ledger_store.Lock(self.home / "gate.lock", wait)

    @staticmethod
    def _json(path):
        for left in range(20, -1, -1):
            try:
                d = json.loads(path.read_text(encoding="utf-8"))
                return {k: str(v) for k, v in d.items()}
            except FileNotFoundError:
                return None
            except (OSError, ValueError, AttributeError, RecursionError) as e:
                if not left or not isinstance(e, PermissionError):
                    raise Refuse("%s cannot be read. Nothing was written." % path)
                time.sleep(0.05)  # Windows: another command is putting the file there right now

    def places(self):
        """What this config says: the ledger's id, and the paths of the three folders."""
        return dict({"ledger": Book(self.cfg.ledger).verify().bound()["id"]}, **{
            k: os.path.normcase(str(p)) for k, p in (("ledger_home", self.cfg.ledger.home), ("notes", self.notes), ("home", self.home))})

    def rebind(self):
        """After the folders were MOVED: write their new paths down. Returns [(which, old path, new path)]. A folder that is still at its
        old path was copied, and a copy must not take over: it may lack a no that the user gave since."""
        mine, b, m = self.places(), self._json(self.binding), self._json(self.mark)
        if b is None or m is None:
            raise Refuse("%s is missing. Put it back from a backup; nothing was written." % (self.mark if b else self.binding))
        if b.get("ledger") != mine["ledger"]:
            raise Refuse("the config names another ledger than the one this gate home belongs to (id %s, not %s). `rebind` follows a moved "
                         "folder, never another ledger: put `ledger_config` right. Nothing was written." % (mine["ledger"], b.get("ledger")))
        if m.get("id") != b.get("id"):
            raise Refuse("the notes folder belongs to another gate home: %s. Put `notes` in the config right. Nothing was written." % self.notes)
        old = [(k, p, mine[k]) for k, p in [(k, b.get(k)) for k in ("home", "ledger_home", "notes")] + [("home", m.get("home"))] if p != mine[k]]
        for k, p, _ in old:
            if p and os.path.exists(os.path.join(p, {"home": "gate.json", "ledger_home": "binding.json", "notes": ".gate.json"}[k])):
                raise Refuse("the old folder is still there: %s. This is a copy, not a move, and only one of them may count. Nothing was "
                             "written. Use the old one, or take it away first if this one is right" % p)
        un = self.unfinished(self.load())
        if un:
            raise Refuse("batch %s was started and is not finished. Move the folder back, finish or reject the batch, then move it. Nothing "
                         "was written." % un[0])
        if old:
            replace_file(self.binding, json.dumps(dict(mine, id=b["id"]), indent=1).encode("utf-8"))
            replace_file(self.mark, json.dumps({"id": b["id"], "home": mine["home"]}).encode("utf-8"))
        return sorted(set((k, str(p), n) for k, p, n in old))

    def verify(self, make=False):
        """One home at one place, one notes folder, one ledger. So a yes in a test ledger, or a copy of this home, opens nothing here.
        The first save of a queue makes the binding (make=True)."""
        mine = self.places()
        used, m = self.queue.exists() or self.logfile.exists(), self._json(self.mark)
        b = self._json(self.binding)  # last: the first command writes it before the others, and this may run beside that command
        if b is None:
            if used:
                raise Refuse("%s is missing but the queue or the log is there. Put it back from a backup; nothing was written." % self.binding)
            if m:
                raise Refuse("the notes folder %s belongs to another gate home. Nothing was read or written." % self.notes)
            if not make:
                return
            b = dict(mine, id=secrets.token_hex(8))
            replace_file(self.binding, json.dumps(b, indent=1).encode("utf-8"))
        for k, what in (("ledger", "another ledger"), ("home", "another place"), ("ledger_home", "a ledger with another home"), ("notes", "another notes folder")):
            if b.get(k) != mine[k]:
                raise Refuse("the gate home %s belongs to %s (%s), not to this config's (%s). Nothing was read or written. If you MOVED "
                             "the folder, run `rebind`; a copy or a backup is not used in place of the real one"
                             % (self.home, what, b.get(k), mine[k]))
        if m is None and make:
            make_home(self.notes)
            replace_file(self.mark, json.dumps({"id": b["id"], "home": b["home"]}).encode("utf-8"))
        elif m is not None and (m.get("id"), m.get("home")) != (b["id"], b["home"]):
            raise Refuse("the notes folder %s belongs to another gate home (%s). Nothing was read or written." % (self.notes, m.get("home")))

    # ---- the queue
    def load(self):
        """The queue. A line that is not a JSON object refuses every command: nothing is guessed."""
        out = []
        for n, ln in enumerate(read_text(self.queue, "the queue")[0].split("\n"), 1):
            if ln.strip():
                try:
                    d = json.loads(ln)
                except (ValueError, RecursionError):
                    d = None
                if not isinstance(d, dict):
                    raise Refuse("line %d of %s is not a candidate. Repair or remove that line by hand; nothing was written." % (n, self.queue))
                out.append(d)
        return out

    def save(self, rows):
        if not (self.binding.exists() and self.mark.exists()):
            self.verify(make=True)
        replace_file(self.queue, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode("ascii"))

    def sound(self, cands):
        for c in cands:
            why = problem(c, self.cfg.index)
            if why:
                raise Refuse("the queue holds a candidate that is not well formed (%s: %s). Nothing was written."
                             % (" ".join(str(c.get("cid")).split())[:20], why))
        return cands

    def batch(self, rows, bid):
        """The candidates of a batch: well formed, and exactly the ones the batch was made from."""
        if not BID.fullmatch(bid or ""):
            raise Refuse("--batch must be a batch id as `summary` prints it (B- and 8 digits)")
        mine = self.sound([c for c in rows if c.get("batch") == bid])
        if not mine:
            raise Refuse("no such batch: %s" % bid)
        if batch_id(mine) != bid:  # a missing, an extra or a doubled candidate gives another id
            raise Refuse("batch %s does not hold exactly the candidates it was made from. Repair the queue by hand "
                         "(%s); nothing was written." % (bid, self.queue))
        return mine

    # ---- the log: the record of what was approved and done. The state in the queue is only for reading.
    def entries(self):
        try:
            data = self.logfile.read_bytes().decode("utf-8", "replace")
        except FileNotFoundError:
            return []
        return [p for p in (ln.rstrip("\r").split(" | ") for ln in data.split("\n")) if len(p) == 7]

    def log(self, bid, decision, cid, op, what, word):
        glue = b""
        if self.logfile.exists() and self.logfile.stat().st_size:
            with open(self.logfile, "rb") as fh:
                fh.seek(-1, 2)
                glue = b"" if fh.read(1) == b"\n" else b"\n"  # a line cut short by a crash must not swallow this one
        with open(self.logfile, "ab") as fh:
            fh.write(glue + (" | ".join((stamp(), bid, decision, cid, op, what, word)) + "\n").encode("utf-8"))
            fh.flush()
            os.fsync(fh.fileno())

    def started(self, bid):
        """{decision, digest, exc} of the run that started a batch, or None."""
        for p in self.entries():
            if p[1] == bid and p[6] == "started":
                dig, _, exc = p[5].partition(":")
                return {"decision": p[2], "digest": dig, "exc": "" if exc == "-" else exc}
        return None

    def result(self, bid, decision, cid):
        """"applied" or "failed:<REASON>" under this decision, "rejected" or "partly" (rejected after a cut run had written some of
        it) under any, or "": no result yet."""
        for p in self.entries():
            if p[1] == bid and p[3] == cid and (p[6] in NO or p[2] == decision and (p[6] == "applied" or p[6].startswith("failed:"))):
                return p[6]
        return ""

    def refused(self, bid, c):
        """A no is final: by the state or by the log, whichever says so. One line of `reject` is a no to the whole batch: that
        command may have been cut after it."""
        return c["state"] == "rejected" or any(p[1] == bid and p[6] in NO and (p[3] == c["cid"] or p[2] == "reject") for p in self.entries())

    def progress(self, bid, mine, st):
        """The result of each approved candidate of a started batch. The batch is finished when none is ""."""
        return [self.result(bid, st["decision"], c["cid"]) for c in mine if c["cid"] not in st["exc"].split(",")]

    def unfinished(self, rows, but=None):
        """(batch, its start) of the one batch that was started and is not finished, or None."""
        for bid in dict.fromkeys(p[1] for p in self.entries() if p[6] == "started" and p[1] != but):
            mine = [c for c in rows if c.get("batch") == bid]
            if mine:  # candidates gone from the queue: nothing can finish the batch, so it must not block the others
                st = self.started(bid)
                if "" in self.progress(bid, self.sound(mine), st):
                    return bid, st
        return None
