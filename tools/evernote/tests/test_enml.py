import pytest

from enml import Converter, plain, squeeze, visible


def convert(body, media=None, picture=lambda url: None):
    c = Converter((media or {}).get, picture)
    return c.convert(f"<en-note>{body}</en-note>"), c


def lines(body, **kw):
    return plain(convert(body, **kw)[0])


@pytest.mark.parametrize("body, text", [
    ("<div>一</div><div>二</div>", "一\n二\n"),
    ("<div>一</div><div><br/></div><div>二</div>", "一\n\n二\n"),
    ("<div>一<br/>二</div>", "一\n二\n"),
    ("<div>一<br/></div><div>二</div>", "一\n二\n"),
    ("一<div>二</div>三", "一\n二\n三\n"),
    ("<div><div>一</div><div>二</div></div>", "一\n二\n"),
    ("<div>  多個 \n  空白  <b> 粗 </b> 字</div>", "多個 空白 粗 字\n"),
    ("<div>A&nbsp;&nbsp;B &amp; C &lt;</div>", "A  B & C <\n"),
    ("<div></div><div>一</div>", "一\n"),
    ("<div>一</div><div><br/></div><div><br/></div>", "一\n"),
    ("", "\n"),
])
def test_lines(body, text):
    assert lines(body) == text


def test_formats():
    delta, c = convert('<div><b>粗</b><i>斜</i><u>底</u><s>刪</s><span style="color:rgb(11, 83, 148);">藍</span>'
                       '<span style="background-color:#fff3b0;font-size:24px;">大</span><a href="https://example.com/?a=1&amp;b=2">連</a></div>')
    assert c.problems == []
    assert [(op["insert"], op.get("attributes")) for op in delta] == [
        ("粗", {"bold": True}), ("斜", {"italic": True}), ("底", {"underline": True}), ("刪", {"strike": True}),
        ("藍", {"color": "#0B5394"}), ("大", {"background": "#FFF3B0", "size": "18"}),
        ("連", {"link": "https://example.com/?a=1&b=2"}), ("\n", None)]


@pytest.mark.parametrize("colour", ["rgb(0, 0, 0)", "#000", "black", "rgb(60, 64, 67)", "rgba(0,0,0,0.87)", "inherit"])
def test_black_and_the_greys_of_web_pages_become_the_default(colour):
    delta, c = convert(f'<div><span style="color:{colour};">字</span></div>')
    assert (delta, c.problems) == ([{"insert": "字\n"}], [])


def test_blocks():
    delta, c = convert('<h1>標題</h1><h5>小</h5><div style="text-align:center">中</div><blockquote>引</blockquote>'
                       "<ul><li><div>甲</div></li><li>乙<ol><li>乙一</li></ol></li></ul><div>後</div><hr/>")
    assert c.problems == []
    ends = [op.get("attributes") for op in delta if op["insert"] == "\n"]
    assert ends == [{"header": 1}, {"header": 3}, {"align": "center"}, {"blockquote": True}, {"list": "bullet"},
                    {"list": "bullet"}, {"list": "ordered", "indent": 1}, None]
    assert {"insert": {"note_divider": ""}} in delta


def test_an_attachment_stands_on_a_line_of_its_own():
    embed = {"note_image": "{}"}
    delta, c = convert('<div>前<en-media hash="h" type="image/jpeg"/>後</div>', media={"h": embed})
    assert delta == [{"insert": "前\n"}, {"insert": embed}, {"insert": "\n後\n"}]
    assert c.used == ["h"]


def test_hidden_settings_of_evernote_are_left_out():
    delta, c = convert('<div style="display:none;--en-chs:&quot;eyJ=&quot;"></div><div>字</div>')
    assert (delta, c.problems) == ([{"insert": "字\n"}], [])


@pytest.mark.parametrize("body, problem", [
    ("<table><tr><td>格</td></tr></table>", "unknown element <table>"),
    ('<div><en-todo checked="true"/>做</div>', "unknown element <en-todo>"),
    ('<div style="display:none">秘密</div>', "hidden block with content"),
    ('<en-media hash="gone" type="image/png"/>', "attachment missing from the export"),
    ('<div><span style="color:lab(1 2 3)">字</span></div>', "unreadable colour lab(1 2 3)"),
    ('<div style="--en-codeblock:true"><div>x</div></div>', "unknown style --en-codeblock"),
    ('<div style="shape-outside:none">x</div>', "unknown style shape-outside"),
    ('<div future="1">x</div>', "unknown attribute future on <div>"),
])
def test_whatever_is_unknown_is_told(body, problem):
    assert problem in convert(body)[1].problems


def test_a_picture_that_is_only_an_address():
    embed = {"note_image": "{}"}
    delta, c = convert('<img src="https://example.com/a.png"/>', picture=lambda url: embed)
    assert (delta[0], c.notes) == ({"insert": embed}, [])
    delta, c = convert('<img src="https://example.com/a.png"/>')
    assert delta[0] == {"insert": "（圖片已經失效）", "attributes": {"link": "https://example.com/a.png"}}
    assert len(c.notes) == 1


def test_the_text_is_the_same_read_another_way():
    body = '<en-note><div>一 <b>二</b>&nbsp;三</div><ul><li>四</li></ul><div style="display:none"></div></en-note>'
    assert squeeze(plain(Converter({}.get, lambda u: None).convert(body))) == visible(body) == "一二三四"
