"""Lexical to HTML: the port of Ghost's renderer matches Ghost's output.

Unless a test says otherwise, each expected string is what Ghost itself returns
for the same document (kg-lexical-html-renderer 1.5.7 with kg-default-nodes
2.4.3, target "html"), checked by running Ghost's renderer on it. The markdown
card is an approximation (Python-Markdown in place of markdown-it); its tests
use input where the two agree.
"""
import copy
import json

import pytest

from flatout.lexical_html import render

VIS = {"web": {"nonMember": True, "memberSegment": "status:free,status:-free"},
       "email": {"memberSegment": "status:free,status:-free"}}


def t(text, fmt=0):
    return {"detail": 0, "format": fmt, "mode": "normal", "style": "", "text": text, "type": "extended-text",
            "version": 1}


def el(typ, *children, **fields):
    return {"children": list(children), "direction": "ltr", "format": "", "indent": 0, "type": typ, "version": 1,
            **fields}


def p(*children):
    return el("paragraph", *children)


def h(tag, *children):
    return el("extended-heading", *children, tag=tag)


def link(url, *children, rel=None):
    return el("link", *children, rel=rel, target=None, title=None, url=url)


def br():
    return {"type": "linebreak", "version": 1}


def li(*children):
    return el("listitem", *children, value=1)


def lst(kind, *items, start=1):
    return el("list", *items, listType=kind, start=start, tag="ol" if kind == "number" else "ul")


def doc(*children):
    return {"root": {"children": list(children), "direction": None, "format": "", "indent": 0, "type": "root",
                     "version": 1}}


def test_paragraph_text_is_escaped():
    """Text is escaped as jsdom serializes it: & < > and no-break spaces, not quotes."""
    document = doc(p(t("Fish & chips <b> \"quoted\" 'single' \u00a0nbsp")))
    assert render(document) == "<p>Fish &amp; chips &lt;b&gt; \"quoted\" 'single' &nbsp;nbsp</p>"


def test_overlapping_bold_and_italic():
    """Tags kept open for the next node open first; a tag closes with everything inside it."""
    document = doc(p(t("a", 1), t("b", 3), t("c", 2), t("d")))
    assert render(document) == "<p><strong>a<em>b</em></strong><em>c</em>d</p>"


def test_every_format_nests_in_ghost_order():
    """Bold 1, italic 2, strike 4, underline 8, code 16, sub 32, sup 64, highlight 128."""
    document = doc(
        p(t("all", 255), t(" code", 16), t(" mark", 128), t(" s", 4), t(" u", 8), t(" sub", 32), t(" sup", 64)),
    )
    assert render(document) == (
        "<p><code><mark><s><u><sub><sup><strong><em>all</em></strong></sup></sub></u></s></mark> "
        "code</code><mark> mark</mark><s> s</s><u> u</u><sub> sub</sub><sup> sup</sup></p>"
    )


def test_format_tags_shared_with_later_text_open_outermost():
    """The sort looks ahead at later text nodes."""
    document = doc(p(t("one", 2), t("two", 3), t("three", 1), t("four", 9), t("five", 8)))
    assert render(document) == (
        "<p><em>one<strong>two</strong></em><strong>three<u>four</u></strong><u>five</u></p>"
    )


def test_code_and_highlight():
    """Inline code and highlight, alone and combined."""
    document = doc(p(t("run "), t("make test", 16), t(" and "), t("note", 128), t(" both", 144)))
    assert render(document) == "<p>run <code>make test</code> and <mark>note<code> both</code></mark></p>"


def test_adjacent_text_with_the_same_format_merges_first():
    """Lexical merges same-format neighbors on load, which changes the tag order."""
    document = doc(p(t("x", 64), t("y", 16), t("<&>", 5), t("b", 5), t("b", 4), t(" ", 2)))
    assert render(document) == (
        "<p><sup>x</sup><code>y</code><s><strong>&lt;&amp;&gt;b</strong>b</s><em> </em></p>"
    )


def test_empty_text_nodes_are_dropped():
    """An empty text node between two bold ones doesn't split the tag."""
    document = doc(p(t("a", 1), t(""), t("b", 1)))
    assert render(document) == "<p><strong>ab</strong></p>"


def test_link_with_formatted_text():
    """Links close every open format and render their own formats inside."""
    document = doc(
        p(t("see ", 1), link("https://example.com/?a=1&b=2", t("the ", 1), t("site", 3)), t(" now", 1)),
    )
    assert render(document) == (
        "<p><strong>see </strong><a href=\"https://example.com/?a=1&amp;b=2\"><strong>the <em>site</em>"
        "</strong></a><strong> now</strong></p>"
    )


def test_link_rel_and_empty_url():
    """rel is kept; an empty URL leaves the href off."""
    document = doc(p(link("https://x.test", t("x"), rel="noopener"), t(" "), link("", t("nohref"))))
    assert render(document) == "<p><a href=\"https://x.test\" rel=\"noopener\">x</a> <a>nohref</a></p>"


def test_line_breaks():
    """Line breaks are <br> and don't close formats."""
    document = doc(p(t("one"), br(), t("two", 1), br(), t("three", 1)))
    assert render(document) == "<p>one<br><strong>two<br>three</strong></p>"


def test_heading_ids_are_deduplicated():
    """The same heading text gets -1, -2 suffixes across all heading levels."""
    document = doc(h("h2", t("Intro")), h("h3", t("Intro")), h("h2", t("Intro")), h("h2", t("")), h("h3", t("")))
    assert render(document) == (
        "<h2 id=\"intro\">Intro</h2><h3 id=\"intro-1\">Intro</h3><h2 id=\"intro-2\">Intro</h2><h2 id=\"\"></h2>"
        "<h3 id=\"-1\"></h3>"
    )


def test_heading_ids_drop_symbols_and_encode_unicode():
    """kg-utils slugify: symbols go, runs of dashes vanish, the rest is URI-encoded."""
    document = doc(
        h("h4", t("Hello, World! & more")),
        h("h2", t("Caf\u00e9 \u2014 \u00fcn\u00efc\u00f6d\u00e9")),
        h("h2", t("a  --  b")),
        h("h2", t("Big ", 1), t("deal", 2)),
    )
    assert render(document) == (
        "<h4 id=\"hello-world-more\">Hello, World! &amp; more</h4><h2 "
        "id=\"caf%C3%A9-%E2%80%94-%C3%BCn%C3%AFc%C3%B6d%C3%A9\">Café \u2014 ünïcödé</h2><h2 id=\"ab\">a  --  "
        "b</h2><h2 id=\"big-deal\"><strong>Big </strong><em>deal</em></h2>"
    )


def test_bullet_list():
    """A bullet list."""
    document = doc(lst("bullet", li(t("one")), li(t("two", 1))))
    assert render(document) == "<ul><li>one</li><li><strong>two</strong></li></ul>"


def test_numbered_list_with_start():
    """A numbered list keeps a start other than 1."""
    document = doc(lst("number", li(t("three")), li(t("four")), start=3), lst("number", li(t("one")), start=1))
    assert render(document) == "<ol start=\"3\"><li>three</li><li>four</li></ol><ol><li>one</li></ol>"


def test_nested_lists():
    """A list nested in an item closes that item after the nested list."""
    document = doc(
        lst("bullet", li(t("one")), li(lst("bullet", li(t("one.a")), li(t("one.b")))), li(t("two"))),
        lst("number", li(t("a")), li(lst("number", li(t("b")))), li(lst("bullet", li(t("c")))), start=2),
    )
    assert render(document) == (
        "<ul><li>one<ul><li>one.a</li><li>one.b</li></ul></li><li>two</li></ul><ol start=\"2\"><li>a<ol>"
        "<li>b</li></ol></li><ul><li>c</li></ul></ol>"
    )


def test_quote_and_aside():
    """Quotes, including the alternative style (aside)."""
    document = doc(
        el("extended-quote", t("q", 2), br(), t("r")),
        el("aside", t("aside")),
        el("quote", t("plain quote")),
    )
    assert render(document) == (
        "<blockquote><em>q</em><br>r</blockquote><blockquote class=\"kg-blockquote-alt\">aside</blockquote>"
        "<blockquote>plain quote</blockquote>"
    )


def test_trailing_empty_paragraph_is_dropped():
    """Koenig's trailing empty paragraph goes, whitespace only included."""
    document = doc(p(t("Body")), p())
    assert render(document) == "<p>Body</p>"


def test_trailing_whitespace_paragraph_is_dropped():
    """A paragraph of spaces counts as empty."""
    document = doc(p(t("Body")), p(t("   ")))
    assert render(document) == "<p>Body</p>"


def test_empty_paragraph_in_the_middle_stays():
    """Only the last paragraph is dropped."""
    document = doc(p(), p(t("Body")))
    assert render(document) == "<p></p><p>Body</p>"


def test_tab_and_zwnj_nodes():
    """Tabs render as a tab character; zero-width joiner nodes render nothing."""
    document = doc(
        p(t("a"), {"type": "tab", "text": "\t", "format": 0, "detail": 2, "mode": "normal", "style": "", "version": 1}, t("b"), {"type": "zwnj", "text": "", "format": 0, "detail": 0, "mode": "normal", "style": "", "version": 1}),
    )
    assert render(document) == "<p>a\tb</p>"


def test_link_search_nodes_are_removed_with_one_space():
    """The editor's @-link search node is removed, with the space before it."""
    document = doc(
        p(t("x "), el("at-link", {"type": "at-link-search", "text": "query", "format": 0, "detail": 0, "mode": "normal", "style": "", "placeholder": None, "version": 1}, linkFormat=None), t(" y")),
    )
    assert render(document) == "<p>x y</p>"


def test_sample_document():
    """The document from the editor: a heading and a callout."""
    document = {
        "root": {
            "children": [{"children": [{"detail": 0, "format": 0, "mode": "normal", "style": "", "text": "A heading", "type": "extended-text", "version": 1}], "direction": "ltr", "format": "", "indent": 0, "type": "extended-heading", "version": 1, "tag": "h2"}, {"type": "callout", "version": 1, "calloutText": "<p dir=\"ltr\"><span style=\"white-space: pre-wrap;\">Watch out</span></p>", "calloutEmoji": "\U0001f4a1", "backgroundColor": "blue", "visibility": VIS}],
            "direction": None,
            "format": "",
            "indent": 0,
            "type": "root",
            "version": 1,
        },
    }
    assert render(document) == (
        "<h2 id=\"a-heading\">A heading</h2><div class=\"kg-card kg-callout-card kg-callout-card-blue\"><div "
        "class=\"kg-callout-emoji\">💡</div><div class=\"kg-callout-text\">Watch out</div></div>"
    )


def test_image_card():
    """Caption, title, dimensions and a wide card; no srcset for this site's media."""
    document = doc(
        {
            "type": "image",
            "version": 1,
            "src": "/media/abc.png",
            "width": 1200,
            "height": 800,
            "title": "T",
            "alt": "An \"alt\"",
            "caption": "<span style=\"white-space: pre-wrap;\">Cap &amp; more</span>",
            "cardWidth": "wide",
            "href": "",
            "visibility": VIS,
        },
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-image-card kg-width-wide kg-card-hascaption\"><img "
        "src=\"/media/abc.png\" class=\"kg-image\" alt=\"An &quot;alt&quot;\" loading=\"lazy\" title=\"T\" "
        "width=\"1200\" height=\"800\"><figcaption><span style=\"white-space: pre-wrap;\">Cap &amp; more</span>"
        "</figcaption></figure>"
    )


def test_image_card_with_link_and_no_dimensions():
    """A linked image; an `&region=` query isn't read as an entity."""
    document = doc(
        {
            "type": "image",
            "version": 1,
            "src": "https://x.test/a.jpg?a=1&region=2",
            "width": None,
            "height": None,
            "title": "",
            "alt": "",
            "caption": "",
            "cardWidth": "regular",
            "href": "https://x.test",
        },
        {"type": "image", "src": ""},
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-image-card\"><a href=\"https://x.test\"><img "
        "src=\"https://x.test/a.jpg?a=1&amp;region=2\" class=\"kg-image\" alt=\"\" loading=\"lazy\"></a></figure>"
    )


def test_gallery_card():
    """Rows from the images, the 3n+1 rule moving one image down, invalid images skipped."""
    document = doc(
        {
            "type": "gallery",
            "version": 1,
            "images": [{"row": 0, "src": "/media/1.jpg", "width": 800, "height": 600, "fileName": "1.jpg", "alt": "one"}, {"row": 0, "src": "/media/2.jpg", "width": 1600, "height": 900, "fileName": "2.jpg", "href": "https://x.test"}, {"row": 0, "src": "/media/3.jpg", "width": 400, "height": 400, "fileName": "3.jpg", "title": "Three"}, {"row": 1, "src": "/media/4.jpg", "width": 400, "height": 400, "fileName": "4.jpg"}, {"row": 1, "src": "", "width": 400, "height": 400, "fileName": "bad.jpg"}],
            "caption": "Gallery <b>caption</b>",
        },
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-gallery-card kg-width-wide kg-card-hascaption\"><div "
        "class=\"kg-gallery-container\"><div class=\"kg-gallery-row\"><div class=\"kg-gallery-image\"><img "
        "src=\"/media/1.jpg\" width=\"800\" height=\"600\" loading=\"lazy\" alt=\"one\"></div><div "
        "class=\"kg-gallery-image\"><a href=\"https://x.test\"><img src=\"/media/2.jpg\" width=\"1600\" "
        "height=\"900\" loading=\"lazy\" alt=\"\"></a></div></div><div class=\"kg-gallery-row\"><div "
        "class=\"kg-gallery-image\"><img src=\"/media/3.jpg\" width=\"400\" height=\"400\" loading=\"lazy\" alt=\"\" "
        "title=\"Three\"></div><div class=\"kg-gallery-image\"><img src=\"/media/4.jpg\" width=\"400\" "
        "height=\"400\" loading=\"lazy\" alt=\"\"></div></div></div><figcaption>Gallery <b>caption</b>"
        "</figcaption></figure>"
    )


def test_callout_card():
    """Only inline tags survive in the text; a background that isn't a class name becomes white."""
    document = doc(
        {
            "type": "callout",
            "version": 1,
            "calloutText": "<p><b>Bold</b> and <a href=\"https://x.test\">link</a><br><span>span</span> <i>it</i></p><p>Second</p>",
            "calloutEmoji": "",
            "backgroundColor": "rgba(0, 0, 0, 0)",
        },
        {"type": "callout", "calloutText": "<p>Plain</p>", "backgroundColor": "accent"},
    )
    assert render(document) == (
        "<div class=\"kg-card kg-callout-card kg-callout-card-white\"><div class=\"kg-callout-text\"><b>"
        "Bold</b> and <a href=\"https://x.test\">link</a><br>span <i>it</i>Second</div></div><div "
        "class=\"kg-card kg-callout-card kg-callout-card-accent\"><div class=\"kg-callout-emoji\">💡</div>"
        "<div class=\"kg-callout-text\">Plain</div></div>"
    )


def test_toggle_card():
    """The template keeps its whitespace; heading and content are HTML."""
    document = doc(
        {
            "type": "toggle",
            "version": 1,
            "heading": "<span style=\"white-space: pre-wrap;\">Question?</span>",
            "content": "<p dir=\"ltr\"><span style=\"white-space: pre-wrap;\">Answer</span></p>",
            "visibility": VIS,
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-toggle-card\" data-kg-toggle-state=\"close\">\n"
        "            <div class=\"kg-toggle-heading\">\n"
        "                <h4 class=\"kg-toggle-heading-text\"><span style=\"white-space: pre-wrap;\">"
        "Question?</span></h4>\n"
        "                <button class=\"kg-toggle-card-icon\" aria-label=\"Expand toggle to read content\">\n"
        "                    <svg id=\"Regular\" xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                        <path class=\"cls-1\" "
        "d=\"M23.25,7.311,12.53,18.03a.749.749,0,0,1-1.06,0L.75,7.311\"></path>\n"
        "                    </svg>\n"
        "                </button>\n"
        "            </div>\n"
        "            <div class=\"kg-toggle-content\"><p dir=\"ltr\"><span style=\"white-space: pre-wrap;\">"
        "Answer</span></p></div>\n"
        "        </div>"
    )


def test_button_card():
    """Alignment class, escaped text, default text, and no card without a URL."""
    document = doc(
        {
            "type": "button",
            "version": 1,
            "buttonText": "Go <now>",
            "alignment": "left",
            "buttonUrl": "https://x.test/?a=1&b=2",
            "visibility": VIS,
        },
        {"type": "button", "buttonText": "", "buttonUrl": "https://x"},
        {"type": "button", "buttonUrl": "  "},
    )
    assert render(document) == (
        "<div class=\"kg-card kg-button-card kg-align-left\"><a href=\"https://x.test/?a=1&amp;b=2\" "
        "class=\"kg-btn kg-btn-accent\">Go &lt;now&gt;</a></div><div class=\"kg-card kg-button-card "
        "kg-align-center\"><a href=\"https://x\" class=\"kg-btn kg-btn-accent\">Button Title</a></div>"
    )


def test_bookmark_card():
    """Metadata as text, swapped author and publisher classes, thumbnail and caption."""
    document = doc(
        {
            "type": "bookmark",
            "version": 1,
            "url": "https://ghost.org/",
            "metadata": {
                "icon": "https://ghost.org/icon.png",
                "title": "Ghost: The Creator Economy Platform",
                "description": "The world's most popular <open source> headless Node.js CMS",
                "author": "Ghost & co",
                "publisher": "Ghost",
                "thumbnail": "https://ghost.org/thumb.png",
            },
            "caption": "A <em>caption</em>",
            "visibility": VIS,
        },
        {"type": "bookmark", "url": "https://x.test", "metadata": {}},
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-bookmark-card kg-card-hascaption\"><a class=\"kg-bookmark-container\" "
        "href=\"https://ghost.org/\"><div class=\"kg-bookmark-content\"><div class=\"kg-bookmark-title\">"
        "Ghost: The Creator Economy Platform</div><div class=\"kg-bookmark-description\">The world's most "
        "popular &lt;open source&gt; headless Node.js CMS</div><div class=\"kg-bookmark-metadata\"><img "
        "class=\"kg-bookmark-icon\" src=\"https://ghost.org/icon.png\" alt=\"\"><span "
        "class=\"kg-bookmark-author\">Ghost</span><span class=\"kg-bookmark-publisher\">Ghost &amp; co</span>"
        "</div></div><div class=\"kg-bookmark-thumbnail\"><img src=\"https://ghost.org/thumb.png\" alt=\"\" "
        "onerror=\"this.style.display = 'none'\"></div></a><figcaption>A <em>caption</em></figcaption>"
        "</figure><figure class=\"kg-card kg-bookmark-card\"><a class=\"kg-bookmark-container\" "
        "href=\"https://x.test\"><div class=\"kg-bookmark-content\"><div class=\"kg-bookmark-title\"></div>"
        "<div class=\"kg-bookmark-description\"></div><div class=\"kg-bookmark-metadata\"></div></div></a>"
        "</figure>"
    )


def test_embed_card():
    """The embed code is parsed and serialized: bare attributes get empty values."""
    document = doc(
        {
            "type": "embed",
            "version": 1,
            "url": "https://www.youtube.com/watch?v=x",
            "embedType": "video",
            "html": "<iframe width=\"200\" height=\"113\" src=\"https://www.youtube.com/embed/x?feature=oembed\" frameborder=\"0\" allowfullscreen title=\"A &amp; B\"></iframe>",
            "metadata": {"thumbnail_url": "https://i.ytimg.com/x.jpg"},
            "caption": "My video",
        },
        {"type": "embed", "url": "", "html": ""},
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-embed-card kg-card-hascaption\"><iframe width=\"200\" height=\"113\" "
        "src=\"https://www.youtube.com/embed/x?feature=oembed\" frameborder=\"0\" allowfullscreen=\"\" "
        "title=\"A &amp; B\"></iframe><figcaption>My video</figcaption></figure>"
    )


def test_embed_card_twitter():
    """Twitter embeds are trimmed and render even when empty."""
    document = doc(
        {
            "type": "embed",
            "version": 1,
            "url": "https://twitter.com/x/status/1",
            "embedType": "twitter",
            "html": "  <blockquote class=\"twitter-tweet\"><p lang=\"en\" dir=\"ltr\">Hello</p>&mdash; X (@x) <a href=\"https://twitter.com/x/status/1?ref_src=twsrc%5Etfw\">June 1, 2023</a></blockquote>\n<script async src=\"https://platform.twitter.com/widgets.js\" charset=\"utf-8\"></script>\n\n",
            "metadata": {},
            "caption": "",
        },
        {"type": "embed", "embedType": "twitter", "html": ""},
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-embed-card\"><blockquote class=\"twitter-tweet\"><p lang=\"en\" dir=\"ltr\">"
        "Hello</p>\u2014 X (@x) <a href=\"https://twitter.com/x/status/1?ref_src=twsrc%5Etfw\">June 1, 2023</a>"
        "</blockquote>\n"
        "<script async=\"\" src=\"https://platform.twitter.com/widgets.js\" charset=\"utf-8\"></script>"
        "</figure><figure class=\"kg-card kg-embed-card\"></figure>"
    )


def test_html_card():
    """Raw HTML is wrapped in Ghost's comments and not reparsed."""
    document = doc(
        {
            "type": "html",
            "version": 1,
            "html": "<div class=\"x\">Raw <b>html</b> &copy; <br/></div>",
            "visibility": VIS,
        },
        {"type": "html", "html": ""},
    )
    assert render(document) == (
        "\n"
        "<!--kg-card-begin: html-->\n"
        "<div class=\"x\">Raw <b>html</b> &copy; <br/></div>\n"
        "<!--kg-card-end: html-->\n"
    )


def test_markdown_card():
    """Approximate: Python-Markdown standing in for markdown-it; this common case matches Ghost."""
    document = doc(
        {
            "type": "markdown",
            "version": 1,
            "markdown": "# Title\n\nSome *em* and **strong** text\nwith a break.\n\n- a\n- b\n    - nested\n\n1. one\n2. two\n\n> quote\n\n```js\nconst a = 1 < 2;\n```\n\n---\n\n[link](https://x.test \"T\") and ![alt](/i.png \"T\")\n\n<figure><img src=\"x.png\"></figure>",
        },
    )
    assert render(document) == (
        "<h1 id=\"title\">Title</h1>\n"
        "<p>Some <em>em</em> and <strong>strong</strong> text<br>\n"
        "with a break.</p>\n"
        "<ul>\n"
        "<li>a</li>\n"
        "<li>b\n"
        "<ul>\n"
        "<li>nested</li>\n"
        "</ul>\n"
        "</li>\n"
        "</ul>\n"
        "<ol>\n"
        "<li>one</li>\n"
        "<li>two</li>\n"
        "</ol>\n"
        "<blockquote>\n"
        "<p>quote</p>\n"
        "</blockquote>\n"
        "<pre><code class=\"language-js\">const a = 1 &lt; 2;\n"
        "</code></pre>\n"
        "<hr>\n"
        "<p><a href=\"https://x.test\" title=\"T\">link</a> and <img src=\"/i.png\" alt=\"alt\" title=\"T\" "
        "loading=\"lazy\"></p>\n"
        "<figure><img src=\"x.png\"></figure>"
    )


def test_markdown_card_extensions():
    """Approximate: footnotes, tables, strike, mark, sub, sup and bare links shaped like markdown-it's."""
    document = doc(
        {
            "type": "markdown",
            "markdown": "Hi[^n] there.\n\n| a | b |\n|:-|-:|\n| 1 | 2 |\n\n~~del~~ ==m== H~2~O x^2^ https://example.com/a. me@x.com\n\n[^n]: Note here",
        },
    )
    assert render(document) == (
        "<p>Hi<sup class=\"footnote-ref\"><a href=\"#fn1\" id=\"fnref1\">[1]</a></sup> there.</p>\n"
        "<table>\n"
        "<thead>\n"
        "<tr>\n"
        "<th style=\"text-align:left\">a</th>\n"
        "<th style=\"text-align:right\">b</th>\n"
        "</tr>\n"
        "</thead>\n"
        "<tbody>\n"
        "<tr>\n"
        "<td style=\"text-align:left\">1</td>\n"
        "<td style=\"text-align:right\">2</td>\n"
        "</tr>\n"
        "</tbody>\n"
        "</table>\n"
        "<p><s>del</s> <mark>m</mark> H<sub>2</sub>O x<sup>2</sup> <a href=\"https://example.com/a\">"
        "https://example.com/a</a>. <a href=\"mailto:me@x.com\">me@x.com</a></p>\n"
        "<hr class=\"footnotes-sep\">\n"
        "<section class=\"footnotes\">\n"
        "<ol class=\"footnotes-list\">\n"
        "<li id=\"fn1\" class=\"footnote-item\"><p>Note here <a href=\"#fnref1\" class=\"footnote-backref\">"
        "↩︎</a></p>\n"
        "</li>\n"
        "</ol>\n"
        "</section>\n"
    )


def test_codeblock_card():
    """Escaped code, a language class, a caption figure; blank code renders nothing."""
    document = doc(
        {
            "type": "codeblock",
            "version": 1,
            "code": "if (a < b && c) {\n  return \"x\";\n}",
            "language": "javascript",
            "caption": "Some <b>code</b>",
        },
        {"type": "codeblock", "code": "plain", "language": ""},
        {"type": "codeblock", "code": "   "},
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-code-card\"><pre><code class=\"language-javascript\">if (a &lt; b "
        "&amp;&amp; c) {\n"
        "  return \"x\";\n"
        "}</code></pre><figcaption>Some <b>code</b></figcaption></figure><pre><code>plain</code></pre>"
    )


def test_horizontal_rule_card():
    """A divider is a bare <hr>."""
    document = doc(p(t("a")), {"type": "horizontalrule", "version": 1}, p(t("b")))
    assert render(document) == "<p>a</p><hr><p>b</p>"


def test_video_card():
    """The player template, the poster pixel, and null dimensions written as Ghost writes them."""
    document = doc(
        {
            "type": "video",
            "version": 1,
            "src": "/media/v.mp4",
            "caption": "A <i>video</i>",
            "fileName": "v.mp4",
            "mimeType": "video/mp4",
            "width": 1920,
            "height": 1080,
            "duration": 125.6,
            "thumbnailSrc": "/media/thumb.jpg",
            "customThumbnailSrc": "",
            "thumbnailWidth": 1920,
            "thumbnailHeight": 1080,
            "cardWidth": "wide",
            "loop": False,
            "visibility": VIS,
        },
        {
            "type": "video",
            "src": "/media/v.mp4",
            "width": None,
            "height": None,
            "duration": 5,
            "thumbnailSrc": "",
            "customThumbnailSrc": "/media/c's.jpg",
            "cardWidth": "regular",
            "loop": True,
        },
    )
    assert render(document) == (
        "<figure class=\"kg-card kg-video-card kg-width-wide kg-card-hascaption\" "
        "data-kg-thumbnail=\"/media/thumb.jpg\" data-kg-custom-thumbnail=\"\">\n"
        "            <div class=\"kg-video-container\">\n"
        "                <video src=\"/media/v.mp4\" "
        "poster=\"data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7\" "
        "width=\"1920\" height=\"1080\" playsinline=\"\" preload=\"metadata\" style=\"aspect-ratio: 1920 / 1080; "
        "background: transparent url('/media/thumb.jpg') 50% 50% / cover no-repeat;\"></video>\n"
        "                <div class=\"kg-video-overlay\">\n"
        "                    <button class=\"kg-video-large-play-icon\" aria-label=\"Play video\">\n"
        "                        <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                            <path d=\"M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 "
        "1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z\"></path>\n"
        "                        </svg>\n"
        "                    </button>\n"
        "                </div>\n"
        "                <div class=\"kg-video-player-container\">\n"
        "                    <div class=\"kg-video-player\">\n"
        "                        <button class=\"kg-video-play-icon\" aria-label=\"Play video\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 "
        "1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <button class=\"kg-video-pause-icon kg-video-hide\" aria-label=\"Pause "
        "video\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <rect x=\"3\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect>\n"
        "                                <rect x=\"14\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <span class=\"kg-video-current-time\">0:00</span>\n"
        "                        <div class=\"kg-video-time\">\n"
        "                            /<span class=\"kg-video-duration\">2:05</span>\n"
        "                        </div>\n"
        "                        <input type=\"range\" class=\"kg-video-seek-slider\" max=\"100\" value=\"0\">\n"
        "                        <button class=\"kg-video-playback-rate\" aria-label=\"Adjust playback "
        "speed\">1×</button>\n"
        "                        <button class=\"kg-video-unmute-icon\" aria-label=\"Unmute\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M15.189 2.021a9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 "
        "1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 9.73 9.73 0 0 0 "
        "7.924 4.85h.06a1 1 0 0 0 1-1V3.02a1 1 0 0 0-1.06-.998Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <button class=\"kg-video-mute-icon kg-video-hide\" aria-label=\"Mute\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M16.177 4.3a.248.248 0 0 0 .073-.176v-1.1a1 1 0 0 "
        "0-1.061-1 9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 "
        "3h.114a.251.251 0 0 0 .177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 22a1 1 0 0 0 0 "
        "1.414l.009.009a1 1 0 0 0 1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 0 0 1 .177.075 "
        "10.081 10.081 0 0 0 6.5 2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <input type=\"range\" class=\"kg-video-volume-slider\" max=\"100\" "
        "value=\"100\">\n"
        "                    </div>\n"
        "                </div>\n"
        "            </div>\n"
        "            <figcaption>A <i>video</i></figcaption>\n"
        "        </figure><figure class=\"kg-card kg-video-card kg-width-regular\" data-kg-thumbnail=\"\" "
        "data-kg-custom-thumbnail=\"/media/c's.jpg\">\n"
        "            <div class=\"kg-video-container\">\n"
        "                <video src=\"/media/v.mp4\" "
        "poster=\"data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7\" "
        "width=\"null\" height=\"null\" loop=\"\" autoplay=\"\" muted=\"\" playsinline=\"\" preload=\"metadata\" "
        "style=\"aspect-ratio: 16 / 9; background: transparent url('/media/c%27s.jpg') 50% 50% / cover "
        "no-repeat;\"></video>\n"
        "                <div class=\"kg-video-overlay\">\n"
        "                    <button class=\"kg-video-large-play-icon\" aria-label=\"Play video\">\n"
        "                        <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                            <path d=\"M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 "
        "1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z\"></path>\n"
        "                        </svg>\n"
        "                    </button>\n"
        "                </div>\n"
        "                <div class=\"kg-video-player-container kg-video-hide\">\n"
        "                    <div class=\"kg-video-player\">\n"
        "                        <button class=\"kg-video-play-icon\" aria-label=\"Play video\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 "
        "1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <button class=\"kg-video-pause-icon kg-video-hide\" aria-label=\"Pause "
        "video\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <rect x=\"3\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect>\n"
        "                                <rect x=\"14\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <span class=\"kg-video-current-time\">0:00</span>\n"
        "                        <div class=\"kg-video-time\">\n"
        "                            /<span class=\"kg-video-duration\">0:05</span>\n"
        "                        </div>\n"
        "                        <input type=\"range\" class=\"kg-video-seek-slider\" max=\"100\" value=\"0\">\n"
        "                        <button class=\"kg-video-playback-rate\" aria-label=\"Adjust playback "
        "speed\">1×</button>\n"
        "                        <button class=\"kg-video-unmute-icon\" aria-label=\"Unmute\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M15.189 2.021a9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 "
        "1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 9.73 9.73 0 0 0 "
        "7.924 4.85h.06a1 1 0 0 0 1-1V3.02a1 1 0 0 0-1.06-.998Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <button class=\"kg-video-mute-icon kg-video-hide\" aria-label=\"Mute\">\n"
        "                            <svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\">\n"
        "                                <path d=\"M16.177 4.3a.248.248 0 0 0 .073-.176v-1.1a1 1 0 0 "
        "0-1.061-1 9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 "
        "3h.114a.251.251 0 0 0 .177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 22a1 1 0 0 0 0 "
        "1.414l.009.009a1 1 0 0 0 1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 0 0 1 .177.075 "
        "10.081 10.081 0 0 0 6.5 2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z\"></path>\n"
        "                            </svg>\n"
        "                        </button>\n"
        "                        <input type=\"range\" class=\"kg-video-volume-slider\" max=\"100\" "
        "value=\"100\">\n"
        "                    </div>\n"
        "                </div>\n"
        "            </div>\n"
        "            \n"
        "        </figure>"
    )


def test_audio_card():
    """The audio player, with and without a thumbnail."""
    document = doc(
        {
            "type": "audio",
            "version": 1,
            "src": "/media/a.mp3",
            "title": "Episode <1>",
            "duration": 3605,
            "mimeType": "audio/mpeg",
            "thumbnailSrc": "/media/t.jpg",
            "visibility": VIS,
        },
        {"type": "audio", "src": "/media/b.mp3", "title": "", "duration": 12.5},
    )
    assert render(document) == (
        "<div class=\"kg-card kg-audio-card\"><img src=\"/media/t.jpg\" alt=\"audio-thumbnail\" "
        "class=\"kg-audio-thumbnail\"><div class=\"kg-audio-thumbnail placeholder kg-audio-hide\"><svg "
        "width=\"24\" height=\"24\" fill=\"none\"><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M7.5 "
        "15.33a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 1-4.5 "
        "0ZM15 13.83a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 "
        "1-4.5 0Z\"></path><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M14.486 6.81A2.25 2.25 0 0 1 "
        "17.25 9v5.579a.75.75 0 0 1-1.5 0v-5.58a.75.75 0 0 0-.932-.727.755.755 0 0 "
        "1-.059.013l-4.465.744a.75.75 0 0 0-.544.72v6.33a.75.75 0 0 1-1.5 0v-6.33a2.25 2.25 0 0 1 "
        "1.763-2.194l4.473-.746Z\"></path><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M3 1.5a.75.75 "
        "0 0 0-.75.75v19.5a.75.75 0 0 0 .75.75h18a.75.75 0 0 0 .75-.75V5.133a.75.75 0 0 "
        "0-.225-.535l-.002-.002-3-2.883A.75.75 0 0 0 18 1.5H3ZM1.409.659A2.25 2.25 0 0 1 3 0h15a2.25 "
        "2.25 0 0 1 1.568.637l.003.002 3 2.883a2.25 2.25 0 0 1 .679 1.61V21.75A2.25 2.25 0 0 1 21 "
        "24H3a2.25 2.25 0 0 1-2.25-2.25V2.25c0-.597.237-1.169.659-1.591Z\"></path></svg></div><div "
        "class=\"kg-audio-player-container\"><audio src=\"/media/a.mp3\" preload=\"metadata\"></audio><div "
        "class=\"kg-audio-title\">Episode &lt;1&gt;</div><div class=\"kg-audio-player\"><button "
        "class=\"kg-audio-play-icon\" aria-label=\"Play audio\"><svg viewBox=\"0 0 24 24\"><path d=\"M23.14 "
        "10.608 2.253.164A1.559 1.559 0 0 0 0 1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 "
        "13.393a1.557 1.557 0 0 0 0-2.785Z\"></path></svg></button><button class=\"kg-audio-pause-icon "
        "kg-audio-hide\" aria-label=\"Pause audio\"><svg viewBox=\"0 0 24 24\"><rect x=\"3\" y=\"1\" width=\"7\" "
        "height=\"22\" rx=\"1.5\" ry=\"1.5\"></rect><rect x=\"14\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect></svg></button><span class=\"kg-audio-current-time\">0:00</span><div class=\"kg-audio-time\">"
        "/<span class=\"kg-audio-duration\">3605</span></div><input type=\"range\" "
        "class=\"kg-audio-seek-slider\" max=\"100\" value=\"0\"><button class=\"kg-audio-playback-rate\" "
        "aria-label=\"Adjust playback speed\">1×</button><button class=\"kg-audio-unmute-icon\" "
        "aria-label=\"Unmute\"><svg viewBox=\"0 0 24 24\"><path d=\"M15.189 2.021a9.728 9.728 0 0 0-7.924 "
        "4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 "
        "9.73 9.73 0 0 0 7.924 4.85h.06a1 1 0 0 0 1-1V3.02a1 1 0 0 0-1.06-.998Z\"></path></svg></button>"
        "<button class=\"kg-audio-mute-icon kg-audio-hide\" aria-label=\"Mute\"><svg viewBox=\"0 0 24 24\">"
        "<path d=\"M16.177 4.3a.248.248 0 0 0 .073-.176v-1.1a1 1 0 0 0-1.061-1 9.728 9.728 0 0 0-7.924 "
        "4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h.114a.251.251 0 0 0 "
        ".177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 22a1 1 0 0 0 0 1.414l.009.009a1 1 0 0 0 "
        "1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 0 0 1 .177.075 10.081 10.081 0 0 0 6.5 "
        "2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z\"></path></svg></button><input "
        "type=\"range\" class=\"kg-audio-volume-slider\" max=\"100\" value=\"100\"></div></div></div><div "
        "class=\"kg-card kg-audio-card\"><img src=\"\" alt=\"audio-thumbnail\" class=\"kg-audio-thumbnail "
        "kg-audio-hide\"><div class=\"kg-audio-thumbnail placeholder\"><svg width=\"24\" height=\"24\" "
        "fill=\"none\"><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M7.5 15.33a.75.75 0 1 0 0 "
        "1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 1-4.5 0ZM15 13.83a.75.75 0 "
        "1 0 0 1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 1-4.5 0Z\"></path>"
        "<path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M14.486 6.81A2.25 2.25 0 0 1 17.25 "
        "9v5.579a.75.75 0 0 1-1.5 0v-5.58a.75.75 0 0 0-.932-.727.755.755 0 0 "
        "1-.059.013l-4.465.744a.75.75 0 0 0-.544.72v6.33a.75.75 0 0 1-1.5 0v-6.33a2.25 2.25 0 0 1 "
        "1.763-2.194l4.473-.746Z\"></path><path fill-rule=\"evenodd\" clip-rule=\"evenodd\" d=\"M3 1.5a.75.75 "
        "0 0 0-.75.75v19.5a.75.75 0 0 0 .75.75h18a.75.75 0 0 0 .75-.75V5.133a.75.75 0 0 "
        "0-.225-.535l-.002-.002-3-2.883A.75.75 0 0 0 18 1.5H3ZM1.409.659A2.25 2.25 0 0 1 3 0h15a2.25 "
        "2.25 0 0 1 1.568.637l.003.002 3 2.883a2.25 2.25 0 0 1 .679 1.61V21.75A2.25 2.25 0 0 1 21 "
        "24H3a2.25 2.25 0 0 1-2.25-2.25V2.25c0-.597.237-1.169.659-1.591Z\"></path></svg></div><div "
        "class=\"kg-audio-player-container\"><audio src=\"/media/b.mp3\" preload=\"metadata\"></audio><div "
        "class=\"kg-audio-title\"></div><div class=\"kg-audio-player\"><button class=\"kg-audio-play-icon\" "
        "aria-label=\"Play audio\"><svg viewBox=\"0 0 24 24\"><path d=\"M23.14 10.608 2.253.164A1.559 1.559 0 "
        "0 0 0 1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z\">"
        "</path></svg></button><button class=\"kg-audio-pause-icon kg-audio-hide\" aria-label=\"Pause "
        "audio\"><svg viewBox=\"0 0 24 24\"><rect x=\"3\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\">"
        "</rect><rect x=\"14\" y=\"1\" width=\"7\" height=\"22\" rx=\"1.5\" ry=\"1.5\"></rect></svg></button><span "
        "class=\"kg-audio-current-time\">0:00</span><div class=\"kg-audio-time\">/<span "
        "class=\"kg-audio-duration\">12.5</span></div><input type=\"range\" class=\"kg-audio-seek-slider\" "
        "max=\"100\" value=\"0\"><button class=\"kg-audio-playback-rate\" aria-label=\"Adjust playback speed\">"
        "1×</button><button class=\"kg-audio-unmute-icon\" aria-label=\"Unmute\"><svg viewBox=\"0 0 24 24\">"
        "<path d=\"M15.189 2.021a9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 "
        "3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 9.73 9.73 0 0 0 7.924 4.85h.06a1 1 0 0 0 "
        "1-1V3.02a1 1 0 0 0-1.06-.998Z\"></path></svg></button><button class=\"kg-audio-mute-icon "
        "kg-audio-hide\" aria-label=\"Mute\"><svg viewBox=\"0 0 24 24\"><path d=\"M16.177 4.3a.248.248 0 0 0 "
        ".073-.176v-1.1a1 1 0 0 0-1.061-1 9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 "
        "0 0-3 3v2a3 3 0 0 0 3 3h.114a.251.251 0 0 0 .177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 "
        "22a1 1 0 0 0 0 1.414l.009.009a1 1 0 0 0 1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 "
        "0 0 1 .177.075 10.081 10.081 0 0 0 6.5 2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z\">"
        "</path></svg></button><input type=\"range\" class=\"kg-audio-volume-slider\" max=\"100\" value=\"100\">"
        "</div></div></div>"
    )


def test_file_card():
    """The download card and its formatted size."""
    document = doc(
        {
            "type": "file",
            "version": 1,
            "src": "/media/f.pdf",
            "fileTitle": "Report",
            "fileCaption": "Annual & final",
            "fileName": "f.pdf",
            "fileSize": 123456,
            "visibility": VIS,
        },
        {"type": "file", "src": "/media/g.zip", "fileSize": 0},
    )
    assert render(document) == (
        "<div class=\"kg-card kg-file-card\"><a class=\"kg-file-card-container\" href=\"/media/f.pdf\" "
        "title=\"Download\" download=\"\"><div class=\"kg-file-card-contents\"><div class=\"kg-file-card-title\">"
        "Report</div><div class=\"kg-file-card-caption\">Annual &amp; final</div><div "
        "class=\"kg-file-card-metadata\"><div class=\"kg-file-card-filename\">f.pdf</div><div "
        "class=\"kg-file-card-filesize\">121 KB</div></div></div><div class=\"kg-file-card-icon\"><svg "
        "viewBox=\"0 0 24 24\"><defs><style>.a{fill:none;stroke:currentColor;stroke-linecap:round;stroke-li"
        "nejoin:round;stroke-width:1.5px;}</style></defs><title>download-circle</title><polyline "
        "class=\"a\" points=\"8.25 14.25 12 18 15.75 14.25\"></polyline><line class=\"a\" x1=\"12\" y1=\"6.75\" "
        "x2=\"12\" y2=\"18\"></line><circle class=\"a\" cx=\"12\" cy=\"12\" r=\"11.25\"></circle></svg></div></a>"
        "</div><div class=\"kg-card kg-file-card\"><a class=\"kg-file-card-container\" href=\"/media/g.zip\" "
        "title=\"Download\" download=\"\"><div class=\"kg-file-card-contents\"><div class=\"kg-file-card-title\">"
        "</div><div class=\"kg-file-card-caption\"></div><div class=\"kg-file-card-metadata\"><div "
        "class=\"kg-file-card-filename\"></div><div class=\"kg-file-card-filesize\">0 Byte</div></div></div>"
        "<div class=\"kg-file-card-icon\"><svg viewBox=\"0 0 24 24\"><defs><style>"
        ".a{fill:none;stroke:currentColor;stroke-linecap:round;stroke-linejoin:round;stroke-width:1.5px;}"
        "</style></defs><title>download-circle</title><polyline class=\"a\" points=\"8.25 14.25 12 18 15.75 "
        "14.25\"></polyline><line class=\"a\" x1=\"12\" y1=\"6.75\" x2=\"12\" y2=\"18\"></line><circle class=\"a\" "
        "cx=\"12\" cy=\"12\" r=\"11.25\"></circle></svg></div></a></div>"
    )


def test_header_card_version_1():
    """The one-line template, slug ids, image style and button."""
    document = doc(
        {
            "type": "header",
            "version": 1,
            "size": "large",
            "style": "image",
            "buttonEnabled": True,
            "buttonUrl": "https://x.test/?a&b",
            "buttonText": "Click <me>",
            "header": "Header <b>bold</b>",
            "subheader": "Sub header<br>",
            "backgroundImageSrc": "/media/bg.jpg",
            "visibility": VIS,
        },
        {
            "type": "header",
            "version": 1,
            "header": "",
            "subheader": "<br>",
            "buttonEnabled": True,
            "buttonUrl": "https://x",
            "buttonText": "Go",
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-header-card kg-width-full kg-size-large kg-style-image\" "
        "data-kg-background-image=\"/media/bg.jpg\" style=\"background-image: url('/media/bg.jpg')\"><h2 "
        "class=\"kg-header-card-header\" id=\"header-bold\"> Header <b>bold</b></h2><h3 "
        "class=\"kg-header-card-subheader\" id=\"sub-header\"> Sub header<br></h3><a "
        "class=\"kg-header-card-button\" href=\"https://x.test/?a&amp;b\"> Click &lt;me&gt; </a></div><div "
        "class=\"kg-card kg-header-card kg-width-full kg-size-small kg-style-dark\" "
        "data-kg-background-image=\"\" style=\"\"><a class=\"kg-header-card-button\" href=\"https://x\"> Go </a>"
        "</div>"
    )


def test_header_card_version_2():
    """Split layout with an image, and a wide one with only a heading."""
    document = doc(
        {
            "type": "header",
            "version": 2,
            "size": "small",
            "style": "dark",
            "buttonEnabled": True,
            "buttonUrl": "https://x.test",
            "buttonText": "Subscribe",
            "header": "<span style=\"white-space: pre-wrap;\">Big header</span>",
            "subheader": "<span>Sub</span>",
            "backgroundImageSrc": "/media/bg.jpg",
            "accentColor": "#FF1A75",
            "alignment": "center",
            "backgroundColor": "#000000",
            "backgroundImageWidth": 1200,
            "backgroundImageHeight": 800,
            "backgroundSize": "cover",
            "textColor": "#FFFFFF",
            "buttonColor": "accent",
            "buttonTextColor": "#000000",
            "layout": "split",
            "swapped": True,
            "visibility": VIS,
        },
        {
            "type": "header",
            "version": 2,
            "header": "Only header",
            "subheader": "",
            "buttonEnabled": False,
            "backgroundColor": "accent",
            "layout": "wide",
            "alignment": "left",
            "buttonColor": "#ff0000",
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-header-card kg-v2 kg-layout-split kg-width-full kg-swapped \" "
        "style=\"background-color: #000000;\" data-background-color=\"#000000\">\n"
        "            \n"
        "            <div class=\"kg-header-card-content\">\n"
        "                \n"
        "            <picture><img class=\"kg-header-card-image\" src=\"/media/bg.jpg\" loading=\"lazy\" "
        "alt=\"\"></picture>\n"
        "        \n"
        "                <div class=\"kg-header-card-text kg-align-center\">\n"
        "                    <h2 id=\"big-header\" class=\"kg-header-card-heading\" style=\"color: #FFFFFF;\" "
        "data-text-color=\"#FFFFFF\"><span style=\"white-space: pre-wrap;\">Big header</span></h2>\n"
        "                    <p id=\"sub\" class=\"kg-header-card-subheading\" style=\"color: #FFFFFF;\" "
        "data-text-color=\"#FFFFFF\"><span>Sub</span></p>\n"
        "                    <a href=\"https://x.test\" class=\"kg-header-card-button kg-style-accent\" "
        "style=\"color: #000000;\" data-button-color=\"accent\" data-button-text-color=\"#000000\">"
        "Subscribe</a>\n"
        "                </div>\n"
        "            </div>\n"
        "        </div><div class=\"kg-card kg-header-card kg-v2 kg-width-wide kg-style-accent\" "
        "data-background-color=\"accent\">\n"
        "            \n"
        "            <div class=\"kg-header-card-content\">\n"
        "                \n"
        "                <div class=\"kg-header-card-text \">\n"
        "                    <h2 id=\"only-header\" class=\"kg-header-card-heading\" style=\"color: #FFFFFF;\" "
        "data-text-color=\"#FFFFFF\">Only header</h2>\n"
        "                    \n"
        "                    \n"
        "                </div>\n"
        "            </div>\n"
        "        </div>"
    )


def test_product_card():
    """Image, star rating, description and button; a card with nothing in it renders nothing."""
    document = doc(
        {
            "type": "product",
            "version": 1,
            "productImageSrc": "/media/p.jpg",
            "productImageWidth": 600,
            "productImageHeight": 400,
            "productImageAlt": "A \"thing\" & more",
            "productTitle": "<span>Product</span>",
            "productDescription": "<p>Desc</p>",
            "productRatingEnabled": True,
            "productStarRating": 3,
            "productButtonEnabled": True,
            "productButton": "Buy <now>",
            "productUrl": "https://x.test/buy?a&b",
            "visibility": VIS,
        },
        {"type": "product"},
    )
    assert render(document) == (
        "<div class=\"kg-card kg-product-card\">\n"
        "            <div class=\"kg-product-card-container\">\n"
        "                <img src=\"/media/p.jpg\" width=\"600\" height=\"400\" alt=\"A &quot;thing&quot; &amp; "
        "more\" class=\"kg-product-card-image\" loading=\"lazy\">\n"
        "                <div class=\"kg-product-card-title-container\">\n"
        "                    <h4 class=\"kg-product-card-title\"><span>Product</span></h4>\n"
        "                </div>\n"
        "                \n"
        "                    <div class=\"kg-product-card-rating\">\n"
        "                        <span class=\"kg-product-card-rating-active kg-product-card-rating-star\">"
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><path "
        "d=\"M12.729,1.2l3.346,6.629,6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,"
        "1-1.151.935L12,19.934,5.48,23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,"
        ".5-1.374l6.44-.638L11.271,1.2A.819.819,0,0,1,12.729,1.2Z\"></path></svg></span>\n"
        "                        <span class=\"kg-product-card-rating-active kg-product-card-rating-star\">"
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><path "
        "d=\"M12.729,1.2l3.346,6.629,6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,"
        "1-1.151.935L12,19.934,5.48,23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,"
        ".5-1.374l6.44-.638L11.271,1.2A.819.819,0,0,1,12.729,1.2Z\"></path></svg></span>\n"
        "                        <span class=\"kg-product-card-rating-active kg-product-card-rating-star\">"
        "<svg xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><path "
        "d=\"M12.729,1.2l3.346,6.629,6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,"
        "1-1.151.935L12,19.934,5.48,23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,"
        ".5-1.374l6.44-.638L11.271,1.2A.819.819,0,0,1,12.729,1.2Z\"></path></svg></span>\n"
        "                        <span class=\" kg-product-card-rating-star\"><svg "
        "xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><path "
        "d=\"M12.729,1.2l3.346,6.629,6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,"
        "1-1.151.935L12,19.934,5.48,23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,"
        ".5-1.374l6.44-.638L11.271,1.2A.819.819,0,0,1,12.729,1.2Z\"></path></svg></span>\n"
        "                        <span class=\" kg-product-card-rating-star\"><svg "
        "xmlns=\"http://www.w3.org/2000/svg\" viewBox=\"0 0 24 24\"><path "
        "d=\"M12.729,1.2l3.346,6.629,6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,"
        "1-1.151.935L12,19.934,5.48,23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,"
        ".5-1.374l6.44-.638L11.271,1.2A.819.819,0,0,1,12.729,1.2Z\"></path></svg></span>\n"
        "                    </div>\n"
        "                \n"
        "\n"
        "                <div class=\"kg-product-card-description\"><p>Desc</p></div>\n"
        "                \n"
        "                    <a href=\"https://x.test/buy?a&amp;b\" class=\"kg-product-card-button "
        "kg-product-card-btn-accent\" target=\"_blank\" rel=\"noopener noreferrer\"><span>Buy "
        "&lt;now&gt;</span></a>\n"
        "                \n"
        "            </div>\n"
        "        </div>"
    )


def test_paywall_card():
    """The paywall marker is the members-only comment."""
    document = doc(p(t("free")), {"type": "paywall", "version": 1}, p(t("paid")))
    assert render(document) == "<p>free</p><!--members-only--><p>paid</p>"


def test_signup_card():
    """The members form, labels as hidden inputs, the empty subheader removed."""
    document = doc(
        {
            "type": "signup",
            "version": 1,
            "alignment": "center",
            "backgroundColor": "#F0F0F0",
            "backgroundImageSrc": "",
            "backgroundSize": "cover",
            "textColor": "#000000",
            "buttonColor": "accent",
            "buttonTextColor": "#FFFFFF",
            "buttonText": "Subscribe",
            "disclaimer": "<span>No spam</span>",
            "header": "<span>Sign up</span>",
            "labels": ["one", "t\"wo"],
            "layout": "wide",
            "subheader": "",
            "successMessage": "Email sent!",
            "swapped": False,
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-signup-card kg-width-wide \" data-lexical-signup-form=\"\" "
        "style=\"background-color: #F0F0F0; display: none;\">\n"
        "            \n"
        "            <div class=\"kg-signup-card-content\">\n"
        "                \n"
        "                <div class=\"kg-signup-card-text kg-align-center\">\n"
        "                    <h2 class=\"kg-signup-card-heading\" style=\"color: #000000;\"><span>Sign "
        "up</span></h2>\n"
        "                    \n"
        "                    \n"
        "        <form class=\"kg-signup-card-form\" data-members-form=\"signup\">\n"
        "            <input data-members-label=\"\" type=\"hidden\" value=\"one\">\n"
        "<input data-members-label=\"\" type=\"hidden\" value=\"t&quot;wo\">\n"
        "            <div class=\"kg-signup-card-fields\">\n"
        "                <input class=\"kg-signup-card-input\" id=\"email\" data-members-email=\"\" "
        "type=\"email\" required=\"true\" placeholder=\"jamie@example.com\">\n"
        "                <button class=\"kg-signup-card-button kg-style-accent\" style=\"color: #FFFFFF;\" "
        "type=\"submit\">\n"
        "                    <span class=\"kg-signup-card-button-default\">Subscribe</span>\n"
        "                    <span class=\"kg-signup-card-button-loading\"><svg "
        "xmlns=\"http://www.w3.org/2000/svg\" height=\"24\" width=\"24\" viewBox=\"0 0 24 24\">\n"
        "        <g stroke-linecap=\"round\" stroke-width=\"2\" fill=\"currentColor\" stroke=\"none\" "
        "stroke-linejoin=\"round\" class=\"nc-icon-wrapper\">\n"
        "            <g class=\"nc-loop-dots-4-24-icon-o\">\n"
        "                <circle cx=\"4\" cy=\"12\" r=\"3\"></circle>\n"
        "                <circle cx=\"12\" cy=\"12\" r=\"3\"></circle>\n"
        "                <circle cx=\"20\" cy=\"12\" r=\"3\"></circle>\n"
        "            </g>\n"
        "            <style data-cap=\"butt\">\n"
        "                .nc-loop-dots-4-24-icon-o{--animation-duration:0.8s}\n"
        "                .nc-loop-dots-4-24-icon-o "
        "*{opacity:.4;transform:scale(.75);animation:nc-loop-dots-4-anim var(--animation-duration) "
        "infinite}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(1){transform-origin:4px "
        "12px;animation-delay:-.3s;animation-delay:calc(var(--animation-duration)/-2.666)}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(2){transform-origin:12px "
        "12px;animation-delay:-.15s;animation-delay:calc(var(--animation-duration)/-5.333)}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(3){transform-origin:20px 12px}\n"
        "                @keyframes nc-loop-dots-4-anim{0%,100%{opacity:.4;transform:scale(.75)}50%{opaci"
        "ty:1;transform:scale(1)}}\n"
        "            </style>\n"
        "        </g>\n"
        "    </svg></span>\n"
        "                </button>\n"
        "            </div>\n"
        "            <div class=\"kg-signup-card-success\" style=\"color: #000000;\">\n"
        "                Email sent!\n"
        "            </div>\n"
        "            <div class=\"kg-signup-card-error\" style=\"color: #000000;\" data-members-error=\"\">"
        "</div>\n"
        "        </form>\n"
        "        \n"
        "                    <p class=\"kg-signup-card-disclaimer\" style=\"color: #000000;\"><span>No "
        "spam</span></p>\n"
        "                </div>\n"
        "            </div>\n"
        "        </div>"
    )


def test_signup_card_split_layout():
    """A split layout with an image, a transparent background and no disclaimer."""
    document = doc(
        {
            "type": "signup",
            "backgroundColor": "transparent",
            "backgroundImageSrc": "/media/s.jpg",
            "layout": "split",
            "header": "H",
            "subheader": "S",
            "disclaimer": "",
            "buttonColor": "#123456",
            "labels": [],
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-signup-card kg-layout-split kg-width-full \" data-lexical-signup-form=\"\" "
        "style=\"background-color: transparent; display: none;\">\n"
        "            \n"
        "            <div class=\"kg-signup-card-content\">\n"
        "                \n"
        "        <picture><img class=\"kg-signup-card-image\" src=\"/media/s.jpg\" alt=\"\"></picture>\n"
        "    \n"
        "                <div class=\"kg-signup-card-text \">\n"
        "                    <h2 class=\"kg-signup-card-heading\">H</h2>\n"
        "                    <p class=\"kg-signup-card-subheading\">S</p>\n"
        "                    \n"
        "        <form class=\"kg-signup-card-form\" data-members-form=\"signup\">\n"
        "            \n"
        "            <div class=\"kg-signup-card-fields\">\n"
        "                <input class=\"kg-signup-card-input\" id=\"email\" data-members-email=\"\" "
        "type=\"email\" required=\"true\" placeholder=\"jamie@example.com\">\n"
        "                <button class=\"kg-signup-card-button \" style=\"background-color: #123456;color: "
        "#FFFFFF;\" type=\"submit\">\n"
        "                    <span class=\"kg-signup-card-button-default\">Subscribe</span>\n"
        "                    <span class=\"kg-signup-card-button-loading\"><svg "
        "xmlns=\"http://www.w3.org/2000/svg\" height=\"24\" width=\"24\" viewBox=\"0 0 24 24\">\n"
        "        <g stroke-linecap=\"round\" stroke-width=\"2\" fill=\"currentColor\" stroke=\"none\" "
        "stroke-linejoin=\"round\" class=\"nc-icon-wrapper\">\n"
        "            <g class=\"nc-loop-dots-4-24-icon-o\">\n"
        "                <circle cx=\"4\" cy=\"12\" r=\"3\"></circle>\n"
        "                <circle cx=\"12\" cy=\"12\" r=\"3\"></circle>\n"
        "                <circle cx=\"20\" cy=\"12\" r=\"3\"></circle>\n"
        "            </g>\n"
        "            <style data-cap=\"butt\">\n"
        "                .nc-loop-dots-4-24-icon-o{--animation-duration:0.8s}\n"
        "                .nc-loop-dots-4-24-icon-o "
        "*{opacity:.4;transform:scale(.75);animation:nc-loop-dots-4-anim var(--animation-duration) "
        "infinite}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(1){transform-origin:4px "
        "12px;animation-delay:-.3s;animation-delay:calc(var(--animation-duration)/-2.666)}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(2){transform-origin:12px "
        "12px;animation-delay:-.15s;animation-delay:calc(var(--animation-duration)/-5.333)}\n"
        "                .nc-loop-dots-4-24-icon-o :nth-child(3){transform-origin:20px 12px}\n"
        "                @keyframes nc-loop-dots-4-anim{0%,100%{opacity:.4;transform:scale(.75)}50%{opaci"
        "ty:1;transform:scale(1)}}\n"
        "            </style>\n"
        "        </g>\n"
        "    </svg></span>\n"
        "                </button>\n"
        "            </div>\n"
        "            <div class=\"kg-signup-card-success\">\n"
        "                Email sent! Check your inbox to complete your signup.\n"
        "            </div>\n"
        "            <div class=\"kg-signup-card-error\" data-members-error=\"\"></div>\n"
        "        </form>\n"
        "        \n"
        "                    \n"
        "                </div>\n"
        "            </div>\n"
        "        </div>"
    )


def test_call_to_action_card():
    """Sponsor label cleaned to its inner content, linked image, text and button."""
    document = doc(
        {
            "type": "call-to-action",
            "version": 1,
            "layout": "immersive",
            "alignment": "center",
            "textValue": "<p><span style=\"white-space: pre-wrap;\">Text</span></p>",
            "showButton": True,
            "showDividers": False,
            "buttonText": "Learn more",
            "buttonUrl": "https://x.test",
            "buttonColor": "#000000",
            "buttonTextColor": "#ffffff",
            "hasSponsorLabel": True,
            "sponsorLabel": "<p><span style=\"white-space: pre-wrap;\">SPONSORED</span></p>",
            "backgroundColor": "grey",
            "linkColor": "accent",
            "imageUrl": "/media/c.jpg",
            "imageWidth": 200,
            "imageHeight": 100,
            "visibility": VIS,
        },
        {
            "type": "call-to-action",
            "textValue": "",
            "showButton": False,
            "hasSponsorLabel": False,
            "backgroundColor": "bad color!",
            "buttonColor": "nope nope",
        },
    )
    assert render(document) == (
        "<div class=\"kg-card kg-cta-card kg-cta-bg-grey kg-cta-immersive kg-cta-no-dividers "
        "kg-cta-has-img kg-cta-link-accent kg-cta-centered\" data-layout=\"immersive\">\n"
        "            \n"
        "                <div class=\"kg-cta-sponsor-label-wrapper\">\n"
        "                    <div class=\"kg-cta-sponsor-label\">\n"
        "                        <span style=\"white-space: pre-wrap;\">SPONSORED</span>\n"
        "                    </div>\n"
        "                </div>\n"
        "            \n"
        "            <div class=\"kg-cta-content\">\n"
        "                \n"
        "                    <div class=\"kg-cta-image-container\">\n"
        "                        <a href=\"https://x.test\"><img src=\"/media/c.jpg\" alt=\"CTA Image\" "
        "data-image-dimensions=\"200x100\"></a>\n"
        "                    </div>\n"
        "                \n"
        "                \n"
        "                    <div class=\"kg-cta-content-inner\">\n"
        "                    \n"
        "                        <div class=\"kg-cta-text\">\n"
        "                            <p><span style=\"white-space: pre-wrap;\">Text</span></p>\n"
        "                        </div>\n"
        "                    \n"
        "                    \n"
        "                        <a href=\"https://x.test\" class=\"kg-cta-button \" "
        "style=\"background-color: #000000; color: #ffffff;\">\n"
        "                            Learn more\n"
        "                        </a>\n"
        "                        \n"
        "                    </div>\n"
        "                \n"
        "            </div>\n"
        "        </div><div class=\"kg-card kg-cta-card kg-cta-bg-white kg-cta-minimal    \" "
        "data-layout=\"minimal\">\n"
        "            \n"
        "            <div class=\"kg-cta-content\">\n"
        "                \n"
        "                \n"
        "            </div>\n"
        "        </div>"
    )


def test_email_cards_render_nothing_on_the_web():
    """Email-only content is left out of the web page."""
    document = doc(
        {"type": "email", "version": 1, "html": "<p>Hey {first_name}</p>"},
        {
            "type": "email-cta",
            "version": 1,
            "html": "<p>x</p>",
            "showButton": True,
            "buttonText": "b",
            "buttonUrl": "u",
        },
        p(t("web")),
    )
    assert render(document) == "<p>web</p>"


def test_hidden_card_renders_nothing():
    """A card hidden from the web renders nothing, in Ghost too."""
    document = doc(
        {
            "type": "callout",
            "calloutText": "hidden",
            "visibility": {
                "web": {"nonMember": False, "memberSegment": ""},
                "email": {"memberSegment": "status:free,status:-free"},
            },
        },
        p(t("shown")),
    )
    assert render(document) == "<p>shown</p>"


def test_members_only_card_is_hidden_from_visitors():
    """Ghost wraps it in a gated block its server strips for visitors; the port strips it here."""
    # Ghost: the card inside <!--kg-gated-block:begin nonMember:false ...--> markers.
    document = doc(
        {
            "type": "html",
            "html": "<p>members</p>",
            "visibility": {
                "web": {"nonMember": False, "memberSegment": "status:free,status:-free"},
                "email": {"memberSegment": ""},
            },
        },
        p(t("after")),
    )
    assert render(document) == "<p>after</p>"


def test_card_visible_to_visitors_renders_without_gate_markers():
    """Visitors may see it, so the gated block opens to its content."""
    # Ghost: the same inside <!--kg-gated-block:begin nonMember:true ...--> markers.
    document = doc(
        {
            "type": "html",
            "html": "<p>public+paid</p>",
            "visibility": {"web": {"nonMember": True, "memberSegment": "status:-free"}, "email": {"memberSegment": ""}},
        },
    )
    assert render(document) == (
        "\n"
        "<!--kg-card-begin: html-->\n"
        "<p>public+paid</p>\n"
        "<!--kg-card-end: html-->\n"
    )


def test_old_visibility_format_is_migrated():
    """showOnWeb false hides the card; emailOnly false shows it."""
    document = doc(
        {"type": "html", "html": "<p>old</p>", "visibility": {"showOnWeb": False, "showOnEmail": True}},
        {"type": "html", "html": "<p>old2</p>", "visibility": {"emailOnly": False}},
    )
    assert render(document) == (
        "\n"
        "<!--kg-card-begin: html-->\n"
        "<p>old2</p>\n"
        "<!--kg-card-end: html-->\n"
    )


def test_transistor_card_is_for_members_only_by_default():
    """Its default visibility hides it from visitors."""
    # Ghost: the embed inside members-only gated block markers.
    document = doc({"type": "transistor", "version": 1, "accentColor": "", "backgroundColor": ""}, p(t("x")))
    assert render(document) == "<p>x</p>"

def test_unknown_nodes_render_their_children():
    """Ghost fails on node types it doesn't know; the port renders what it can."""
    document = doc(el("mystery", t("inside")), {"type": "mystery-card", "foo": 1}, p(t("end")))
    assert render(document) == "inside<p>end</p>"


def test_accepts_the_stored_json_string_and_leaves_a_dict_unchanged():
    """The stored string and the parsed document render alike; normalizing works on a copy."""
    document = doc(p(t("a", 1), t("b", 1)), p(t("x "), el("at-link", linkFormat=None), t(" y")))
    before = copy.deepcopy(document)
    assert render(json.dumps(document)) == render(document) == "<p><strong>ab</strong></p><p>x y</p>"
    assert document == before


@pytest.mark.parametrize("document", [
    None, 5, "", "not json", "[]", "{}", {"root": None}, {"root": {"children": "x"}},
    {"root": {"children": [None, 1, "s", [], {"type": None}]}},
    doc({"type": "paragraph", "children": [{"type": "text", "text": 5, "format": "bold"},
                                            {"type": "text", "text": None, "format": None},
                                            {"type": "link", "url": 7, "children": None}]}),
    doc({"type": "list", "listType": "number", "start": "3", "children": [{"type": "listitem", "children": "x"}, 5]}),
    doc(*[{"type": card, "src": 5, "caption": ["a"], "html": {"a": 1}, "images": "x", "metadata": "m",
           "visibility": "v", "calloutText": 3, "labels": "l", "version": "2", "markdown": 4, "code": 9,
           "buttonUrl": 1, "url": 2, "textValue": 3}
          for card in ("image", "gallery", "bookmark", "button", "callout", "toggle", "html", "markdown",
                       "codeblock", "embed", "video", "audio", "file", "header", "product", "signup",
                       "call-to-action", "transistor", "paywall", "horizontalrule", "email", "email-cta")]),
])
def test_malformed_documents_never_raise(document):
    """Whatever is stored, rendering returns a string."""
    assert isinstance(render(document), str)


def test_a_broken_card_does_not_take_the_rest_of_the_post_down():
    """A toggle whose content breaks out of its root element renders nothing; the rest renders."""
    document = doc(p(t("before")), {"type": "toggle", "heading": "h", "content": "</div></div><div>x"},
                   p(t("after")))
    assert render(document) == "<p>before</p><p>after</p>"
