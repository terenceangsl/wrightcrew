"""The inbox: an append-only, numbered file of the user's own messages. It lives in the home, outside the repo.

  inbox.jsonl     one JSON row per message: n, ts, session, via (hook or cli), text; no command changes or removes a row
  triage.jsonl    one row per triage mark: n, to (a ledger id or "none"); the last mark for a number counts
  spool/*.json    messages that met a busy inbox; the next add numbers them, so a message is never lost to a lock
"""
import bisect, itertools, json, os, re, time

from . import store
from .config import MACHINE_TAGS, Refuse

TEXT_MAX = 20000
TWICE = 60  # seconds: the same text again within this time is one message that was captured twice
QUOTE_WORDS, QUOTE_MAX = 3, 160
SEQ = itertools.count()  # part of the sid: some clocks step slowly, so one process can read one time twice
# Claude Code puts machine text through the same event as the user's messages. A message that starts like this was
# written by a machine or a model. The config key not_user adds more.
NOT_USER = ("<agent-message", "<task-notification", "<scheduled-task", "<side-sessions-event", "<ci-monitor-event",
            "<cross-session-message", "<peer-message", "[SYSTEM NOTIFICATION", "[Cross-session",
            "Another Claude session sent a message", "Background (from the session", "This session is being continued")
# What the user did not type: everything in a paired tag <name ...> ... </name>, whatever the name. A harness adds new tags
# without telling anybody, so there is no list of the bad ones. A block can hold anything, closing tags too, so it runs from
# its first opening tag to the LAST closing tag of that name. Typed words between two blocks of one name are lost that way.
TAG = re.compile(r"<(/?)([\w:-]+)")
REMINDER = re.compile(r"<system-reminder>.*?(?:</system-reminder>|\Z)", re.S)
GAP = " \0 "  # stands where a part was: no quote can contain it, so the words on its two sides never join


def squash(s):
    return " ".join(s.replace("|", "/").split()).casefold()


def typed(text, cut=False):
    """The part of a message the user typed. A harness tag that is opened and not closed runs to the end. cut: the end of the
    message was not saved, and with it maybe the closing tag, so every tag runs to the end."""
    first, last, loose = {}, {}, {}  # by name: the first opening, the last closing after it, the first opening after that one
    for m in TAG.finditer(text):
        name = m.group(2).lower()
        if not m.group(1):
            first.setdefault(name, m.start())
            loose.setdefault(name, m.start())
        elif name in first:
            last[name] = m.start()
            loose.pop(name, None)
    ends = [i for i, c in enumerate(text) if c == ">"] if last else []
    spans = []
    for name, at in first.items():
        if cut:
            spans.append((at, len(text)))
            continue
        if name in last:
            k = bisect.bisect(ends, last[name])
            spans.append((at, ends[k] + 1 if k < len(ends) else len(text)))
        if name in loose and name in MACHINE_TAGS:
            spans.append((loose[name], len(text)))
    out, at = [], 0
    for a, z in sorted(spans):  # taken from the whole text, so a tag inside one block still closes another one
        if a >= at:
            out += [text[at:a], GAP]
        at = max(at, z)
    return "".join(out) + text[at:]


def machine(cfg, text):
    starts = NOT_USER + cfg.not_user
    return text.lstrip().startswith(starts) or typed(text).lstrip(GAP + "\r\n\t").startswith(starts)


def own_text(cfg, text):
    """What to save of a raw message, or "" when the user wrote none of it. One plain reminder is left out. With any other tag
    the text is saved whole: cutting a part out could take away the tag that shows what was not typed."""
    text = text.strip()
    tags = [(m.group(1), m.group(2).lower()) for m in TAG.finditer(text)]
    if ("", "pasted_content") not in tags:
        bare = REMINDER.sub("", text).strip()
        if not bare or machine(cfg, bare):
            return ""
        if tags == [("", "system-reminder"), ("/", "system-reminder")]:
            text = bare
    return "" if machine(cfg, text) else text


def _rows(path):
    """(rows that parse, raw lines that do not). A damaged line never hides the others."""
    good, bad = [], []
    try:
        data = path.read_bytes().decode("utf-8", "replace")
    except FileNotFoundError:
        return good, bad
    for ln in data.split("\n"):
        if ln.strip():
            try:
                r = json.loads(ln)
            except (ValueError, RecursionError):
                r = None
            if isinstance(r, dict) and isinstance(r.get("n"), int):
                good.append(r)
            else:
                bad.append(ln)
    return good, bad


def rows(cfg):
    return _rows(cfg.home / "inbox.jsonl")[0]


def damaged(cfg):
    return len(_rows(cfg.home / "inbox.jsonl")[1])


def marks(cfg):
    return {r["n"]: r.get("to") for r in _rows(cfg.home / "triage.jsonl")[0]}


def waiting(cfg):
    """Messages saved but not numbered yet."""
    d = cfg.home / "spool"
    return sorted(d.glob("*.json")) if d.is_dir() else []


def _spooled(f):
    """The message in a spool file, or None when the file does not hold one."""
    try:
        s = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return None
    ok = (isinstance(s, dict) and isinstance(s.get("sid"), str) and isinstance(s.get("text"), str)
          and all(isinstance(s.get(k, ""), str) for k in ("ts", "session", "via")) and isinstance(s.get("cut", 0), int))
    return s if ok else None


def _append(path, new):
    """Append only. A cut last line (no newline) must not swallow the next row."""
    glue = b""
    if path.exists() and path.stat().st_size:
        with open(path, "rb") as fh:
            fh.seek(-1, 2)
            glue = b"" if fh.read(1) == b"\n" else b"\n"
    with open(path, "ab") as fh:
        fh.write(glue + b"".join(json.dumps(r, ensure_ascii=False).encode("utf-8", "replace") + b"\n" for r in new))


def _lock(cfg, wait):
    return store.Lock(cfg.home / "inbox.lock", wait)


def _top(have, bad):
    """The highest number given out. One still readable inside a damaged line is never used again."""
    return max([r["n"] for r in have] + [int(x) for ln in bad for x in re.findall(r'"n":\s*(\d+)', ln)], default=0)


def twins(a, b):
    """One typed message in two rows: the same text, under TWICE seconds apart. The sid starts with the time in nanoseconds; a
    row without one was not written by this tool, and then the text alone decides."""
    at = [re.match(r"\d{1,25}", str(r.get("sid"))) for r in (a, b)]
    return a.get("text") == b.get("text") and (None in at or abs(int(at[0].group()) - int(at[1].group())) < TWICE * 10**9)


def same_as(have, n):
    """The numbers, as text, of every row that is the same typed message as row n, n too."""
    mine = [r for r in have if r["n"] == n]
    return {str(n)} | {str(r["n"]) for r in have if any(twins(r, m) for m in mine)}


def _number(cfg, more=()):
    """Give the spooled messages, and then `more`, their numbers: (new rows, the newest row or number, spool files that are done)."""
    have, bad = _rows(cfg.home / "inbox.jsonl")
    n, seen, new, done = _top(have, bad), {r.get("sid") for r in have}, [], []
    last = max(have, key=lambda r: r["n"], default=None)
    for f, s in [(f, _spooled(f)) for f in waiting(cfg)] + [(None, m) for m in more]:
        if s is None:
            continue  # it stays in the spool; `check` reports it
        done += [f] if f else []
        if s["sid"] in seen:
            continue  # numbered by a run that was cut before it removed the file
        seen.add(s["sid"])
        if last and twins(last, s) and last.get("cut") == s.get("cut"):
            continue  # captured twice
        n += 1
        last = dict({"n": n}, **dict(s, n=n))
        new.append(last)
    return new, last["n"] if more else n, done


def newest(cfg):
    """The number of the newest message saved so far. The ones in the spool count: they get the next numbers."""
    with _lock(cfg, 10.0):
        return _number(cfg)[1]


def add(cfg, text, session="-", via="cli", wait=10.0):
    """Save one message. Returns its number, or None when the inbox was busy and the message waits in the spool. When the
    newest row is the same message, captured a moment ago, no row is added and its number is returned."""
    text = own_text(cfg, text)
    if not text:
        raise Refuse("this is not a message of the user (it is empty, or it starts like a system, task or agent text)")
    msg = {"ts": store.now().strftime(store.DATE_FMT), "session": str(session)[:8], "via": via, "text": text[:TEXT_MAX],
           "sid": "%d_%d_%06d" % (time.time_ns(), os.getpid(), next(SEQ))}
    if len(text) > TEXT_MAX:
        msg["cut"] = len(text)  # the full length, so a reader sees that the end is missing
    try:
        with _lock(cfg, wait):
            new, n, done = _number(cfg, [msg])
            _append(cfg.home / "inbox.jsonl", new)
            for f in done:
                try:
                    f.unlink()
                except OSError:
                    pass  # its sid is in the inbox now, so it is never numbered twice
            return n
    except store.Busy:
        d = cfg.home / "spool"
        d.mkdir(parents=True, exist_ok=True)
        store.replace_file(d / (msg["sid"] + ".json"), json.dumps(msg, ensure_ascii=False).encode("utf-8", "replace"))
        return None


def triage(cfg, n, to):
    with _lock(cfg, 10.0):
        if not any(r["n"] == n for r in rows(cfg)):
            raise Refuse("no inbox message number %d" % n)
        _append(cfg.home / "triage.jsonl", [{"n": n, "to": to, "ts": store.now().strftime(store.DATE_FMT)}])


def quote_problem(cfg, n, quote, have=None):
    """None when inbox row n holds the words `quote`, typed by the user; otherwise why not."""
    q = squash(quote or "")
    if sum(any(c.isalnum() for c in w) for w in q.split()) < QUOTE_WORDS:
        return "the quote needs at least %d words of the user's message (a word has a letter or a digit)" % QUOTE_WORDS
    hit = [r for r in (rows(cfg) if have is None else have) if str(r["n"]) == str(n)]
    if len(hit) != 1:
        return "there are %d rows with number %s in the inbox" % (len(hit), n)
    text = str(hit[0].get("text") or "")
    if machine(cfg, text):
        return "inbox row %s is not the user's own message (it starts like a system, task or agent text)" % n
    if not re.search(r"(?<!\w)%s(?!\w)" % re.escape(q), squash(typed(text, bool(hit[0].get("cut"))))):
        return "the quoted words are not in what the user typed in inbox row %s" % n
    return None
