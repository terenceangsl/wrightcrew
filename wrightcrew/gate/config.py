"""The gate's config, one JSON file. Relative paths are relative to its folder.

  {"ledger_config": "ledger.config.json",   the config of the ledger whose user decisions open this gate
   "home": "~/.wrightcrew/my-project-memory",   the queue, the log, the phrase file and the removed notes
   "notes": "~/.wrightcrew/my-project-memory/notes",   one file per note, and the index
   "index": "MEMORY.md"}                     the index file in the notes folder
Every key is optional. Without `home` it is the ledger's home plus "-memory"; without `notes` it is <home>/notes.
Home and notes must be OUTSIDE the project, the config folders and any git repo, as the ledger's home must.
"""
import json, os, re
from pathlib import Path

from wrightcrew.ledger.config import BadConfig, Config as LedgerConfig, misplaced
from wrightcrew.recall.cli import inside, under

TEXTS = ("ledger_config", "home", "notes", "index")
INDEX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,60}\.md")


def within(a, b):
    """True when folder a is b or lies in b. inside() says True when it is unsure, and it is unsure of a folder that is not there yet."""
    return inside(str(a), str(b)) if os.path.exists(str(b)) else a == b or under(str(a), str(b))


class Config:
    def __init__(self, path):
        self.file = Path(path).expanduser().resolve()
        try:
            with open(self.file, encoding="utf-8-sig") as fh:
                d = json.load(fh)
        except (OSError, ValueError, RecursionError) as e:
            raise BadConfig("cannot read the config %s (%s)" % (path, e.__class__.__name__))
        if not isinstance(d, dict):
            raise BadConfig("the config must be a JSON object")
        if set(d) - set(TEXTS):
            raise BadConfig("unknown config key(s): %s" % ", ".join(sorted(set(d) - set(TEXTS))))
        for k in d:
            if not isinstance(d[k], str) or not d[k].strip() or "\0" in d[k]:
                raise BadConfig("config key %s must be a text that is not empty" % k)
        self.index = d.get("index", "MEMORY.md")
        if not INDEX.fullmatch(self.index):
            raise BadConfig("config key index must be a plain file name that ends in .md")
        base, at = self.file.parent, LedgerConfig._at
        self.ledger = LedgerConfig(at(d.get("ledger_config", "ledger.config.json"), base))
        self.home = at(d.get("home") or str(self.ledger.home) + "-memory", base)
        self.notes = at(d.get("notes") or str(self.home / "notes"), base)
        for name, p in (("home", self.home), ("notes", self.notes)):
            if misplaced(p, base, self.ledger.root, self.ledger.file.parent):
                raise BadConfig("%s must be OUTSIDE the project, the config folders and any git repo: it holds private notes "
                                "(%s is %s)" % (name, name, p))
            if within(p, self.ledger.home) or within(self.ledger.home, p):
                raise BadConfig("%s and the ledger's home must be separate folders (%s is %s)" % (name, name, p))
        if within(self.home, self.notes) or within(self.notes, self.home / "removed"):
            raise BadConfig("home must not be the notes folder or lie in it, and notes must not lie in <home>/removed: a removed "
                            "note would still be read as a note")
