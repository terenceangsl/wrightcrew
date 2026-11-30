"""Readers: turn the files that own the facts into records. Which reader reads which file is config, never code.

Every reader is called as reader(files, src_cfg, root) and returns a list of records (record.make). A reader reads
only, never raises on bad input, and skips a file it cannot read with one stderr line `SKIPPED: <path>`.
Bytes are decoded as UTF-8 with errors="replace" (a leading byte-order mark is dropped); CR is stripped.

Options every reader understands (in the source's config entry):
  kind        the kind given to every record (default "statement")
  kind_map    {id prefix or front-matter value: kind}; the longest matching prefix wins
  privacy     public | session | private (default "public"; the notes reader defaults to "session")
  id_pattern  a regular expression an id must match in full (pipe_lines, table_rows) or be found in (headings)

The readers:
  pipe_lines  one record per line `<id> | <col> | <col> ...`; `columns` names the cells after the id
              (status, time, text, by, keys; others are kept in the text). A `keys` cell holds `k=v` words
              (src=..., by=...).
  headings    one record per markdown heading of `level` (default 2) and its body; the id is the first
              id_pattern match in the heading, else `<id_prefix><file stem>#<n>`.
  notes       one file per note with a front-matter block (--- ... ---); id = id_prefix + the `id_field` value
              (default "name", else the file stem). `kind_field` (default "type") goes through kind_map;
              `private: true` makes it private; `status: superseded` + `by:` supersede it; `text_fields` are
              put in front of the body; `src` in the front matter replaces the file pointer.
  table_rows  one record per markdown table row whose `id_column` cell (default the first) matches id_pattern;
              the header row names the columns; `time_column`, `status_column` and `by_column` are optional
              and are left out of the text.
"""
import glob, os, re, sys

from .record import TEXT_MAX, make

DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?)\b")
SUP_BY = re.compile(r"superseded\W+(?:by\s+)?([A-Za-z][\w:.#-]*\d[\w:.#-]*)", re.I)


def skip(path):
    print("SKIPPED: %s" % path, file=sys.stderr)


def lines_of(path):
    """List of lines (no CR), or None when the file cannot be read."""
    try:
        with open(path, "rb") as fh:
            t = fh.read().decode("utf-8-sig", errors="replace")  # a leading BOM is not part of the first line
    except OSError:
        return None
    return t.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def rel(path, root):
    """The path as written in a src pointer: root-relative with / when under root, else absolute with /."""
    a, r = os.path.abspath(path), os.path.abspath(root)
    try:
        if os.path.commonpath([a, r]) == r:
            return os.path.relpath(a, r).replace(os.sep, "/")
    except ValueError:
        pass
    return a.replace(os.sep, "/")


def expand(pattern, root):
    """A file, a folder (its *.md files) or a glob, relative to root unless absolute or ~. Sorted; [] when none."""
    p = os.path.expanduser(pattern)
    if not os.path.isabs(p):
        p = os.path.join(root, *p.split("/"))
    if os.path.isdir(p):
        return sorted(f for f in glob.glob(os.path.join(p, "*.md")) if os.path.isfile(f))
    if os.path.isfile(p):
        return [p]
    return sorted(f for f in glob.glob(p, recursive=True) if os.path.isfile(f))


def kind_for(key, cfg):
    """kind_map lookup by longest prefix (case-insensitive), else the source's kind."""
    kmap = cfg.get("kind_map") or {}
    best = ""
    for pre in kmap:
        if str(key).lower().startswith(pre.lower()) and len(pre) > len(best):
            best = pre
    return kmap[best] if best else cfg.get("kind", "statement")


def full_match(pattern, s):
    return bool(pattern) and re.fullmatch(pattern, s, re.I) is not None


def superseded(status_text, line_text):
    """(status, by) from a status cell and the whole line."""
    st = (status_text or "").strip().lower()
    m = SUP_BY.search(status_text or "") or SUP_BY.search(line_text or "")
    if st.startswith("superseded") or (not status_text and m):
        return "superseded", (m.group(1) if m else "")
    return "live", ""


def first_date(s):
    m = DATE.search(s or "")
    return m.group(1).replace("T", " ") if m else ""


# ---------------------------------------------------------------- pipe_lines
def read_pipe_lines(files, cfg, root):
    out = []
    cols = list(cfg.get("columns") or ["text"])
    pat = cfg.get("id_pattern", "")
    for f in files:
        ls = lines_of(f)
        if ls is None:
            skip(f)
            continue
        where = rel(f, root)
        for n, ln in enumerate(ls, 1):
            parts = [p.strip() for p in ln.split(" | ")]
            if len(parts) < 2 or not full_match(pat, parts[0]):
                continue
            cells, extra = dict(zip(cols, parts[1:])), parts[1 + len(cols):]
            keys = {}
            for w in cells.pop("keys", "").split():
                k, sep, v = w.partition("=")
                if sep:
                    keys[k] = v
            text = " | ".join([cells.get("text", "")] + extra).strip(" |")
            status, by = superseded(cells.get("status", ""), "")
            by = cells.get("by") or keys.get("by") or by
            out.append(make(parts[0], kind_for(parts[0], cfg), cells.get("time") or first_date(ln), text,
                            keys.get("src") or "%s:%d" % (where, n), cfg.get("privacy", "public"), status, where,
                            by if status == "superseded" else ""))
    return out


# ---------------------------------------------------------------- headings
def read_headings(files, cfg, root):
    out = []
    mark = "#" * int(cfg.get("level", 2)) + " "
    pat = cfg.get("id_pattern", "")
    prefix = cfg.get("id_prefix", "")
    for f in files:
        ls = lines_of(f)
        if ls is None:
            skip(f)
            continue
        where = rel(f, root)
        stem = os.path.splitext(os.path.basename(f))[0]
        cur, n = None, 0

        def flush():
            if cur and " ".join(cur["text"]).strip():
                head = cur["text"][0]
                m = re.search(pat, head, re.I) if pat else None
                rid = m.group(0) if m else "%s%s#%d" % (prefix, stem, cur["n"])
                body = " ".join(cur["text"])
                status, by = superseded("", body)
                out.append(make(rid, kind_for(rid, cfg), first_date(body), body, "%s:%d" % (where, cur["line"]),
                                cfg.get("privacy", "public"), status, where, by))

        level = len(mark) - 1
        for i, ln in enumerate(ls, 1):
            h = re.match(r"^(#+) ", ln)
            if h and len(h.group(1)) == level:  # this level starts a record
                flush()
                n += 1
                cur = {"n": n, "line": i, "text": [ln[len(mark):].strip()]}
            elif h and len(h.group(1)) < level:  # a higher heading ends it
                flush()
                cur = None
            elif cur is not None and ln.strip():  # body, deeper headings included
                cur["text"].append(ln.strip().lstrip("#").strip())
        flush()
    return out


# ---------------------------------------------------------------- notes
def front_matter(ls):
    """(dict, body lines) or None when the file has no closed front-matter block. Top-level `key: value` only."""
    if not ls or ls[0].strip() != "---":
        return None
    for i in range(1, len(ls)):
        if ls[i].strip() == "---":
            fm = {}
            for raw in ls[1:i]:
                if raw[:1] in (" ", "\t"):
                    continue
                k, sep, v = raw.partition(":")
                if sep and k.strip() and v.strip():
                    fm.setdefault(k.strip(), v.strip().strip('"').strip("'"))
            return fm, ls[i + 1:]
    return None


def read_notes(files, cfg, root):
    out = []
    prefix = cfg.get("id_prefix", "note:")
    idf, kf, tf = cfg.get("id_field", "name"), cfg.get("kind_field", "type"), cfg.get("time_field", "time")
    for f in files:
        ls = lines_of(f)
        parsed = front_matter(ls) if ls else None
        if not parsed:
            skip(f)
            continue
        fm, body = parsed
        where = rel(f, root)
        name = fm.get(idf) or os.path.splitext(os.path.basename(f))[0]
        lead = ["%s: %s" % (k.replace("_", " "), fm[k]) for k in cfg.get("text_fields", []) if fm.get(k)]
        text = " ".join(lead + ([fm["description"]] if fm.get("description") else [])
                        + [b.strip() for b in body if b.strip()])[:TEXT_MAX]
        if not text:
            skip(f)
            continue
        private = fm.get("private", "").lower() in ("true", "yes", "1")
        status = "superseded" if fm.get("status", "").lower() == "superseded" else "live"
        out.append(make(prefix + name, kind_for(fm.get(kf, ""), cfg) if fm.get(kf) else cfg.get("kind", "statement"),
                        fm.get(tf, ""), text, fm.get("src") or "%s:1" % where,
                        "private" if private else cfg.get("privacy", "session"), status, where,
                        fm.get("by", "") if status == "superseded" else ""))
    return out


# ---------------------------------------------------------------- table_rows
def cells_of(ln):
    return [c.strip() for c in ln.strip().strip("|").split("|")]


def read_table_rows(files, cfg, root):
    out = []
    pat = cfg.get("id_pattern", "")
    for f in files:
        ls = lines_of(f)
        if ls is None:
            skip(f)
            continue
        where = rel(f, root)
        header = []
        for n, ln in enumerate(ls, 1):
            s = ln.strip()
            if not s.startswith("|"):
                header = []
                continue
            cells = cells_of(s)
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
                continue
            col = {h.lower(): i for i, h in enumerate(header)}
            idi = col.get(str(cfg.get("id_column", "")).lower(), 0)
            rid = cells[idi].strip("*` ") if idi < len(cells) else ""
            if not full_match(pat, rid):
                if not header:
                    header = cells
                continue

            def cell(name):
                i = col.get(str(name or "").lower())
                return cells[i] if name and i is not None and i < len(cells) else ""

            status, by = superseded(cell(cfg.get("status_column")), s)
            by = cell(cfg.get("by_column")) or by
            used = {idi} | {col.get(str(cfg.get(k) or "").lower()) for k in ("time_column", "status_column", "by_column")}
            text = " | ".join(c for i, c in enumerate(cells) if i not in used and c)
            out.append(make(rid, kind_for(rid, cfg), cell(cfg.get("time_column")) or first_date(s), text,
                            "%s:%d" % (where, n), cfg.get("privacy", "public"), status, where,
                            by if status == "superseded" else ""))
    return out


READERS = {"pipe_lines": read_pipe_lines, "headings": read_headings, "notes": read_notes, "table_rows": read_table_rows}


def read_source(src_cfg, root):
    """Records of one config entry; [] and a stderr line when the reader is unknown or the path matches nothing."""
    fn = READERS.get(src_cfg.get("reader"))
    files = expand(str(src_cfg.get("path", "")), root) if src_cfg.get("path") else []
    if fn is None or not files:
        print("MISSING: %s" % src_cfg.get("name", src_cfg.get("path", "?")), file=sys.stderr)
        return []
    try:
        return fn(files, src_cfg, root)
    except Exception:  # noqa: BLE001 - one bad source must not stop the run
        print("MISSING: %s" % src_cfg.get("name", "?"), file=sys.stderr)
        return []
