"""Release check: AGENTS.md section 9 rule 5, automated (L-54: a number nobody re-measures goes stale).

  python tools/release_check.py                  # runs the six test files, then compares everything below
  python tools/release_check.py --counts smoke=42,run_lane=7,lane_summary=5,recall=49,ledger=77,gate=98   # skip the runs; use these case totals
  python tools/release_check.py --expect-tag     # after releasing: the tag for the CHANGELOG version must exist
  python tools/release_check.py --root DIR       # check another copy of the repo

It compares, and prints one PASS / FAIL / INFO line for each:
  1. version   the first `vX.Y.Z` in README "## Status" equals the newest numbered CHANGELOG heading;
               if the CHANGELOG starts with an "Unreleased" heading, the README Status says "Unreleased" too (and the reverse)
  2. lessons   every `L-01..L-NN` in README equals the last lesson id in docs/lessons.md; the ids run 1..NN without a gap
  3. tests     the README "**Tested.**" line, written exactly as
                 `tests/smoke_test.py`: N cases; `tests/test_run_lane.py`: N cases; `tests/test_lane_summary.py`: N cases;
                 `tests/test_recall.py`: N cases; `tests/test_ledger.py`: N cases; `tests/test_gate.py`: N cases
               equals the real totals (ok + FAIL + SKIP) from running the files, and no test FAILs
  4. tag       the tag of the newest numbered CHANGELOG version, when it exists, is annotated (`--expect-tag`: it must exist)
  5. subjects  every commit since the newest tag starts with `[CARD-ID] ` (rule 9.6)
Exit code 0 only if nothing FAILs. Needs Python 3.9+ and git; stdlib only.
"""
import argparse, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
TESTS = [("smoke", "tests/smoke_test.py"), ("run_lane", "tests/test_run_lane.py"), ("lane_summary", "tests/test_lane_summary.py"),
         ("recall", "tests/test_recall.py"), ("ledger", "tests/test_ledger.py"), ("gate", "tests/test_gate.py")]
SUBJECT_RE = re.compile(r"^\[[A-Za-z0-9][A-Za-z0-9._-]*\] ")
results = []


def report(status, name, detail=""):
    results.append(status)
    print(f"{status:<4} {name}: {detail}", flush=True)


def read(root, rel):
    with open(os.path.join(root, *rel.split("/")), encoding="utf-8") as f: return f.read()


def git(root, *args):
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout.strip()


def readme_status(readme):
    m = re.search(r"^## Status\s*$(.*?)(?=^## |\Z)", readme, re.S | re.M)
    return m.group(1) if m else ""


def changelog_headings(changelog):
    heads = re.findall(r"^## (.+?)\s*$", changelog, re.M)
    numbered = next((re.match(r"v(\d+\.\d+\.\d+)", h).group(1) for h in heads if re.match(r"v\d+\.\d+\.\d+", h)), None)
    return (heads[0] if heads else ""), numbered


def lesson_ids(text):
    return [int(x) for x in re.findall(r"^\| \*\*L-(\d+)\*\*", text, re.M)]


def run_suite(root, rel):
    r = subprocess.run([sys.executable, os.path.join(root, *rel.split("/"))], cwd=root, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=3600)
    m = None
    for m in re.finditer(r"(\d+) ok / (\d+) FAIL(?: / (\d+) SKIP)?", r.stdout): pass
    if not m: return None, f"no 'N ok / M FAIL' line in the output of {rel} (rc {r.returncode}): {r.stdout[-200:]!r} {r.stderr[-200:]!r}"
    ok, fail, skip = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
    return (ok, fail, skip), ""


def main(argv=None):
    ap = argparse.ArgumentParser(description="Wrightcrew release check")
    ap.add_argument("--root", default=os.path.dirname(HERE))
    ap.add_argument("--counts", help="skip the test runs: smoke=N,run_lane=N,lane_summary=N,recall=N,ledger=N,gate=N (total cases each)")
    ap.add_argument("--expect-tag", action="store_true")
    a = ap.parse_args(argv)
    results.clear()
    root = os.path.abspath(a.root)
    readme, changelog = read(root, "README.md"), read(root, "CHANGELOG.md")
    status = readme_status(readme)

    # 1. version
    top, numbered = changelog_headings(changelog)
    rv = re.search(r"\bv(\d+\.\d+\.\d+)\b", status)
    unreleased = top.lower().startswith("unreleased")
    if not rv or not numbered: report("FAIL", "version", f"cannot read a version (README status: {rv.group(1) if rv else None}, CHANGELOG: {numbered})")
    elif rv.group(1) != numbered: report("FAIL", "version", f"README status says v{rv.group(1)}, the newest numbered CHANGELOG entry is v{numbered}")
    elif unreleased != ("unreleased" in status.lower()):
        report("FAIL", "version", "CHANGELOG " + ("starts with Unreleased but the README Status does not say so" if unreleased else "has no Unreleased section but the README Status mentions one"))
    else: report("PASS", "version", f"README status v{numbered}" + (" + Unreleased" if unreleased else "") + " matches the CHANGELOG")

    # 2. lessons
    ids = lesson_ids(read(root, "docs/lessons.md")); last = ids[-1] if ids else 0
    if ids != list(range(1, last + 1)): report("FAIL", "lessons", f"lesson ids are not 1..{last} without gaps or repeats")
    else:
        claimed = sorted({int(x) for x in re.findall(r"L-01\.\.L-(\d+)", readme)})
        if claimed != [last]: report("FAIL", "lessons", f"README claims L-01..L-{claimed}; docs/lessons.md ends at L-{last}")
        else: report("PASS", "lessons", f"README range L-01..L-{last} matches docs/lessons.md")

    # 3. tests
    m = re.search(r"\*\*Tested\.\*\*(.*)", readme)
    tested = m.group(1) if m else ""
    claimed_counts = {}
    for key, rel in TESTS:
        mm = re.search(r"`" + re.escape(rel) + r"`: (\d+) cases", tested)
        claimed_counts[key] = int(mm.group(1)) if mm else None
    real = {}
    if a.counts:
        for kv in a.counts.split(","):
            k, _, v = kv.partition("="); real[k.strip()] = (int(v), 0, 0)
        real = {k: (v[0], 0, 0) for k, v in real.items()}
    for key, rel in TESTS:
        if a.counts:
            tot = real.get(key, (None,))[0]; fail = 0
            if tot is None: report("FAIL", f"tests {key}", "missing from --counts"); continue
        else:
            res, err = run_suite(root, rel)
            if res is None: report("FAIL", f"tests {key}", err); continue
            tot, fail = sum(res), res[1]
            print(f"     ({rel}: {res[0]} ok / {res[1]} FAIL / {res[2]} SKIP)", flush=True)
        if fail: report("FAIL", f"tests {key}", f"{rel} has {fail} FAIL")
        elif claimed_counts[key] is None: report("FAIL", f"tests {key}", f"README **Tested.** line has no '`{rel}`: N cases'")
        elif claimed_counts[key] != tot: report("FAIL", f"tests {key}", f"README says {claimed_counts[key]} cases; the suite has {tot}")
        else: report("PASS", f"tests {key}", f"{tot} cases, README agrees")

    # 4. tag, 5. subjects (need git)
    rc, _ = git(root, "rev-parse", "--git-dir")
    if rc != 0: report("INFO", "tag/subjects", "not a git checkout; skipped"); return finish()
    if numbered:
        rc, kind = git(root, "cat-file", "-t", f"refs/tags/v{numbered}")
        if rc != 0: (report("FAIL", "tag", f"tag v{numbered} does not exist") if a.expect_tag else report("INFO", "tag", f"no tag v{numbered} yet (expected before the release is tagged)"))
        elif kind != "tag": report("FAIL", "tag", f"v{numbered} is a lightweight tag; releases use annotated tags (rule 9.1)")
        else: report("PASS", "tag", f"v{numbered} is annotated")
    rc, base = git(root, "describe", "--tags", "--abbrev=0")
    if rc != 0: report("INFO", "subjects", "no tag to measure from; skipped")
    else:
        rc, out = git(root, "log", "--no-merges", "--format=%h %s", f"{base}..HEAD")
        bad = [ln for ln in out.splitlines() if ln and not SUBJECT_RE.match(ln.split(" ", 1)[1] if " " in ln else "")]
        if bad: report("FAIL", "subjects", f"{len(bad)} commit(s) since {base} do not start with [CARD-ID]: {bad[:3]}")
        else: report("PASS", "subjects", f"{len([x for x in out.splitlines() if x])} commit(s) since {base}, all start with [CARD-ID]")
    return finish()


def finish():
    ok = "FAIL" not in results
    print("RELEASE CHECK: " + ("PASS" if ok else "FAIL"), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
