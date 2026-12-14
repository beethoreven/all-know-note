"""Turns the body of an Evernote note (ENML) into the app's: a Quill Delta, as a list of insert operations.

★ Whatever isn't known is collected in `problems` and never dropped in silence. A note with a problem isn't
  converted until the rule for it is written here.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from html.entities import name2codepoint
from typing import Callable

BLOCKS = {"en-note", "div", "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "blockquote", "center"}
INLINE = {"span", "font", "b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a"}

# Styles that say nothing the app could show differently, or only how Evernote laid the page out.
IGNORED_STYLES = re.compile(
    r"^(--en-(naturalWidth|naturalHeight|chs|markholder|clipped-.*|viewAs|viewerProps|paragraph|nodeId|richlink|href)|--inversion-type-color|font-family|line-height|"
    r"white-space(-collapse)?|word-(break|wrap|spacing)|overflow(-wrap|-x|-y)?|letter-spacing|text-indent|margin.*|"
    r"padding(-(top|bottom|right|left))?|border.*|display|box-sizing|orphans|widows|float|width|height|"
    r"(min|max)-(width|height)|vertical-align|font-variant.*|text-transform|caret-color|text-size-adjust|"
    r"-webkit-.*|-en-.*|text-decoration-(color|style|thickness)|list-style.*|cursor|position|outline.*|"
    r"unicode-bidi|direction|font-stretch|font-kerning|font-feature-settings|font-size-adjust|"
    r"font-optical-sizing|font-variation-settings|text-wrap.*|top|left|right|bottom|opacity|tab-size)$")
IGNORED_ATTRIBUTES = {"class", "id", "lang", "dir", "title", "rev", "rel", "target", "name", "shape", "bgcolor",
                      "start", "type", "value", "clear", "xmlns"}

SIZES = [8, 10, 12, 14, 16, 18, 20]
DEFAULT_SIZE = 12
NAMED = {"black": (0, 0, 0), "white": (255, 255, 255), "red": (255, 0, 0), "blue": (0, 0, 255), "green": (0, 128, 0),
         "yellow": (255, 255, 0), "gray": (128, 128, 128), "grey": (128, 128, 128), "orange": (255, 165, 0)}


# What [Converter.media] answers for a picture that was broken already, and what the note says in its place.
BROKEN = {"broken": ""}
BROKEN_TEXT = "（這張圖片在 Evernote 裡已經損壞）"
GONE_TEXT = "（圖片已經失效）"


@dataclass
class Line:
    ops: list = field(default_factory=list)
    attributes: dict = field(default_factory=dict)


def parse(enml: str) -> ET.Element:
    body = re.sub(r"<\?xml[^>]*\?>|<!DOCTYPE[^>]*>", "", enml).strip()
    # XML knows five names; ENML may use all of HTML's.
    body = re.sub(r"&([A-Za-z]\w*);",
                  lambda m: m[0] if m[1] in ("amp", "lt", "gt", "quot", "apos") else chr(name2codepoint[m[1]]), body)
    return ET.fromstring(body)


def styles(e: ET.Element) -> dict[str, str]:
    out = {}
    for part in re.split(r";(?=(?:[^\"]*\"[^\"]*\")*[^\"]*$)", e.get("style", "")):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip() if k.strip().startswith("--") else k.strip().lower()] = v.strip()
    return out


def colour(value: str) -> tuple[int, int, int] | None | str:
    """(r, g, b); None for "nothing set"; the text itself when it can't be read."""
    v = value.strip().lower().removesuffix("!important").strip()
    if v in ("inherit", "initial", "unset", "transparent", "currentcolor", "windowtext", "auto", "none", ""):
        return None
    if v in NAMED:
        return NAMED[v]
    if m := re.fullmatch(r"#([0-9a-f]{3}|[0-9a-f]{6})", v):
        h = m[1] if len(m[1]) == 6 else "".join(c * 2 for c in m[1])
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    if m := re.fullmatch(r"rgba?\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)(?:[\s,/]+([\d.]+)%?)?\s*\)", v):
        if m[4] is not None and float(m[4]) == 0:
            return None
        return tuple(min(255, int(m[i])) for i in (1, 2, 3))
    return value


def dark_grey(c: tuple[int, int, int]) -> bool:
    """Black, and the greys web pages write their text in: the app's own text colour, which is white in the
    dark theme, where these couldn't be read."""
    return max(c) <= 100 and max(c) - min(c) <= 12


class Converter:
    """[media] gives the embed for an attachment's MD5, or None when the note has no such attachment; [picture]
    the one for a picture that is only an address, or None when it can't be had any more."""

    def __init__(self, media: Callable[[str], dict | None], picture: Callable[[str], dict | None]):
        self.media, self.picture = media, picture
        self.problems: list[str] = []
        self.notes: list[str] = []
        self.used: list[str] = []
        self.lines: list[Line] = []
        self.line = Line()

    def convert(self, enml: str) -> list[dict]:
        self._walk(parse(enml), {}, {}, 0, [])
        self._end_line(only_if_filled=True)
        while self.lines and not self.lines[-1].ops:
            self.lines.pop()
        return self._delta()

    # ── Lines ──────────────────────────────────────────────────

    def _end_line(self, block: dict | None = None, only_if_filled: bool = False) -> None:
        if only_if_filled and not self.line.ops:
            return
        if block is not None:
            self.line.attributes = dict(block)
        self._trim(self.line)
        self.lines.append(self.line)
        self.line = Line()

    @staticmethod
    def _trim(line: Line) -> None:
        for i, strip in ((0, str.lstrip), (-1, str.rstrip)):
            while line.ops and isinstance(line.ops[i][0], str):
                text = strip(line.ops[i][0], " ")
                if text:
                    line.ops[i] = (text, line.ops[i][1])
                    break
                line.ops.pop(i)

    def _text(self, text: str, inline: dict) -> None:
        text = re.sub(r"[ \t\r\n\f]+", " ", text).replace("​", "").replace("﻿", "")
        if not self.line.ops:
            text = text.lstrip(" ")
        elif isinstance(self.line.ops[-1][0], str) and self.line.ops[-1][0].endswith(" "):
            text = text.lstrip(" ")
        text = text.replace(" ", " ")
        if text:
            self.line.ops.append((text, dict(inline)))

    def _embed(self, embed: dict, block: dict) -> None:
        self._end_line(block, only_if_filled=True)
        self.line.ops.append((embed, {}))
        self._end_line({})

    def _delta(self) -> list[dict]:
        out: list[dict] = []

        def add(insert, attributes: dict) -> None:
            if isinstance(insert, str) and out and isinstance(out[-1]["insert"], str) \
                    and out[-1].get("attributes", {}) == attributes:
                out[-1]["insert"] += insert
                return
            out.append({"insert": insert, **({"attributes": attributes} if attributes else {})})

        for line in self.lines or [Line()]:
            for insert, attributes in line.ops:
                add(insert, attributes)
            add("\n", line.attributes)
        return out

    # ── Elements ───────────────────────────────────────────────

    def _walk(self, e: ET.Element, inline: dict, block: dict, depth: int, lists: list[str]) -> None:
        tag, css = e.tag, styles(e)
        if css.get("display") == "none":
            # Evernote keeps its own settings in hidden blocks. Anything a person wrote there is no use hidden.
            if "".join(e.itertext()).strip() or e.find(".//en-media") is not None:
                self.problems.append("hidden block with content")
            return
        if tag == "br":
            self._end_line(block)
        elif tag == "hr":
            self._embed({"note_divider": ""}, block)
        elif tag == "en-media":
            embed = self.media(e.get("hash", ""))
            if embed is None:
                self.problems.append("attachment missing from the export")
            elif embed == BROKEN:
                self.used.append(e.get("hash"))
                self._end_line(block, only_if_filled=True)
                self.line.ops.append((BROKEN_TEXT, {}))
                self._end_line({})
            else:
                self.used.append(e.get("hash"))
                self._embed(embed, block)
        elif tag == "img":
            self._picture(e, block)
        elif tag in BLOCKS or tag in INLINE:
            self._children(e, tag, css, inline, block, depth, lists)
        else:
            self.problems.append(f"unknown element <{tag}>")

    def _picture(self, e: ET.Element, block: dict) -> None:
        src = e.get("src", "")
        embed = self.picture(src)
        if embed is not None:
            self._embed(embed, block)
            return
        self.notes.append(f"picture that was only a link and can't be had: {src}")
        self._end_line(block, only_if_filled=True)
        link = {"link": src} if src.startswith(("http://", "https://")) else {}
        self.line.ops.append((GONE_TEXT, link))
        self._end_line({})

    def _children(self, e, tag, css, inline, block, depth, lists) -> None:
        inline = {**inline, **self._inline(e, tag, css)}
        # A card that shows a page: what stays of it is the link.
        if (href := css.get("--en-href", "").strip('"')) and css.get("--en-richlink") == "true":
            inline["link"] = href
            if not "".join(e.itertext()).strip():
                self._end_line(block, only_if_filled=True)
                self.line.ops.append((href, dict(inline)))
                self._end_line(dict(block))
                self.notes.append(f"card of a page without a text, kept as its address: {href}")
                return
        is_block = tag in BLOCKS
        if is_block:
            self._end_line(block, only_if_filled=True)
            block, depth, lists = self._block(e, tag, css, block, depth, lists)
        if e.text:
            self._text(e.text, inline)
        for child in e:
            self._walk(child, inline, block, depth, lists)
            if child.tail:
                self._text(child.tail, inline)
        if is_block:
            self._end_line(block, only_if_filled=True)

    def _inline(self, e, tag, css) -> dict:
        out: dict = {}
        if tag in ("b", "strong"):
            out["bold"] = True
        if tag in ("i", "em"):
            out["italic"] = True
        if tag in ("u", "ins"):
            out["underline"] = True
        if tag in ("s", "strike", "del"):
            out["strike"] = True
        if tag == "a" and (href := e.get("href", "").strip()):
            out["link"] = html.unescape(href)
        if tag == "font" and e.get("color"):
            css = {"color": e.get("color"), **css}
        for key, value in css.items():
            low = value.lower().strip()
            if key == "font-weight":
                if low in ("bold", "bolder") or low.isdigit() and int(low) >= 600:
                    out["bold"] = True
            elif key == "font-style":
                if low in ("italic", "oblique"):
                    out["italic"] = True
            elif key in ("text-decoration", "text-decoration-line"):
                if "underline" in low and tag != "a":
                    out["underline"] = True
                if "line-through" in low:
                    out["strike"] = True
            elif key == "color":
                self._colour("color", value, out)
            elif key in ("background-color", "background", "--en-highlight"):
                self._colour("background", value, out)
            elif key == "font-size":
                self._size(low, out)
            elif key in ("text-align", "padding-left", "margin-left", "font"):
                pass  # text-align: see _block.
            elif key.startswith("--en-") and re.search("todo|codeblock|task|table|checked", key):
                if low not in ("false", "none", ""):
                    self.problems.append(f"unknown style {key}")
            elif not IGNORED_STYLES.match(key):
                self.problems.append(f"unknown style {key}")
        for key in e.attrib:
            if key not in IGNORED_ATTRIBUTES and key not in ("style", "href", "color", "size", "face", "align") \
                    and not key.startswith("data-"):
                self.problems.append(f"unknown attribute {key} on <{tag}>")
        return out

    def _colour(self, key: str, value: str, out: dict) -> None:
        if key == "background" and value.strip().lower() in NAMED_HIGHLIGHTS:
            out[key] = NAMED_HIGHLIGHTS[value.strip().lower()]
            return
        c = colour(value)
        if isinstance(c, str):
            self.problems.append(f"unreadable colour {value}")
        elif c is not None and not (dark_grey(c) if key == "color" else min(c) >= 245):
            out[key] = "#%02X%02X%02X" % c

    def _size(self, value: str, out: dict) -> None:
        if m := re.fullmatch(r"([\d.]+)(px|pt|em|rem)", value):
            points = float(m[1]) * {"px": 0.75, "pt": 1, "em": DEFAULT_SIZE, "rem": DEFAULT_SIZE}[m[2]]
            size = min(SIZES, key=lambda s: abs(s - points))
            if size != DEFAULT_SIZE:
                out["size"] = str(size)
        elif value not in ("inherit", "initial", "medium", "unset", "100%"):
            self.problems.append(f"unreadable size {value}")

    def _block(self, e, tag, css, block, depth, lists):
        out = dict(block)
        if m := re.fullmatch(r"h([1-6])", tag):
            out["header"] = min(int(m[1]), 3)
        if tag == "blockquote" or css.get("--en-blockquote", css.get("--en-quote")) == "true":
            out["blockquote"] = True
        align = css.get("text-align", e.get("align", "center" if tag == "center" else "")).lower()
        if align in ("center", "right", "justify"):
            out["align"] = align
        elif align in ("left", "start"):
            out.pop("align", None)
        # Evernote indents by 40 pixels a step.
        if tag not in ("ul", "ol", "li") and (m := re.fullmatch(r"(\d+)px", css.get("padding-left", css.get("margin-left", "")))) \
                and int(m[1]) >= 40:
            out["indent"] = min(int(m[1]) // 40, 8)
        if tag in ("ul", "ol"):
            lists = [*lists, "bullet" if tag == "ul" else "ordered"]
        if tag == "li":
            if not lists:
                self.problems.append("list item outside a list")
                return out, depth, lists
            if e.get("checked") is not None:
                self.problems.append("checkbox")
            out["list"] = lists[-1]
            if len(lists) > 1:
                out["indent"] = len(lists) - 1
        return out, depth, lists


NAMED_HIGHLIGHTS = {"yellow": "#FFF3B0", "red": "#FFD6D6", "pink": "#FFD6D6", "green": "#D4F5D4", "blue": "#CDE7FF",
                    "purple": "#CDE7FF", "orange": "#FFF3B0"}


def plain(delta: list[dict]) -> str:
    return "".join(op["insert"] for op in delta if isinstance(op["insert"], str))


def visible(enml: str) -> str:
    """The text of the original without any spacing, read without the converter: what [plain] must match."""
    out = []

    def walk(e: ET.Element) -> None:
        if styles(e).get("display") == "none":
            return
        out.append(e.text or "")
        for child in e:
            walk(child)
            out.append(child.tail or "")

    walk(parse(enml))
    return squeeze("".join(out))


def squeeze(text: str) -> str:
    return re.sub(r"[\s ​﻿]+", "", text)
