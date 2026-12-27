"""Tests for wrightcrew/recall (the read side of docs/retrieval.md). No model, no network.   python tests/test_recall.py

Every case works in its own temp folder (the example profiles are only read), and leaves nothing behind.
"""
import contextlib, io, json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
KIT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, KIT)
from wrightcrew.recall import cli, readers, record  # noqa: E402

results = []


def case(name, f):
    try:
        f()
        results.append(("ok", name))
    except Exception as e:
        results.append(("FAIL", f"{name}: {e!r}"))


def write(d, rel, text):
    p = os.path.join(d, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return p


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = cli.main(argv)
    return rc, out.getvalue(), err.getvalue()


def rec(id, kind="ruling", text="t", time="", privacy="public", status="live", by="", src="x.md:1"):
    return record.make(id, kind, time, text, src, privacy, status, "x.md", by)


# A small profile written fresh into a temp folder for the cli cases.
def profile(d, extra=None):
    write(d, "p/rules.md", "| Id | Date | Words |\n|---|---|---|\n"
          "| K-1 | 2026-01-01 | Lanterns are trimmed every month with plain paraffin. |\n")
    write(d, "p/work.md", "W-1 | open | 2026-05-01 | Buy paraffin for the lantern trimming run\n")
    write(d, "p/notes/a.md", "---\nname: tea\ntype: lesson\n---\nGreen tea brews at eighty degrees, never boiling.\n")
    write(d, "p/notes/b.md", "---\nname: secret\nprivate: true\n---\nThe spare office key is kept under the blue mug.\n")
    write(d, "p/raw.txt", "someone said: the toaster crumbs tray jams\n")
    cfg = {"root": ".", "raw": ["raw.txt"], "questions": "q.tsv", "sources": [
        {"name": "rules", "path": "rules.md", "reader": "table_rows", "id_pattern": "K-[0-9]+", "kind": "ruling",
         "time_column": "date"},
        {"name": "work", "path": "work.md", "reader": "pipe_lines", "id_pattern": "W-[0-9]+", "kind": "ask",
         "columns": ["status", "time", "text", "by"]},
        {"name": "notes", "path": "notes", "reader": "notes", "kind_map": {"lesson": "lesson"}}]}
    cfg.update(extra or {})
    return write(d, "p/config.json", json.dumps(cfg))


# ---------------------------------------------------------------- record
def t_record_checks():
    r = record.make("X-1", "ruling", "", "a\nb  c" + "x" * 700, "f.md:1", "public", "live", "f.md")
    assert r["text"].startswith("a b c") and len(r["text"]) == record.TEXT_MAX, r["text"][:20]
    assert record.problems(r) == []
    assert "NOSRC" in record.problems(rec("X-2", src=""))
    assert "BADKIND" in record.problems(rec("X-3", kind="banana"))
    assert record.problems(rec("X-3", kind="banana"), record.KINDS + ("banana",)) == []
    assert "BADPRIVACY" in record.problems(rec("X-4", privacy="secret"))
    assert "BADSTATUS" in record.problems(rec("X-5", status="gone"))
    assert "NOBY" in record.problems(rec("X-6", status="superseded"))
    assert record.problems({"id": "X-7"}) == ["FORMAT"] and "FORMAT" in record.problems(rec("", text="t"))


def t_record_set_checks():
    with tempfile.TemporaryDirectory() as d:
        write(d, "x.md", "one\ntwo\n")
        recs = [rec("A-1"), rec("a-1"), rec("A-2", src="x.md:9"), rec("A-3", src="gone.md:1"),
                rec("A-4", status="superseded", by="A-1"), rec("A-1", status="superseded", by="A-9")]
        codes = record.check_all(recs, d)
        assert codes["DUP"] == ["A-1"], codes["DUP"]
        assert sorted(codes["DEAD-SRC"]) == ["A-2", "A-3"], codes["DEAD-SRC"]
        assert not codes["NOBY"] and not codes["FORMAT"], codes


# ---------------------------------------------------------------- readers
def t_reader_pipe_lines():
    with tempfile.TemporaryDirectory() as d:
        f = write(d, "l.md", "# head | not a line\nQ-1 | open | 2026-02-01 | first ask | src=log@2026-02-01\n"
                  "QQ-2 | open | x | not matched\nD-3 | superseded | 2026-02-02 | old way | by=D-4\n"
                  "D-4 | live | 2026-02-03 | new way | extra cell\n")
        rs = readers.read_pipe_lines([f], {"id_pattern": "(Q|D)-[0-9]+", "columns": ["status", "time", "text", "keys"],
                                           "kind_map": {"Q-": "ask", "D-": "decision"}}, d)
        by = {r["id"]: r for r in rs}
        assert sorted(by) == ["D-3", "D-4", "Q-1"], sorted(by)
        assert by["Q-1"]["kind"] == "ask" and by["Q-1"]["src"] == "log@2026-02-01" and by["Q-1"]["time"] == "2026-02-01"
        assert by["D-3"]["status"] == "superseded" and by["D-3"]["by"] == "D-4", by["D-3"]
        assert by["D-4"]["src"] == "l.md:5" and by["D-4"]["kind"] == "decision", by["D-4"]
        assert all(record.problems(r) == [] for r in rs)


def t_reader_headings():
    with tempfile.TemporaryDirectory() as d:
        f = write(d, "lessons.md", "# Title\nintro\n## LX-1: first\nbody one\n### deeper\nmore\n## no id here\nbody two\n"
                  "# Next part\nignored\n")
        rs = readers.read_headings([f], {"id_pattern": "LX-[0-9]+", "kind": "lesson"}, d)
        assert [r["id"] for r in rs] == ["LX-1", "lessons#2"], [r["id"] for r in rs]
        assert rs[0]["text"] == "LX-1: first body one deeper more" and rs[0]["src"] == "lessons.md:3", rs[0]
        assert "ignored" not in rs[1]["text"] and rs[1]["src"] == "lessons.md:7", rs[1]


def t_reader_notes():
    with tempfile.TemporaryDirectory() as d:
        a = write(d, "n/a.md", "---\nname: alpha\ntype: feedback\ntime: 2026-04-01\nwho_said: sam\n---\nBody text.\n")
        b = write(d, "n/b.md", "---\nname: beta\nprivate: true\nstatus: superseded\nby: note:alpha\nsrc: s1@t\n---\nOld.\n")
        c = write(d, "n/c.md", "no front matter\n")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            rs = readers.read_notes([a, b, c], {"kind_map": {"feedback": "lesson"}, "text_fields": ["who_said"]}, d)
        assert "SKIPPED" in err.getvalue() and "c.md" in err.getvalue(), err.getvalue()
        by = {r["id"]: r for r in rs}
        assert sorted(by) == ["note:alpha", "note:beta"], sorted(by)
        assert by["note:alpha"]["kind"] == "lesson" and by["note:alpha"]["privacy"] == "session"
        assert by["note:alpha"]["text"] == "who said: sam Body text." and by["note:alpha"]["src"] == "n/a.md:1"
        assert by["note:beta"]["privacy"] == "private" and by["note:beta"]["status"] == "superseded"
        assert by["note:beta"]["by"] == "note:alpha" and by["note:beta"]["src"] == "s1@t", by["note:beta"]


def t_reader_table_rows():
    with tempfile.TemporaryDirectory() as d:
        f = write(d, "t.md", "| Key | When | State | Says |\n|---|---|---|---|\n| **T-1** | 2026-01-02 | live | one |\n"
                  "| T-2 | 2026-01-03 | superseded by T-3 | two |\n| junk | x | y | z |\n\n| T-3 | | | three 2026-02-02 |\n")
        rs = readers.read_table_rows([f], {"id_pattern": "T-[0-9]+", "kind": "canon", "time_column": "when",
                                           "status_column": "state"}, d)
        by = {r["id"]: r for r in rs}
        assert sorted(by) == ["T-1", "T-2", "T-3"], sorted(by)
        assert by["T-1"]["text"] == "one" and by["T-1"]["time"] == "2026-01-02" and by["T-1"]["src"] == "t.md:3"
        assert by["T-2"]["status"] == "superseded" and by["T-2"]["by"] == "T-3", by["T-2"]
        assert by["T-3"]["time"] == "2026-02-02", by["T-3"]


def t_reader_config_and_missing():
    with tempfile.TemporaryDirectory() as d:
        write(d, "a/x.md", "R-1 | one\n")
        write(d, "a/y.md", "R-2 | two\n")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rs = readers.read_source({"reader": "pipe_lines", "path": "a/*.md", "id_pattern": "R-[0-9]+"}, d)
            none = readers.read_source({"name": "gone", "reader": "pipe_lines", "path": "nope/*.md"}, d)
            bad = readers.read_source({"name": "odd", "reader": "no_such_reader", "path": "a"}, d)
        assert [r["id"] for r in rs] == ["R-1", "R-2"] and none == [] and bad == [], rs
        assert "MISSING: gone" in err.getvalue() and "MISSING: odd" in err.getvalue(), err.getvalue()


# ---------------------------------------------------------------- ranking
def t_rank_authority_before_freshness():
    recs = [rec("ASK-9", "ask", "can the checker be the maker on this card", time="2026-12-01")] + \
           [rec("ASK-%d" % i, "ask", "checker and maker work row %d" % i, time="2026-11-%02d" % (i + 1)) for i in range(5)] + \
           [rec("RULE-1", "ruling", "the checker is never the maker, on any card, in any week, for any reason", time="2020-01-01")]
    hits = cli.rank(recs, "can the checker be the maker", k=3)
    assert hits[0].rec["id"] == "RULE-1", [h.rec["id"] for h in hits]
    flat = cli.rank(recs, "can the checker be the maker", k=3, weights={})
    assert flat[0].rec["id"] != "RULE-1", "with flat weights the newer work rows should win; the weight did nothing"


def t_rank_tie_newer_and_superseded():
    a, b = rec("N-1", "decision", "same words here", time="2026-01-01"), rec("N-2", "decision", "same words here", time="2026-02-01")
    assert [h.rec["id"] for h in cli.rank([a, b], "same words here")] == ["N-2", "N-1"]
    s = rec("N-3", "decision", "same words here", time="2026-03-01", status="superseded", by="N-1")
    hits = cli.rank([a, s], "same words here")
    assert hits[0].rec["id"] == "N-1" and abs(hits[1].score - hits[0].score * 0.5) < 1e-9, hits


def t_rank_coverage_and_partial():
    recs = [rec("C-1", "decision", "alpha beta gamma delta epsilon"), rec("C-2", "decision", "alpha beta gamma"),
            rec("C-3", "decision", "alpha beta")]
    hits = cli.rank(recs, "alpha beta gamma delta epsilon")
    assert [h.rec["id"] for h in hits] == ["C-1", "C-2"], [h.rec["id"] for h in hits]  # 2/5 is under 60 %
    assert hits[0].full and not hits[1].full
    recs2 = [rec("C-4", "ruling", "alpha beta gamma delta zeta"), rec("C-5", "park", "alpha beta gamma delta epsilon")]
    assert cli.rank(recs2, "alpha beta gamma delta epsilon")[0].rec["id"] == "C-5", "a full hit must rank above a partial"


def t_rank_one_word_phrasing_skipped():
    recs = [rec("O-1", "decision", "lantern"), rec("O-2", "decision", "teapot spout drips")]
    assert cli.rank(recs, ["lantern", "teapot spout drips"])[0].rec["id"] == "O-2"
    assert [h.rec["id"] for h in cli.rank(recs, ["lantern", "teapot spout drips"])] == ["O-2"]
    assert cli.rank(recs, ["o-1", "teapot spout drips"])[0].rec["id"] == "O-1", "an id phrasing is kept"
    assert cli.rank(recs, "lantern")[0].rec["id"] == "O-1", "a single one-word query still searches"


# ---------------------------------------------------------------- cli
def t_cli_exit_codes():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "find", "lanterns trimmed paraffin"])
        assert rc == 0 and out.splitlines()[0].startswith("K-1 | ruling | 2026-01-01 | rules.md:3 | match 3/3"), (rc, out)
        rc, out, _ = run(["--config", c, "find", "lanterns trimmed lemon", "--no-raw"])
        assert rc == 3 and "PARTIAL K-1" in out and out.rstrip().endswith(cli.PARTIAL_LINE), (rc, out)
        rc, out, _ = run(["--config", c, "find", "submarine periscope polish"])
        assert rc == 1 and out.strip() == "nothing found", (rc, out)
        rc, out, _ = run(["--config", c, "find", "toaster crumbs tray"])
        assert rc == 3 and "RAW, not a record | raw.txt:1" in out and cli.RAW_LINE in out, (rc, out)
        rc, out, _ = run(["--config", c, "find", "lanterns trimmed paraffin", "--why"])
        assert "score" in out and "* kind 1.5" in out, out
        assert run(["--config", c, "get", "k-1"])[0] == 0 and run(["--config", c, "get", "K-99"])[0] == 1
        assert run(["--config", c, "nonsense"])[0] == 2 and run(["--config", os.path.join(d, "none.json"), "check"])[0] == 2


def t_find_closest():   # [WCFIND-1] a miss with one shared word leads somewhere and says it is no answer
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "find", "paraffin submarine volcano"])
        lines = out.rstrip().split("\n")
        assert rc == 1 and any(x.startswith("CLOSEST K-1 |") for x in lines), (rc, out)
        assert lines[-1].startswith("nothing found with most of these words"), (rc, out)


def t_find_closest_free_places():   # partial hits keep their places and CLOSEST fills the rest
    with tempfile.TemporaryDirectory() as d:
        write(d, "r.md", "| Id | Words |\n|---|---|\n" + "".join(f"| K-{i} | alpha beta number {i} |\n" for i in (1, 2))
              + "".join(f"| K-{i} | alpha only {i} |\n" for i in range(3, 9)))
        c = write(d, "c.json", json.dumps({"root": ".", "sources": [{"name": "r", "path": "r.md", "reader": "table_rows",
                                                                    "id_pattern": "K-[0-9]+", "kind": "ruling"}]}))
        rc, out, _ = run(["--config", c, "find", "alpha beta gamma"])
        lines = out.rstrip().split("\n")
        assert rc == 3 and sum(x.startswith("PARTIAL K-") for x in lines) == 2 and sum(x.startswith("CLOSEST K-") for x in lines) == 3, out
        assert lines[-1] == cli.PARTIAL_LINE, out


def t_find_closest_and_raw():   # raw lines are never pushed out by CLOSEST lines
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "find", "toaster crumbs tray", "paraffin submarine volcano"])
        lines = out.rstrip().split("\n")
        assert rc == 3 and lines[0].startswith("RAW, not a record") and lines[1].startswith("CLOSEST "), (rc, out)
        rc, out, _ = run(["--config", c, "find", "toaster crumbs tray", "paraffin submarine volcano", "--budget", "200"])
        assert "RAW, not a record" in out and "CLOSEST " not in out, (rc, out)


def t_find_closest_guards():   # the same on the old code
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "find", "submarine volcano glacier"])
        assert rc == 1 and out.strip() == "nothing found", (rc, out)
        rc, out, _ = run(["--config", c, "find", "lanterns trimmed paraffin"])
        assert rc == 0 and "CLOSEST" not in out, (rc, out)
        rc, out, _ = run(["--config", c, "find", "office submarine volcano", "--public"])
        assert "blue mug" not in out and "CLOSEST" not in out, (rc, out)
        for budget in (400, 180):
            rc, out, _ = run(["--config", c, "find", "paraffin submarine volcano", "--budget", str(budget)])
            assert len(out.rstrip("\n").encode("utf-8")) <= budget, (budget, out)


def t_cli_public_drops_private_and_session():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "find", "spare office key", "--no-raw"])
        assert rc == 0 and out.startswith("[PRIVATE] note:secret"), out
        rc, out, _ = run(["--config", c, "find", "spare office key", "--public"])
        assert rc == 1 and "secret" not in out, (rc, out)
        rc, out, _ = run(["--config", c, "find", "green tea brews", "--public"])
        assert rc == 1 and "note:tea" not in out, (rc, out)
        rc, out, _ = run(["--config", c, "find", "toaster crumbs tray", "--public"])
        assert "RAW" not in out, "--public must not print raw words"
        assert run(["--config", c, "get", "note:secret", "--public"])[0] == 1


def t_cli_check_and_leak_scan():
    with tempfile.TemporaryDirectory() as d:
        terms = write(d, "outside/terms.txt", "# a comment\nparaffin\nzebra\nmug\n")
        c = profile(d, {"terms_file": "../outside/terms.txt"})
        rc, out, _ = run(["--config", c, "check"])
        leaks = [ln for ln in out.splitlines() if ln.startswith("LEAK:")]
        assert rc == 1 and "check: FAIL" in out, (rc, out)
        assert "LEAK: rules.md:3 term #2" in leaks and "LEAK: notes/b.md:5 term #4" in leaks, leaks
        assert not any(w in out for w in ("paraffin", "zebra", "mug")), "the scan printed a term"
        write(d, "p/rules.md", "| Id | Words |\n|---|---|\n| K-1 | A paraffiny smell is fine. |\n")
        write(d, "p/work.md", "W-1 | open | 2026-05-01 | Buy lemons\n")
        write(d, "p/notes/b.md", "---\nname: secret\nprivate: true\n---\nThe key is elsewhere.\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "leak scan: 0 hit(s), 3 term(s)" in out and "check: PASS" in out, (rc, out)  # whole words
        os.remove(terms)
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "cannot be read" in out, (rc, out)
        c2 = profile(d, {"terms_file": "terms_inside.txt"})
        write(d, "p/terms_inside.txt", "lemons\n")
        rc, _, err = run(["--config", c2, "check"])
        assert rc == 2 and "OUTSIDE" in err, (rc, err)


def t_cli_check_finds_bad_records():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        write(d, "p/work.md", "W-1 | superseded | 2026-05-01 | old\nW-1 | open | 2026-05-02 | dup a\nW-1 | open | x | dup b\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "NOBY: 1" in out and "DUP: 1  ids: W-1" in out, (rc, out)


def t_cli_test_scoring():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        write(d, "p/q.tsv", "# comment\ndirect\tlantern trimming paraffin\tK-1\nreworded\thot drink temperature\tnote:tea"
              "\tgreen tea brews\nnone\tsubmarine periscope\t\n")
        rc, out, _ = run(["--config", c, "test"])
        assert rc == 0 and out.splitlines()[-1].startswith("direct 1/1, reworded 1/1, none 1/1"), (rc, out)
        write(d, "p/q.tsv", "direct\tlantern trimming paraffin\tK-1\nnone\tgreen tea brews\t\n")
        rc, out, _ = run(["--config", c, "test"])
        assert rc == 1 and "MISS | line 2 | none" in out and out.rstrip().endswith("FAIL"), (rc, out)
        write(d, "p/q.tsv", "maybe\tq\tK-1\n")
        assert run(["--config", c, "test"])[0] == 2


def t_example_profiles_score():
    for name in ("crew", "triage"):
        cfgp = os.path.join(KIT, "examples", "recall", name, "config.json")
        r = subprocess.run([sys.executable, "-m", "wrightcrew.recall.cli", "--config", cfgp, "test"], cwd=KIT,
                           capture_output=True, text=True, timeout=120)
        last = r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr
        assert r.returncode == 0 and last.endswith("PASS"), (name, r.returncode, last)
        assert "none 5/5" in last and sum(int(x.split("/")[1]) for x in last.split(", ")[:2] if "/" in x) == 13, last
        rc, out, _ = run(["--config", cfgp, "check"])
        assert rc == 0 and "check: PASS" in out, (name, out)


# ---------------------------------------------------------------- fix round 1 (check report findings)
def t_i1_session_src_not_dead():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        write(d, "p/notes/c.md", "---\nname: said\nsrc: abcd1234@2026-05-01 14:02\n---\nThe porch light stays on.\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "DEAD-SRC: 0" in out, (rc, out)
        assert not record.dead_src("abcd1234@2026-05-01 14:02", d) and record.dead_src("gone.md:3", d)


def t_i2_leak_scan_no_silent_gap():
    with tempfile.TemporaryDirectory() as d:
        write(d, "outside/terms.txt", "paraffin\n")
        c = profile(d, {"terms_file": "../outside/terms.txt"})
        write(d, "p/rules.md", "| Id | Words |\n|---|---|\n| K-1 | Lanterns are trimmed. |\n")
        write(d, "p/work.md", "W-1 | open | 2026-05-01 | Buy lemons\n")
        write(d, "p/big.txt", ("filler line\n" * 380000) + "the paraffin is here\n")  # past 4 MB
        with open(os.path.join(d, "p", "wide.txt"), "w", encoding="utf-16") as f:
            f.write("a UTF-16 line\nparaffin again\n")
        with open(os.path.join(d, "p", "blob.bin"), "wb") as f:
            f.write(b"\x89PNG\x00\x00\x01\x02 paraffin \x00\xff")
        rc, out, _ = run(["--config", c, "check"])
        leaks = [ln for ln in out.splitlines() if ln.startswith("LEAK:")]
        assert "LEAK: big.txt:380001 term #1" in leaks and "LEAK: wide.txt:2 term #1" in leaks, out
        assert "NOT SCANNED: blob.bin (binary)" in out and "1 not scanned" in out, out
        assert rc == 1 and "paraffin" not in out, (rc, out)


def t_leak_scan_one_pattern():
    """A clean file costs one search. The combined pattern finds exactly what the walk by line and term finds."""
    with tempfile.TemporaryDirectory() as d:
        terms = ["paraffin", "lamp oil", "a.b", "(x)", "oil", "c++", "\u00c9clair", "x|y"]
        write(d, "outside/terms.txt", "\n".join(terms) + "\n")
        write(d, "p/clean.txt", "paraffins lamp  oily aXb x y\nlamp\noils\n" * 50)
        write(d, "p/dirty.txt", "LAMP OIL\nparaffin,a.b\n(x) c++\n\u00e9clair\nx|y\x0bparaffin\n")
        cfg = {"root": os.path.join(d, "p"), "terms_file": os.path.join(d, "outside", "terms.txt")}
        calls, real = [], cli.word_re

        class Counted:
            def __init__(self, *w):
                self.w, self.p = w, real(*w)

            def search(self, text):
                calls.append((len(self.w), text))
                return self.p.search(text)

        cli.word_re = Counted
        try:
            out, ok = cli.leak_scan(cfg)
        finally:
            cli.word_re = real
        assert sum("paraffins" in t for _, t in calls) == 1, "a clean file is searched once"
        got = sorted(x for x in out if x.startswith("LEAK:"))
        want = sorted("LEAK: dirty.txt:%d term #%d" % x for x in ((1, 2), (1, 5), (2, 1), (2, 3), (3, 4), (3, 6), (4, 7), (5, 8), (6, 1)))
        assert got == want and not ok, (got, want)
        write(d, "outside/terms.txt", "# nothing here\n")
        out, ok = cli.leak_scan(cfg)
        assert ok and out == ["leak scan: 0 hit(s), 0 term(s), 2 file(s), 0 not scanned (0 binary, 0 unreadable)"], out


def t_leak_scan_git_timeout():
    with tempfile.TemporaryDirectory() as d:
        write(d, "outside/terms.txt", "paraffin\n")
        c = profile(d, {"terms_file": "../outside/terms.txt"})
        real = subprocess.run

        def slow(argv, *a, **kw):
            raise subprocess.TimeoutExpired(argv, kw["timeout"])

        subprocess.run = slow
        try:
            rc, out, err = run(["--config", c, "check"])
        finally:
            subprocess.run = real
        assert "leak scan: git did not list the files within 60 s; every file under the root is scanned instead" in out.splitlines(), out
        assert rc == 1 and "LEAK: rules.md:3 term #1" in out and "Traceback" not in out + err, (rc, out, err)


def t_i3_docs_say_read_side_in_kit():
    stale = ("the code is not in the kit yet", "no change to the kit's code", "A design only")
    for rel in ("README.md", "docs/guidance.md", "CHANGELOG.md", "docs/retrieval.md"):
        text = open(os.path.join(KIT, *rel.split("/")), encoding="utf-8").read()
        unreleased = text.split("\n## v")[0] if rel == "CHANGELOG.md" else text
        for s in stale:
            assert s not in unreleased, f"{rel} still says {s!r}"
    assert "wrightcrew/recall" in open(os.path.join(KIT, "README.md"), encoding="utf-8").read()


def t_m1_idf_pinned():
    recs = [rec("I-1", "decision", "alpha omega", time="2026-02-01"), rec("I-2", "decision", "zeta omega", time="2026-01-01")] + \
           [rec("I-F%d" % i, "decision", "alpha filler") for i in range(4)]
    hits = cli.rank(recs, "alpha zeta omega")
    assert [h.rec["id"] for h in hits] == ["I-2", "I-1"], [h.rec["id"] for h in hits]  # the rare word wins
    n, df_zeta = 6, 1
    idf = __import__("math").log(1 + (n - df_zeta + 0.5) / (df_zeta + 0.5))
    assert idf > 1.4 and hits[0].bm25 > hits[1].bm25, (idf, hits[0].bm25, hits[1].bm25)


def score_with(cfgp, weights=None, coverage=None):
    """The example's `test` verdict line under a mutated ranking (on the in-memory config only)."""
    cfg = cli.load_config(cfgp)
    if weights is not None:
        cfg["kind_weights"] = weights(cfg["kind_weights"])
    old = cli.COVERAGE
    try:
        if coverage is not None:
            cli.COVERAGE = coverage
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.cmd_test(None, cfg, cli.load_records(cfg))
    finally:
        cli.COVERAGE = old
    return rc, out.getvalue().strip().splitlines()[-1]


FLAT = lambda w: {k: 1.0 for k in w}  # noqa: E731
REVERSED = lambda w: {k: (2.3 - v if v != 1.0 else 1.0) for k, v in w.items()}  # noqa: E731  1.5 <-> 0.8, 1.25 -> 1.05


def t_m2_examples_discriminate():
    for name in ("crew", "triage"):
        cfgp = os.path.join(KIT, "examples", "recall", name, "config.json")
        assert score_with(cfgp)[0] == 0, (name, score_with(cfgp))
        for label, kw in (("flat weights", {"weights": FLAT}), ("reversed authority", {"weights": REVERSED}),
                          ("40 % threshold", {"coverage": 0.4})):
            rc, last = score_with(cfgp, **kw)
            assert rc == 1 and last.endswith("FAIL"), f"{name} still passes under {label}: {last}"


def t_m3_id_is_a_token():
    recs = [rec("RB-x-y", "canon", "steps to follow"), rec("Q-2", "canon", "steps to follow later")]
    hits = cli.rank(recs, "rb-x-y steps")
    assert hits and hits[0].rec["id"] == "RB-x-y" and hits[0].full, [(h.rec["id"], h.full) for h in hits]


def t_m4_terms_file_guard():
    with tempfile.TemporaryDirectory() as d:
        terms = write(d, "outside/terms.txt", "paraffin\n")
        c = profile(d, {"terms_file": "../outside/terms.txt",
                        "sources": [{"name": "t", "path": terms, "reader": "headings"}]})
        rc, _, err = run(["--config", c, "check"])
        assert rc == 2 and "terms file" in err, (rc, err)
        r = subprocess.run(["git", "init", "-q", d], capture_output=True, timeout=60)
        if r.returncode == 0:
            rc, _, err = run(["--config", profile(d, {"terms_file": "../outside/terms.txt"}), "check"])
            assert rc == 2 and "OUTSIDE" in err, (rc, err)


def t_m5_get_public_hides_private_chain():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        write(d, "p/work.md", "W-1 | superseded | 2026-05-01 | old way | note:secret\n")
        rc, out, _ = run(["--config", c, "get", "W-1", "--public"])
        assert rc == 0 and "secret" not in out, (rc, out)
        rc, out, _ = run(["--config", c, "get", "W-1"])
        assert "chain: W-1 -> note:secret" in out, out


def t_m9_inside_refuses_when_unsure():
    with tempfile.TemporaryDirectory() as d:
        assert cli.inside("bad\0path", d), "an unresolvable path must count as inside"
        assert cli.inside(os.path.join(d, "x", "..", "y"), d) and not cli.inside(os.path.dirname(d), d)


TERM = "zanzibarite"


def make_link(link, target):
    try:
        os.symlink(target, link, target_is_directory=True)
        return True
    except (OSError, NotImplementedError, AttributeError):
        pass
    if os.name == "nt":
        return subprocess.run(["cmd", "/c", "mklink", "/J", link, target], capture_output=True,
                              timeout=60).returncode == 0
    return False


def drop_link(link):
    try:
        os.rmdir(link)
    except OSError:
        os.unlink(link)


def t_n3_guard_follows_a_link_or_junction():
    with tempfile.TemporaryDirectory() as d:
        real, link = os.path.join(d, "real"), os.path.join(d, "link")
        terms = write(d, "real/terms.txt", TERM + "\n")
        assert make_link(link, real), "could not make a link or a junction"
        try:
            assert cli.inside(os.path.join(link, "terms.txt"), real), "inside() missed the link"
            c = profile(d, {"terms_file": terms, "raw": [os.path.join(link, "terms.txt")]})
            rc, out, err = run(["--config", c, "find", TERM + " lamp"])
            assert rc == 2 and "terms file" in err and TERM not in out + err, (rc, out, err)
        finally:
            drop_link(link)


def t_n3_inside_refuses_on_error():
    real = os.path.realpath
    def boom(*a, **k):
        raise OSError("cannot resolve")
    with tempfile.TemporaryDirectory() as d:
        try:
            os.path.realpath = boom
            got = cli.inside(os.path.join(d, "x"), os.path.join(d, "y"))
        finally:
            os.path.realpath = real
        assert got is True, "an error while resolving must count as inside"


def t_terms_file_table():
    """Every reader type and every config key that can name a file, times five spellings: exit 2, term never shown."""
    rows, skipped = 0, []
    for key in ("pipe_lines", "headings", "notes", "table_rows", "raw", "questions", "src"):
        for how in ("direct", "dotdot", "case", "glob", "hardlink"):
            with tempfile.TemporaryDirectory() as d:
                terms = write(d, "outside/terms.txt", TERM + "\n" + TERM + " lamp oil\n")
                if how == "direct":
                    spelled = terms
                elif how == "dotdot":
                    spelled = os.path.join(d, "p", "..", "outside", "terms.txt")
                elif how == "case":
                    spelled = os.path.join(d, "outside", "TERMS.TXT")
                    if not os.path.exists(spelled):
                        skipped.append("%s/%s (case-sensitive file system)" % (key, how))
                        continue
                elif how == "glob":
                    if key in ("src", "questions"):
                        continue  # a src pointer and the question file are never globs
                    spelled = os.path.join(d, "outside", "term?.txt")
                else:
                    spelled = os.path.join(d, "p", "linked.txt")
                    os.makedirs(os.path.dirname(spelled), exist_ok=True)
                    try:
                        os.link(terms, spelled)
                    except (OSError, AttributeError, NotImplementedError):
                        skipped.append("%s/%s (no hard links here)" % (key, how))
                        continue
                if key in ("raw", "questions"):
                    extra = {"raw": [spelled]} if key == "raw" else {"questions": spelled}
                elif key == "src":
                    extra = {}
                else:
                    extra = {"sources": [{"name": "t", "path": spelled, "reader": key, "id_pattern": "[a-z]+"}]}
                c = profile(d, dict({"terms_file": "../outside/terms.txt"}, **extra))
                if key == "src":  # a record whose src points at the terms file
                    write(d, "p/work.md", "W-1 | open | 2026-05-01 | Buy lemons | - | src=%s:1\n" % spelled)
                    with open(c, encoding="utf-8") as fh:
                        cfg = json.load(fh)
                    cfg["sources"][1]["columns"] = ["status", "time", "text", "by", "keys"]
                    write(d, "p/config.json", json.dumps(cfg))
                argvs = [["check"]] if key == "src" else [["get", "K-1"], ["find", TERM + " lamp oil"], ["check"],
                                                         ["test"], ["find", TERM + " lamp oil", "--public"]]
                for argv in argvs:
                    rc, out, err = run(["--config", c] + argv)
                    assert rc == 2 and "terms file" in err and TERM not in out + err, (key, how, argv, rc, out, err)
                rows += 1
    for sk in skipped:
        print("SKIP terms table row " + sk)
    assert rows >= 25, (rows, skipped)


def t_public_by_construction():
    """--public drops private and session records at load: output and warnings are the same with or without one."""
    outs = []
    for with_private in (False, True):
        with tempfile.TemporaryDirectory() as d:
            c = profile(d)
            if not with_private:
                os.remove(os.path.join(d, "p", "notes", "b.md"))
            write(d, "p/work.md", "W-1 | superseded | 2026-05-01 | the old pump rule for lanterns | note:secret\n")
            got = []
            for argv in (["find", "old pump rule", "--public"], ["find", "spare office key", "--public"],
                         ["find", "note:secret", "blue", "--public"], ["get", "W-1", "--public"],
                         ["get", "note:secret", "--public"]):
                got.append(run(["--config", c] + argv))
            outs.append(got)
    assert outs[0] == outs[1], (outs[0], outs[1])
    rc, out, _ = outs[1][0]
    assert rc == 0 and out.strip().endswith("-> replaced (not public)") and "secret" not in out, (rc, out)
    assert outs[1][1][0] == 1 and outs[1][4][0] == 1, outs[1]


def t_priv_ref_fails_check():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "PRIV-REF: 0" in out, (rc, out)
        write(d, "p/rules.md", "| Id | Date | Words |\n|---|---|---|\n"
              "| K-1 | 2026-01-01 | Lanterns are trimmed, see ref.NOTE:SECRET for why. |\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "PRIV-REF: 1  ids: K-1 text@" in out and "secret" not in out.lower(), (rc, out)


def t_same_file_hard_link_and_error():
    with tempfile.TemporaryDirectory() as d:
        terms = write(d, "terms.txt", TERM + "\n")
        other = write(d, "other.txt", "nothing\n")
        assert not cli.same_file(other, terms)
        link = os.path.join(d, "hl.txt")
        try:
            os.link(terms, link)
        except (OSError, AttributeError, NotImplementedError):
            print("SKIP same_file hard link (no hard links here)")
        else:
            assert cli.same_file(link, terms), "a hard link to the terms file must count as the terms file"
        real = os.path.realpath
        def boom(*a, **k):
            raise OSError("cannot resolve")
        try:
            os.path.realpath = boom
            got = cli.same_file(other, terms)
        finally:
            os.path.realpath = real
        assert got is True, "an error while comparing must refuse"


def t_n3_unreadable_file_fails_check():
    with tempfile.TemporaryDirectory() as d:
        write(d, "outside/terms.txt", TERM + "\n")
        c = profile(d, {"terms_file": "../outside/terms.txt"})
        write(d, "p/locked.txt", "a file the scan cannot open\n")
        real = open
        def locked(path, *a, **k):
            if os.path.basename(str(path)) == "locked.txt":
                raise PermissionError(path)
            return real(path, *a, **k)
        try:
            cli.open = locked  # shadows the builtin inside cli only
            rc, out, _ = run(["--config", c, "check"])
        finally:
            del cli.open
        assert rc == 1 and "NOT SCANNED: locked.txt (cannot be read)" in out and "check: FAIL" in out, (rc, out)


def t_priv_ref_session_id_and_by():
    """PRIV-REF covers session ids (note:tea is a session note) and the `by` field, not only private text."""
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        write(d, "p/rules.md", "| Id | Date | Words |\n|---|---|---|\n"
              "| K-1 | 2026-01-01 | Lanterns are trimmed, as (note:tea) says. |\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "PRIV-REF: 1  ids: K-1 text@" in out and "tea" not in out, ("session id", rc, out)
        write(d, "p/rules.md", "| Id | Date | Words |\n|---|---|---|\n| K-1 | 2026-01-01 | Lanterns are trimmed. |\n")
        write(d, "p/work.md", "W-1 | superseded | 2026-05-01 | the old pump rule | note:tea\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "PRIV-REF: 1  ids: W-1 by" in out and "tea" not in out, ("by", rc, out)


def t_public_stderr_names_no_private_file():
    """Under --public, reading warnings (MISSING, SKIPPED) are not printed, so stderr names no private file."""
    errs = []
    for with_private in (False, True):
        with tempfile.TemporaryDirectory() as d:
            extra = {}
            if with_private:
                write(d, "p/notes/hush-plan.md", "---\nname: hush\nprivate: true\n---\n")  # no body: SKIPPED
                extra = {"sources": json.load(open(profile(d), encoding="utf-8"))["sources"] +
                         [{"name": "hush-source", "path": "gone/*.md", "reader": "notes", "privacy": "private"}]}
            c = profile(d, extra)
            rc, out, err = run(["--config", c, "find", "lanterns trimmed paraffin", "--public"])
            errs.append(err)
            assert "hush" not in out + err, (rc, out, err)
    assert errs[0] == errs[1], errs
    with tempfile.TemporaryDirectory() as d:  # without --public the warnings still show
        write(d, "p/notes/hush-plan.md", "---\nname: hush\nprivate: true\n---\n")
        rc, out, err = run(["--config", profile(d), "find", "lanterns trimmed paraffin"])
        assert "SKIPPED:" in err and "hush-plan" in err, err


def t_n6_dead_src_with_at_sign():
    with tempfile.TemporaryDirectory() as d:
        assert record.dead_src("docs/a@b.md:5", d), "a path holding @ is still a path"
        assert not record.dead_src("abcd1234@2026-05-01 14:02", d)


# ---------------------------------------------------------------- RECALL-PORT-2: stored phrases and the reword line
def aka_profile(d, aka_text=None, extra=None):
    """The small profile, plus a phrase file `p/aka.tsv` when aka_text is given."""
    if aka_text is None:
        return profile(d, extra)
    write(d, "p/aka.tsv", aka_text)
    return profile(d, dict({"aka": "aka.tsv"}, **(extra or {})))


def t_aka_absent_is_old_behaviour():
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        assert all("aka" not in r for r in cli.load_records(cli.load_config(c))), "no aka key must add no field"
        rc, out, err = run(["--config", c, "check"])
        assert rc == 0 and "aka" not in out.lower() and "aka" not in err.lower(), (rc, out, err)
        argvs = (["find", "lanterns trimmed paraffin", "--why"], ["find", "lanterns trimmed lemon", "--no-raw"],
                 ["find", "submarine periscope polish"], ["get", "K-1"], ["test"])
        write(d, "p/q.tsv", "direct\tlantern trimming paraffin\tK-1\nnone\tsubmarine periscope\t\n")
        before = [run(["--config", c] + a) for a in argvs]
        assert "| aka" not in before[0][1], before[0]
        c2 = aka_profile(d, "# only a comment\n\n")  # a key with no phrases changes no result
        after = [run(["--config", c2] + a) for a in argvs]
        assert after[:4] == before[:4], (after, before)
        strip = lambda r: (r[0], r[1].rsplit("slowest", 1)[0])  # noqa: E731  the timing differs run to run
        assert strip(after[4]) == strip(before[4]), (after[4], before[4])


def t_aka_words_match_and_score():
    with tempfile.TemporaryDirectory() as d:
        c = aka_profile(d, "K-1\tlamp wick care, oil lamp upkeep\nk-1\tlantern maintenance\nnote:tea\thot drink heat\n")
        recs = {r["id"]: r for r in cli.load_records(cli.load_config(c))}
        assert recs["K-1"]["aka"] == ["lamp wick care", "oil lamp upkeep", "lantern maintenance"], recs["K-1"]
        assert recs["K-1"]["text"] == "Lanterns are trimmed every month with plain paraffin.", "text must not change"
        rc, out, _ = run(["--config", c, "find", "lamp wick care", "--why"])
        assert rc == 0 and out.startswith("K-1 | ruling") and "match 3/3" in out and out.rstrip().endswith("| aka 3"), out
        assert "wick" not in out.split("| score")[0] and "Lanterns are trimmed" in out, "the snippet showed a phrase"
        rc, out, _ = run(["--config", c, "find", "lanterns wick", "--why"])  # one own word, one phrase word
        assert rc == 0 and out.rstrip().endswith("| aka 1"), out
        rc, out, _ = run(["--config", c, "find", "lanterns trimmed paraffin", "--why"])
        assert rc == 0 and "| aka" not in out, "a hit that needed no phrase word must not say aka"
        rc, out, _ = run(["--config", c, "find", "hot drink heat", "--no-raw"])
        assert rc == 0 and out.startswith("note:tea") and "Green tea brews" in out and "drink" not in out, out
        bare = cli.rank([rec("Z-1", "decision", "alpha beta")], "alpha beta gamma")
        with_aka = cli.rank([dict(rec("Z-1", "decision", "alpha beta"), aka=["gamma delta"])], "alpha beta gamma")
        assert not bare[0].full and with_aka[0].full and with_aka[0].aka == 1, (bare, with_aka)
        assert with_aka[0].bm25 != bare[0].bm25, "phrase words must count in BM25 (length and match)"


def t_aka_check_rules():
    with tempfile.TemporaryDirectory() as d:
        c = aka_profile(d, "# phrases\nK-1\tlamp wick care, oil lamp upkeep\nK-1\tlantern maintenance, wick trim\n"
                           "NOPE-9\tghost record words\nnote:tea\tone two three four five six seven\nno tab here\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "check: FAIL" in out, (rc, out)
        for want in ("aka: 6 phrase(s) on 3 id(s) in aka.tsv", "AKA-FORMAT: 1  lines: line 6", "AKA-NOID: 1  ids: nope-9",
                     "AKA-MANY: 1  ids: K-1", "AKA-LONG: 1  ids: note:tea"):
            assert want in out.splitlines(), (want, out)
        c = aka_profile(d, "K-1\tlamp wick care, oil lamp upkeep, lantern maintenance\nnote:tea\tone two three four five six\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "AKA-MANY: 0" in out and "AKA-LONG: 0" in out and "check: PASS" in out, (rc, out)
        os.remove(os.path.join(d, "p", "aka.tsv"))
        rc, out, err = run(["--config", c, "check"])
        assert rc == 1 and "aka: aka.tsv cannot be read: check not passed" in out and "MISSING: aka" in err, (rc, out, err)


def t_aka_outside_root_refused():
    with tempfile.TemporaryDirectory() as d:
        write(d, "elsewhere/aka.tsv", "K-1\tlamp wick care\n")
        for spelled in ("../elsewhere/aka.tsv", os.path.join(d, "elsewhere", "aka.tsv"), "."):
            c = profile(d, {"aka": spelled})
            for argv in (["find", "lamp wick care"], ["check"], ["get", "K-1"]):
                rc, out, err = run(["--config", c] + argv)
                assert rc == 2 and "INSIDE the root" in err and out == "", (spelled, argv, rc, out, err)
                assert cli.REWORD_LINE not in err, "a refused run never prints the reword line"


def t_aka_private_term_refused():
    with tempfile.TemporaryDirectory() as d:
        write(d, "outside/terms.txt", "# list\n" + TERM + "\n")
        c = aka_profile(d, "K-1\tlamp wick care\nW-1\t%s lamp oil\n" % TERM, {"terms_file": "../outside/terms.txt"})
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "LEAK: aka.tsv:2 term #2" in out and TERM not in out, (rc, out)
        if subprocess.run(["git", "init", "-q", os.path.join(d, "p")], capture_output=True, timeout=60).returncode == 0:
            write(d, "p/.gitignore", "aka.tsv\n")  # git ignores it; the leak scan still reads it
            rc, out, _ = run(["--config", c, "check"])
            assert rc == 1 and "LEAK: aka.tsv:2 term #2" in out and TERM not in out, ("ignored", rc, out)
        else:
            print("SKIP aka leak scan of a git-ignored phrase file (no git)")
    with tempfile.TemporaryDirectory() as d:
        terms = write(d, "outside/terms.txt", TERM + " lamp oil\n")
        c = profile(d, {"terms_file": "../outside/terms.txt", "aka": "aka.tsv"})
        try:
            os.link(terms, os.path.join(d, "p", "aka.tsv"))
        except (OSError, AttributeError, NotImplementedError):
            print("SKIP aka as a hard link to the terms file (no hard links here)")
            return
        for argv in (["find", TERM + " lamp oil"], ["check"], ["test"]):
            rc, out, err = run(["--config", c] + argv)
            assert rc == 2 and "terms file" in err and TERM not in out + err, (argv, rc, out, err)


def t_aka_priv_when_published():
    with tempfile.TemporaryDirectory() as d:
        c = aka_profile(d, "K-1\tlamp wick care\nnote:secret\tspare door key spot\nnote:tea\thot drink heat\n")
        top = cli.git_top(os.path.join(d, "p"))
        if top:
            print("SKIP AKA-PRIV outside git (the temp folder is inside a git work tree)")
        else:
            rc, out, _ = run(["--config", c, "check"])
            assert rc == 0 and "AKA-PRIV: 0 (the phrase file is in no git work tree: not judged)" in out, (rc, out)
        if subprocess.run(["git", "init", "-q", os.path.join(d, "p")], capture_output=True, timeout=60).returncode != 0:
            print("SKIP AKA-PRIV in a git work tree (no git)")
            return
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 1 and "AKA-PRIV: 2  lines: line 2, line 3" in out.splitlines() and "secret" not in out, (rc, out)
        write(d, "p/.gitignore", "aka.tsv\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "AKA-PRIV: 0" in out.splitlines(), ("ignored = not published", rc, out)
        rc, out, _ = run(["--config", c, "find", "spare door key", "--public"])  # a dropped record shows no phrase
        assert rc == 1 and "secret" not in out and "door" not in out, (rc, out)


def t_reword_line():
    line = cli.REWORD_LINE
    assert '"word word"' not in line and line.count('"<2-3 words>"') == 5, line
    assert "little or nothing found in the records" in line and "five" in line and "2 to 3 words" in line, line
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        for argv, want_rc in ((["find", "submarine periscope polish"], 1), (["find", "lanterns trimmed lemon", "--no-raw"], 3),
                              (["find", "toaster crumbs tray"], 3), (["find", "toaster crumbs tray", "--public"], 1)):
            rc, out, err = run(["--config", c] + argv)
            assert rc == want_rc and err.count(line) == 1 and line not in out, (argv, rc, out, err)
            assert out.rstrip().split("\n")[-1] in ("nothing found", cli.PARTIAL_LINE, cli.RAW_LINE), out
        rc, out, err = run(["--config", c, "find", "lanterns trimmed paraffin"])
        assert rc == 0 and line not in err, "a full hit never prints it"
        five = ["submarine periscope", "deep sea boat", "ocean dive gear", "hull rust paint", "sonar ping noise"]
        rc, out, err = run(["--config", c, "find"] + five)
        assert rc == 1 and line not in err, "five phrasings: the line is not printed again"
        rc, out, err = run(["--config", c, "find"] + five[:4])
        assert rc == 1 and line in err, "four phrasings still get it"
        rc, out, err = run(["--config", os.path.join(d, "none.json"), "find", "submarine periscope polish"])
        assert rc == 2 and line not in err, "a failed run (exit 2) never prints it"


def t_test_counts_phrase_only_rows():
    with tempfile.TemporaryDirectory() as d:
        write(d, "p/q.tsv", "direct\tlantern trimming paraffin\tK-1\nreworded\tcaring for the oil lamp\tK-1\tlamp wick care"
              "\toil lamp upkeep\nreworded\thot drink temperature\tnote:tea\tgreen tea brews\nnone\tsubmarine periscope\t\n")
        rc, out, _ = run(["--config", profile(d), "test"])
        assert rc == 1 and "reworded 1/2" in out and "reworded only by a phrase 0," in out, (rc, out)
        rc, out, _ = run(["--config", aka_profile(d, "K-1\tlamp wick care\n"), "test"])
        assert rc == 0 and "reworded 2/2" in out and "reworded only by a phrase 1," in out, (rc, out)


def t_examples_need_their_phrases():
    for name in ("crew", "triage"):
        cfgp = os.path.join(KIT, "examples", "recall", name, "config.json")
        cfg = cli.load_config(cfgp)
        rc, last = score_with(cfgp)
        assert rc == 0 and "reworded only by a phrase 3," in last, (name, last)
        bare = dict(cfg, aka="")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cli.cmd_test(None, bare, cli.load_records(bare))
        last = out.getvalue().strip().splitlines()[-1]
        assert rc == 1 and last.endswith("FAIL") and "reworded 2/5" in last, (name, "without phrases", last)
        recs = {r["id"].lower(): r for r in cli.load_records(cfg)}
        rows = [r for r in cli.read_questions(cfg["questions"]) if r[1] == "reworded"][-3:]
        for n, _, q, want, extra in rows:
            r = recs[sorted(want)[0]]
            own = {cli.stem(t) for t in cli.tokens(r["text"] + " " + r["id"] + " " + r["id"].replace("-", " "))}
            assert not own & {cli.stem(t) for t in cli.query_tokens(q)}, (name, n, "the question shares a word")
            assert len(extra) == 5 and all(2 <= len(x.split()) <= 3 for x in extra), (name, n, extra)
            assert q.lower() not in [p.lower() for p in r["aka"]], (name, n, "a phrase copies the question")
        for k, v in cli.read_aka(cfg["aka"])[0].items():
            assert len(v) <= 3 and all(len(p.split()) <= 6 for p, _ in v), (name, k, v)

def t_reword_line_counts_used_phrasings():
    line = cli.REWORD_LINE
    with tempfile.TemporaryDirectory() as d:
        c = profile(d)
        rc, out, err = run(["--config", c, "find", "lanterns trimmed lemon", "x", "y", "z", "w", "--no-raw"])
        assert rc == 3 and line in err, ("four one-word phrasings are skipped: 1 used", rc, err)
        same = ["deep sea boat"] * 5
        rc, out, err = run(["--config", c, "find"] + same)
        assert rc == 1 and line in err, ("five copies of one phrasing are 1 used", rc, err)
        rc, out, err = run(["--config", c, "find", "deep sea boats", "deep sea boat", "boat sea deep", "a", "b"])
        assert rc == 1 and line in err, ("plural, order and one-word copies still count once", rc, err)
        five = ["submarine periscope", "deep sea boat", "ocean dive gear", "hull rust paint", "sonar ping noise"]
        rc, out, err = run(["--config", c, "find"] + five + ["x"])
        assert rc == 1 and line not in err, ("five distinct used phrasings, plus a skipped one", rc, err)
    recs = [rec("Q-1", "decision", "alpha")]
    assert len(cli.used_phrasings(recs, ["alpha beta", "Alpha  Betas", "q-1", "zz"])) == 2
    assert len(cli.used_phrasings(recs, "zz")) == 1, "a single one-word query is still used"


def t_bom_dropped_by_the_reader():
    with tempfile.TemporaryDirectory() as d:
        bom = "\ufeff"
        c = aka_profile(d, bom + "K-1\tlamp wick care\n")
        rc, out, _ = run(["--config", c, "check"])
        assert rc == 0 and "AKA-NOID: 0" in out and bom not in out, (rc, out)
        rc, out, _ = run(["--config", c, "find", "lamp wick care"])
        assert rc == 0 and out.startswith("K-1 |"), (rc, out)
        write(d, "p/work.md", bom + "W-1 | open | 2026-05-01 | Buy paraffin for the lantern trimming run\n")
        write(d, "p/notes/a.md", bom + "---\nname: tea\ntype: lesson\n---\nGreen tea brews at eighty degrees.\n")
        recs = {r["id"]: r for r in cli.load_records(cli.load_config(c))}
        assert "W-1" in recs and recs["W-1"]["src"] == "work.md:1", sorted(recs)
        assert "note:tea" in recs and recs["note:tea"]["kind"] == "lesson", sorted(recs)

for n, f in [("record: one-line text, the per-record codes", t_record_checks),
             ("record: DUP and DEAD-SRC over the set", t_record_set_checks),
             ("reader pipe_lines: id pattern, columns, keys, supersede", t_reader_pipe_lines),
             ("reader headings: level, id pattern, fallback id", t_reader_headings),
             ("reader notes: front matter, private, supersede, text fields", t_reader_notes),
             ("reader table_rows: header, id column, status, date", t_reader_table_rows),
             ("readers by config: glob, missing path, unknown reader", t_reader_config_and_missing),
             ("rank: authority before freshness (L-60)", t_rank_authority_before_freshness),
             ("rank: newer only breaks a tie; superseded x0.5", t_rank_tie_newer_and_superseded),
             ("rank: 60 % coverage; full above partial", t_rank_coverage_and_partial),
             ("rank: one-word phrasing skipped unless an id", t_rank_one_word_phrasing_skipped),
             ("cli: exit codes 0/3/1/2, PARTIAL, RAW, --why, get", t_cli_exit_codes),
             ("cli: --public drops private and session records", t_cli_public_drops_private_and_session),
             ("cli: leak scan prints line numbers, never terms; terms file outside", t_cli_check_and_leak_scan),
             ("cli: check reports NOBY and DUP", t_cli_check_finds_bad_records),
             ("cli: test scores a question set; bad class refused", t_cli_test_scoring),
             ("examples: crew and triage profiles pass test and check", t_example_profiles_score),
             ("I1 a session src (id@date time) is not DEAD-SRC", t_i1_session_src_not_dead),
             ("I2 leak scan: past 4 MB and UTF-16 scanned; binaries reported as not scanned", t_i2_leak_scan_no_silent_gap),
             ("I3 docs say the read side is in the kit", t_i3_docs_say_read_side_in_kit),
             ("m1 the rare word outranks the common one (idf pinned)", t_m1_idf_pinned),
             ("m2 both examples fail under flat weights, reversed authority, 40 %", t_m2_examples_discriminate),
             ("m3 the whole id is a searchable token", t_m3_id_is_a_token),
             ("leak scan: one search for a clean file, the same hits as the walk by line and term", t_leak_scan_one_pattern),
             ("leak scan: git taking too long is one clear line, and every file is scanned", t_leak_scan_git_timeout),
             ("m4 terms file: refused as a source and inside the git repo", t_m4_terms_file_guard),
             ("m5 get --public never names a private replacement", t_m5_get_public_hides_private_chain),
             ("m9 inside() refuses when unsure", t_m9_inside_refuses_when_unsure),
             ("N3 the guard follows a link or junction", t_n3_guard_follows_a_link_or_junction),
             ("N3 inside() refuses on an error", t_n3_inside_refuses_on_error),
             ("N3 an unreadable file fails check", t_n3_unreadable_file_fails_check),
             ("N6 a dead path holding @ is still DEAD-SRC", t_n6_dead_src_with_at_sign),
             ("terms file: every reader and file key x 5 spellings -> exit 2, term never shown", t_terms_file_table),
             ("--public drops private and session records at load (same output either way)", t_public_by_construction),
             ("check: PRIV-REF when a public record cites a private id", t_priv_ref_fails_check),
             ("same_file: a hard link counts; an error refuses", t_same_file_hard_link_and_error),
             ("check: PRIV-REF flags a session id and a by field", t_priv_ref_session_id_and_by),
             ("--public: stderr names no private source or note", t_public_stderr_names_no_private_file),
             ("aka: no key = the old output; an empty phrase file changes nothing", t_aka_absent_is_old_behaviour),
             ("aka: phrase words match and score; snippet is the record's text; --why says aka N", t_aka_words_match_and_score),
             ("aka check: unknown id, 4 phrases, a 7-word phrase, a bad line, an unreadable file", t_aka_check_rules),
             ("aka: a phrase file outside root is refused (exit 2, no reword line)", t_aka_outside_root_refused),
             ("aka: a private term in the phrase file fails check; the terms file as aka is refused", t_aka_private_term_refused),
             ("aka check: AKA-PRIV only when git would publish the phrase file", t_aka_priv_when_published),
             ("reword line: on rc 1 and 3 under 5 phrasings; never on a full hit, 5 phrasings or exit 2", t_reword_line),
             ("test: counts reworded rows found only by a phrase", t_test_counts_phrase_only_rows),
             ("examples: the new reworded rows fail without phrases and pass with them", t_examples_need_their_phrases),
             ("reword line: counts phrasings used (distinct, after one-word skips), not arguments", t_reword_line_counts_used_phrasings),
             ("readers drop a leading BOM: phrase file, pipe_lines and notes", t_bom_dropped_by_the_reader),
             ("find: a miss with a shared word lists CLOSEST, exit 1", t_find_closest),
             ("find: CLOSEST fills the free places after PARTIAL", t_find_closest_free_places),
             ("find: CLOSEST never pushes a raw line out", t_find_closest_and_raw),
             ("find: nothing shared, full hit, --public and the byte limit", t_find_closest_guards)]:
    case(n, f)
for r, n in results: print(f"{r:<4} {n}")
print(f"{sum(r == 'ok' for r, _ in results)} ok / {sum(r == 'FAIL' for r, _ in results)} FAIL")
sys.exit(0 if all(r == "ok" for r, _ in results) else 1)
