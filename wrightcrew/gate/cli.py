"""The memory gate: no note is added, removed or given search phrases without the user's yes for exactly that change.

  python -m wrightcrew.gate.cli --config PATH propose add --name SLUG --kind statement|lesson --text "..." --src "..." [--private] [--pin]
  ... propose aka --id RECORD-ID --aka "phrase, phrase"
  ... propose remove --id note:SLUG
  ... list                                every candidate and its state
  ... drop C-ID                           take back a candidate that is in no batch yet
  ... summary                             freeze the pending candidates into a batch and print them for the user
  ... summary --batch B-ID [--except C-ID,C-ID]     print it again, or print the commands for "yes except these"
  ... reject --batch B-ID                 the user's no: close the batch; what is not written yet never is
  ... apply --batch B-ID --decision V-ID [--except C-ID,C-ID]
  ... rebind                              after you moved the gate's home, the notes or the ledger's home

`apply` writes only when the ledger holds the user's yes whose text names this batch and the digest of exactly the candidates
being written, each time it runs, also when it finishes a batch that was cut short. One path for a batch: waiting -> rejected,
or waiting -> started -> finished, or started -> the rest rejected. The start is logged before the first change; no other batch
starts before a started one is finished or rejected.
Exit codes: 0 done, or nothing to do; 1 refused, stopped half way, or a change failed for good; 2 usage or a refused config.
Standard library only; no network. docs/gate.md has the rules and what this does not protect against.
"""
import argparse, errno, os, re, shutil, sys

from wrightcrew.ledger.cli import user_said_yes
from wrightcrew.ledger.config import BadConfig, Refuse
from wrightcrew.ledger.store import replace_file
from wrightcrew.recall import readers
from wrightcrew.recall.cli import AKA_MAX, read_aka

from . import store
from .config import Config
from .store import CID, PAIR, Store, batch_id, clean, digest, phrases, problem, read_text, stamp, target

PRIVATE_PIN = "(private: read the note, never copy it into a repo)"
PIN_MAX, EXCEPT_MAX = 80, 20000
DECISION = re.compile(r"[A-Z][A-Z0-9]{0,19}-[0-9]{4,12}")
LINK = re.compile(r"\]\(\s*(?:\./)?([^)\s]+)\s*\)")
WHY = {"EXISTS": "a note of that name is there and is not this candidate's; it is never overwritten",
       "GONE": "the note is not there", "NOADD": "the note it belongs to was not added by this batch",
       "FULL": "the id would have more than %d phrases" % AKA_MAX}


class Stopped(Exception):
    """An apply that began and could not go on. What it was doing may be half done; the same command finishes it."""


def me(s, *words):
    return " ".join(('python -m wrightcrew.gate.cli --config "%s"' % s.cfg.file,) + words)


def apply_command(s, bid, decision, exc):
    return me(s, "apply --batch", bid, "--decision", decision, *(["--except " + exc] if exc else []))


def show(c):
    if c["op"] == "add":
        return "%s | add | %s | %snote:%s%s | src %s | %s" % (
            c["cid"], c["kind"], "[PRIVATE] " if c["private"] else "", c["name"], " | pinned" if c["pin"] else "", c["src"], c["text"])
    if c["op"] == "aka":
        return "%s | also called | %s | %s" % (c["cid"], c["id"], c["aka"])
    return "%s | REMOVE | %s (moved to the removed folder, not deleted)" % (c["cid"], c["id"])


def except_list(mine, text):
    if len(text or "") > EXCEPT_MAX:
        raise Refuse("--except is %d characters; the limit is %d" % (len(text), EXCEPT_MAX))
    ids = [x.strip(" ") for x in (text or "").split(",") if x.strip(" ")]
    bad = [x for x in ids if not CID.fullmatch(x) or x not in [c["cid"] for c in mine]]
    if bad:
        raise Refuse("--except names something that is not a candidate of this batch: %s" % ", ".join(ascii(x)[:40] for x in bad[:5]))
    return set(ids)


# ---------------------------------------------------------------- the files a change touches
def files_named(s, name):
    """The notes with this name, whatever the case: on some systems A.md and a.md are one file, and ids ignore case."""
    return [f for f in s.notes.iterdir() if f.name.lower() == name + ".md"] if s.notes.is_dir() else []


def stored_phrases(s, rid):
    got = read_aka(str(s.aka)) if s.aka.exists() else None
    return [p.casefold() for p, _ in (got[0].get(rid.lower(), []) if got else [])]


def put_text(path, lines, eol):
    replace_file(path, eol.join(lines).encode("utf-8"))


def edit_index(s, name, line=None):
    """Leave `line`, or none, as the only line whose first link is this note. It takes the place of the first old one; without
    one it goes to the end. Doing it again changes nothing."""
    text, eol = read_text(s.index, "the index")
    lines, f = text.split("\n"), name + ".md"
    named = [x for x in lines if LINK.search(x) and LINK.search(x).group(1).lower() == f]
    if line and not named:
        while lines and not lines[-1].strip():
            lines.pop()
        put_text(s.index, lines + [line, ""], eol)
    elif named != ([line] if line else []):
        at = lines.index(named[0])
        put_text(s.index, lines[:at] + ([line] if line else []) + [x for x in lines[at:] if x not in named], eol)


def move(src, dst):
    """Move a file, also to another drive: there it is copied whole under its final name before the first one goes."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(str(src), str(dst))
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        part = dst.with_name(dst.name + ".tmp")
        shutil.copy2(str(src), str(part))
        os.replace(str(part), str(dst))
        src.unlink()


def same_bytes(a, b):
    return a.read_bytes() == b.read_bytes()


def note_text(c):
    """In the form of the look-up's `notes` reader. `approved` tells a later run that this note is its own."""
    head = ["name: " + c["name"], "type: " + c["kind"]] + (["private: true"] if c["private"] else [])
    return "\n".join(["---"] + head + ["time: " + stamp(), "src: " + c["src"], "approved: %s %s" % (c["batch"], c["cid"]), "---", "", c["text"], ""])


def own_note(s, c):
    """Is the note with this name the one that this candidate wrote?"""
    there = files_named(s, c["name"])
    fm = readers.front_matter(readers.lines_of(str(there[0])) or []) if there else None
    return bool(fm) and fm[0].get("approved") == "%s %s" % (c["batch"], c["cid"])


def moved_note(s, c):
    return sorted((s.home / "removed").glob("*/%s.%s.md" % (c["cid"], c["name"])))


def begun(s, c):
    """Is something of a change on disk that has no line in the log? A run was cut there."""
    if c["op"] == "aka":
        return {p.casefold() for p in phrases(c["aka"])} <= set(stored_phrases(s, c["id"]))
    return own_note(s, c) if c["op"] == "add" else bool(moved_note(s, c))


def change(s, c):
    """Make one approved change so that making it again changes nothing. Returns "applied" or the rule that stops it for good."""
    if c["op"] == "add":
        p = s.notes / (c["name"] + ".md")
        if not files_named(s, c["name"]):
            replace_file(p, note_text(c).encode("utf-8"))
        elif not own_note(s, c):
            return "EXISTS"
        short = PRIVATE_PIN if c["private"] else c["text"] if len(c["text"]) <= PIN_MAX else c["text"][:PIN_MAX - 3] + "..."
        # the note is new, so an index line that names it already is stale: it goes, pin or no pin
        edit_index(s, c["name"], "- [%s](%s): %s" % (c["name"], p.name, short) if c["pin"] else None)
        return "applied"
    if c["op"] == "aka":
        have = stored_phrases(s, c["id"])
        new = [p for p in phrases(c["aka"]) if p.casefold() not in have]
        if not new:
            return "applied"
        if c["id"].lower().startswith("note:") and not files_named(s, c["id"].lower()[5:]):
            return "GONE"
        if len(have) + len(new) > AKA_MAX:
            return "FULL"
        text, eol = read_text(s.aka, "the phrase file")
        put_text(s.aka, text.rstrip("\n").split("\n") * bool(text.strip()) + ["%s\t%s" % (c["id"], ", ".join(new)), ""], eol)
        return "applied"
    p = s.notes / (c["name"] + ".md")
    kept = moved_note(s, c)
    if not kept:
        if not p.is_file():
            return "GONE"
        kept = [s.home / "removed" / stamp()[:10] / ("%s.%s.md" % (c["cid"], c["name"]))]
        move(p, kept[0])
    elif p.is_file():
        if not same_bytes(p, kept[0]):
            return "applied"  # moved by a run that was cut short; a NEWER note of that name stands there now: not ours
        p.unlink()  # copied to another drive by a run that was cut short: the copy is whole
    edit_index(s, c["name"])
    text, eol = read_text(s.aka, "the phrase file")
    gone = [x for x in text.split("\n") if x.partition("\t")[0].strip().lower() == c["id"]]
    if gone:  # phrases of a note that is not there would fail the look-up's check; they are kept beside the note
        put_text(kept[0].with_name("%s.%s.aka.tsv" % (c["cid"], c["name"])), gone + [""], eol)
        put_text(s.aka, [x for x in text.split("\n") if x not in gone], eol)
    return "applied"


# ---------------------------------------------------------------- commands
def touched(c):
    """The id a candidate changes, as the look-up compares ids."""
    return "note:" + c["name"] if c["name"] else c["id"].lower()


def cmd_propose(s, a):
    rows = s.load()
    c = dict({k: clean(getattr(a, k, None), k) for k in store.LIMITS}, cid=store.new_cid(), op=a.op, state="pending", batch="",
             time=stamp(), private=bool(getattr(a, "private", False)), pin=bool(getattr(a, "pin", False)))
    if a.op == "remove" and c["id"].startswith("note:"):
        c["name"] = c["id"][5:]
    if a.op == "aka":
        c["aka"] = ", ".join(phrases(c["aka"]))
    why = problem(c, s.cfg.index)
    if why:
        raise Refuse(why)
    rid = touched(c)
    waiting = s.sound([r for r in rows if r.get("state") in ("pending", "batched")])
    same = [r for r in waiting if touched(r) == rid]
    un = s.unfinished(rows)
    if un and any(r["batch"] == un[0] and touched(r) == rid for r in rows):
        raise Refuse("batch %s changes this note or id, was started and is not finished: what is on disk for it may be half done. %s"
                     % (un[0], ways(s, *un)))
    if a.op != "aka" and any(r["op"] == a.op for r in same):
        raise Refuse("the same change of %s is already waiting (see `list`)" % rid)
    if a.op == "add" and files_named(s, c["name"]):
        raise Refuse("a note with this name exists: propose its removal first, or pick another name")
    if a.op == "remove" and not (s.notes / (c["name"] + ".md")).is_file():
        raise Refuse("no such note: %s.md is not in the notes folder" % c["name"])
    if a.op == "aka":
        if rid.startswith("note:") and not files_named(s, rid[5:]) and not any(r["op"] == "add" for r in same):
            raise Refuse("no such note: %s" % c["id"])
        have = stored_phrases(s, rid) + [p.casefold() for r in same for p in phrases(r["aka"])]
        new = [p.casefold() for p in phrases(c["aka"])]
        if set(new) & set(have):
            raise Refuse("this id already has, or waits for, the phrase: %s" % ", ".join(sorted(set(new) & set(have))))
        if len(have) + len(new) > AKA_MAX:
            raise Refuse("an id takes at most %d phrases; %s has or waits for %d" % (AKA_MAX, c["id"], len(have)))
    s.save(rows + [c])
    print("%s proposed (%s). Nothing is written to memory until the user approves a batch: %s" % (c["cid"], a.op, me(s, "summary")))


def cmd_list(s, a):
    rows = s.load()
    for c in rows:
        print(" | ".join(" ".join(str(x).split())[:90] for x in (
            c.get("cid"), c.get("state"), c.get("batch") or "-", c.get("op"), c.get("name") or c.get("id"))))
    print("%d candidate(s)" % len(rows))


def cmd_drop(s, a):
    if not CID.fullmatch(a.cid):
        raise Refuse("a candidate id is C- and 12 digits, as `list` prints it")
    rows = s.load()
    hit = [c for c in rows if c.get("cid") == a.cid]
    if len(hit) != 1:
        raise Refuse("there are %d candidates with the id %s" % (len(hit), a.cid))
    if hit[0].get("state") != "pending":
        raise Refuse("only a pending candidate can be dropped; %s is %s" % (a.cid, str(hit[0].get("state"))[:30]))
    hit[0]["state"] = "rejected"
    s.save(rows)
    print("%s dropped" % a.cid)


def ways(s, bid, st):
    """The two ways out of a batch that was started and is not finished."""
    return ("Finish it first, if its yes still holds: %s . Or reject what is not written yet: %s"
            % (apply_command(s, bid, st["decision"], st["exc"]), me(s, "reject --batch", bid)))


def so_far(s, bid, mine, st):
    """What the log says about each approved candidate, in one sentence."""
    got = [(c["cid"], s.result(bid, st["decision"], c["cid"])) for c in mine if c["cid"] not in st["exc"].split(",")]
    parts = [(what, [i for i, g in got if test(g)]) for what, test in (
        ("applied", lambda g: g == "applied"), ("failed for good", lambda g: g.startswith("failed:")),
        ("partly written", lambda g: g == "partly"), ("rejected, not applied", lambda g: g == "rejected"),
        ("not applied, or cut short before its log line", lambda g: not g))]
    return "The log says: " + "; ".join("%s: %s" % (what, ", ".join(ids)) for what, ids in parts if ids)


def cmd_reject(s, a):
    """The user's no. After a start it stops what is not written yet."""
    rows = s.load()
    mine = s.batch(rows, a.batch)
    st = s.started(a.batch)
    if st and "" not in s.progress(a.batch, mine, st) and not any(s.refused(a.batch, c) for c in mine if c["cid"] not in st["exc"].split(",")):
        raise Refuse("batch %s is finished: there is nothing to reject. %s. To undo a change, propose the opposite change."
                     % (a.batch, so_far(s, a.batch, mine, st)))
    n = refuse_all(s, a.batch, mine, st, "reject")
    s.save(rows)
    if not n:
        print("nothing to do: batch %s was rejected before" % a.batch)
    elif not st:
        print("batch %s: %d candidate(s) rejected. Nothing of it was written to memory. A no is final; to ask again, propose again." % (a.batch, n))
    else:
        print("batch %s: the rest is rejected, after it was started. %s. To undo a change, propose the opposite change." % (a.batch, so_far(s, a.batch, mine, st)))


def cmd_rebind(s, a):
    old = s.rebind()
    for k, was, now in old:
        print("%s: %s -> %s" % (k, was, now))
    print("bound to the new place" if old else "nothing to do: every folder is where the binding says")


def refuse_all(s, bid, cands, st, via):
    """Record a no for what has no result yet: the log line first, then the state (the caller saves the queue)."""
    n = 0
    for c in cands:
        got = s.result(bid, st["decision"] if st else "", c["cid"])
        if not got:
            got = "partly" if st and c["cid"] not in st["exc"].split(",") and begun(s, c) else "rejected"
            s.log(bid, via, c["cid"], c["op"], target(c), got)
            n += 1
        c["state"] = "rejected" if got == "partly" else got
    return n


def reprint_started(s, bid, mine, st):
    open_ = "" in s.progress(bid, mine, st)
    print("batch %s was started under %s and is %s. This is a reprint, not a question." % (bid, st["decision"], "NOT FINISHED" if open_ else "FINISHED"))
    words = {"applied": "applied", "rejected": "REJECTED, not applied", "partly": "REJECTED, PARTLY WRITTEN", "": "NOT LOGGED YET (may be half done)"}
    for c in mine:
        got = s.result(bid, st["decision"], c["cid"])
        print("%s: %s" % ("REJECTED (excepted)" if c["cid"] in st["exc"].split(",") else words.get(got) or "FAILED FOR GOOD (%s)" % got[7:], show(c)))
    if open_:
        print("Nothing else can be applied before. " + ways(s, bid, st))


def cmd_summary(s, a):
    rows, no = s.load(), set()
    if a.batch is not None:
        bid, mine = a.batch, s.batch(rows, a.batch)
        st = s.started(bid)
        if st:
            return reprint_started(s, bid, mine, st)
        no = {c["cid"] for c in mine if s.refused(bid, c)}
        if len(no) == len(mine):
            print("batch %s was rejected. To ask again, propose again." % bid)
            for c in mine:
                print("REJECTED: " + show(c))
            return None  # nothing waits for an answer, so no commands are printed
    elif a.exc:
        raise Refuse("--except needs --batch: show the user the whole batch first")
    else:
        mine = s.sound([c for c in rows if c.get("state") == "pending"])
        if not mine:
            print("nothing pending")
            return None
        if len({c["cid"] for c in mine}) != len(mine):
            raise Refuse("two candidates have the same id. Repair the queue by hand (%s); nothing was written." % s.queue)
        bid = batch_id(mine)
        for c in mine:
            c["state"], c["batch"] = "batched", bid
        s.save(rows)
    skip = except_list(mine, a.exc) | no
    yes = [c for c in mine if c["cid"] not in skip]
    if not yes:
        raise Refuse("every candidate is excepted: that is a no. Run: %s" % me(s, "reject --batch", bid))
    led = 'python -m wrightcrew.ledger.cli --config "%s" ' % s.cfg.ledger.file
    print("1) BEFORE you ask the user, write the question into the ledger. An answer that is older than its question proves nothing:")
    print('   %sadd decision --text "Memory batch %s/%s: %d change(s), list shown to the user" --default "no change" --veto "no"' % (led, bid, digest(yes), len(yes)))
    print("2) Show the user this list (never paste it into a repo file):\n")
    print("MEMORY CHANGES FOR APPROVAL: batch %s, %d candidate(s)%s" % (bid, len(mine), ", %d excepted" % len(skip) if skip else ""))
    for c in mine:
        print(("EXCEPTED, will not be written: " if c["cid"] in skip else "") + show(c))
    print("")
    print("The user answers: yes | yes except <C-ids> | no.")
    print("On a no:  " + me(s, "reject --batch", bid))
    print("On \"yes except\":  " + me(s, "summary --batch", bid, "--except", "".join(x + "," for x in sorted(skip)) + "<C-ids>")
          + "  (a new question with its own digest: start at 1 again)")
    print("On a yes to %s:" % ("these %d of %d" % (len(yes), len(mine)) if skip else "all %d" % len(mine)))
    print('3) %sdecide <V-ID> --by user --answer yes --inbox <N> --quote "<3 or more words of message N>" --text "<what was approved>"' % led)
    print("4) " + apply_command(s, bid, "<V-ID>", ",".join(sorted(skip))))
    print("A no after step 4 has started stops only what is not written yet.")


def check_yes(s, decision, bid, dig):
    """The ledger's own proof, and then: this yes names exactly these changes."""
    if not DECISION.fullmatch(decision):
        raise Refuse("--decision must be the id of a decision in the ledger, like V-0001")
    d = user_said_yes(str(s.cfg.ledger.file), decision)
    pairs = PAIR.findall(d["text"])
    if len(pairs) != 1:
        raise Refuse("%s must name exactly one batch and digest, as `summary` prints them (it names %d)" % (decision, len(pairs)))
    if pairs[0] != (bid, dig):
        raise Refuse("%s is a yes to %s/%s, not to what would be written now (%s/%s): another batch, other exceptions, or a candidate "
                     "that was changed after the yes" % ((decision,) + pairs[0] + (bid, dig)))


def cmd_apply(s, a):
    rows = s.load()
    mine = s.batch(rows, a.batch)
    skip = except_list(mine, a.exc)
    yes, exc = [c for c in mine if c["cid"] not in skip], ",".join(sorted(skip))
    if not yes:
        raise Refuse("every candidate is excepted: nothing to apply")
    dig, st = digest(yes), s.started(a.batch)
    if st and (st["decision"], st["digest"], st["exc"]) != (a.decision, dig, exc):
        if "" not in s.progress(a.batch, mine, st):
            raise Refuse("batch %s is finished under %s. %s. Nothing was written by this run. To change memory again, propose again."
                         % (a.batch, st["decision"], so_far(s, a.batch, mine, st)))
        raise Refuse("batch %s was started by another command, or a candidate was changed since. It can only be finished as it was started. "
                     "%s . Nothing was written by this run." % (a.batch, ways(s, a.batch, st)))
    try:  # the same proof each time, whatever the log says: a line in the log is not a yes
        check_yes(s, a.decision, a.batch, dig)
        no = [c["cid"] for c in yes if s.refused(a.batch, c)]
        if no:
            raise Refuse("%d candidate(s) of this batch were rejected (%s). A no is final; propose them again to ask again" % (len(no), ", ".join(no[:5])))
    except Refuse as e:
        more = ". %s. %s" % (so_far(s, a.batch, mine, st), ways(s, a.batch, st) if "" in s.progress(a.batch, mine, st) else "The batch is closed") if st else ""
        raise Refuse("%s. Nothing was written by this run%s" % (str(e).rstrip("."), more))
    read_text(s.index, "the index")  # a file this run could not write back stops it here, before the start
    read_text(s.aka, "the phrase file")
    if not st:
        other = s.unfinished(rows, but=a.batch)
        if other:
            raise Refuse("batch %s was started and is not finished. One batch at a time. %s . Nothing was written by this run."
                         % (other[0], ways(s, *other)))
        s.log(a.batch, a.decision, "-", "start", "%s:%s" % (dig, exc or "-"), "started")
    try:
        return carry_out(s, a, rows, yes, [c for c in mine if c["cid"] in skip])
    except (OSError, ValueError, Refuse) as e:
        raise Stopped("%s. Batch %s is started and not finished; the change that was being made may be half done. Put the cause right and "
                      "run the same command again: while the yes holds, it finishes exactly this batch and writes nothing twice: %s"
                      % (e, a.batch, apply_command(s, a.batch, a.decision, exc)))


def carry_out(s, a, rows, yes, skipped):
    refuse_all(s, a.batch, skipped, s.started(a.batch), a.decision)
    s.save(rows)
    fresh = bad = 0
    # A note is added before its phrases. When this batch did not add it, a note of that name is somebody else's: no phrases.
    yes = sorted(yes, key=lambda c: c["op"] != "add")
    added = {touched(c): c for c in yes + skipped if c["op"] == "add"}
    for c in yes:
        got, note = s.result(a.batch, a.decision, c["cid"]), " (logged earlier; not touched)"
        if not got:
            base = added.get(touched(c)) if c["op"] == "aka" else None
            got, note = "NOADD" if base and base["state"] != "applied" else change(s, c), ""
            if got != "applied":
                got, note = "failed:" + got, " (for good: %s. To ask again, propose again)" % WHY[got]
            s.log(a.batch, a.decision, c["cid"], c["op"], target(c), got)  # before the queue: a crash in between loses nothing
            fresh += 1
            bad += got != "applied"
        c["state"] = got
        s.save(rows)
        print("%s | %s | %s | %s%s" % (c["cid"], c["op"], target(c), got, note))
    for c in skipped:
        print("%s | %s | %s | rejected (the user excepted it)" % (c["cid"], c["op"], target(c)))
    made = sum(c["state"] == "applied" for c in yes)
    print("batch %s is finished: %d of %d approved change(s) made%s%s" % (
        a.batch, made, len(yes), ", %d FAILED FOR GOOD" % (len(yes) - made) if made < len(yes) else "", "" if fresh else "; nothing new"))
    return 1 if bad else 0


# ---------------------------------------------------------------- the command line
def parser():
    ap = argparse.ArgumentParser(prog="python -m wrightcrew.gate.cli", description=__doc__.split("\n")[0], allow_abbrev=False)
    ap.add_argument("--config", required=True)
    sp = ap.add_subparsers(dest="cmd", metavar="command")
    ops = sp.add_parser("propose", help="put one change in the queue").add_subparsers(dest="op", required=True, metavar="add|aka|remove")
    for op, names in (("add", ("name", "kind", "text", "src")), ("aka", ("id", "aka")), ("remove", ("id",))):
        p = ops.add_parser(op, allow_abbrev=False)
        for n in names:
            p.add_argument("--" + n, required=True)
        if op == "add":
            p.add_argument("--private", action="store_true", help="the look-up never gives it to a card or a worker")
            p.add_argument("--pin", action="store_true", help="add a line to the index file")
    sp.add_parser("list", help="every candidate and its state")
    sp.add_parser("drop", help="take back a candidate that is in no batch yet").add_argument("cid")
    p = sp.add_parser("summary", help="freeze the pending candidates into a batch and print them for the user", allow_abbrev=False)
    p.add_argument("--batch")
    p.add_argument("--except", dest="exc")
    sp.add_parser("reject", help="the user's no", allow_abbrev=False).add_argument("--batch", required=True)
    p = sp.add_parser("apply", help="write an approved batch", allow_abbrev=False)
    p.add_argument("--batch", required=True)
    p.add_argument("--decision", required=True, help="the ledger id of the user's yes")
    p.add_argument("--except", dest="exc")
    sp.add_parser("rebind", help="after a folder was moved: write its new path down", allow_abbrev=False)
    return ap


def main(argv=None):
    for f in (sys.stdout, sys.stderr):
        try:
            f.reconfigure(encoding="utf-8", errors="replace")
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
        s = Store(Config(a.config))
        if a.cmd == "rebind":
            if not s.binding.exists():
                raise Refuse("%s is missing: there is no gate home to bind. Nothing was written." % s.binding)
            with s.lock():
                return cmd_rebind(s, a) or 0
        s.verify()  # before the lock file: a refused config leaves nothing behind
        if a.cmd == "list":
            return cmd_list(s, a) or 0
        with s.lock():
            s.verify()  # again: another command may have made the binding meanwhile
            return globals()["cmd_" + a.cmd](s, a) or 0
    except BadConfig as e:
        print("gate: %s" % e, file=sys.stderr)
        return 2
    except Refuse as e:
        print("REFUSED: %s" % e, file=sys.stderr)
    except Stopped as e:
        print("STOPPED: %s" % e, file=sys.stderr)
    except (OSError, ValueError) as e:
        print("REFUSED: a file could not be read or written (%s: %s). No change to memory was made by this run."
              % (e.__class__.__name__, e), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
