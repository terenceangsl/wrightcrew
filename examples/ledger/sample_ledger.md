# ledger format: 1
# ledger id: 0123456789abcdef
# One line per ask (A-), ruling (R-), user decision (V-) and parked idea (P-).
# WRITTEN ONLY BY wrightcrew.ledger. A hand edit breaks the seal: every write is refused until it is put right.
# Line: ID | status | kind | date | owner | text | key=value ...
# Status words: open, decided, done, superseded, parked.
A-0001 | done | ask | 2026-05-04 09:12 | builder | Compare two ways to show high tide | ev=notes/tide_report.md closed=2026-05-04 from=planner ack=2026-05-04 09:12 gate=user
V-0001 | decided | decision | 2026-05-04 09:12 | user | Show high tide in kitchen time? | default=no change veto=keep harbour time closed=2026-05-04 decided_by=user parent=A-0001 answer=yes inbox=1 quote=show it in kitchen time inbox_at=0
R-0001 | decided | ruling | 2026-05-04 09:12 | user | The clock shows high tide in kitchen time | src=V-0001 inbox=1 quote=show it in kitchen time
A-0002 | done | ask | 2026-05-04 09:12 | builder | Change the clock face to kitchen time | ev=notes/face_check.md closed=2026-05-04 parent=V-0001
P-0001 | parked | park | 2026-05-04 09:12 | user | Bigger digits on the clock | src=inbox 1
