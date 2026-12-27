"""Find what a crew already knows: exact lookup, ranked keyword search, record checks and a fixed question set.

  python -m wrightcrew.recall.cli --config PATH get <id> [--public]
  python -m wrightcrew.recall.cli --config PATH find "<3 to 6 words>" ["<phrasing 2>" ...]
                                  [--k 5] [--kind K] [--budget 1500] [--public] [--why] [--no-raw]
  python -m wrightcrew.recall.cli --config PATH check
  python -m wrightcrew.recall.cli --config PATH test

The config (JSON) names the sources and the files around them; paths are relative to the config file's folder:
  {"root": ".",                                   the folder src pointers and source paths are relative to
   "sources": [{"name": "...", "path": "file, folder or glob", "reader": "pipe_lines|headings|notes|table_rows",
                "kind": "...", "privacy": "public|session|private", "id_pattern": "regex", ...}],
   "kinds": ["extra kind", ...], "kind_weights": {"kind": 1.5},          optional
   "terms_file": "a path OUTSIDE root",                                 optional: the private-term list for check
   "questions": "questions.tsv",                                        for test
   "raw": ["glob of raw-words files", ...],                            optional: the labelled last tier of find
   "aka": "aka.tsv"}                                                    optional: stored phrases, a path INSIDE root
Records are generated from the sources on every run; there is no index file to keep in step.

aka (the phrase file, relative to root): `id<TAB>phrase, phrase, phrase`; `#` and blank lines are skipped; later lines
for one id add to earlier ones. A record's phrase words count as its words for matching and scoring; the printed
snippet is always the record's own text. `check` reports AKA-FORMAT, AKA-NOID (no such record), AKA-MANY (over 3
phrases), AKA-LONG (a phrase over 6 words) and AKA-PRIV (a phrase on a private or session record while the phrase file
is one git would publish); the leak scan covers the phrase file.

find: each phrasing is scored on its own and a record keeps its best phrasing. A hit needs 60 % of the phrasing's
distinct words; fewer than all is PARTIAL, and full hits always rank above partial ones. Score = BM25 x kind weight
(x 0.5 if superseded); a newer time only breaks an exact tie. With several phrasings a one-word phrasing is skipped
unless it is an id. With no full hit (and no --public / --no-raw) the raw-words files are searched; each such line is
labelled `RAW, not a record`. With no full hit and fewer than 5 phrasings used (distinct, after one-word skips), one line on stderr (REWORD_LINE) asks for
five short rewordings; stdout and the exit code are the same with or without it.
Output line: [PRIVATE ][PARTIAL ]id | kind | date | src | match N/M | snippet [-> replaced by <id>]
--public drops private and session records when they are loaded; a dropped replacement prints "replaced (not public)".
Exit codes: find 0 a full hit, 3 partial hits or raw lines only, 1 nothing found with most of the words (the closest records are listed as CLOSEST); get 0 found, 1 absent;
check and test 0 pass, 1 fail; 2 usage or a refused config. Standard library only; no network.
"""
import argparse, contextlib, io, json, math, os, re, subprocess, sys, time
from collections import Counter, namedtuple

from . import readers
from .record import KINDS, check_all, src_path

K1, B = 1.2, 0.75
COVERAGE = 0.6
TOKEN = re.compile(r"[a-z0-9][a-z0-9_-]+")
STOP = frozenset("""a about an and are as at be been but by can did do does for from had has have how i if in is it its
me my of on or our say said decide decided so that the their this to was we were what when where which who why will with
you your""".split())
KIND_WEIGHT = {"ruling": 1.5, "canon": 1.5, "statement": 1.25, "lesson": 1.25, "decision": 1.0, "ask": 0.8, "park": 0.8}
PARTIAL_LINE = "partial matches only: treat as not found unless a line clearly answers"
RAW_LINE = "raw words only, no record: treat as not found unless a line clearly answers"
REWORD_MIN = 5
CLOSE_LINE = "nothing found with most of these words; these are the closest records, the right one may be missing"
REWORD_LINE = ("recall: little or nothing found in the records. Before you say it is not recorded, run find again with "
               "five short phrasings, 2 to 3 words each, in other everyday words for the same thing: "
               'find "<2-3 words>" "<2-3 words>" "<2-3 words>" "<2-3 words>" "<2-3 words>"')
AKA_MAX, AKA_WORDS = 3, 6
SHOW_IDS = 20
STEM_MIN = 3
ES_AFTER = ("s", "x", "z", "ch", "sh")


GIT_WAIT = 60  # seconds for one git command


class Refused(Exception):
    pass


class Hit(namedtuple("Hit", "rec score matched m exact bm25 kw aka")):
    @property
    def full(self):
        return self.exact or len(self.matched) >= self.m


# ---------------------------------------------------------------- words
def tokens(s):
    return TOKEN.findall(str(s).lower())


def stem(t):
    """One small fixed rule, first step that applies, each only when 3 letters remain: strip "ing"; strip "ed";
    strip "es" after s, x, z, ch or sh; else strip "s" (never from "ss"). Words with a digit, "_" or "-" stay."""
    if any(c.isdigit() or c in "_-" for c in t):
        return t
    for e in ("ing", "ed"):
        if t.endswith(e) and len(t) - len(e) >= STEM_MIN:
            return t[:-len(e)]
    if t.endswith("es") and len(t) - 2 >= STEM_MIN and t[:-2].endswith(ES_AFTER):
        return t[:-2]
    if t.endswith("s") and not t.endswith("ss") and len(t) - 1 >= STEM_MIN:
        return t[:-1]
    return t


def query_tokens(s):
    """Distinct non-stop words of a phrasing, one per stem, in order."""
    seen, out = set(), []
    for t in tokens(s):
        if t not in STOP and stem(t) not in seen:
            seen.add(stem(t))
            out.append(t)
    return out


def id_words(phrase):
    """Words of a phrasing that can name an id: they hold a digit, ':' or '#'. A bare word is never an exact id."""
    words = {w.strip("?!.,;\"'()[]").lower() for w in str(phrase).split()}
    return {w for w in words if w and re.search(r"[\d:#]", w)}


# ---------------------------------------------------------------- config
def inside(path, folder):
    """True when path is folder or under it, by resolved spelling or by file identity of an ancestor (a junction,
    a mapped drive or another spelling of the same folder). A path that cannot be resolved counts as inside."""
    if chr(0) in str(path) or chr(0) in str(folder):
        return True
    try:
        a, f = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
        if os.path.splitdrive(a)[0] == os.path.splitdrive(f)[0] and os.path.commonpath([a, f]) == f:
            return True
        p = os.path.abspath(os.path.expanduser(str(path)))
        while True:
            if os.path.exists(p) and os.path.samefile(p, folder):
                return True
            up = os.path.dirname(p)
            if up == p:
                return False
            p = up
    except (OSError, ValueError, TypeError):
        return True


def under(path, folder):
    """True only when the resolved path is strictly inside the resolved folder; False when unsure (the opposite of
    inside(), which guards the terms file and so says True when unsure)."""
    try:
        if chr(0) in str(path) or chr(0) in str(folder):
            return False
        a, f = os.path.normcase(os.path.realpath(path)), os.path.normcase(os.path.realpath(folder))
        return a != f and os.path.splitdrive(a)[0] == os.path.splitdrive(f)[0] and os.path.commonpath([a, f]) == f
    except (OSError, ValueError, TypeError):
        return False


def git_top(folder):
    """The work-tree top of the git repo holding folder, or "" when it is not in one."""
    try:
        r = subprocess.run(["git", "-C", folder, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                           timeout=GIT_WAIT)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def load_config(path):
    try:
        with open(path, encoding="utf-8") as fh:
            cfg = json.load(fh)
    except (OSError, ValueError) as e:
        raise Refused("cannot read the config %s (%s)" % (path, e.__class__.__name__))
    if not isinstance(cfg, dict) or not isinstance(cfg.get("sources"), list):
        raise Refused("the config needs a \"sources\" list")
    base = os.path.dirname(os.path.abspath(path))

    def at(p):
        p = os.path.expanduser(str(p))
        return p if os.path.isabs(p) else os.path.join(base, *p.split("/"))

    cfg["root"] = os.path.abspath(at(cfg.get("root", ".")))
    for k in ("terms_file", "questions"):
        if cfg.get(k):
            cfg[k] = at(cfg[k])
    if cfg.get("terms_file"):
        guards = [cfg["root"], base] + [t for t in (git_top(cfg["root"]), git_top(base)) if t]
        if any(inside(cfg["terms_file"], g) for g in guards):
            raise Refused("terms_file must be OUTSIDE the root, the config folder and their git repo "
                          "(it holds private terms)")
    if cfg.get("aka"):
        p = os.path.expanduser(str(cfg["aka"]))
        cfg["aka"] = os.path.abspath(p if os.path.isabs(p) else os.path.join(cfg["root"], *p.split("/")))
        if not under(cfg["aka"], cfg["root"]):
            raise Refused("aka must be a file INSIDE the root (it is searched like the records)")
    cfg["kinds"] = tuple(KINDS) + tuple(cfg.get("kinds") or ())
    w = dict(KIND_WEIGHT)
    w.update(cfg.get("kind_weights") or {})
    cfg["kind_weights"] = w
    return cfg


def same_file(path, terms):
    """True when path is the terms file: the same real path, or the same file (a hard link, a junction, another
    spelling). If either test raises, the answer is True: refuse when unsure."""
    try:
        if chr(0) in str(path):
            raise ValueError("NUL in a path")
        if os.path.normcase(os.path.realpath(path)) == os.path.normcase(os.path.realpath(terms)):
            return True
        return os.path.exists(path) and os.path.exists(terms) and os.path.samefile(path, terms)
    except (OSError, ValueError, TypeError):
        return True


def config_files(cfg):
    """Every file the config names: each source of every reader, the raw globs and the question file."""
    files = [f for s in cfg["sources"] if s.get("path") for f in readers.expand(str(s["path"]), cfg["root"])]
    files += [f for g in (cfg.get("raw") or []) for f in readers.expand(g, cfg["root"])]
    files += [cfg["aka"]] if cfg.get("aka") else []
    return files + ([cfg["questions"]] if cfg.get("questions") else [])


def refuse_terms(cfg, files):
    """The one terms-file test: exit 2 (Refused) when any of files is the terms file. Nothing else guards reads."""
    if cfg.get("terms_file") and any(same_file(f, cfg["terms_file"]) for f in files):
        raise Refused("a file the config names is the terms file; refused before reading it "
                      "(private terms never become records, raw words or questions)")


def load_records(cfg, public=False):
    """All records; with public, only public ones: private and session records are dropped here, before indexing,
    chains or output. A replacement that was dropped is kept as `by_hidden` (printed "replaced (not public)").
    With public the reading warnings (MISSING, SKIPPED) are not printed: they could name a private source or note."""
    recs = []
    with contextlib.redirect_stderr(io.StringIO()) if public else contextlib.nullcontext():
        for s in cfg["sources"]:
            recs.extend(readers.read_source(s, cfg["root"]))
        if public:
            recs = [r for r in recs if r.get("privacy") == "public"]
            known = {r["id"].lower() for r in recs}
            recs = [dict(r, by="", by_hidden=True) if r.get("by") and r["by"].lower() not in known else r for r in recs]
        if cfg.get("aka"):  # after the public filter: a dropped record never gets, or shows, a phrase
            aka = read_aka(cfg["aka"])
            if aka is None:
                print("MISSING: aka", file=sys.stderr)
            else:
                recs = [dict(r, aka=[p for p, _ in aka[0].get(r["id"].lower(), [])]) for r in recs]
    return recs


def read_aka(path):
    """({id lower: [(phrase, line no)]}, [bad line nos]) from the phrase file, or None when it cannot be read.
    `id<TAB>phrase, phrase, ...`; `#` and blank lines skipped; later lines for one id add to earlier ones."""
    ls = readers.lines_of(path)
    if ls is None:
        return None
    out, bad = {}, []
    for n, ln in enumerate(ls, 1):
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        rid, tab, rest = ln.partition("\t")
        phrases = [" ".join(p.split()) for p in rest.split(",") if p.strip()]
        if not tab or not rid.strip() or not phrases:
            bad.append(n)
            continue
        out.setdefault(rid.strip().lower(), []).extend((p, n) for p in phrases)
    return out, bad


# ---------------------------------------------------------------- ranking
def used_phrasings(recs, phrasings, warn=False):
    """[(query words, id words)] of the phrasings a search really uses: a one-word phrasing is skipped when there are
    several (unless it is an id), an empty one is dropped, and a repeat (the same stems and ids) counts once."""
    if isinstance(phrasings, str):
        phrasings = [phrasings]
    all_ids = {str(r.get("id", "")).lower() for r in recs}
    plist, seen = [], set()
    for ph in phrasings:
        q, ids = query_tokens(ph), id_words(ph) & all_ids
        if len(phrasings) > 1 and len(q) < 2 and not ids:
            if warn:
                print("skipped a one-word phrasing: use 3 to 6 words", file=sys.stderr)
            continue
        key = (frozenset(stem(t) for t in q), frozenset(ids))
        if (q or ids) and key not in seen:
            seen.add(key)
            plist.append((q, ids))
    return plist


def rank(recs, phrasings, k=5, kind=None, weights=None, warn=False, coverage=None):
    """[Hit] best first: exact id, then full hits, then partial hits; score order inside each group, newer first on
    an exact tie. Each phrasing is scored on its own; a record keeps its best phrasing."""
    if isinstance(phrasings, str):
        phrasings = [phrasings]
    weights = KIND_WEIGHT if weights is None else weights
    pool = [r for r in recs if not kind or r.get("kind") == kind]
    plist = used_phrasings(recs, phrasings, warn)
    if not plist or not pool:
        return []
    own = [Counter(stem(t) for t in tokens(r.get("text", "")) + tokens(str(r.get("id", "")))  # the whole id, and
                   + tokens(re.sub(r"[-_:#]", " ", str(r.get("id", "")))))                  # its parts
           for r in pool]
    docs = [o + Counter(stem(t) for p in (r.get("aka") or []) for t in tokens(p)) if r.get("aka") else o
            for r, o in zip(pool, own)]  # stored phrases count as the record's words
    n = len(docs)
    avg = (sum(sum(d.values()) for d in docs) / n) or 1.0
    best = {}
    for q, ids in plist:
        need = max(1, math.ceil((COVERAGE if coverage is None else coverage) * len(q) - 1e-9))
        sq = {t: stem(t) for t in q}
        df = {t: sum(1 for d in docs if sq[t] in d) for t in q}
        idf = {t: math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5)) for t in q}
        for j, (r, d) in enumerate(zip(pool, docs)):
            exact = str(r.get("id", "")).lower() in ids
            matched = [t for t in q if d[sq[t]]]
            if not exact and (not q or len(matched) < need):
                continue
            dl = sum(d.values())
            bm = sum(idf[t] * d[sq[t]] * (K1 + 1) / (d[sq[t]] + K1 * (1 - B + B * dl / avg)) for t in matched)
            kw = weights.get(r.get("kind"), 1.0)
            s = bm * kw * (0.5 if r.get("status") == "superseded" else 1.0)
            h = Hit(r, s, matched, len(q), exact, bm, kw, sum(1 for t in matched if not own[j][sq[t]]))
            old = best.get(j)
            if old is None or (h.exact, h.full, h.score) > (old.exact, old.full, old.score):
                best[j] = h
    tier = lambda h: 0 if h.exact else (1 if h.full else 2)  # noqa: E731
    hits = sorted(best.values(), key=lambda h: str(h.rec.get("time", "")), reverse=True)  # tie-break: newer first
    hits.sort(key=lambda h: (tier(h), -round(h.score, 6)))  # stable sort keeps newer-first on equal scores
    return hits[:k]


# ---------------------------------------------------------------- output
def snippet(text, matched, width=160):
    low = text.lower()
    pos = [m.start() for t in matched for m in [re.search(r"(?<![a-z0-9])" + re.escape(stem(t)), low)] if m]
    i = min(pos) if pos else 0
    s = max(0, i - 40)
    return ("..." if s else "") + text[s:s + width]


def line(r, body, match=None, partial=False):
    out = "%s%s%s | %s | %s | %s | %s%s" % (
        "[PRIVATE] " if r.get("privacy") == "private" else "", "PARTIAL " if partial else "", r.get("id", ""),
        r.get("kind", ""), str(r.get("time", ""))[:10], r.get("src", ""), (match + " | ") if match else "", body)
    if r.get("status") == "superseded":
        by = r.get("by") or "(not named)"
        out += " -> replaced (not public)" if r.get("by_hidden") else " -> replaced by %s" % by
    return out


def hit_line(h, why=False):
    out = line(h.rec, snippet(h.rec.get("text", ""), h.matched),
               "match id" if h.exact else "match %d/%d" % (len(h.matched), h.m), not h.full)
    if why:
        out += " | score %.6f = bm25 %.6f * kind %g%s" % (
            h.score, h.bm25, h.kw, " * superseded 0.5" if h.rec.get("status") == "superseded" else "")
        if h.aka:  # how many matched words came only from the record's stored phrases
            out += " | aka %d" % h.aka
    return out


def cut(lines, budget):
    out, used = [], 0
    for ln in lines:
        n = len(ln.encode("utf-8")) + (1 if out else 0)
        if used + n > budget:
            break
        out.append(ln)
        used += n
    if not out and lines and budget > 0:
        out = [lines[0].encode("utf-8")[:budget].decode("utf-8", "ignore")]
    return out


def word_re(*words):
    """Any of the words, as a whole word, in any case."""
    return re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(w) for w in words) + r")(?![A-Za-z0-9_])", re.I)


def raw_tier(cfg, phrasings, cap=5):
    """Lines of the raw-words files holding every word of a phrasing (whole words), up to `cap` over all phrasings."""
    files = [f for g in (cfg.get("raw") or []) for f in readers.expand(g, cfg["root"])]
    out = []
    for ph in phrasings:
        pats = [word_re(t) for t in query_tokens(ph)]
        if not pats:
            continue
        for f in files:
            for n, ln in enumerate(readers.lines_of(f) or [], 1):
                if len(out) < cap and ln.strip() and all(p.search(ln) for p in pats):
                    item = "RAW, not a record | %s:%d | %s" % (readers.rel(f, cfg["root"]), n, ln.strip()[:200])
                    if item not in out:
                        out.append(item)
    return out


# ---------------------------------------------------------------- commands
def cmd_get(a, cfg, recs):
    want = a.id.lower()
    got = [r for r in recs if r["id"].lower() == want]
    if not got:
        print("not found: %s" % a.id, file=sys.stderr)
        return 1
    out = [line(r, r["text"]) for r in got]
    chain, cur, seen = [got[0]["id"]], want, {want}
    while True:
        by = next((r["by"] for r in recs if r["id"].lower() == cur and r["status"] == "superseded" and r["by"]), "")
        if not by or by.lower() in seen:
            break
        chain.append(by)
        seen.add(by.lower())
        cur = by.lower()
    if len(chain) > 1:
        out.append("chain: " + " -> ".join(chain))
    print("\n".join(out))
    return 0


def cmd_find(a, cfg, recs):
    hits = rank(recs, a.words, k=a.k, kind=a.kind, weights=cfg["kind_weights"], warn=True)
    full = any(h.full for h in hits)
    lines = [hit_line(h, a.why) for h in hits]
    raw = [] if (full or a.public or a.no_raw) else raw_tier(cfg, a.words)
    lines += raw
    near = []
    if not full and len(hits) < a.k:   # fill the free places with the best records that share at least one word
        have = {id(h.rec) for h in hits}
        more = rank(recs, a.words, k=a.k + len(hits), kind=a.kind, weights=cfg["kind_weights"], coverage=0)
        near = [h for h in more if id(h.rec) not in have][:a.k - len(hits)]
    lines += [hit_line(h, a.why).replace("PARTIAL ", "CLOSEST ", 1) for h in near]   # last, so the byte limit drops them first
    if full:
        print("\n".join(cut(lines, a.budget)))
        return 0
    if not lines:
        print("nothing found")
        rc = 1
    else:
        tail = PARTIAL_LINE if hits else CLOSE_LINE if near else RAW_LINE
        print("\n".join(cut(lines, a.budget - len(tail.encode("utf-8")) - 1) + [tail]))
        rc = 3 if (hits or raw) else 1
    if len(used_phrasings(recs, a.words)) < REWORD_MIN:  # phrasings really used; weak result only (rc 1 or 3)
        print(REWORD_LINE, file=sys.stderr)
    return rc


def scan_files(root):
    """(files to scan, note): git's tracked and untracked-not-ignored files under root when root is in a git work tree,
    else every file under it. note is a line to print when git took too long, else ""."""
    note = ""
    try:
        r = subprocess.run(["git", "-C", root, "ls-files", "-z", "--cached", "--others", "--exclude-standard"], capture_output=True, timeout=GIT_WAIT)
        if r.returncode == 0:
            return [os.path.join(root, *p.split("/")) for p in r.stdout.decode("utf-8", "replace").split("\0") if p], note
    except subprocess.TimeoutExpired:
        note = "leak scan: git did not list the files within %d s; every file under the root is scanned instead" % GIT_WAIT
    except (OSError, subprocess.SubprocessError):
        pass
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x != ".git"]
        out.extend(os.path.join(d, f) for f in files)
    return sorted(out), note


def decode_text(data):
    """The text of a file, or None for a binary one. UTF-16 (with a BOM, or with NULs in every other byte) is text."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "replace")
    head = data[:8192]
    if b"\0" not in head:
        return data.decode("utf-8", "replace")
    even, odd = head[0::2], head[1::2]
    if odd and odd.count(0) > 0.9 * len(odd) and even.count(0) < 0.1 * len(even):
        return data.decode("utf-16-le", "replace")
    if even and even.count(0) > 0.9 * len(even) and odd.count(0) < 0.1 * len(odd):
        return data.decode("utf-16-be", "replace")
    return None


def leak_scan(cfg):
    """(lines, ok). Prints file:line and the term's line number in the list, never the term (docs/retrieval.md 9)."""
    if not cfg.get("terms_file"):
        return ["leak scan: not configured"], True
    try:
        with open(cfg["terms_file"], encoding="utf-8", errors="replace") as fh:
            terms = [(n, t.strip()) for n, t in enumerate(fh.read().splitlines(), 1)
                     if t.strip() and not t.strip().startswith("#")]
    except OSError:
        return ["leak scan: the terms file cannot be read: check not passed"], False
    pats = [(n, word_re(t)) for n, t in terms]
    # one pattern for all terms tests a whole file once; the walk by line and term below runs only on a file with a hit
    any_term = word_re(*[t for _, t in terms])
    files, note = scan_files(cfg["root"])
    out, hits, unread, binary = [note] if note else [], 0, 0, 0
    if cfg.get("aka") and os.path.exists(cfg["aka"]):  # the phrase file is scanned even when git ignores it
        seen = {os.path.normcase(os.path.realpath(f)) for f in files}
        if os.path.normcase(os.path.realpath(cfg["aka"])) not in seen:
            files.append(cfg["aka"])
    for f in files:
        name = readers.rel(f, cfg["root"])
        try:
            with open(f, "rb") as fh:
                data = fh.read()  # the whole file: a size cap would be a silent gap
        except OSError:
            unread += 1
            out.append("NOT SCANNED: %s (cannot be read)" % name)
            continue
        text = decode_text(data)
        if text is None:
            binary += 1
            out.append("NOT SCANNED: %s (binary)" % name)
            continue
        if not terms or not any_term.search(text):
            continue
        for ln_no, ln in enumerate(text.splitlines(), 1):
            for n, p in pats:
                if p.search(ln):
                    hits += 1
                    out.append("LEAK: %s:%d term #%d" % (name, ln_no, n))
    out.append("leak scan: %d hit(s), %d term(s), %d file(s), %d not scanned (%d binary, %d unreadable)" % (
        hits, len(terms), len(files), binary + unread, binary, unread))
    return out, hits == 0 and unread == 0


def published(path):
    """True when git would publish the file: it is in a git work tree and not git-ignored (tracked files never are).
    None when it is in no git work tree. An error counts as published (refuse when unsure)."""
    top = git_top(os.path.dirname(os.path.abspath(path)))
    if not top:
        return None
    try:
        r = subprocess.run(["git", "-C", top, "check-ignore", "-q", "--", os.path.abspath(path)],
                           capture_output=True, timeout=GIT_WAIT)
        return r.returncode != 0
    except (OSError, subprocess.SubprocessError):
        return True


def aka_check(cfg, recs):
    """(lines, ok) for the phrase file: one named line with a count per rule. AKA-PRIV prints line numbers only."""
    name = readers.rel(cfg["aka"], cfg["root"])
    got = read_aka(cfg["aka"])
    if got is None:
        return ["aka: %s cannot be read: check not passed" % name], False
    aka, bad = got
    ids = {r["id"].lower(): r["id"] for r in recs if isinstance(r, dict) and r.get("id")}
    hidden = {r["id"].lower() for r in recs if isinstance(r, dict) and r.get("id") and r.get("privacy") != "public"}
    show = lambda k: ids.get(k) or k  # noqa: E731  the record's spelling of the id
    noid = sorted(show(k) for k in aka if k not in ids)
    many = sorted(show(k) for k, v in aka.items() if len(v) > AKA_MAX)
    long_ = sorted({show(k) for k, v in aka.items() for p, _ in v if len(p.split()) > AKA_WORDS})
    pub = published(cfg["aka"])
    priv = sorted({n for k, v in aka.items() if k in hidden for _, n in v}) if pub else []
    groups = [("AKA-FORMAT", ["line %d" % n for n in bad], "lines"), ("AKA-NOID", noid, "ids"),
              ("AKA-MANY", many, "ids"), ("AKA-LONG", long_, "ids"), ("AKA-PRIV", ["line %d" % n for n in priv], "lines")]
    out = ["aka: %d phrase(s) on %d id(s) in %s" % (sum(len(v) for v in aka.values()), len(aka), name)]
    for code, items, label in groups:
        more = " +%d more" % (len(items) - SHOW_IDS) if len(items) > SHOW_IDS else ""
        note = " (the phrase file is in no git work tree: not judged)" if code == "AKA-PRIV" and pub is None else ""
        out.append("%s: %d%s%s" % (code, len(items), ("  %s: " % label + ", ".join(items[:SHOW_IDS]) + more)
                                   if items else "", note))
    return out, not any(items for _, items, _ in groups)


def cmd_check(a, cfg, recs):
    codes = check_all(recs, cfg["root"], cfg["kinds"])
    out = ["records: %d" % len(recs)]
    for c, ids in codes.items():
        more = " +%d more" % (len(ids) - SHOW_IDS) if len(ids) > SHOW_IDS else ""
        out.append("%s: %d%s" % (c, len(ids), ("  ids: " + ", ".join(ids[:SHOW_IDS]) + more) if ids else ""))
    aka_ok = True
    if cfg.get("aka"):
        aka_lines, aka_ok = aka_check(cfg, recs)
        out += aka_lines
    leaks, ok = leak_scan(cfg)
    out += leaks
    bad = any(codes.values()) or not ok or not recs or not aka_ok
    out.append("check: " + ("FAIL" if bad else "PASS"))
    print("\n".join(out))
    return 1 if bad else 0


def read_questions(path):
    """[(row number, class, question, {expected ids}, [extra phrasings])] from class<TAB>question<TAB>ids<TAB>..."""
    rows = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    for n, ln in enumerate(text.replace("\r", "").split("\n"), 1):
        if not ln.strip() or ln.startswith("#"):
            continue
        p = ln.split("\t")
        if p[0] not in ("direct", "reworded", "none") or len(p) < 2 or not p[1].strip():
            raise Refused("question file line %d: needs direct|reworded|none<TAB>question" % n)
        want = {x.strip().lower() for x in (p[2] if len(p) > 2 else "").split(",") if x.strip()}
        if (p[0] == "none") != (not want):
            raise Refused("question file line %d: a none question has no ids; the others need one" % n)
        rows.append((n, p[0], p[1].strip(), want, [x.strip() for x in p[3:] if x.strip()]))
    if not rows:
        raise Refused("the question file is empty")
    return rows


def cmd_test(a, cfg, recs):
    if not cfg.get("questions"):
        raise Refused("the config names no \"questions\" file")
    try:
        rows = read_questions(cfg["questions"])
    except OSError as e:
        raise Refused("the question file cannot be read (%s)" % e.__class__.__name__)
    score, total, out, slow, by_aka = Counter(), Counter(), [], 0.0, 0
    plain = [dict(r, aka=[]) for r in recs] if any(r.get("aka") for r in recs) else None  # the same, no phrases
    for n, cls, q, want, extra in rows:
        t0 = time.perf_counter()
        phr = [q] + (extra if cls == "reworded" else [])
        hits = rank(recs, phr, k=3, weights=cfg["kind_weights"])
        slow = max(slow, time.perf_counter() - t0)
        if cls == "none":
            ok = not any(h.full for h in hits)
        else:
            ok = any(h.rec["id"].lower() in want for h in hits)
        if ok and cls == "reworded" and plain is not None:  # found only thanks to a stored phrase?
            by_aka += not any(h.rec["id"].lower() in want for h in rank(plain, phr, k=3, weights=cfg["kind_weights"]))
        total[cls] += 1
        score[cls] += ok
        out.append("%s | line %d | %s" % ("ok" if ok else "MISS", n, cls))
    ans, ans_total = score["direct"] + score["reworded"], total["direct"] + total["reworded"]
    passed = ans >= math.ceil(0.9 * ans_total - 1e-9) and score["none"] == total["none"]
    out.append("direct %d/%d, reworded %d/%d, none %d/%d, reworded only by a phrase %d, records %d, slowest %.3f s: %s"
               % (score["direct"], total["direct"], score["reworded"], total["reworded"], score["none"],
                  total["none"], by_aka, len(recs), slow, "PASS" if passed else "FAIL"))
    print("\n".join(out))
    return 0 if passed else 1


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m wrightcrew.recall.cli", description=__doc__.split("\n")[0])
    ap.add_argument("--config", required=True)
    sub = ap.add_subparsers(dest="cmd")
    g = sub.add_parser("get")
    g.add_argument("id")
    g.add_argument("--public", action="store_true")
    f = sub.add_parser("find")
    f.add_argument("words", nargs="+", help="one or more phrasings")
    f.add_argument("--k", type=int, default=5)
    f.add_argument("--kind")
    f.add_argument("--budget", type=int, default=1500)
    f.add_argument("--public", action="store_true", help="public records only; the only form for a card or a worker")
    f.add_argument("--why", action="store_true", help="end each line with its score factors")
    f.add_argument("--no-raw", action="store_true")
    sub.add_parser("check")
    sub.add_parser("test")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not a.cmd:
        ap.print_usage(sys.stderr)
        return 2
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        cfg = load_config(a.config)
        refuse_terms(cfg, config_files(cfg))  # before any source is read
        recs = load_records(cfg, public=getattr(a, "public", False))
        if a.cmd == "check":  # the src files check will open, before it opens them
            refuse_terms(cfg, [p for p in (src_path(r.get("src"), cfg["root"]) for r in recs) if p])
        return {"get": cmd_get, "find": cmd_find, "check": cmd_check, "test": cmd_test}[a.cmd](a, cfg, recs)
    except Refused as e:
        print("recall: %s" % e, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
