"""The record of docs/retrieval.md section 4, and its checks. Standard library only.

One record is one stored fact with a pointer to its proof. Records are built by the readers from the files that own
the facts; nobody types a record.

  id       the natural key of the home file
  kind     one of KINDS, or a kind the config adds
  time     "YYYY-MM-DD HH:MM", "YYYY-MM-DD" or "" when the home gives none
  text     at most TEXT_MAX characters, one line
  src      where the proof is: path:line, a session id and time, or a commit. Empty = NOSRC
  privacy  public | session (usable in a session, never in a card or a worker's prompt) | private
  status   live | superseded (then `by` names the replacement)
  home     the file that owns the fact
"""
import os, re

KINDS = ("ruling", "ask", "decision", "park", "statement", "lesson", "case", "canon", "role")
PRIVACY = ("public", "session", "private")
STATUS = ("live", "superseded")
FIELDS = ("id", "kind", "time", "text", "src", "privacy", "status", "home", "by")
TEXT_MAX = 600
CODES = ("FORMAT", "NOSRC", "DEAD-SRC", "DUP", "NOBY", "BADKIND", "BADPRIVACY", "BADSTATUS", "PRIV-REF")


def one_line(s):
    return re.sub(r"\s+", " ", str(s if s is not None else "")).strip()


def make(id, kind, time, text, src, privacy, status, home, by=""):
    """Build a record. Never raises: a bad value is kept and reported by problems()."""
    return {"id": one_line(id), "kind": one_line(kind), "time": one_line(time), "text": one_line(text)[:TEXT_MAX],
            "src": one_line(src), "privacy": one_line(privacy), "status": one_line(status), "home": one_line(home),
            "by": one_line(by)}


def problems(rec, kinds=KINDS):
    """Codes for what is wrong with one record on its own; [] when it is sound."""
    if not isinstance(rec, dict) or any(not isinstance(rec.get(k), str) for k in FIELDS):
        return ["FORMAT"]
    out = []
    if not rec["id"] or not rec["text"] or len(rec["text"]) > TEXT_MAX or "\n" in rec["text"]:
        out.append("FORMAT")
    if not rec["src"]:
        out.append("NOSRC")
    if rec["kind"] not in kinds:
        out.append("BADKIND")
    if rec["privacy"] not in PRIVACY:
        out.append("BADPRIVACY")
    if rec["status"] not in STATUS:
        out.append("BADSTATUS")
    elif rec["status"] == "superseded" and not rec["by"]:
        out.append("NOBY")
    return out


SRC_LINE = re.compile(r"^(.+?):(\d+)$")
SESSION_SRC = re.compile(r"^[^\s/\\@]+@\d{4}-\d{2}-\d{2}")  # <session>@<date> HH:MM, never a path


def src_path(src, root):
    """The file a `path:line` src points at, or "" for other forms: a session source (`<session>@<date> HH:MM`,
    SESSION_SRC) is never a path, whatever follows its last ':'. dead_src opens only this path."""
    if not isinstance(src, str) or SESSION_SRC.match(src):
        return ""
    m = SRC_LINE.match(src)
    if not m or re.match(r"^[A-Za-z]$", m.group(1)):
        return ""
    return m.group(1) if os.path.isabs(m.group(1)) else os.path.join(root, *m.group(1).split("/"))


def dead_src(src, root):
    """True when src is `path:line` and the file is absent or shorter than that line. Other forms are not checked."""
    p = src_path(src, root)
    if not p:
        return False
    m = SRC_LINE.match(src)
    if not os.path.isfile(p):
        return True
    try:
        with open(p, "rb") as fh:
            n = fh.read().count(b"\n") + 1
    except OSError:
        return True
    return int(m.group(2)) > n or int(m.group(2)) < 1


def check_all(recs, root, kinds=KINDS):
    """{code: [ids]} over the whole set: per-record codes, DEAD-SRC, DUP (two live records, one id), PRIV-REF."""
    codes = {c: [] for c in CODES}
    live = {}
    for r in recs:
        rid = r.get("id", "?") if isinstance(r, dict) else "?"
        ps = problems(r, kinds)
        for c in ps:
            codes[c].append(rid)
        if "FORMAT" in ps:
            continue
        if dead_src(r["src"], root):
            codes["DEAD-SRC"].append(rid)
        if r["status"] == "live":
            live.setdefault(rid.lower(), []).append(rid)
    codes["DUP"] = sorted(v[0] for v in live.values() if len(v) > 1)
    codes["PRIV-REF"] = priv_refs(recs)
    return codes


def priv_refs(recs):
    """Public records whose text or `by` cites the id of a private or session record, as `<public id> text@<char>`
    or `<public id> by`. The private id itself is never part of the result."""
    good = [r for r in recs if isinstance(r, dict) and r.get("id")]
    public = {r["id"].lower() for r in good if r.get("privacy") == "public"}
    hidden = sorted({r["id"] for r in good if r["id"].lower() not in public}, key=len, reverse=True)
    if not hidden:
        return []
    pat = re.compile(r"(?<![A-Za-z0-9])(?:%s)(?![A-Za-z0-9])" % "|".join(re.escape(h) for h in hidden), re.I)
    out = []
    for r in good:
        if r.get("privacy") != "public":
            continue
        m = pat.search(str(r.get("text", "")))
        if m:
            out.append("%s text@%d" % (r["id"], m.start()))
        if pat.fullmatch(str(r.get("by", ""))):
            out.append("%s by" % r["id"])
    return out
