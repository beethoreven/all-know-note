"""Reads an Evernote export (ENEX): one file per notebook."""

from __future__ import annotations

import base64
import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

KNOWN_NOTE_FIELDS = {"title", "created", "updated", "note-attributes", "content", "resource", "tag"}
KNOWN_NOTE_ATTRIBUTES = {"author", "source", "source-url", "source-application", "latitude", "longitude", "altitude",
                         "subject-date", "reminder-order", "reminder-time", "reminder-done-time", "content-class"}


@dataclass
class EnexNote:
    title: str
    created: int
    updated: int
    body: str
    tags: list[str]
    remind_at: int | None
    """Attachments by MD5."""
    files: dict[str, bytes]
    mimes: dict[str, str]
    problems: list[str] = field(default_factory=list)


def moment(text: str | None) -> int:
    return round(datetime.strptime(text, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def read_enex(path: Path) -> Iterator[EnexNote]:
    for _, e in ET.iterparse(path):
        if e.tag != "note":
            continue
        problems = [f"unknown part <{c.tag}> of a note" for c in e if c.tag not in KNOWN_NOTE_FIELDS]
        about = {c.tag: c.text or "" for c in e.findall("note-attributes/*")}
        problems += [f"unknown note attribute {k}" for k in about if k not in KNOWN_NOTE_ATTRIBUTES]
        files, mimes = {}, {}
        for r in e.findall("resource"):
            data = r.find("data")
            if data is None or data.get("encoding", "base64") != "base64":
                problems.append("attachment in an unknown encoding")
                continue
            raw = base64.b64decode(data.text or "")
            md5 = hashlib.md5(raw).hexdigest()
            files[md5], mimes[md5] = raw, r.findtext("mime") or ""
        created = moment(e.findtext("created"))
        remind = about.get("reminder-time")
        yield EnexNote(
            title=e.findtext("title") or "",
            created=created,
            updated=moment(e.findtext("updated")) if e.findtext("updated") else created,
            body=e.findtext("content") or "",
            tags=[c.text or "" for c in e.findall("tag")],
            remind_at=moment(remind) if remind and not about.get("reminder-done-time") else None,
            files=files, mimes=mimes, problems=problems)
        e.clear()
