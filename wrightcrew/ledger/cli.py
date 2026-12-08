"""The ledger: one sealed line per ask, ruling, user decision and parked idea. The only writer of the ledger file.

  python -m wrightcrew.ledger.cli --config PATH init
  ... add ask|ruling|park --owner ROLE --text "..."  [--from ROLE] [--parent ID] [--gate user] [--due YYYY-MM-DD] ...
  ... add decision --text "<question>" --default "<if no answer>" --veto "<words that stop it>" [--parent ID] [--due ...]
  ... inbox add "<the user's message>" | inbox add -  (reads stdin) | inbox list [--new] | inbox show N
  ... triage N ID|none                 say where message N was logged
  ... decide ID --by user --answer yes|no --inbox N --quote "<3+ words of message N>" --text "<the decision>"
  ... decide ID --by default --text "..."     only after the due date, never on gated work
  ... proof ID                         exit 0 only if ID is the user's yes, checked now against the inbox
  ... close ID --ev FILE|COMMIT        open -> done; the evidence must exist
  ... supersede OLD --by NEW
  ... take ID | back ID --text "why" | drop ID --text "why" | handed      hand-offs (an ask with --from)
  ... show ID | open [--role ROLE] | check | archive | reseal --reason "..."
Who you are: --role ROLE, or the environment variable WRIGHTCREW_ROLE. It is a claim, not a login (docs/ledger.md).
`add` also takes the id prefix of the kind (A, R, V, P by default).
Exit codes: 0 done; 1 refused, or `check` found an error, or `proof` says no; 2 usage or a refused config.
Standard library only; no network.
"""
import argparse, os, re, subprocess, sys
from datetime import datetime, timedelta

from . import inbox, store
from .config import KINDS, BadConfig, Config, Refuse
from .store import DATE_FMT, DAY_FMT, Book, find, fmt, is_day, item_text, value

START = {"ask": "open", "ruling": "decided", "decision": "open", "park": "parked"}
ADD_KEYS = ("src", "when", "due", "default", "veto", "lands", "ev", "spec", "basis", "from", "parent", "gate")


def today():
    return store.now().strftime(DAY_FMT)


# ---------------------------------------------------------------- rules
def evidence_ok(cfg, ev):
    """An existing file (under root, or an absolute path), or a commit of the root's repo. A folder is not evidence."""
    if ev.strip() and (cfg.root / ev).is_file():
        return True
    if re.fullmatch(r"[0-9a-f]{7,40}", ev):
        try:
            r = subprocess.run(["git", "-C", str(cfg.root), "cat-file", "-t", ev], capture_output=True, text=True, timeout=30)
            return r.returncode == 0 and r.stdout.strip() == "commit"
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def claims_user(d):
    return d["keys"].get("decided_by") == "user" or bool(d["keys"].get("inbox") or d["keys"].get("quote"))


def unproven(cfg, d, have=None):
    """Why the user's words behind a line cannot be found, or None. Looked up at read time, every time."""
    k = d["keys"]
    return too_old(d, k.get("inbox")) or inbox.quote_problem(cfg, k.get("inbox"), k.get("quote"), have)


def too_old(d, n):
    """Why message n cannot answer this decision: it was there before the question. inbox_at is the newest number at that time."""
    at = d["keys"].get("inbox_at", "")
    if d["kind"] != "decision" or not str(n or "").isdecimal():
        return None
    if not at.isdecimal():
        return "%s does not say where the inbox stood when the question was written (inbox_at)" % d["id"]
    if int(n) <= int(at):
        return ("message %s is older than the question %s: a yes cannot be older than its question. Ask the user, and quote the "
                "answer (a message after number %s)" % (n, d["id"], at))
    return None


def not_a_yes(cfg, d):
    """None when the line is the user's yes; otherwise why not. A gate opens only on None."""
    k = d["keys"]
    if d["kind"] != "decision" or d["owner"] != cfg.user:
        return "%s is not a decision owned by %s" % (d["id"], cfg.user)
    if d["status"] != "decided":
        return "%s is %s, not decided" % (d["id"], d["status"])
    if k.get("decided_by") != "user":
        return "%s was decided by %s, not by the user" % (d["id"], k.get("decided_by") or "nobody")
    if k.get("answer") != "yes":
        return "the user's answer on %s is %s, not yes" % (d["id"], k.get("answer") or "not recorded")
    return unproven(cfg, d)


def user_said_yes(config_path, i):
    """For other tools: the decision line as a dict when `i` is the user's yes, now, in an untouched ledger; otherwise Refuse."""
    book = Book(Config(config_path)).verify()
    with book.lock():
        d = find(book.load_sealed()[1], i)
    if not d:
        raise Refuse("no such id in the live ledger: %s (a user's yes never moves to the archive)" % i)
    why = not_a_yes(book.cfg, d)
    if why:
        raise Refuse(why)
    return d


def gate_check(book, pool, kind, pid):
    """Refuse a new line that may not hang under its parent. pool = live lines + the sealed archive."""
    cfg, par = book.cfg, find(pool, pid)
    if not par:
        raise Refuse("--parent names an id that does not exist: %s" % pid)
    if par["keys"].get("gate") == "user":
        if kind == "decision":
            return
        asked = [x for x in pool if x["kind"] == "decision" and x["keys"].get("parent") == pid]
        yes = [x for x in asked if not_a_yes(cfg, x) is None]
        if yes:
            raise Refuse("%s is gated and the user said yes in %s: hang the work under the decision, --parent %s"
                         % (pid, yes[0]["id"], yes[0]["id"]))
        settled = [x for x in asked if x["status"] == "decided"]
        if settled:
            raise Refuse("%s is gated and nothing follows from it: %s" % (pid, not_a_yes(cfg, settled[0])))
        pending = [x for x in asked if x["status"] == "open"]
        if pending:
            raise Refuse("%s needs the user's approval and %s still waits for it" % (pid, pending[0]["id"]))
        raise Refuse("%s needs the user's approval before any work follows from it. Raise the decision first: add decision "
                     "--parent %s --text \"<what to approve>\" --default \"no action\" --veto \"<words>\"" % (pid, pid))
    if par["kind"] == "decision":
        above = find(pool, par["keys"].get("parent", ""))
        why = not_a_yes(cfg, par) if above and above["keys"].get("gate") == "user" else None
        if why:
            raise Refuse("%s decides on gated work (%s) and nothing may follow from it: %s" % (pid, above["id"], why))


def children(items, i):
    return [x for x in items if x["keys"].get("parent") == i]


def open_work(items, i):
    """Open asks under a line. A decision that waits on the user is not work, so it never blocks a close."""
    return [x for x in children(items, i) if x["status"] == "open" and x["kind"] != "decision"]


def me(book, a, must=True):
    r = getattr(a, "role", None) or os.environ.get("WRIGHTCREW_ROLE")
    if not r and must:
        raise Refuse("say who you are: --role <name>, or the environment variable WRIGHTCREW_ROLE")
    return book.cfg.need_role_name(r, "the role") if r else None


# ---------------------------------------------------------------- writing
def cmd_init(book, a):
    book.create()
    print("created %s (home %s)" % (book.cfg.ledger, book.cfg.home))


def cmd_add(book, a):
    cfg = book.cfg
    kind = a.kind if a.kind in KINDS else book.kind_of.get(a.kind)
    if not kind:
        raise Refuse("the kind is one of: %s" % ", ".join("%s (%s)" % (k, cfg.prefixes[k]) for k in KINDS))
    text, kv = item_text(a.text), {}
    for k in ADD_KEYS:
        if getattr(a, k) is not None:
            kv[k] = value(getattr(a, k), "--" + k)
            if len(kv[k]) > store.VALUE_MAX:
                raise Refuse("--%s must be at most %d characters (it has %d)" % (k, store.VALUE_MAX, len(kv[k])))
    owner = a.owner or (cfg.user if kind == "decision" else None)
    if not owner:
        raise Refuse("--owner is needed: who holds it")
    cfg.need_role_name(owner, "--owner")
    if kind == "decision":
        if owner != cfg.user:
            raise Refuse("a decision belongs to the user (--owner %s, or leave it out)" % cfg.user)
        if not (kv.get("default") and kv.get("veto")):
            raise Refuse("a decision needs --default (what happens with no answer) and --veto (the words that stop it)")
    if kv.get("from"):
        cfg.need_role_name(kv["from"], "--from")
        if kind != "ask":
            raise Refuse("only an ask can be handed over (--from)")
    if kv.get("due") and not is_day(kv["due"]):
        raise Refuse("--due must be YYYY-MM-DD")
    if kv.get("gate") and kv["gate"] != "user":
        raise Refuse("--gate takes only the value user")
    for p in (kv.get("lands") or "").split(","):
        if p and not (cfg.root / p).exists():
            raise Refuse("the --lands path does not exist: %s" % p)
    if kv.get("ev") and not evidence_ok(cfg, kv["ev"]):
        raise Refuse("the --ev evidence does not exist (not a file, not a commit): %s" % kv["ev"])
    who = me(book, a, False) or "-"
    with book.lock():
        head, items = book.load_sealed()
        if kind == "decision":
            kv["inbox_at"] = str(inbox.newest(cfg))
        if kv.get("parent"):
            gate_check(book, items + book.trusted_archive(), kind, kv["parent"])
        d = {"id": book.next_id(items, kind), "status": START[kind], "kind": kind, "date": store.now().strftime(DATE_FMT),
             "owner": owner, "text": text, "keys": kv}
        book.save(head, items + [d], [(None, fmt(d))], who)
    print(fmt(d))


def change(book, a, fn, note=""):
    """Change one line under the lock. fn(line, all lines) edits it or refuses; it may return new lines to add."""
    who = me(book, a, False) or "-"
    with book.lock():
        head, items = book.load_sealed()
        d = find(items, a.id)
        if not d and find(book.archived(), a.id):
            raise Refuse("%s is in the archive: it is finished (done, dropped or superseded) and cannot be changed" % a.id)
        if not d:
            raise Refuse("no such id: %s" % a.id)
        old = fmt(d)
        extra = fn(d, items) or []
        book.save(head, items + extra, [(note + old, fmt(d))] + [(None, fmt(x)) for x in extra], who)
    for x in [d] + extra:
        print(fmt(x))


def cmd_close(book, a):
    ev = value(a.ev, "--ev")
    if not evidence_ok(book.cfg, ev):
        raise Refuse("the evidence does not exist (not a file, not a commit): %s" % a.ev)

    def fn(d, items):
        if d["kind"] == "decision":
            raise Refuse("%s: a decision ends by `decide`, with the user's words, or by default after its due date" % d["id"])
        if d["status"] != "open":
            raise Refuse("%s is %s, not open" % (d["id"], d["status"]))
        if d["keys"].get("from"):  # a hand-off is finished by the one who holds it
            handoff(d, me(book, a), "owner")
        kids = open_work(items, d["id"])
        if kids:
            raise Refuse("%s still has open work under it: %s. Finish it, or the giver drops it (`drop`)."
                         % (d["id"], ", ".join("%s (%s)" % (x["id"], x["owner"]) for x in kids)))
        d["status"] = "done"
        d["keys"].update(ev=ev, closed=today())
    change(book, a, fn)


def cmd_decide(book, a):
    cfg, text, proof = book.cfg, item_text(a.text), {}
    if a.by == "user":
        if a.inbox is None or not a.quote:
            raise Refuse("--by user needs the user's own words: --inbox <n> --quote \"<words from that message>\" "
                         "(`inbox list` shows the numbers)")
        quote = " ".join(value(a.quote, "--quote").split())
        if len(quote) > inbox.QUOTE_MAX:
            quote = quote[:inbox.QUOTE_MAX + 1].rsplit(" ", 1)[0]
        proof = {"inbox": str(a.inbox), "quote": quote}
    elif a.inbox is not None or a.quote or a.answer:
        raise Refuse("--inbox, --quote and --answer go with --by user only")

    def fn(d, items):
        if d["kind"] != "decision" or d["status"] != "open":
            raise Refuse("%s is not an open decision" % d["id"])
        pool = items + book.trusted_archive()
        if a.by == "user":
            why = inbox.quote_problem(cfg, a.inbox, proof["quote"]) or too_old(d, a.inbox)
            if why:
                raise Refuse(why)
            same = inbox.same_as(inbox.rows(cfg), a.inbox)
            used = [x["id"] for x in pool if x["kind"] == "decision" and x["keys"].get("inbox") in same]
            if used:
                raise Refuse("message %s already proves %s: one message proves one decision, also when it was saved twice. Ask the user about %s by itself"
                             % (a.inbox, used[0], d["id"]))
        pid = d["keys"].get("parent")
        par = find(pool, pid) if pid else None  # an archived gated line still gates
        gated = bool(par) and par["keys"].get("gate") == "user"
        if a.by == "default":
            due = d["keys"].get("due")
            if gated:
                raise Refuse("%s decides on gated work (%s): silence is never a yes there (--by user only)" % (d["id"], pid))
            if not due or today() <= due:
                raise Refuse("--by default is refused until the due date has passed (%s)" % (due or "none set"))
            d["keys"]["basis"] = "default applied: " + value(text, "--text")[:140].strip()
        elif gated and not a.answer:
            raise Refuse("%s decides on gated work (%s): say which way, --answer yes or --answer no" % (d["id"], pid))
        d["status"] = "decided"
        d["keys"].update(proof, decided_by=a.by, closed=today())
        if a.answer:
            d["keys"]["answer"] = a.answer
        if a.by == "user":  # what the user decided also becomes a ruling line, with the same proof
            return [{"id": book.next_id(items, "ruling"), "status": "decided", "kind": "ruling",
                     "date": store.now().strftime(DATE_FMT), "owner": d["owner"], "text": text, "keys": dict(proof, src=d["id"])}]
    change(book, a, fn)


def cmd_supersede(book, a):
    def fn(d, items):
        new = find(items, a.by) or find(book.trusted_archive(), a.by)
        if not new:
            raise Refuse("the replacing id does not exist: %s" % a.by)
        if new is d:
            raise Refuse("a line cannot replace itself")
        for x in (d, new):
            if x["status"] == "superseded":
                raise Refuse("%s is already replaced by %s" % (x["id"], x["keys"].get("by")))
        if d["kind"] == "decision" and d["status"] == "open" and not (
                new["kind"] == "decision" and new["status"] == "open" and new["keys"].get("parent") == d["keys"].get("parent")):
            raise Refuse("%s still waits for the user: only another open decision under the same parent can replace it" % d["id"])
        if d["keys"].get("gate") == "user" and new["keys"].get("gate") != "user":
            raise Refuse("%s needs the user's approval and %s does not: a gated line is replaced by a gated line only" % (d["id"], a.by))
        kids = open_work(items, d["id"])
        if kids:
            raise Refuse("%s still has open work under it: %s" % (d["id"], ", ".join(x["id"] for x in kids)))
        d["status"] = "superseded"
        d["keys"].update(by=a.by, closed=today())
    change(book, a, fn)


# ---------------------------------------------------------------- hand-offs: an ask with from=
def handoff(d, who, field):
    """Refuse unless d is an open hand-off and `who` is its holder (field owner) or its giver (field from)."""
    if d["status"] != "open" or not d["keys"].get("from"):
        raise Refuse("%s is not an open hand-off (status %s, from=%s)" % (d["id"], d["status"], d["keys"].get("from") or "none"))
    held, name = (d["owner"], "holder") if field == "owner" else (d["keys"]["from"], "giver")
    if held != who:
        raise Refuse("%s is a hand-off: only its %s can do this, that is %s, and you are %s" % (d["id"], name, held, who))


def reason_of(a):
    why = value(a.text, "--text")[:120].strip()
    if not why:
        raise Refuse("--text must say why")
    return why


def cmd_take(book, a):
    def fn(d, items):
        handoff(d, me(book, a), "owner")
        d["keys"].setdefault("ack", store.now().strftime(DATE_FMT))
        d["keys"].pop("blocked", None)
    change(book, a, fn)


def cmd_back(book, a):
    why = reason_of(a)

    def fn(d, items):
        handoff(d, me(book, a), "owner")
        d["owner"] = d["keys"]["from"]
        d["keys"]["blocked"] = why
        d["keys"].pop("ack", None)
    change(book, a, fn)


def cmd_drop(book, a):
    why = reason_of(a)

    def fn(d, items):
        handoff(d, me(book, a), "from")
        d["status"] = "parked"
        d["keys"]["closed"] = today()
    change(book, a, fn, note="DROP (%s): " % why)


def minutes_text(m):
    return "%d min" % m if m < 120 else "%d h" % (m // 60) if m < 2880 else "%d d" % (m // 1440)


def handoff_state(cfg, d):
    """(rank, words) of an open hand-off: 0 given back, 1 not taken in time, 2 overdue, 3 the rest."""
    k = d["keys"]
    if k.get("blocked"):
        return 0, "BACK: %s" % k["blocked"]
    over = bool(k.get("due")) and today() > k["due"]
    tail = " OVERDUE (due %s)" % k["due"] if over else " (due %s)" % k["due"] if k.get("due") else ""
    taken = is_day(k.get("ack", ""), DATE_FMT)
    since = datetime.strptime(k["ack"] if taken else d["date"], DATE_FMT)
    m = max(0, int((store.now() - since).total_seconds() // 60))
    if taken:
        return (2 if over else 3), "taken %s ago%s" % (minutes_text(m), tail)
    if m > cfg.untaken_minutes:
        return 1, "UNTAKEN %s%s" % (minutes_text(m), tail)
    return (2 if over else 3), "not taken yet%s" % tail


def cmd_handed(book, a):
    who = me(book, a)
    mine = [d for d in book.load() if d["keys"].get("from") == who and d["status"] == "open"]
    rows = sorted(((handoff_state(book.cfg, d), d) for d in mine), key=lambda x: (x[0][0], x[1]["date"]))
    for (_, words), d in rows:
        print("%s %s | %s | %s" % (d["id"], d["owner"], words, d["text"][:60]))
    if not rows:
        print("(nothing handed out by %s is open)" % who)


# ---------------------------------------------------------------- the inbox
def cmd_inbox(book, a):
    cfg = book.cfg
    if a.what == "add":
        text = sys.stdin.buffer.read().decode("utf-8-sig", "replace") if a.text == "-" else a.text
        old = {r["n"] for r in inbox.rows(cfg)}
        n = inbox.add(cfg, text, a.session)
        print("inbox %d holds this message already, saved under %d seconds ago; no second row" % (n, inbox.TWICE) if n in old else "inbox %d saved" % n if n else "saved; the inbox was busy, so the next add gives it its number")
        return
    marks, rows = inbox.marks(cfg), inbox.rows(cfg)
    if a.what == "show":
        rows = [r for r in rows if r["n"] == a.n]
        if not rows:
            raise Refuse("no inbox message number %d" % a.n)
        for r in rows:
            print("inbox %d | %s | via %s | session %s | %s\n%s" % (
                r["n"], r.get("ts"), r.get("via"), r.get("session"), marks.get(r["n"]) or "not triaged", r.get("text")))
        return
    rows = [r for r in rows if not (a.new and marks.get(r["n"]))]
    for r in rows:
        print("%d | %s | %s | %s" % (r["n"], r.get("ts"), marks.get(r["n"]) or "-", " ".join(str(r.get("text")).split())[:100]))
    if not rows:
        print("(no messages)")


def cmd_triage(book, a):
    if a.target != "none" and not find(book.load() + book.archived(), a.target):
        raise Refuse("no such id: %s (or use: none)" % a.target)
    inbox.triage(book.cfg, a.n, a.target)
    print("inbox %d -> %s" % (a.n, a.target))


def cmd_proof(book, a):
    k = user_said_yes(book.cfg.file, a.id)["keys"]
    r = next(x for x in inbox.rows(book.cfg) if str(x["n"]) == k["inbox"])
    print("%s is the user's yes: \"%s\" (inbox %s, %s, via %s)" % (a.id, k["quote"], r["n"], r.get("ts"), r.get("via")))


# ---------------------------------------------------------------- reading
def line_errors(book, items, old):
    """(level, flag, id, detail): what is wrong with a line."""
    cfg, known, have = book.cfg, {d["id"] for d in items + old}, inbox.rows(book.cfg)
    for d in items:
        k = d["keys"]
        for dk, form in (("due", DAY_FMT), ("closed", DAY_FMT), ("ack", DATE_FMT)):
            if k.get(dk) and not is_day(k[dk], form):
                yield "ERROR", "FORMAT", d["id"], "%s=%s is not a date" % (dk, k[dk])
        for dk in ("parent", "by"):
            if k.get(dk) and k[dk] not in known:
                yield "ERROR", "ORPHAN", d["id"], "%s=%s does not exist" % (dk, k[dk])
        if d["status"] == "done":
            if not (k.get("ev") and evidence_ok(cfg, k["ev"])):
                yield "ERROR", "NOEV", d["id"], "done without existing evidence (%s)" % (k.get("ev") or "none")
            if open_work(items, d["id"]):
                yield "ERROR", "CHILD-OPEN", d["id"], "done while this is open: %s" % ", ".join(x["id"] for x in open_work(items, d["id"]))
        why = unproven(cfg, d, have) if claims_user(d) else None
        if why:
            yield "ERROR", "UNPROVEN", d["id"], "it says the user decided, but %s" % why


def line_warnings(book, items):
    """(level, flag, id, detail): what needs a look."""
    cfg = book.cfg
    for d in items:
        k, due = d["keys"], d["keys"].get("due", "")
        if d["status"] == "open":
            if k.get("from"):
                rank, words = handoff_state(cfg, d)
                if rank < 2:
                    yield "WARN", ("BACK", "UNTAKEN")[rank], d["id"], "held by %s, from %s: %s" % (d["owner"], k["from"], words)
            if is_day(due) and today() > due:
                if d["kind"] == "decision":
                    yield "WARN", "DEFAULT-DUE", d["id"], "no answer by %s; the default is: %s" % (due, k.get("default"))
                else:
                    yield "WARN", "AGED", d["id"], "past due %s" % due
            elif not due and not k.get("when") and store.now() - datetime.strptime(d["date"], DATE_FMT) >= timedelta(days=cfg.aged_days):
                yield "WARN", "AGED", d["id"], "open since %s with no --when or --due" % d["date"]
        elif d["status"] in ("decided", "done"):
            for p in [x for x in k.get("lands", "").split(",") if x]:
                f = cfg.root / p
                if not f.exists():
                    yield "WARN", "UNLANDED", d["id"], "%s is missing" % p
                elif datetime.fromtimestamp(f.stat().st_mtime) < datetime.strptime(d["date"], DATE_FMT):
                    yield "WARN", "UNLANDED", d["id"], "%s was not changed since %s" % (p, d["date"])


def cmd_show(book, a):
    pool = book.load() + book.archived()
    d, seen = find(pool, a.id), set()
    if not d:
        raise Refuse("no such id: %s" % a.id)
    while d and d["id"] not in seen:
        print(fmt(d))
        seen.add(d["id"])
        d = find(pool, d["keys"].get("by", "")) if d["status"] == "superseded" else None
    for x in children(pool, a.id):
        print("  under it: " + fmt(x))


def cmd_open(book, a):
    """Open lines, oldest first, then their warnings; with a role, that role's lines and what waits on the user."""
    items, who = book.load(), me(book, a, False)
    mine = [d for d in items if not who or d["owner"] in (who, book.cfg.user)]
    rows = [fmt(d) for d in sorted((d for d in mine if d["status"] == "open"), key=lambda d: d["date"])]
    rows += [" | ".join(f) for f in line_warnings(book, mine)]
    used = cut = 0
    for r in rows:
        used += len(r.encode("utf-8")) + 1
        if used > a.max_bytes:
            cut += 1
        else:
            print(r)
    if cut:
        print("+%d more (raise --max-bytes, now %d)" % (cut, a.max_bytes))
    if not rows:
        print("(nothing open%s)" % (" for %s" % who if who else ""))


def cmd_check(book, a):
    with book.lock():  # not in the middle of a write
        out, (head, raw), seal, moved = [], book.read(), book.seal(), book.archive_changed()

    def err(flag, i, what):
        out.append(("ERROR", flag, i, what))
    if head[:1] != [store.HEAD1]:
        err("FORMAT", "-", "line 1 must say: %s" % store.HEAD1)
    if store.sha("\n".join(head)) != seal["head"]:
        err("SEAL", "-", "comment lines (#) differ from the seal")
    here = [store.sha(x) for x in raw]
    new = [h for h in here if h not in seal["lines"]]
    gone = len([h for h in seal["lines"] if h not in here]) - len(new)  # removed, not merely changed
    if gone > 0:
        err("SEAL", "-", "%d sealed line(s) were removed outside the tool" % gone)
    elif here != seal["lines"] and not new:
        err("SEAL", "-", "the lines are repeated or in another order than the tool wrote them")
    items, old = [], book.archived()
    seen = {d["id"] for d in old}
    for n, ln in enumerate(raw):
        try:
            d = book.parse(ln)
        except ValueError as e:
            err("FORMAT", "-", "item %d does not parse: %s" % (n + 1, e))
            continue
        if here[n] not in seal["lines"]:
            err("SEAL", d["id"], "the line was changed or added outside the tool")
        if d["id"] in seen:
            err("FORMAT", d["id"], "duplicate id")
        seen.add(d["id"])
        items.append(d)
    for name in moved:
        err("SEAL", "-", "archive file %s differs from the seal" % name)
    for f in book.archive_files():
        bad = book.archive_lines(f)[1]
        if bad:
            err("FORMAT", "-", "archive file %s has %d line(s) that do not parse" % (f.name, bad))
    out += list(line_errors(book, items, old)) + list(line_warnings(book, items))
    out += [("WARN", "GAP", i, "missing from the sequence: the line was removed outside the tool") for i in book.missing_ids(items + old)]
    broken, spool, marks = inbox.damaged(book.cfg), inbox.waiting(book.cfg), inbox.marks(book.cfg)
    if broken:
        out.append(("WARN", "INBOX", "-", "%d line(s) of the inbox do not parse" % broken))
    if spool:
        out.append(("WARN", "INBOX", "-", "%d message(s) wait in the spool; the next `inbox add` numbers the readable ones" % len(spool)))
    left = [str(r["n"]) for r in inbox.rows(book.cfg) if not marks.get(r["n"])]
    if left:
        out.append(("WARN", "UNTRIAGED", "-", "%d message(s) of the user are not logged: %s" % (len(left), ", ".join(left[:20]))))
    for o in out:
        print(" | ".join(o))
    e = sum(o[0] == "ERROR" for o in out)
    print("check: %d errors, %d warnings" % (e, len(out) - e))
    return 1 if e else 0


# ---------------------------------------------------------------- the seal and the archive
def cmd_reseal(book, a):
    """Accept the files as they are after a deliberate repair. What is accepted is logged. Never accepted: a user decision that
    is not exactly as the tool wrote it, whatever was changed, and a line that claims the user's words with no proof."""
    reason, who = value(a.reason, "--reason"), me(book, a, False) or "-"
    if len(reason) < 8:
        raise Refuse("--reason must say why (at least 8 characters)")
    with book.lock():
        (head, raw), seal = book.read(), book.seal()
        items = [book.parse(x) for x in raw]
        if head[:1] != [store.HEAD1]:
            raise Refuse("line 1 must say: %s. Put it back first." % store.HEAD1)
        changed, old = book.archive_changed(), []
        suspects = [d for x, d in zip(raw, items) if store.sha(x) not in seal["lines"]]
        for f in book.archive_files():
            got, bad = book.archive_lines(f)
            if bad or book.archive_hashes()[f.name] == store.UNREADABLE:
                raise Refuse("archive file %s cannot be read, or has lines that do not parse: put it right first" % f.name)
            old += got
            suspects += got if f.name in changed else []
        moved = {fmt(d) for d in old}  # the same line in both places: an `archive` run that was cut; the next one finishes it
        ids = [d["id"] for d in old] + [d["id"] for d in items if fmt(d) not in moved]
        twice = sorted({i for i in ids if ids.count(i) > 1})
        if twice:
            raise Refuse("the same id is there twice: %s. Fix it first." % ", ".join(twice))
        known, there = seal["decisions"], {d["id"]: store.sha(fmt(d)) for d in old + items if d["kind"] == "decision"}
        touched = sorted(i for i in set(known) | set(there) if known.get(i) != there.get(i))
        if touched:
            raise Refuse("%s: a user decision is changed, missing or not written by this tool, and `reseal` never accepts that. Nothing was "
                         "resealed. Put the line back as it was (git, a backup, or the end of its last entry in %s). If the decision "
                         "itself is wrong, then supersede it and ask the user again." % (", ".join(touched), book.log))
        forged = sorted({d["id"] for d in suspects if claims_user(d) and unproven(book.cfg, d)})
        if forged:
            raise Refuse("%s: it says the user decided, with no proof (inbox= and quote= that match a message of the user). "
                         "Nothing was resealed. Put the line back, then record the decision with `decide`." % ", ".join(forged))
        here = [store.sha(x) for x in raw]
        log = ["accepted line: " + x for x, h in zip(raw, here) if h not in seal["lines"]]
        gone = len([h for h in seal["lines"] if h not in here]) - len(log)
        if gone > 0:
            log.append("accepted the loss of %d line(s); ids missing now: %s" % (gone, ", ".join(book.missing_ids(items + old)) or "none"))
        if not log and here != seal["lines"]:
            log.append("accepted another order of the lines")
        if store.sha("\n".join(head)) != seal["head"]:
            log.append("accepted comment lines: " + " / ".join(head)[:600])
        log += ["accepted archive file %s as it is now" % n for n in changed]
        if not log:
            print("reseal: nothing to do, everything matches the seal")
            return
        book.save(head, items, [("RESEAL (%s)" % reason, x) for x in log], who, book.archive_hashes())
    print("reseal: accepted and logged:\n  " + "\n  ".join(log))


def cmd_archive(book, a):
    """Move finished lines (done, dropped, superseded) closed more than archive_days ago to <archive>/YYYY-MM.md (the month
    the line was added). A decided line is in force, however old: it stays, so that it can be replaced."""
    who = me(book, a, False) or "-"
    with book.lock():
        head, items = book.load_sealed()
        already = {d["id"] for d in book.trusted_archive()}
        limit = (store.now() - timedelta(days=book.cfg.archive_days)).strftime(DAY_FMT)
        moved = [d for d in items if d["status"] in ("done", "superseded", "parked")
                 and d["keys"].get("closed") and d["keys"]["closed"] < limit]  # a parked idea has no closed=, a dropped ask has
        if moved:
            book.cfg.archive.mkdir(parents=True, exist_ok=True)
            files = {}
            for d in moved:
                if d["id"] not in already:  # else an earlier run was cut after it wrote the archive
                    files.setdefault(d["date"][:7] + ".md", []).append(fmt(d))
            for name, lines in sorted(files.items()):
                f = book.cfg.archive / name
                was = f.read_bytes() if f.exists() else ("# ledger archive %s (format %d; written by wrightcrew.ledger)\n"
                                                         % (name[:-3], store.FORMAT)).encode("utf-8")
                end = "\r\n" if b"\r\n" in was else "\n"
                was += b"" if was.endswith(b"\n") else end.encode()
                store.replace_file(f, was + "".join(x + end for x in lines).encode("utf-8"))
            out = {d["id"] for d in moved}
            book.save(head, [d for d in items if d["id"] not in out], [(fmt(d), None) for d in moved], who, book.archive_hashes())
    print("archive: moved %d, kept %d" % (len(moved), len(items) - len(moved)))


# ---------------------------------------------------------------- the command line
def parser():
    ap = argparse.ArgumentParser(prog="python -m wrightcrew.ledger.cli", description=__doc__.split("\n")[0])
    ap.add_argument("--config", required=True)
    sp = ap.add_subparsers(dest="cmd", metavar="command")

    def sub(name, help_, *opts):
        p = sp.add_parser(name, help=help_)
        for o in opts:
            p.add_argument(o, **({"required": True} if o.startswith("--") else {}))
        p.add_argument("--role", help="who you are (default: WRIGHTCREW_ROLE)")
        return p
    sub("init", "create an empty ledger and bind it to its home")
    p = sub("add", "add one line; the tool picks the id and the time", "kind", "--text")
    p.add_argument("--owner", help="who holds it (a decision: always the user)")
    for k in ADD_KEYS:
        p.add_argument("--" + k)
    p = sub("decide", "settle an open decision: by the user with proof, or by default after its due date", "id", "--text")
    p.add_argument("--by", required=True, choices=["user", "default"])
    p.add_argument("--answer", choices=["yes", "no"])
    p.add_argument("--inbox", type=int, help="the number of the user's message")
    p.add_argument("--quote", help="at least %d words copied from that message" % inbox.QUOTE_WORDS)
    sub("proof", "exit 0 only if this line is the user's yes, checked now", "id")
    sub("close", "open -> done; the evidence must exist", "id", "--ev")
    sub("supersede", "mark a line as replaced by another", "id", "--by")
    sub("take", "holder: I have this hand-off", "id")
    sub("back", "holder: I cannot do it; give it back with the reason", "id", "--text")
    sub("drop", "giver: cancel a hand-off; the reason is logged", "id", "--text")
    sub("handed", "giver: what you handed out and is still open, worst first")
    box = sub("inbox", "the user's own messages").add_subparsers(dest="what", required=True, metavar="add|list|show")
    p = box.add_parser("add", help="save one message of the user; - reads it from stdin")
    p.add_argument("text")
    p.add_argument("--session", default="-")
    box.add_parser("list", help="one line per message").add_argument("--new", action="store_true", help="only the ones not triaged")
    box.add_parser("show", help="one message in full").add_argument("n", type=int)
    p = sub("triage", "say where message N was logged")
    p.add_argument("n", type=int)
    p.add_argument("target", help="a ledger id, or none")
    sub("show", "one line, what replaced it and what hangs under it", "id")
    sub("open", "open lines and their warnings").add_argument("--max-bytes", type=int, default=4000)
    sub("check", "check everything; exit 1 on an ERROR")
    sub("reseal", "accept the files as they are after a deliberate repair (logged)", "--reason")
    sub("archive", "move old closed lines to the archive folder")
    return ap


def main(argv=None):
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = parser()
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    try:
        book = Book(Config(a.config))
        if a.cmd == "inbox":
            book.verify_home()  # the user's words are saved even while the ledger file is away (another branch)
        elif a.cmd != "init":
            book.verify()
        return globals()["cmd_" + a.cmd](book, a) or 0
    except BadConfig as e:
        print("ledger: %s" % e, file=sys.stderr)
        return 2
    except Refuse as e:
        print("REFUSED: %s" % e, file=sys.stderr)
    except UnicodeDecodeError as e:
        print("REFUSED: the ledger is not UTF-8 text (byte %d). Nothing was written. Put the file back (git or a backup)."
              % e.start, file=sys.stderr)
    except ValueError as e:
        print("REFUSED: the ledger does not parse (%s). Run `check`." % e, file=sys.stderr)
    except OSError as e:
        print("REFUSED: a file could not be read or written (%s). Run the command again, or `check`." % e, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
