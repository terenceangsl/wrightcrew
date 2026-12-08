"""The ledger's config: every path, role name and id prefix comes from one JSON file. Relative paths are relative to
the config file's folder for `root` and `home`, and to `root` for `ledger` and `archive`.

  {"root": ".",                       the project folder; evidence paths and commits are looked up here
   "ledger": "LEDGER.md",             the ledger file
   "archive": "ledger_archive",       the folder for old closed lines
   "home": "~/.wrightcrew/my-project",  OUTSIDE root, the config folder and any git repo: the inbox, the seal, the log
   "user": "user",                    the role name of the person whose yes counts
   "roles": ["planner", "builder"],   the other role names allowed; leave it out to allow any one word
   "prefixes": {"ask": "A", "ruling": "R", "decision": "V", "park": "P"},
   "not_user": ["..."],               more text starts that mark a message as machine-written
   "untaken_minutes": 30, "aged_days": 7, "archive_days": 14}
Every key is optional. Without `home` it is ~/.wrightcrew/<root folder name>-<8 hex digits of the root path>.
"""
import hashlib, json, os, re
from pathlib import Path

from wrightcrew.recall.cli import inside

KINDS = ("ask", "ruling", "decision", "park")
PREFIXES = {"ask": "A", "ruling": "R", "decision": "V", "park": "P"}
NUMBERS = {"untaken_minutes": 30, "aged_days": 7, "archive_days": 14}
TEXTS = {"root": ".", "ledger": "LEDGER.md", "archive": "ledger_archive", "home": "", "user": "user"}
DAYS_MAX = 36500
ROLE_MAX = 40
# Tags that a harness puts into a message. One of these with no closing tag takes the rest of the message with it.
MACHINE_TAGS = frozenset((
    "pasted_content", "agent-message", "system-reminder", "cross-session-message", "peer-message", "scheduled-task", "task-notification",
    "side-sessions-event", "ci-monitor-event", "command-name", "command-message", "command-args", "local-command-stdout",
    "local-command-stderr", "local-command-caveat", "bash-input", "bash-stdout", "bash-stderr", "ide_selection", "ide_opened_file",
    "user-prompt-submit-hook", "new-diagnostics"))
WORD = re.compile(r"[A-Za-z0-9_.-]{1,%d}" % ROLE_MAX)


class Refuse(Exception):
    """A command that was not carried out; the message says why and that nothing was written."""


class BadConfig(Refuse):
    pass


def repo_top(folder):
    """The nearest folder at or above `folder` that holds a .git entry, or None. No git process: the hook must be quick."""
    for p in [Path(folder)] + list(Path(folder).parents):
        if (p / ".git").exists():
            return p
    return None


def misplaced(folder, *near):
    """True when a private folder is in a git repo, or in one of these folders or their repos."""
    guards = list(near) + [t for t in map(repo_top, near) if t]
    return bool(repo_top(folder)) or any(inside(str(folder), str(g)) for g in guards)


def plain(p):
    """Windows sometimes gives the long form of a path (two backslashes, a question mark, a backslash) while another process makes
    the folder. Paths are stored and compared, so only the usual form is used."""
    return "\\" + p[7:] if p.startswith("\\\\?\\UNC\\") else p[4:] if p.startswith("\\\\?\\") else p


class Config:
    def __init__(self, path):
        self.file = Path(path).expanduser().resolve()
        try:
            with open(self.file, encoding="utf-8-sig") as fh:
                d = json.load(fh)
        except (OSError, ValueError) as e:
            raise BadConfig("cannot read the config %s (%s)" % (path, e.__class__.__name__))
        if not isinstance(d, dict):
            raise BadConfig("the config must be a JSON object")
        known = set(TEXTS) | set(NUMBERS) | {"roles", "prefixes", "not_user"}
        if set(d) - known:
            raise BadConfig("unknown config key(s): %s" % ", ".join(sorted(set(d) - known)))
        for k, default in TEXTS.items():
            if not isinstance(d.get(k, default), str) or (k in d and not d[k].strip()):
                raise BadConfig("config key %s must be a text that is not empty" % k)
        for k, default in NUMBERS.items():
            v = d.get(k, default)
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise BadConfig("config key %s must be a whole number, 0 or more" % k)
            if k.endswith("_days") and v > DAYS_MAX:
                raise BadConfig("config key %s must be at most %d" % (k, DAYS_MAX))
            setattr(self, k, v)
        for k in ("roles", "not_user"):
            v = d.get(k, [])
            if not isinstance(v, list) or not all(isinstance(x, str) and x.strip() for x in v):
                raise BadConfig("config key %s must be a list of texts" % k)
        self.user, self.roles, self.not_user = d.get("user", "user"), list(d.get("roles", [])), tuple(d.get("not_user", []))
        if not all(WORD.fullmatch(r) for r in [self.user] + self.roles):
            raise BadConfig("a role name is one word (letters, digits, _ . -; at most %d characters)" % ROLE_MAX)
        own = d.get("prefixes", {})
        if not isinstance(own, dict) or set(own) - set(KINDS):
            raise BadConfig("config key prefixes maps %s to an id prefix" % ", ".join(KINDS))
        self.prefixes = dict(PREFIXES, **own)
        vals = list(self.prefixes.values())
        if not all(isinstance(v, str) and re.fullmatch(r"[A-Z][A-Z0-9]*", v) for v in vals) or len(set(vals)) != len(vals):
            raise BadConfig("id prefixes are capital letters and digits, and all four differ")
        base = self.file.parent
        self.root = self._at(d.get("root", "."), base)
        self.ledger = self._at(d.get("ledger", TEXTS["ledger"]), self.root)
        self.archive = self._at(d.get("archive", TEXTS["archive"]), self.root)
        if d.get("home"):
            self.home = self._at(d["home"], base)
        else:
            tag = hashlib.sha256(os.path.normcase(str(self.root)).encode("utf-8")).hexdigest()[:8]
            self.home = self._at("~/.wrightcrew/%s-%s" % (self.root.name or "root", tag), base)
        if misplaced(self.home, self.root, base):
            raise BadConfig("home must be OUTSIDE the root, the config folder and any git repo: it holds the user's "
                            "own words (home is %s)" % self.home)

    @staticmethod
    def _at(p, base):
        p = Path(os.path.expanduser(p))
        return Path(plain(os.path.realpath(str(p if p.is_absolute() else Path(base) / p))))

    def role_ok(self, name):
        """One word, and a known role when the config lists roles."""
        return bool(WORD.fullmatch(name)) and (not self.roles or name == self.user or name in self.roles)

    def need_role_name(self, name, what):
        if not self.role_ok(name):
            raise Refuse("%s %r is not a role name (%s)" % (
                what, name[:60], "one of: " + ", ".join([self.user] + self.roles) if self.roles
                else "one word: letters, digits, _ . -; at most %d characters" % ROLE_MAX))
        return name
