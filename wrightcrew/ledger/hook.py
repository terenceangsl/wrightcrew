"""Example hook for Claude Code's UserPromptSubmit event: save the user's message in the ledger's inbox.

  python wrightcrew/ledger/hook.py --config PATH        (the event's JSON arrives on stdin)
Wiring: examples/ledger/claude_settings.example.json and docs/ledger.md. What it prints goes to the session: one line
when earlier messages of this session are not triaged, and one line when a message could not be saved. It always
exits 0: a failing hook must never block the user.
"""
import json, sys
from pathlib import Path

WAIT = 1.0  # seconds to wait for a busy inbox; after that the message goes to the spool


def capture(config, raw):
    from wrightcrew.ledger import inbox
    from wrightcrew.ledger.config import Config
    from wrightcrew.ledger.store import Book
    data = json.loads(raw.decode("utf-8-sig", "replace"))
    text, session = data.get("prompt"), str(data.get("session_id") or "-")[:8]
    cfg = Config(config)
    if not isinstance(text, str) or not inbox.own_text(cfg, text):
        return ""  # nothing the user wrote
    Book(cfg).verify_home()
    n = inbox.add(cfg, text, session, "hook", WAIT)
    marks = inbox.marks(cfg)
    left = [r for r in inbox.rows(cfg) if r.get("session") == session and r["n"] != n and not marks.get(r["n"])]
    if not left:
        return ""
    return ("[ledger] %d earlier message(s) of the user in this session are not logged: %s. For each: `triage <n> <ID|none>` "
            "(first `add`, if it is an ask or a decision)."
            % (len(left), "; ".join('#%d "%s"' % (r["n"], " ".join(str(r.get("text")).split())[:60]) for r in left[-3:])))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        if len(argv) != 2 or argv[0] != "--config":
            raise ValueError("usage: hook.py --config PATH")
        out = capture(argv[1], sys.stdin.buffer.read())
    except Exception as e:  # never block the user, and never fail in silence
        out = "[ledger] the user's message was NOT saved in the inbox: %s: %s" % (e.__class__.__name__, " ".join(str(e).split())[:300])
    if out:
        print(out)
    return 0


if __name__ == "__main__":
    sys.path[0] = str(Path(__file__).resolve().parents[2])  # run by path: make the kit importable from any folder
    sys.exit(main())
