import base64
import hashlib
import io
import json
import sqlite3
import zipfile

import pytest
from PIL import Image

import convert
import library

CREATED, CREATED_MS = "20240102T030405Z", 1704164645000


def jpeg(colour="red", size=(3000, 4000), orientation=None):
    out = io.BytesIO()
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    exif[0x010F] = "Some camera"
    Image.new("RGB", size, colour).save(out, "JPEG", exif=exif)
    return out.getvalue()


def gif(frames=3):
    images = [Image.new("RGB", (40, 30), c) for c in ("red", "green", "blue")[:frames]]
    out = io.BytesIO()
    images[0].save(out, "GIF", save_all=True, append_images=images[1:], duration=100)
    return out.getvalue()


def md5(data):
    return hashlib.md5(data).hexdigest()


def note(title, body, *files, created=CREATED, extra=""):
    resources = "".join(f"<resource><data encoding=\"base64\">{base64.b64encode(f).decode()}</data><mime>{m}</mime>"
                        "<resource-attributes><file-name>x</file-name></resource-attributes></resource>" for f, m in files)
    return (f"<note><title>{title}</title><created>{created}</created><updated>{created}</updated><note-attributes>"
            f"<author>a</author></note-attributes>{extra}<content><![CDATA[<?xml version=\"1.0\" encoding=\"UTF-8\"?>"
            f"<!DOCTYPE en-note SYSTEM \"x\"><en-note>{body}</en-note>]]></content>{resources}</note>")


def media(f, mime="image/jpeg"):
    return f'<en-media hash="{md5(f)}" type="{mime}"/>'


@pytest.fixture
def mac(tmp_path):
    """Evernote's database and a folder of exports."""
    class Mac:
        source, out, database = tmp_path / "enex", tmp_path / "out", tmp_path / "UDB-1+RemoteGraph.sql"

        def __init__(self):
            self.source.mkdir()
            self.db = sqlite3.connect(self.database)
            self.db.executescript("""
                CREATE TABLE Nodes_Note (id, label, isUntitled, created, updated, deleted, parent_Notebook_id, snippet);
                CREATE TABLE Nodes_Notebook (id, label, created);
                CREATE TABLE Nodes_Shortcut (source_Note_id, source_Notebook_id);
                CREATE TABLE Nodes_User (defaultNotebook_Notebook_id);
                INSERT INTO Nodes_User VALUES ('b1');
                INSERT INTO Nodes_Notebook VALUES ('b1', '第一本', 5), ('b2', '食譜/甜點', 6);
                INSERT INTO Nodes_Shortcut VALUES ('n2', NULL), (NULL, 'b2');
            """)

        def has(self, id_, title, book="b1", created=CREATED_MS, untitled=0, snippet=""):
            self.db.execute("INSERT INTO Nodes_Note VALUES (?,?,?,?,?,NULL,?,?)",
                            (id_, title, untitled, created + 7, created + 7, book, snippet))
            self.db.commit()

        def export(self, name, *notes):
            (self.source / f"{name}.enex").write_text(
                f'<?xml version="1.0" encoding="UTF-8"?><en-export>{"".join(notes)}</en-export>', encoding="utf-8")

        def run(self, *args):
            return convert.main([str(self.source), str(self.out), "--library", str(self.database), *args])

        def package(self, name):
            with zipfile.ZipFile(self.out / f"{name}.zip") as z:
                return json.loads(z.read("data.json")), {n: z.read(n) for n in z.namelist() if n != "data.json"}

        @property
        def report(self):
            return (self.out / "report.txt").read_text(encoding="utf-8")

    return Mac()


def embeds(note):
    return [next(iter(op["insert"].items())) for op in json.loads(note["body"]) if isinstance(op["insert"], dict)]


def test_a_notebook_becomes_a_package_the_app_imports(mac):
    photo, moving = jpeg(), gif()
    mac.has("n1", "一")
    mac.has("n2", "二", "b2")
    mac.export("a", note("一", f"<div>字</div>{media(photo)}", (photo, "image/jpeg")))
    mac.export("b", note("二", media(moving, "image/gif"), (moving, "image/gif")))
    assert mac.run() == 0

    data, files = mac.package("第一本")
    assert list(data) == ["format_version", "default_notebook", "notebooks", "notes"]
    assert (data["default_notebook"], data["notebooks"][0]["id"], data["notebooks"][0]["starred"]) == ("default", "default", False)
    n = data["notes"][0]
    assert (n["title"], n["created_at"], n["starred"], n["notebook"]) == ("一", CREATED_MS, False, "default")
    kind, ref = embeds(n)[0]
    ref = json.loads(ref)
    assert (kind, ref["w"], ref["h"], ref["original"]["ext"], ref["original"]["bytes"]) == ("note_image", 660, 880, "jpg", len(photo))
    assert files[f"originals/{ref['original']['id']}.jpg"] == photo, "byte for byte"
    small = Image.open(io.BytesIO(files[f"images/{ref['id']}.jpg"]))
    assert (small.size, dict(small.getexif())) == ((660, 880), {}), "the preview says nothing about the camera"

    data, files = mac.package("食譜_甜點")
    assert "default_notebook" not in data
    assert (data["notebooks"][0]["name"], data["notebooks"][0]["starred"], data["notes"][0]["starred"]) == ("食譜/甜點", True, True)
    kind, ref = embeds(data["notes"][0])[0]
    ref = json.loads(ref)
    assert (kind, ref["ext"], ref["w"], ref["h"]) == ("note_animation", "gif", 40, 30)
    assert files[f"animations/{ref['id']}.gif"] == moving


def test_running_it_again_gives_the_same_names(mac):
    photo = jpeg()
    mac.has("n1", "一")
    mac.export("a", note("一", media(photo), (photo, "image/jpeg")))
    mac.run()
    first = mac.package("第一本")
    mac.run()
    assert mac.package("第一本") == first


def test_a_sideways_photo_is_shown_upright(mac):
    photo = jpeg(size=(400, 300), orientation=6)
    mac.has("n1", "一")
    mac.export("a", note("一", media(photo), (photo, "image/jpeg")))
    mac.run()
    ref = json.loads(embeds(mac.package("第一本")[0]["notes"][0])[0][1])
    assert (ref["w"], ref["h"]) == (300, 400)


def test_a_note_without_a_title_has_none(mac):
    mac.has("n1", "未命名", untitled=1)
    mac.export("a", note("未命名", "<div>字</div>"))
    mac.run()
    assert mac.package("第一本")[0]["notes"][0]["title"] == ""


def test_two_notes_of_the_same_title_and_second_are_told_apart_by_their_text(mac):
    mac.has("n1", "同", snippet="乙的內容")
    mac.has("n2", "同", snippet="甲的內容")
    mac.export("a", note("同", "<div>甲的內容</div>"), note("同", "<div>乙的內容</div>"))
    assert mac.run() == 0
    notes = mac.package("第一本")[0]["notes"]
    assert [n["starred"] for n in notes] == [True, False]
    assert len({n["id"] for n in notes}) == 2


@pytest.mark.parametrize("body, says", [("<table/>", "unknown element <table>"), ('<en-media hash="0" type="x"/>', "attachment missing")])
def test_anything_unknown_stops_it_and_nothing_is_written(mac, body, says):
    mac.has("n1", "一")
    mac.export("a", note("一", body))
    assert mac.run() == 1
    assert says in mac.report
    assert list(mac.out.glob("*.zip")) == []


def test_a_file_the_app_doesnt_know_stops_it(mac):
    mac.has("n1", "一")
    mac.export("a", note("一", media(b"%PDF-1.7"), (b"%PDF-1.7", "application/pdf")))
    assert mac.run() == 1
    assert "no picture or video" in mac.report


def test_what_needs_a_look_is_listed(mac):
    mac.has("n1", "一")
    mac.has("n3", "沒匯出的", snippet="內容")
    mac.export("a", note("一", "<div>字</div>", (b"clip", "application/x-clip")))
    assert mac.run() == 0
    assert "attachment the text doesn't use, left out (application/x-clip" in mac.report
    assert "第一本／沒匯出的：內容" in mac.report


def test_a_note_evernote_doesnt_know_stops_it(mac):
    mac.export("a", note("一", "<div>字</div>"))
    assert mac.run() == 1
    assert "isn't in Evernote's database" in mac.report


def test_the_check_notices_a_changed_text(mac, monkeypatch):
    mac.has("n1", "一")
    mac.export("a", note("一", "<div>字</div>"))
    real = convert.enml.Converter.convert
    monkeypatch.setattr(convert.enml.Converter, "convert", lambda self, body: real(self, body.replace("字", "別的")))
    assert mac.run() == 1
    assert "the text isn't the same" in mac.report


def test_evernotes_database_isnt_touched(mac):
    mac.has("n1", "一")
    before = mac.database.read_bytes()
    assert library.read(mac.database).notes[0].title == "一"
    assert mac.database.read_bytes() == before


def test_a_picture_that_was_broken_already_leaves_a_word_in_its_place(mac):
    good, broken = jpeg(), b"\xfd\xfd\xfd\xfd\x00\x10JFIF" + bytes(50)
    mac.has("n1", "一")
    mac.export("a", note("一", f"<div>前</div>{media(broken)}{media(good)}", (broken, "image/jpeg"), (good, "image/jpeg")))
    assert mac.run() == 0
    n = mac.package("第一本")[0]["notes"][0]
    assert "這張圖片在 Evernote 裡已經損壞" in n["body"]
    assert len(embeds(n)) == 1
    assert "broken in Evernote already" in mac.report
    assert "left out" not in mac.report


def test_reading_from_the_mac_gives_what_the_export_gives(mac, tmp_path, monkeypatch):
    """The same notes both ways, and what only this way shows: a picture whose record is another note's."""
    photo, other = jpeg(), jpeg("blue", (30, 20))
    body = f'<div>字<b>粗</b>後</div><div style="padding-left:80px">縮</div>{media(photo)}<div><br/></div>'
    mac.has("n1", "一")
    mac.has("n2", "二")
    mac.has("n3", "空白範本", None)
    mac.has("n4", "沒有歸屬", None)
    mac.db.executescript("CREATE TABLE Attachment (id, parent_Note_id, dataHash, mime, isActive); CREATE TABLE NoteTag (Note_id);")
    mac.db.execute("INSERT INTO Attachment VALUES (1, 'n1', ?, 'image/jpeg', 1), (2, 'n1', ?, 'image/jpeg', 1)", (md5(photo), md5(other)))
    mac.db.commit()
    home = tmp_path / "home"
    copied = f"<div>抄的</div>{media(other)}"
    for id_, text in (("n1", body + media(other)), ("n2", copied), ("n3", "<div><br/></div>"), ("n4", "<div>有字</div>")):
        p = home / "conduit-fs/x/internal_rteDoc/y" / f"{id_}.dat"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(yjs(f"<en-note>{text}</en-note>"))
    for f in (photo, other):
        p = home / "resource-cache/User1/n1" / md5(f)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(f)
        p.with_suffix(".meta").write_text("{}")
    monkeypatch.setattr("local.HOME", home)
    assert convert.main(["--local", str(mac.out), "--library", str(mac.database)]) == 0, mac.report
    here = {n["title"]: n for n in mac.package("第一本")[0]["notes"]}
    assert set(here) == {"一", "二", "沒有歸屬"}, "an empty template in no notebook is left out, and told"
    assert "空白範本: empty, left out" in mac.report
    assert len(embeds(here["二"])) == 1

    mac.export("a", note("一", body + media(other), (photo, "image/jpeg"), (other, "image/jpeg")),
               note("二", copied, (other, "image/jpeg")))
    assert mac.run() == 0
    for n in mac.package("第一本")[0]["notes"]:
        mine = here[n["title"]]
        assert (n["id"], n["body"]) == (mine["id"], mine["body"])
    assert {"indent": 2} in [op.get("attributes") for op in json.loads(here["一"]["body"])]


def yjs(xml):
    """The body as the Evernote app stores it."""
    import xml.etree.ElementTree as ET

    from pycrdt import Doc, XmlElement, XmlFragment, XmlText
    doc = Doc()
    doc["content"] = root = XmlFragment()

    def add(parent, e):
        node = parent.children.append(XmlElement(e.tag, dict(e.attrib)))
        if e.text:
            node.children.append(XmlText(e.text))
        for child in e:
            add(node, child)
            if child.tail:
                node.children.append(XmlText(child.tail))

    add(root, ET.fromstring(xml))
    return doc.get_update()
