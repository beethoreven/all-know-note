"""Notes straight from what the Evernote app keeps on this Mac: no export needed, as long as the app has
downloaded everything. Yields the same [EnexNote]s reading an export does.

A body is a Yjs document whose root "content" holds the ENML as elements. An attachment is a file named by its
MD5. ★ Only reads: the database is copied first (library.py), bodies and attachments are opened for reading.
"""

from __future__ import annotations

import hashlib
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path

from pycrdt import Doc, XmlElement, XmlFragment, XmlText

import library
from enex import EnexNote

HOME = Path.home() / "Library/Application Support/Evernote"


def enml(update: bytes) -> str:
    doc = Doc()
    doc.apply_update(update)
    root = doc.get("content", type=XmlFragment)
    top = [_element(c) for c in root.children if isinstance(c, XmlElement)]
    if len(top) != 1 or top[0].tag != "en-note":
        raise ValueError(f"a body with {len(top)} roots")
    return ET.tostring(top[0], encoding="unicode")


def _element(node: XmlElement) -> ET.Element:
    e = ET.Element(node.tag, {k: str(v) for k, v in node.attributes})
    last = None
    for child in node.children:
        if isinstance(child, XmlElement):
            last = _element(child)
            e.append(last)
        elif isinstance(child, XmlText):
            text = ""
            for insert, marks in child.diff():
                if not isinstance(insert, str) or marks:
                    raise ValueError("formatting kept in a way not seen before")
                text += insert
            if last is None:
                e.text = (e.text or "") + text
            else:
                last.tail = (last.tail or "") + text
        else:
            raise ValueError(f"unknown node {type(child).__name__}")
    return e


class LocalEvernote:
    def __init__(self, home: Path | None = None, database: Path | None = None):
        home = home or HOME
        self.library, attachments, self._tagged = library.open_copy(
            database or library.find(home / "conduit-storage"), self._extra)
        self.files: dict[str, list[tuple[str, str]]] = {}
        for note, md5, mime in attachments:
            self.files.setdefault(note, []).append((md5, mime))
        self._bodies: dict[str, Path] = {}
        self._blobs: dict[str, list[Path]] = {}
        for p in (home / "conduit-fs").rglob("*.dat"):
            if "internal_rteDoc" in p.parts:
                self._bodies[p.stem] = p
        # One folder per note, so a picture used in two notes is there twice.
        for p in (home / "resource-cache").rglob("*"):
            if p.suffix == "" and p.is_file():
                self._blobs.setdefault(p.name.lower(), []).append(p)

    @staticmethod
    def _extra(db: sqlite3.Connection):
        attachments = [(n, (h.hex() if isinstance(h, bytes) else str(h)).lower(), m or "") for n, h, m in db.execute(
            "SELECT parent_Note_id, dataHash, mime FROM Attachment WHERE isActive = 1 ORDER BY id")]
        return attachments, {r[0] for r in db.execute("SELECT DISTINCT Note_id FROM NoteTag")}

    def note(self, n: library.LibraryNote) -> EnexNote:
        problems, files, mimes, body = [], {}, {}, "<en-note/>"
        if n.id in self._tagged:
            problems.append("tags, which reading from this Mac doesn't cover")
        path = self._bodies.get(n.id)
        if path is None:
            problems.append("the body isn't on this Mac; open the note in Evernote")
        else:
            try:
                body = enml(path.read_bytes())
            except ValueError as e:
                problems.append(str(e))
        # Text copied from another note brings its pictures along, but their records stay with that note.
        listed = dict(self.files.get(n.id, []))
        for e in ET.fromstring(body).iter("en-media"):
            listed.setdefault(e.get("hash", ""), e.get("type", ""))
        for md5, mime in listed.items():
            data = self._blob(md5)
            if data is None:
                problems.append(f"an attachment isn't on this Mac ({mime}, {md5})")
            else:
                files[md5], mimes[md5] = data, mime
        return EnexNote(title=n.title, created=n.created, updated=n.updated, body=body, tags=[], remind_at=n.remind_at,
                        files=files, mimes=mimes, problems=problems)

    def _blob(self, md5: str) -> bytes | None:
        # The name is no proof of the content: a download may have broken off.
        for p in self._blobs.get(md5, []):
            data = p.read_bytes()
            if hashlib.md5(data).hexdigest() == md5:
                return data
        return None
