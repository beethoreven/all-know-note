"""What an ENEX export leaves out, read from the Evernote app's own database on this Mac: which notebook a note
is in, the stars, the default notebook, and whether a note has no title.

★ The database is copied first and only the copy is opened. Nothing of Evernote's is written to.
"""

from __future__ import annotations

import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

HOME = Path.home() / "Library/Application Support/Evernote/conduit-storage"


@dataclass
class Notebook:
    id: str
    name: str
    created: int
    starred: bool = False
    default: bool = False


@dataclass
class LibraryNote:
    id: str
    title: str
    untitled: bool
    created: int
    updated: int
    notebook: str | None
    starred: bool
    snippet: str
    remind_at: int | None = None


@dataclass
class Library:
    notebooks: dict[str, Notebook] = field(default_factory=dict)
    notes: list[LibraryNote] = field(default_factory=list)


def find(root: Path = HOME) -> Path:
    found = sorted(root.glob("**/UDB-*RemoteGraph.sql"), key=lambda p: p.stat().st_mtime)
    if not found:
        raise SystemExit("Evernote's database wasn't found. Is the Evernote app installed and signed in?")
    return found[-1]


def read(path: Path) -> Library:
    return open_copy(path)[0]


def open_copy(path: Path, extra=lambda db: ()) -> tuple:
    """The library, and what [extra] reads from the same copy."""
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "library.sql"
        for suffix in ("", "-wal"):
            if Path(f"{path}{suffix}").exists():
                shutil.copyfile(f"{path}{suffix}", f"{copy}{suffix}")
        db = sqlite3.connect(copy)
        try:
            return (_read(db), *extra(db))
        finally:
            db.close()


def _read(db: sqlite3.Connection) -> Library:
    stars = db.execute("SELECT source_Note_id, source_Notebook_id FROM Nodes_Shortcut").fetchall()
    notes, books = {s[0] for s in stars}, {s[1] for s in stars}
    default = db.execute("SELECT defaultNotebook_Notebook_id FROM Nodes_User").fetchone()
    out = Library()
    for id_, name, created in db.execute("SELECT id, label, created FROM Nodes_Notebook"):
        out.notebooks[id_] = Notebook(id_, name, int(created or 0), id_ in books, bool(default) and default[0] == id_)
    for r in db.execute("SELECT id, label, isUntitled, created, updated, parent_Notebook_id, snippet FROM Nodes_Note "
                        "WHERE deleted IS NULL ORDER BY created, id"):
        out.notes.append(LibraryNote(r[0], r[1] or "", bool(r[2]), int(r[3]), int(r[4]), r[5], r[0] in notes, r[6] or ""))
    return out
