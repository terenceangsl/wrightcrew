"""The ledger file: its line format, the lock, the seal and the only code that writes it.

Line:   <ID> | <status> | <kind> | <YYYY-MM-DD HH:MM> | <owner> | <text> | <key=value ...>
Home (outside the repo, see config.py):
  binding.json   which ledger this home belongs to: the id in the ledger's header and the ledger's path
  seal.json      one SHA-256 for the comment lines, one per item line, one per archive file, and one per user decision by its
                 id, also after it went to the archive
  seal.next      a write that is being made: the new ledger text, its seal and its log lines. From the moment it is there the change
                 counts, and the old ledger does not. After a cut the next command finishes the write with it
  changes.log    every change, old line -> new line
  ledger.lock    an operating-system file lock; a crashed process leaves nothing to clean up
CRLF and LF: hashes are taken over the text without line ends, so git may convert them. A write keeps the ends it finds.
"""
import contextlib, hashlib, json, os, re, secrets, time, unicodedata
from datetime import datetime

from .config import KINDS, Refuse, plain

FORMAT = 1
HEAD1 = "# ledger format: %d" % FORMAT
UNREADABLE = "unreadable"
SEAL_KEYS = ("head", "lines", "archive", "decisions")
SEP = " | "
DATE_FMT, DAY_FMT = "%Y-%m-%d %H:%M", "%Y-%m-%d"
STATUSES = ("open", "decided", "done", "superseded", "parked")
KEYS = ("src", "when", "due", "default", "veto", "lands", "ev", "by", "spec", "closed", "decided_by", "basis",
        "from", "parent", "ack", "blocked", "gate", "answer", "inbox", "quote", "inbox_at")  # a new key goes at the END: old lines keep their order
KEY_SPLIT = re.compile(r"(?:^| )(?=(?:%s)=)" % "|".join(KEYS))
# every character some reader treats as a line end, plus NUL
BREAKS = re.compile("[%s]" % "".join(map(chr, (0x0A, 0x0D, 0x00, 0x0B, 0x0C, 0x1C, 0x1D, 0x1E, 0x85, 0x2028, 0x2029))))
TEXT_MAX, VALUE_MAX = 240, 500
SEAL_MSG = ("the ledger does not match its seal (a line was changed outside the tool, or another version of the file was put there). "
            "Nothing was written. Run `check` to see the line and put it back. (`reseal --reason \"...\"` accepts a changed ask, ruling "
            "or parked idea, never a decision)")


class Busy(Refuse):
    pass


def now():
    return datetime.now()


def sha(text):
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


# ---------------------------------------------------------------- the lock
class Lock:
    """An OS lock on one byte of a small file. The system frees it when the process ends, so it never goes stale."""
    def __init__(self, path, wait=10.0):
        self.path, self.wait, self.fh = path, wait, None

    def _try(self):
        if os.name == "nt":
            import msvcrt
            self.fh.seek(0)
            msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def __enter__(self):
        make_home(self.path.parent)
        self.fh = open(self.path, "a+b")
        end = time.monotonic() + self.wait
        while True:
            try:
                self._try()
                return self
            except OSError:
                if time.monotonic() >= end:
                    self.fh.close()
                    raise Busy("busy: another command held %s for over %.1f s. Nothing was written; run it again."
                                 % (self.path.name, self.wait))
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            if os.name == "nt":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        self.fh.close()  # closing frees the lock too


def make_home(home):
    home.mkdir(parents=True, exist_ok=True, mode=0o700)


def replace_file(path, data):
    """Write bytes in one step (temp file, then rename). On Windows a reader may hold the file for a moment: wait."""
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    for _ in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05)
    tmp.unlink()
    raise Refuse("%s is held open by another program: it was not changed. Run the command again." % path.name)


# ---------------------------------------------------------------- lines
def lines_of(data):
    """Text lines of a file's bytes, the same for LF and CRLF and with or without a byte-order mark."""
    return data.decode("utf-8-sig").replace("\r\n", "\n").split("\n")


def is_day(s, form=DAY_FMT):
    try:
        datetime.strptime(s, form)
        return True
    except ValueError:
        return False


def value(s, what="a value"):
    """A one-line value that can sit in a line and be read back: a pipe becomes a slash; a line break or the start of
    another key (`word=`) is refused."""
    if BREAKS.search(s):
        raise Refuse("%s may not contain a line break (one item is one line)" % what)
    need_visible(s, what)
    s = s.replace("|", "/").strip()
    if KEY_SPLIT.search(" " + s):
        raise Refuse("%s may not contain a key name followed by '=' (%s...)" % (what, "=, ".join(KEYS[:4]) + "="))
    return s


# Characters that show nothing and are in no such category: variation selectors, joiners, fillers, the empty Braille cell.
BLANK = ((0xFE00, 0xFE0F), (0xE0100, 0xE01EF), (0x034F, 0x034F), (0x115F, 0x1160), (0x3164, 0x3164), (0xFFA0, 0xFFA0),
         (0x17B4, 0x17B5), (0x180B, 0x180F), (0x2800, 0x2800))


def hidden(s):
    """The first character nobody can see: a format character (zero width, soft hyphen, direction mark, tag), a private or
    unassigned one, half of a broken one, or one of BLANK. None when there is none."""
    return next((c for c in s if unicodedata.category(c) in ("Cf", "Co", "Cn", "Cs") or any(a <= ord(c) <= z for a, z in BLANK)), None)


def need_visible(s, what):
    c = hidden(s)
    if c:
        raise Refuse("%s holds an invisible character (U+%04X at place %d). What is written must be what a person sees; leave it out"
                     % (what, ord(c), s.index(c) + 1))


def item_text(s):
    if BREAKS.search(s):
        raise Refuse("the text may not contain a line break (one item is one line)")
    need_visible(s, "the text")
    s = s.replace("|", "/").strip()
    if not 1 <= len(s) <= TEXT_MAX:
        raise Refuse("the text must be 1 to %d characters (it has %d)" % (TEXT_MAX, len(s)))
    return s


def fmt(d):
    keys = " ".join("%s=%s" % (k, d["keys"][k]) for k in KEYS if d["keys"].get(k))
    return SEP.join([d["id"], d["status"], d["kind"], d["date"], d["owner"], d["text"]] + ([keys] if keys else []))


def find(items, i):
    return next((d for d in items if d["id"] == i), None)


class Book:
    """The ledger of one config. Opening it checks that ledger and home belong together."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.seal_file, self.log = cfg.home / "seal.json", cfg.home / "changes.log"
        self.next_seal = cfg.home / "seal.next"
        self.binding = cfg.home / "binding.json"
        self.kind_of = {p: k for k, p in cfg.prefixes.items()}
        self.id_re = re.compile(r"(%s)-(\d{4,})" % "|".join(sorted(self.kind_of, key=len, reverse=True)))

    @contextlib.contextmanager
    def lock(self):
        with Lock(self.cfg.home / "ledger.lock"):
            self.heal()
            yield

    # ---- which ledger is this
    def bound(self):
        """The binding of this home, or None. An unreadable one refuses: it must never count as a free home."""
        try:
            b = json.loads(self.binding.read_text(encoding="utf-8"))
            return {"id": str(b["id"]), "ledger": str(b["ledger"])}
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError):
            raise Refuse("%s cannot be read. Nothing was written." % self.binding)

    def verify_home(self):
        """The home belongs to this config's ledger path. So a ledger made elsewhere cannot use this project's inbox and seal."""
        b = self.bound()
        if b is None:
            raise Refuse("the home %s belongs to no ledger yet%s" % (self.cfg.home, (
                self.cut_init() or ", and %s was made with another home: use the config it was made with" % self.cfg.ledger.name
                if self.cfg.ledger.exists() else ". Run `init` first.")))
        if os.path.normcase(plain(os.path.realpath(b["ledger"]))) != os.path.normcase(str(self.cfg.ledger)):
            raise Refuse("the home %s belongs to another ledger (%s), not to %s. Nothing was read or written."
                         % (self.cfg.home, b["ledger"], self.cfg.ledger))
        return b

    def cut_init(self):
        """What to do about a ledger with no item line and a home that belongs to no ledger: an `init` that was cut leaves that. "" for any other file."""
        try:
            head, raw = self.read()
        except (OSError, ValueError):
            return ""
        return "" if raw or head[:1] != [HEAD1] else (
            ", and {0} has no lines yet. If `init` was cut short: remove {0} and run `init` again. If {0} was made with another home: use "
            "the config it was made with".format(self.cfg.ledger.name))

    def verify(self):
        """The home belongs to this ledger and the ledger carries the home's id. So another config cannot accept changes
        to this project's ledger with a home of its own."""
        b = self.verify_home()
        if not self.cfg.ledger.is_file():
            raise Refuse("the ledger file is missing: %s. Put it back (git or a backup); the tool never starts a new one "
                         "over an old home." % self.cfg.ledger)
        ids = [ln.split(":", 1)[1].strip() for ln in self.read()[0] if ln.startswith("# ledger id:")]
        if ids != [b["id"]]:
            raise Refuse("%s does not carry the ledger id this home was made for. Nothing was written." % self.cfg.ledger)
        if self.next_seal.exists():
            with self.lock():  # finishes a cut write, or waits for one that is being made
                pass
        return self

    def header(self, lid):
        p = self.cfg.prefixes
        return [HEAD1,
                "# ledger id: %s" % lid,
                "# One line per ask (%s-), ruling (%s-), user decision (%s-) and parked idea (%s-)."
                % (p["ask"], p["ruling"], p["decision"], p["park"]),
                "# WRITTEN ONLY BY wrightcrew.ledger. A hand edit breaks the seal: every write is refused until it is put right.",
                "# Line: ID | status | kind | date | owner | text | key=value ...",
                "# Status words: %s." % ", ".join(STATUSES)]

    def create(self):
        with Lock(self.cfg.home / "ledger.lock"):
            if self.bound():
                raise Refuse("the home %s already belongs to %s: one home holds one ledger" % (self.cfg.home, self.bound()["ledger"]))
            if self.cfg.ledger.exists():
                raise Refuse("the ledger already exists: %s%s" % (self.cfg.ledger, self.cut_init()))
            if self.archive_hashes():
                raise Refuse("the archive folder is not empty: %s" % self.cfg.archive)
            lid = secrets.token_hex(8)
            self.save(self.header(lid), [], [(None, "init %s" % self.cfg.ledger.name)])
            replace_file(self.binding, json.dumps({"id": lid, "ledger": str(self.cfg.ledger)}, indent=1).encode("utf-8"))

    # ---- reading
    def parse(self, line):
        """One line as a dict, or ValueError."""
        parts = [p.strip() for p in line.split(SEP, 6)]
        if len(parts) < 6:
            raise ValueError("fewer than 6 fields")
        i, status, kind, date, owner, text = parts[:6]
        m = self.id_re.fullmatch(i)
        if not m:
            raise ValueError("bad id %r" % i)
        if kind != self.kind_of[m.group(1)]:
            raise ValueError("%s is not a %s" % (i, kind))
        if status not in STATUSES:
            raise ValueError("bad status %r" % status)
        datetime.strptime(date, DATE_FMT)
        kv = {}
        for chunk in KEY_SPLIT.split(parts[6] if len(parts) == 7 else ""):
            if chunk.strip():
                k, _, v = chunk.partition("=")
                if k not in KEYS or k in kv:
                    raise ValueError("unknown or repeated key %r" % k)
                kv[k] = v.strip()
        return {"id": i, "status": status, "kind": kind, "date": date, "owner": owner, "text": text, "keys": kv}

    def read(self):
        """(comment lines, item lines) as they are on disk."""
        lines = [ln for ln in lines_of(self.cfg.ledger.read_bytes()) if ln.strip()] if self.cfg.ledger.exists() else []
        return [ln for ln in lines if ln.startswith("#")], [ln for ln in lines if not ln.startswith("#")]

    @staticmethod
    def _seal(path):
        try:
            s = json.loads(path.read_text(encoding="utf-8"))
            return {"head": str(s["head"]), "lines": list(s["lines"]), "archive": dict(s["archive"]), "decisions": dict(s["decisions"])}
        except (OSError, ValueError, KeyError, TypeError):
            return {"head": "", "lines": [], "archive": {}, "decisions": {}}

    def seal(self):
        """The recorded hashes. A missing or unreadable seal matches nothing, so deleting it lets nothing in."""
        return self._seal(self.seal_file)

    def fits(self, seal):
        head, raw = self.read()
        return seal["head"] == sha("\n".join(head)) and seal["lines"] == [sha(x) for x in raw]

    # ---- a write that was cut short (call only while holding the lock)
    @staticmethod
    def mark(seal):
        """One hash that names a seal."""
        return sha(json.dumps([seal[k] for k in SEAL_KEYS], sort_keys=True))

    def heal(self):
        """Finish it, always forward: seal.next holds the whole change, so nothing has to be guessed from what the ledger looks like. An old
        ledger file that was put back meanwhile is replaced by the new one. A file with other content is left as it is; it does not fit
        the new seal, so it is refused."""
        try:
            data = self.next_seal.read_bytes()
        except FileNotFoundError:
            return
        try:
            new = json.loads(data.decode("utf-8"))
            text, was, base, mine = str(new["text"]), new["was"], new["base"], self.mark(new)
            new["log"] = [str(x) for x in new["log"]]
        except (ValueError, KeyError, TypeError):
            raise Refuse("a write to the ledger was cut short and %s cannot be read. Put it, or the whole home, back from a backup." % self.next_seal)
        if self.mark(self.seal()) not in (base, mine):
            raise Refuse("a write to the ledger was cut short, and seal.json is not the one it started from (another version was put there, or it "
                         "cannot be read now). Nothing was written. Run the command again; if it stays, put the whole home back from a backup: %s" % self.cfg.home)
        what = "an earlier write to the ledger was cut short"
        if not self.fits(new) and self.disk() == was:
            try:
                self.put(text)
            except (OSError, Refuse) as e:
                raise self.stuck(what, e)
        self.finish(new, what)

    def disk(self):
        head, raw = self.read()
        return sha("\n".join(head + raw))

    def put(self, text):
        crlf = self.cfg.ledger.exists() and b"\r\n" in self.cfg.ledger.read_bytes()
        replace_file(self.cfg.ledger, (text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))

    @staticmethod
    def stuck(what, e):
        return Refuse("%s, but the write could not be finished (%s). Do not repeat the change. Every ledger command except `inbox` is refused "
                      "until one of them can finish it: close the other program and run `check`" % (what, str(e).split(":")[0]))

    def finish(self, new, what):
        """The last steps of a write: the seal, the log, and no seal.next."""
        try:
            replace_file(self.seal_file, json.dumps({k: new[k] for k in SEAL_KEYS}, indent=0).encode("utf-8"))
            have = self.log.read_text(encoding="utf-8", errors="replace").split("\n")[-len(new["log"]) - 1:] if self.log.exists() else []
            with open(self.log, "a", encoding="utf-8", newline="\n") as f:
                f.writelines(x + "\n" for x in new["log"] if x not in have)
            self.drop_next()
        except (OSError, Refuse) as e:
            raise self.stuck(what, e)

    def drop_next(self):
        for _ in range(40):
            try:
                return self.next_seal.unlink()
            except PermissionError:
                time.sleep(0.05)
        raise Refuse("%s is held open by another program" % self.next_seal.name)

    def load(self):
        """Every line of the live ledger, seal or no seal (for looking only)."""
        return [self.parse(x) for x in self.read()[1]]

    def load_sealed(self):
        """(comment lines, items), refused while anything differs from the seal, so that no write can quietly accept a
        hand edit and no decision is read from an edited file."""
        head, raw = self.read()
        if not self.fits(self.seal()):
            raise Refuse(SEAL_MSG)
        return head, [self.parse(x) for x in raw]

    # ---- the archive
    def archive_files(self):
        return sorted(self.cfg.archive.glob("*.md")) if self.cfg.archive.is_dir() else []

    def archive_hashes(self):
        out = {}
        for f in self.archive_files():
            try:
                out[f.name] = sha("\n".join(lines_of(f.read_bytes())))
            except (OSError, ValueError):
                out[f.name] = UNREADABLE
        return out

    def archive_changed(self):
        s, h = self.seal()["archive"], self.archive_hashes()
        return sorted(n for n in set(s) | set(h) if s.get(n) != h.get(n) or h.get(n) == UNREADABLE)

    def archive_lines(self, f):
        """(items, number of lines that do not parse). An unreadable file gives nothing; `check` reports it."""
        items, bad = [], 0
        try:
            lines = lines_of(f.read_bytes())
        except (OSError, ValueError):
            return [], 0
        for ln in lines:
            if ln.strip() and not ln.startswith("#"):
                try:
                    items.append(self.parse(ln))
                except ValueError:
                    bad += 1
        return items, bad

    def archived(self):
        return [d for f in self.archive_files() for d in self.archive_lines(f)[0]]

    def trusted_archive(self):
        """archived(), refused while an archive file differs from its seal: an edited or planted archive line can never
        stand in for a parent or a user's yes."""
        bad = self.archive_changed()
        if bad:
            raise Refuse("the archive does not match its seal (%s). Nothing was written. If an `archive` run was cut short: "
                         "`reseal --reason \"...\"`, then `archive` again, then `check`. If not: run `check` and put the file back, or accept it "
                         "with `reseal`." % ", ".join(bad))
        return self.archived()

    # ---- writing (call only while holding lock())
    def save(self, head, items, changes, who="-", archive=None):
        """Write seal.next (from then on the change counts, see heal), then the ledger, the seal and the log. An ordinary write never re-seals
        the archive: its recorded hashes are carried over; `archive` gives new ones."""
        lines = [fmt(d) for d in items]
        for x in lines:  # last line of defence: what is written must read back as the same item
            if BREAKS.search(x) or fmt(self.parse(x)) != x:
                raise Refuse("a line would not read back as written. Nothing was written: %s" % x[:80])
        self.cfg.ledger.parent.mkdir(parents=True, exist_ok=True)
        was = self.seal()
        seal = {"head": sha("\n".join(head)), "lines": [sha(x) for x in lines], "archive": was["archive"] if archive is None else archive,
                "decisions": dict(was["decisions"], **{d["id"]: sha(x) for d, x in zip(items, lines) if d["kind"] == "decision"})}
        seal["log"] = ["%s | %s | %s" % (now().strftime(DATE_FMT + ":%S"), who, BREAKS.sub(" ", "%s -> %s" % (
            old or "(new)", new or "(moved to the archive)"))) for old, new in changes]
        seal.update(text="\n".join(head + lines) + "\n", was=self.disk(), base=self.mark(was))
        replace_file(self.next_seal, json.dumps(seal, indent=0).encode("utf-8"))
        try:
            self.put(seal["text"])
        except (OSError, Refuse) as e:  # the ledger was not changed: take the change back. The only place that drops a seal.next unused
            try:
                self.drop_next()
            except (OSError, Refuse):
                raise self.stuck("the ledger is not changed yet, but the change is written down and will be made", e)
            raise
        self.finish(seal, "the ledger WAS changed by this command")

    def next_id(self, items, kind):
        p = self.cfg.prefixes[kind]
        nums = [int(d["id"].rsplit("-", 1)[1]) for d in items + self.archived() if d["kind"] == kind]
        return "%s-%04d" % (p, max(nums, default=0) + 1)

    def missing_ids(self, items):
        """Ids are handed out in sequence, so a gap means a line was removed outside the tool."""
        out = []
        for kind in KINDS:
            have = {int(d["id"].rsplit("-", 1)[1]) for d in items if d["kind"] == kind}
            out += ["%s-%04d" % (self.cfg.prefixes[kind], n) for n in range(1, max(have, default=0)) if n not in have][:20]
        return out
