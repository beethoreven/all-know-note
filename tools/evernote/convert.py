"""Turns Evernote notes into transfer packages the app can import.

    python convert.py --local <output folder> [--download]
    python convert.py <folder with .enex files> <output folder> [--library <database>] [--download]

--local reads what the Evernote app keeps on this Mac; everything has to be downloaded there. Otherwise the
notes come from exports, one ENEX file per notebook.

One package per notebook, in the format of an export of one notebook (docs/SPEC.md 3.4). `report.txt` next to
them lists what was converted and everything that needs a look. When a note uses something the tool has no
rule for, nothing is written at all and the report says what it was.

--download   try to get the pictures that are only a web address in the note
--library    Evernote's database, when it isn't where the app keeps it

The output holds private notes in the clear: keep it out of the repository, and delete it afterwards.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import urllib.request
import uuid
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path

import enml
from enex import EnexNote, read_enex
import library
import media

FORMAT_VERSION = 1
TITLE_MAX, TAG_MAX, TAGS_MAX, NOTEBOOK_MAX = 100, 20, 20, 30
# What the app calls the notebook that exists before the user makes any.
FIRST_NOTEBOOK = "default"


def download(url: str) -> bytes | None:
    if not url.startswith(("http://", "https://")):
        return None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
            return r.read(50 * 1024 * 1024)
    except Exception:  # Any reason is the same here: it can't be had.
        return None


class Run:
    def __init__(self, lib: library.Library, fetch=None):
        self.library, self.fetch = lib, fetch or (lambda url: None)
        self.problems: list[str] = []
        self.look: list[str] = []
        self.matched: set[str] = set()
        self.broken: set[str] = set()

    # ── Which note it is ───────────────────────────────────────

    def match(self, notes: list[EnexNote], where: str) -> list[library.LibraryNote | None]:
        """By title and creation time; the export has only whole seconds."""
        by: dict[tuple, list[library.LibraryNote]] = {}
        for n in self.library.notes:
            by.setdefault((n.title, n.created // 1000), []).append(n)
            by.setdefault(("", n.created // 1000), []).append(n)
        out: list[library.LibraryNote | None] = []
        for n in notes:
            second = n.created // 1000
            found = by.get((n.title, second)) or by.get(("", second)) or []
            found = [f for f in found if f.id not in self.matched]
            if len(found) > 1:
                text = enml.visible(n.body)
                found = [f for f in found if text.startswith(enml.squeeze(f.snippet)[:60])] or found
                same = {(enml.squeeze(f.snippet), f.notebook) for f in found}
                if len(same) > 1:
                    self.problems.append(f"{where}: 「{n.title}」 could be one of {len(found)} notes")
            if not found:
                self.problems.append(f"{where}: 「{n.title}」 ({n.created}) isn't in Evernote's database; "
                                     "open the Evernote app and let it sync, then export again")
                out.append(None)
                continue
            self.matched.add(found[0].id)
            out.append(found[0])
        return out

    # ── One notebook ───────────────────────────────────────────

    def export(self, path: Path, out: Path) -> str:
        notes = list(read_enex(path))
        known = self.match(notes, path.name)
        books = Counter(k.notebook for k in known if k)
        if len(books) != 1:
            self.problems.append(f"{path.name}: its notes are in {len(books)} notebooks")
            return f"{path.name}: not converted"
        return self.notebook(self.library.notebooks[next(iter(books))], notes, known, out)

    def local(self, source, out: Path) -> list[str]:
        """Every notebook. Notes in none go to the default one, unless there is nothing in them."""
        by: dict[str, list[library.LibraryNote]] = {b: [] for b in self.library.notebooks}
        default = next(b.id for b in self.library.notebooks.values() if b.default)
        done = []
        for n in self.library.notes:
            by.setdefault(n.notebook if n.notebook in self.library.notebooks else default, []).append(n)
        for id_, known in by.items():
            notes = []
            for n in [*known]:
                note = source.note(n)
                self.matched.add(n.id)
                if n.notebook not in self.library.notebooks:
                    empty = not note.files and not note.problems and not enml.visible(note.body)
                    self.look.append(f"（不在任何記事本）／{n.title}: " + ("empty, left out" if empty else "put into the default notebook"))
                    if empty:
                        known.remove(n)
                        continue
                notes.append(note)
            done.append(self.notebook(self.library.notebooks[id_], notes, known, out))
        return done

    def notebook(self, book: library.Notebook, notes: list[EnexNote], known: list, out: Path) -> str:
        files: dict[str, bytes] = {}
        converted = [c for n, k in zip(notes, known) if k and (c := self._note(n, k, book, files, f"{book.name}／{n.title}"))]
        data = {
            "format_version": FORMAT_VERSION,
            "default_notebook": FIRST_NOTEBOOK if book.default else None,
            "notebooks": [{"id": notebook_id(book), "name": book.name[:NOTEBOOK_MAX], "starred": book.starred,
                           "created_at": book.created, "changed_at": max(book.created, 1)}],
            "notes": converted,
        }
        if not book.default:
            del data["default_notebook"]
        target = out / f"{safe_name(book.name)}.zip"
        out.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w") as z:
            z.writestr("data.json", json.dumps(data, ensure_ascii=False, separators=(",", ":")), zipfile.ZIP_DEFLATED)
            for name, content in files.items():
                z.writestr(name, content, zipfile.ZIP_STORED)
        self._check(target, notes, converted, book.name)
        originals = [n for n in files if not n.startswith("images/")]
        return (f"{target.name}: {len(converted)} 則, {len(originals)} 個原檔, "
                f"{target.stat().st_size / 1024 / 1024:.1f} MB{'（星號）' if book.starred else ''}{'（預設）' if book.default else ''}")

    def _note(self, n: EnexNote, k: library.LibraryNote, book: library.Notebook, files: dict[str, bytes], where: str) -> dict | None:
        def embed(content: bytes, md5: str) -> dict | None:
            try:
                m = media.build(content, md5)
            except media.Broken:
                self.broken.add(md5)
                self.look.append(f"{where}: picture that is broken in Evernote already ({n.mimes[md5]}, {len(content)} bytes)")
                return enml.BROKEN
            except media.Unsupported as e:
                self.problems.append(f"{where}: {e}")
                return None
            files.update(m.files)
            return m.embed

        def picture(url: str) -> dict | None:
            if url.startswith("data:") and ";base64," in url:
                content = base64.b64decode(url.split(";base64,", 1)[1])
            else:
                content = self.fetch(url)
            if not content:
                return None
            try:
                m = media.build(content, hashlib.md5(content).hexdigest())
            except (media.Unsupported, media.Broken):
                return None  # An error page instead of the picture.
            files.update(m.files)
            return m.embed

        c = enml.Converter(lambda md5: embed(n.files[md5], md5) if md5 in n.files else None, picture)
        try:
            delta = c.convert(n.body)
        except ET.ParseError as e:
            self.problems.append(f"{where}: the body can't be read ({e})")
            return None
        self.problems += [f"{where}: {p}" for p in [*n.problems, *c.problems]]
        self.look += [f"{where}: {p}" for p in c.notes]
        for md5 in n.files.keys() - set(c.used):
            self.look.append(f"{where}: attachment the text doesn't use, left out ({n.mimes[md5]}, {len(n.files[md5])} bytes)")
        title = "" if k.untitled else " ".join(n.title.split())
        if len(title) > TITLE_MAX:
            self.problems.append(f"{where}: title longer than {TITLE_MAX}")
        if len(n.tags) > TAGS_MAX or any(len(t) > TAG_MAX for t in n.tags):
            self.problems.append(f"{where}: tags the app can't hold")
        if not title and not enml.plain(delta).strip() and not any(isinstance(op["insert"], dict) for op in delta):
            self.look.append(f"{where}: empty note")
        return {
            "id": str(uuid.uuid5(media.NAMESPACE, f"note:{k.id}")),
            "notebook": notebook_id(book),
            "title": title,
            "body": json.dumps(delta, ensure_ascii=False, separators=(",", ":")),
            "created_at": n.created,
            "updated_at": n.updated,
            "starred": k.starred,
            "tags": n.tags,
            "remind_at": n.remind_at,
        }

    # ── Checking what was written ──────────────────────────────

    def _check(self, package: Path, notes: list[EnexNote], converted: list[dict], book: str) -> None:
        """Reads the package back and compares it with the export: every text, every attachment, byte for byte."""
        with zipfile.ZipFile(package) as z:
            data = json.loads(z.read("data.json"))
            sums = {i.filename.split("/")[-1].split(".")[0]: hashlib.md5(z.read(i)).hexdigest()
                    for i in z.infolist() if i.filename != "data.json"}
        if len(data["notes"]) != len(notes):
            self.problems.append(f"{book}: {len(notes)} notes exported, {len(data['notes'])} written")
            return
        for n, m in zip(notes, data["notes"]):
            delta = json.loads(m["body"])
            mine = enml.squeeze(enml.plain(delta)).replace(enml.GONE_TEXT, "").replace(enml.squeeze(enml.BROKEN_TEXT), "")
            if mine != enml.visible(n.body):
                self.problems.append(f"{book}／{n.title}: the text isn't the same")
            got = []
            for op in delta:
                if not isinstance(op["insert"], dict) or "note_divider" in op["insert"]:
                    continue
                ref = json.loads(next(iter(op["insert"].values())))
                id_ = ref["original"]["id"] if "original" in ref else ref["id"]
                cover = ref.get("cover", ref["id"])
                if cover not in sums:
                    self.problems.append(f"{book}／{n.title}: a preview is missing")
                got.append(sums.get(id_))
            want = [h for e in enml.parse(n.body).iter("en-media") if (h := e.get("hash")) not in self.broken]
            linked = [g for g in got if g not in want]
            if [g for g in got if g in want] != want or None in got:
                self.problems.append(f"{book}／{n.title}: {len(want)} attachments in the text, "
                                     f"{len(got) - len(linked)} of them written")

    def missing(self) -> list[str]:
        """Notes Evernote has that no export held."""
        out = []
        for n in self.library.notes:
            if n.id not in self.matched:
                book = self.library.notebooks.get(n.notebook or "")
                out.append(f"{book.name if book else '（不在任何記事本）'}／{n.title}：{' '.join(n.snippet.split())[:80]}")
        return out


def notebook_id(book: library.Notebook) -> str:
    return FIRST_NOTEBOOK if book.default else str(uuid.uuid5(media.NAMESPACE, f"notebook:{book.id}"))


def safe_name(name: str) -> str:
    return "".join("_" if c in '\\/:*?"<>|' or ord(c) < 32 else c for c in name) or "_"


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("source", type=Path, nargs="?")
    args.add_argument("out", type=Path)
    args.add_argument("--local", action="store_true")
    args.add_argument("--library", type=Path)
    args.add_argument("--download", action="store_true")
    a = args.parse_args(argv)
    if a.local == (a.source is not None):
        args.error("give either a folder with .enex files or --local")
    fetch = download if a.download else None
    if a.local:
        from local import LocalEvernote
        source = LocalEvernote(database=a.library)
        run = Run(source.library, fetch)
        done = run.local(source, a.out)
    else:
        exports = sorted(a.source.glob("*.enex"))
        if not exports:
            raise SystemExit(f"no .enex files in {a.source}")
        run = Run(library.read(a.library or library.find()), fetch)
        done = [run.export(p, a.out) for p in exports]
    missing = run.missing()
    report = ["# 轉換結果", *done, "", f"# 沒有處理規則，或核對不一致（{len(run.problems)}）", *run.problems, "",
              f"# 請看一下（{len(run.look)}）", *run.look, "", f"# Evernote 裡有、匯出檔沒有的筆記（{len(missing)}）", *missing]
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "report.txt").write_text("\n".join(report) + "\n", encoding="utf-8")
    if run.problems:
        for p in a.out.glob("*.zip"):
            p.unlink()
        print(f"stopped: {len(run.problems)} problems, see {a.out / 'report.txt'}")
        return 1
    print(f"{len(done)} packages, {len(run.look)} things to look at, {len(missing)} notes not exported: "
          f"{a.out / 'report.txt'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
