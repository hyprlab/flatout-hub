"""Render a Ghost (Koenig) Lexical document to the HTML Ghost serves on the web.

A port of Ghost's kg-lexical-html-renderer and the web ("html" target)
renderers of kg-default-nodes. The post template styles Ghost's markup
(kg-card classes and so on), so the output follows Ghost's character for
character wherever it can. Ghost builds most cards with a DOM (jsdom) and
serializes them; this module does the same with a small element tree and an
HTML5-style serializer, so escaping, attribute quoting and the parsing of HTML
held in card fields come out the same.

Visibility is resolved for a public visitor of a site without members: a card
anyone can see renders as it is, a card hidden from visitors renders nothing.
"""

from __future__ import annotations

import html as _html
import html.parser as _html_parser
import json
import math
import re
from html.entities import html5 as _ENTITIES
from typing import Any, Callable

import markdown
from markdown.extensions import Extension
from markdown.inlinepatterns import SimpleTagInlineProcessor
from markdown.treeprocessors import Treeprocessor

__all__ = ["render"]


# --- JavaScript semantics -------------------------------------------------
# Ghost's renderers lean on JS truthiness, String() and trim(); these keep the
# same results for the odd values stored card data can hold.

_JS_WS = "\t\n\v\f\r    -     　﻿"
_JS_WS_RUN = re.compile(f"[{_JS_WS}]+")
_JS_TRIM = re.compile(f"^[{_JS_WS}]+|[{_JS_WS}]+\\Z")


def _js_trim(s: str) -> str:
    return _JS_TRIM.sub("", s)


def _truthy(v: Any) -> bool:
    if v is None or v is False:
        return False
    if v is True:
        return True
    if isinstance(v, (int, float)):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ""
    return True  # objects and arrays are always truthy in JS


def _js_number_str(n: float) -> str:
    if isinstance(n, int):
        return str(n)
    if math.isnan(n):
        return "NaN"
    if math.isinf(n):
        return "Infinity" if n > 0 else "-Infinity"
    if n == int(n) and abs(n) < 1e21:
        return str(int(n))
    return repr(n)


def _js_string(v: Any) -> str:
    """String(v), as a template literal or setAttribute() writes it."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return _js_number_str(v)
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return ",".join("" if x is None else _js_string(x) for x in v)
    if isinstance(v, dict):
        return "[object Object]"
    return str(v)


def _js_number(v: Any) -> float:
    """Number(v)."""
    if v is None or v is False:
        return 0
    if v is True:
        return 1
    if isinstance(v, (int, float)):
        return v
    if isinstance(v, str):
        s = _js_trim(v)
        if s == "":
            return 0
        if s in ("Infinity", "+Infinity", "-Infinity"):
            return -math.inf if s[0] == "-" else math.inf
        try:
            if s[:2].lower() == "0x":
                return int(s[2:], 16)
            if "_" in s or not re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", s):
                return math.nan  # Python's float() also takes "inf", "nan" and "1_000"
            return float(s)
        except ValueError:
            return math.nan
    return math.nan


def _js_round(x: float) -> int:
    """Math.round: halves round up, not to even."""
    return math.floor(x + 0.5)


def _v8_sort(items: list, compare: Callable[[Any, Any], int]) -> None:
    """Array.prototype.sort as V8 runs it on short arrays.

    Ghost sorts format tags with a comparator that isn't consistent, so the
    order depends on V8's algorithm (TimSort, which for arrays this short is a
    run scan followed by binary insertion). Ported to give the same order.
    """
    n = len(items)
    if n < 2:
        return
    # CountAndMakeRun
    run = 2
    descending = compare(items[1], items[0]) < 0
    previous = items[1]
    for idx in range(2, n):
        order = compare(items[idx], previous)
        if (descending and order >= 0) or (not descending and order < 0):
            break
        previous = items[idx]
        run += 1
    if descending:
        items[:run] = items[:run][::-1]
    # BinaryInsertionSort(low=0, start=run, high=n)
    for start in range(run, n):
        pivot = items[start]
        left, right = 0, start
        while left < right:
            mid = left + ((right - left) >> 1)
            if compare(pivot, items[mid]) < 0:
                right = mid
            else:
                left = mid + 1
        for p in range(start, left, -1):
            items[p] = items[p - 1]
        items[left] = pivot


# --- Ghost's escaping helpers -----------------------------------------------

_STRICT_ENTITY = re.compile(r"&(#[0-9]+;|#[xX][0-9a-fA-F]+;|[A-Za-z][A-Za-z0-9]*;)")


def _decode_strict(s: str) -> str:
    """entities.decodeHTMLStrict: only entities that end in a semicolon."""

    def repl(m: re.Match) -> str:
        ref = m.group(1)
        if ref.startswith("#"):
            return _html.unescape(m.group(0))
        return _ENTITIES.get(ref, m.group(0))

    return _STRICT_ENTITY.sub(repl, s)


def _escape_html(v: Any) -> str:
    """kg-default-nodes escapeHtml: decode entities, then escape five chars."""
    s = _decode_strict("" if v is None else _js_string(v))
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#039;"))


def _escape_attribute(s: str) -> str:
    """entities.escapeAttribute."""
    return s.replace("&", "&amp;").replace('"', "&quot;").replace(" ", "&nbsp;")


_CSS_URL_STRIP = re.compile(r"^[\x00- ]+|[\x00- ]+\Z")
_CSS_URL_ENCODE = re.compile(f"[\"'\\\\{_JS_WS}\\x00-\\x1f\\x7f]")


def _css_url(url: Any) -> str:
    """kg-default-nodes cssUrl: a quoted CSS url() for a style attribute."""
    s = _decode_strict("" if url is None else _js_string(url))
    s = _CSS_URL_STRIP.sub("", s)
    s = re.sub(r"[\t\n\r]", "", s)
    s = _CSS_URL_ENCODE.sub(
        lambda m: "%27" if m.group(0) == "'" else "".join(f"%{b:02X}" for b in m.group(0).encode("utf-8")), s)
    s = s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return f"url('{s}')"


_COLOR_PATTERN = re.compile(
    r"(?:#[\da-f]{3,8}|[a-z][a-z\d-]*|(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)"
    rf"\([A-Za-z0-9_{_JS_WS}.,%/+-]+\))", re.IGNORECASE)


def _sanitize_color(color: Any, fallback: str = "") -> str:
    if not isinstance(color, str):
        return fallback
    trimmed = _js_trim(color)
    return trimmed if _COLOR_PATTERN.fullmatch(trimmed) else fallback


_KG_SLUG_SYMBOLS = re.compile(r"[\][!\"#$%&'()*+,./:;<=>?@\\^_{|}~]")
_KG_SLUG_DASHES = re.compile(r"^-|-{2,}|-\Z")


def _encode_uri_component(s: str) -> str:
    keep = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'()"
    return "".join(c if c in keep else "".join(f"%{b:02X}" for b in c.encode("utf-8")) for c in s)


def _kg_slugify(s: Any) -> str:
    """@tryghost/kg-utils slugify with Ghost 4+ rules (heading ids)."""
    if not isinstance(s, str) or _js_trim(s) == "":
        return ""
    s = _KG_SLUG_SYMBOLS.sub("", _js_trim(s).lower())
    s = _KG_SLUG_DASHES.sub("", _JS_WS_RUN.sub("-", s))
    return _encode_uri_component(s)


def _basic_slugify(s: Any) -> str:
    """kg-default-nodes slugify, used for header card ids."""
    s = _js_string(s)
    s = re.sub(r"<[^>]*>?", "", s)
    s = re.sub(f"[^A-Za-z0-9_{_JS_WS}]", "", s)
    return _JS_WS_RUN.sub("-", s).lower()


def _oneline(s: str) -> str:
    """The `html` template tag: drop newlines, indentation and space between tags."""
    s = re.sub(f"\n[{_JS_WS}]+", " ", s)
    s = re.sub(f">[{_JS_WS}]+<", "><", s)
    s = re.sub(f"[{_JS_WS}]+>", ">", s)
    return _js_trim(s)


def _bytes_to_size(n: Any) -> str:
    if not _truthy(n):
        return "0 Byte"
    n = _js_number(n)
    sizes = ["Bytes", "KB", "MB", "GB", "TB"]
    try:
        i = math.floor(math.log(n) / math.log(1024))
        unit = sizes[i] if 0 <= i < len(sizes) else "undefined"
        return f"{_js_number_str(_js_round(n / math.pow(1024, i)))} {unit}"
    except (ValueError, OverflowError):
        return "NaN undefined"


_TEMPLATE_VAR = re.compile(r"\$\{(\w+)\}")


def _fill(template: str, **values: str) -> str:
    return _TEMPLATE_VAR.sub(lambda m: values[m.group(1)], template)


# --- A small DOM --------------------------------------------------------------

_VOID = frozenset("area base br col embed hr img input link meta source track wbr "
                  "basefont bgsound frame keygen param".split())
_RAW_TEXT = frozenset("style script xmp iframe noembed noframes plaintext".split())


class _Node:
    parent: "_Element | None" = None


class _Text(_Node):
    def __init__(self, data: str) -> None:
        self.data = data


class _Comment(_Node):
    def __init__(self, data: str) -> None:
        self.data = data


class _Element(_Node):
    def __init__(self, tag: str, attrs: list[tuple[str, str]] | None = None, ns: str = "html") -> None:
        self.tag = tag
        self.ns = ns
        self.attrs: list[list[str]] = [[k, v] for k, v in (attrs or [])]
        self.children: list[_Node] = []

    def get(self, name: str) -> str | None:
        for k, v in self.attrs:
            if k == name:
                return v
        return None

    def set(self, name: str, value: str) -> None:
        for pair in self.attrs:
            if pair[0] == name:
                pair[1] = value
                return
        self.attrs.append([name, value])

    def append(self, node: _Node) -> _Node:
        if node.parent is not None:
            node.parent.children.remove(node)
        node.parent = self
        self.children.append(node)
        return node

    def element_children(self) -> list["_Element"]:
        return [c for c in self.children if isinstance(c, _Element)]

    def text_content(self) -> str:
        out = []
        for c in self.children:
            if isinstance(c, _Text):
                out.append(c.data)
            elif isinstance(c, _Element):
                out.append(c.text_content())
        return "".join(out)

    def set_text(self, value: Any) -> None:
        """element.textContent = value."""
        for c in self.children:
            c.parent = None
        self.children = []
        text = "" if value is None else _js_string(value)
        if text:
            self.append(_Text(text))

    def set_inner(self, markup: Any) -> None:
        """element.innerHTML = markup."""
        for c in self.children:
            c.parent = None
        self.children = []
        _parse_into(self, "" if markup is None else _js_string(markup))


def _el(tag: str, *attrs: tuple[str, str], ns: str = "html") -> _Element:
    return _Element(tag, list(attrs), ns)


def _detach(node: _Node) -> None:
    if node.parent is not None:
        node.parent.children.remove(node)
        node.parent = None


def _replace_with(node: _Node, replacement: _Node) -> None:
    parent = node.parent
    if parent is None:
        return
    idx = parent.children.index(node)
    _detach(replacement)
    parent.children[idx] = replacement
    replacement.parent = parent
    node.parent = None


def _iter_elements(root: _Element):
    for c in root.children:
        if isinstance(c, _Element):
            yield c
            yield from _iter_elements(c)


def _query_class(root: _Element, cls: str) -> _Element | None:
    for el in _iter_elements(root):
        if cls in (el.get("class") or "").split():
            return el
    return None


def _escape_text(s: str) -> str:
    return s.replace("&", "&amp;").replace(" ", "&nbsp;").replace("<", "&lt;").replace(">", "&gt;")


def _escape_attr_value(s: str) -> str:
    return s.replace("&", "&amp;").replace(" ", "&nbsp;").replace('"', "&quot;")


def _serialize(node: _Node, out: list[str]) -> None:
    if isinstance(node, _Text):
        parent = node.parent
        if parent is not None and parent.ns == "html" and parent.tag in _RAW_TEXT:
            out.append(node.data)
        else:
            out.append(_escape_text(node.data))
    elif isinstance(node, _Comment):
        out.append(f"<!--{node.data}-->")
    elif isinstance(node, _Element):
        out.append("<" + node.tag)
        for k, v in node.attrs:
            out.append(f' {k}="{_escape_attr_value(v)}"')
        out.append(">")
        if node.ns == "html" and node.tag in _VOID:
            return
        for c in node.children:
            _serialize(c, out)
        out.append(f"</{node.tag}>")


def _inner(el: _Element) -> str:
    out: list[str] = []
    for c in el.children:
        _serialize(c, out)
    return "".join(out)


def _outer(el: _Element) -> str:
    out: list[str] = []
    _serialize(el, out)
    return "".join(out)


# --- HTML fragment parsing ------------------------------------------------------
# html.parser tokenizes; the tree construction below follows the HTML5 rules
# that matter for card content (void elements, implied closing of p, li and
# headings, SVG case and self-closing tags, tbody), so innerHTML round trips
# come out as jsdom's do for well-formed and lightly broken markup.

_SVG_TAGS = {t.lower(): t for t in (
    "altGlyph altGlyphDef altGlyphItem animateColor animateMotion animateTransform clipPath "
    "feBlend feColorMatrix feComponentTransfer feComposite feConvolveMatrix feDiffuseLighting "
    "feDisplacementMap feDistantLight feDropShadow feFlood feFuncA feFuncB feFuncG feFuncR "
    "feGaussianBlur feImage feMerge feMergeNode feMorphology feOffset fePointLight "
    "feSpecularLighting feSpotLight feTile feTurbulence foreignObject glyphRef linearGradient "
    "radialGradient textPath").split()}
_SVG_ATTRS = {a.lower(): a for a in (
    "attributeName attributeType baseFrequency baseProfile calcMode clipPathUnits diffuseConstant "
    "edgeMode filterUnits glyphRef gradientTransform gradientUnits kernelMatrix kernelUnitLength "
    "keyPoints keySplines keyTimes lengthAdjust limitingConeAngle markerHeight markerUnits "
    "markerWidth maskContentUnits maskUnits numOctaves pathLength patternContentUnits "
    "patternTransform patternUnits pointsAtX pointsAtY pointsAtZ preserveAlpha "
    "preserveAspectRatio primitiveUnits refX refY repeatCount repeatDur requiredExtensions "
    "requiredFeatures specularConstant specularExponent spreadMethod startOffset stdDeviation "
    "stitchTiles surfaceScale systemLanguage tableValues targetX targetY textLength viewBox "
    "viewTarget xChannelSelector yChannelSelector zoomAndPan").split()}
_HEADINGS = frozenset("h1 h2 h3 h4 h5 h6".split())
_CLOSES_P = frozenset(
    "address article aside blockquote center details dialog dir div dl fieldset figcaption figure "
    "footer header hgroup main menu nav ol p search section summary ul pre listing form plaintext "
    "hr xmp".split())
_SPECIAL = frozenset(
    "address applet area article aside base basefont bgsound blockquote body br button caption "
    "center col colgroup dd details dir div dl dt embed fieldset figcaption figure footer form "
    "frame frameset h1 h2 h3 h4 h5 h6 head header hgroup hr html iframe img input keygen li link "
    "listing main marquee menu meta nav noembed noframes noscript object ol p param plaintext pre "
    "script search section select source style summary table tbody td template textarea tfoot th "
    "thead title tr track ul wbr xmp".split())
_SCOPE_BOUNDARY = frozenset("applet caption html table td th marquee object template".split())
_FORMATTING = frozenset("a b big code em font i nobr s small strike strong tt u".split())
_BREAKOUT = frozenset(
    "b big blockquote body br center code dd div dl dt em embed h1 h2 h3 h4 h5 h6 head hr i img li "
    "listing menu meta nobr ol p pre ruby s small span strong strike sub sup table tt u ul "
    "var".split())
_TABLE_PARTS = frozenset("caption col colgroup tbody td tfoot th thead tr".split())
_MARKER_TAGS = frozenset("applet object marquee template td th caption".split())
_MARKER = _Element("marker")
_NO_RECONSTRUCT = (_CLOSES_P - {"xmp"}) | _HEADINGS | frozenset(
    "li dd dt table hr textarea caption col colgroup tbody td tfoot th thead tr template title script "
    "style meta link base iframe noembed noframes".split())
_SCOPED_END = frozenset(
    "address article aside blockquote button center details dialog dir div dl fieldset figcaption figure "
    "footer header hgroup listing main menu nav ol pre search section summary ul form applet marquee "
    "object dd dt table tbody thead tfoot tr td th caption".split())
_LEGACY_ENTITY = re.compile(r"&(#[xX][0-9a-fA-F]+;?|#[0-9]+;?|[A-Za-z][A-Za-z0-9]*;?)")


def _unescape_attr(value: str) -> str:
    """Character references in an attribute value, by the HTML5 rules.

    html.unescape() would turn the `&region` of a URL query into `®ion`;
    in attributes HTML5 leaves a legacy reference alone when a letter, digit
    or `=` follows it.
    """

    def repl(m: re.Match) -> str:
        ref = m.group(1)
        if ref.startswith("#"):
            return _html.unescape(m.group(0))
        if ref.endswith(";") and ref in _ENTITIES:
            return _ENTITIES[ref]
        name = ref.rstrip(";")
        for i in range(len(name), 0, -1):
            prefix = name[:i]
            if prefix in _ENTITIES:  # legacy names are the keys without ';'
                after = value[m.start() + 1 + i:m.start() + 2 + i]
                if after and (after == "=" or after.isalnum()):
                    return m.group(0)
                return _ENTITIES[prefix] + ref[i:]
        return m.group(0)

    return _LEGACY_ENTITY.sub(repl, value)


class _FragmentParser(_html_parser.HTMLParser):
    def __init__(self, context: _Element) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[_Element] = [context]
        self.active: list = []  # the list of active formatting elements
        self.skip_lf = False

    # attributes ----------------------------------------------------------

    def _raw_attrs(self, fallback: list[tuple[str, str | None]]) -> list[tuple[str, str]]:
        text = self.get_starttag_text() or ""
        tagfind = getattr(_html_parser, "tagfind_tolerant", None)
        attrfind = getattr(_html_parser, "attrfind_tolerant", None)
        attrs: list[tuple[str, str | None]] = []
        m = tagfind.match(text, 1) if tagfind and attrfind else None
        if m is None:
            attrs = list(fallback)
        else:
            k = m.end()
            while k < len(text):
                m = attrfind.match(text, k)
                if not m or m.end() == k:
                    break
                name, rest, value = m.group(1, 2, 3)
                if not rest:
                    value = None
                elif value[:1] == "'" == value[-1:] or value[:1] == '"' == value[-1:]:
                    value = value[1:-1]
                if value:
                    value = _unescape_attr(value)
                attrs.append((name.lower(), value))
                k = m.end()
            if not attrs and fallback:
                attrs = list(fallback)
        seen: set[str] = set()
        out: list[tuple[str, str]] = []
        for name, value in attrs:
            if not name or name in seen or name == "/":
                continue
            seen.add(name)
            out.append((name, value or ""))
        return out

    # tree helpers ----------------------------------------------------------

    @property
    def current(self) -> _Element:
        return self.stack[-1]

    def _in_foreign(self) -> bool:
        cur = self.current
        if len(self.stack) == 1 or cur.ns == "html":
            return False
        if cur.ns == "svg" and cur.tag in ("foreignObject", "desc", "title"):
            return False
        if cur.ns == "math" and cur.tag in ("mi", "mo", "mn", "ms", "mtext"):
            return False
        return True

    def _pop(self) -> _Element:
        el = self.stack.pop()
        if el.ns == "html" and el.tag in _MARKER_TAGS:
            while self.active:
                if self.active.pop() is _MARKER:
                    break
        return el

    def _pop_to(self, el: _Element) -> None:
        while len(self.stack) > 1:
            if self._pop() is el:
                return

    def _in_scope(self, tags: frozenset[str] | tuple[str, ...], extra: tuple[str, ...] = ()) -> _Element | None:
        for el in reversed(self.stack[1:]):
            if el.ns == "html" and el.tag in tags:
                return el
            if el.ns == "html" and (el.tag in _SCOPE_BOUNDARY or el.tag in extra):
                return None
            if el.ns == "svg" and el.tag in ("foreignObject", "desc", "title"):
                return None
            if el.ns == "math" and el.tag in ("mi", "mo", "mn", "ms", "mtext", "annotation-xml"):
                return None
        return None

    def _element_in_scope(self, target: _Element) -> bool:
        for el in reversed(self.stack[1:]):
            if el is target:
                return True
            if el.ns == "html" and el.tag in _SCOPE_BOUNDARY or el.ns != "html":
                return False
        return False

    def _in_button_scope(self, tag: str) -> _Element | None:
        return self._in_scope((tag,), ("button",))

    def _close_p(self) -> None:
        p = self._in_button_scope("p")
        if p is not None:
            self._pop_to(p)

    def _close_list_item(self, names: tuple[str, ...]) -> None:
        for el in reversed(self.stack[1:]):
            if el.ns == "html" and el.tag in names:
                self._pop_to(el)
                return
            if el.ns == "html" and el.tag in _SPECIAL and el.tag not in ("address", "div", "p"):
                return

    def _insert(self, el: _Element, push: bool) -> None:
        self.current.append(el)
        if push:
            self.stack.append(el)

    def _reconstruct(self) -> None:
        """Reopen formatting elements that an end tag closed early (HTML5)."""
        if not self.active:
            return
        last = self.active[-1]
        if last is _MARKER or last in self.stack:
            return
        i = len(self.active) - 1
        while i > 0:
            entry = self.active[i - 1]
            if entry is _MARKER or entry in self.stack:
                break
            i -= 1
        for k in range(i, len(self.active)):
            old = self.active[k]
            clone = _Element(old.tag, [tuple(a) for a in old.attrs], old.ns)
            self._insert(clone, True)
            self.active[k] = clone

    def _adoption_agency(self, tag: str) -> None:
        """The HTML5 adoption agency algorithm for misnested formatting tags."""
        cur = self.current
        if cur.ns == "html" and cur.tag == tag and cur not in self.active:
            self._pop()
            return
        for _ in range(8):
            fe = None
            for entry in reversed(self.active):
                if entry is _MARKER:
                    break
                if entry.tag == tag:
                    fe = entry
                    break
            if fe is None:
                self._any_other_end_tag(tag)
                return
            if fe not in self.stack:
                self.active.remove(fe)
                return
            if not self._element_in_scope(fe):
                return
            fe_index = self.stack.index(fe)
            furthest = next((el for el in self.stack[fe_index + 1:]
                             if el.ns != "html" or el.tag in _SPECIAL), None)
            if furthest is None:
                self._pop_to(fe)
                self.active.remove(fe)
                return
            common = self.stack[fe_index - 1]
            bookmark = self.active.index(fe)
            node = last = furthest
            node_index = self.stack.index(furthest)
            inner = 0
            while True:
                inner += 1
                node_index -= 1
                node = self.stack[node_index]
                if node is fe:
                    break
                if inner > 3 and node in self.active:
                    self.active.remove(node)
                if node not in self.active:
                    del self.stack[node_index]
                    continue
                clone = _Element(node.tag, [tuple(a) for a in node.attrs], node.ns)
                self.active[self.active.index(node)] = clone
                self.stack[node_index] = clone
                node = clone
                if last is furthest:
                    bookmark = self.active.index(clone) + 1
                node.append(last)
                last = node
            common.append(last)
            new_fe = _Element(fe.tag, [tuple(a) for a in fe.attrs], fe.ns)
            for child in list(furthest.children):
                new_fe.append(child)
            furthest.append(new_fe)
            fe_active = self.active.index(fe)
            self.active.remove(fe)
            if fe_active < bookmark:
                bookmark -= 1
            self.active.insert(bookmark, new_fe)
            self.stack.remove(fe)
            self.stack.insert(self.stack.index(furthest) + 1, new_fe)

    def _any_other_end_tag(self, tag: str) -> None:
        for el in reversed(self.stack[1:]):
            if el.tag.lower() == tag:
                self._pop_to(el)
                return
            if el.ns == "html" and el.tag in _SPECIAL:
                return

    # tokens --------------------------------------------------------------

    def handle_starttag(self, tag: str, attrs: list) -> None:
        self._start(tag, self._raw_attrs(attrs), False)

    def handle_startendtag(self, tag: str, attrs: list) -> None:
        self._start(tag, self._raw_attrs(attrs), True)

    def _start(self, tag: str, attrs: list[tuple[str, str]], self_closing: bool) -> None:
        self.skip_lf = False
        if self._in_foreign():
            font_breakout = tag == "font" and any(k in ("color", "face", "size") for k, _ in attrs)
            if tag in _BREAKOUT or font_breakout:
                while self._in_foreign():
                    self._pop()
            else:
                self._foreign(tag, attrs, self.current.ns, self_closing)
                return
        if tag == "svg" or tag == "math":
            self._reconstruct()
            self._foreign(tag, attrs, tag, self_closing)
            return
        if tag in ("html", "head", "body", "frameset"):
            return
        if tag in _CLOSES_P:
            self._close_p()
        elif tag in _HEADINGS:
            self._close_p()
            if self.current.ns == "html" and self.current.tag in _HEADINGS:
                self._pop()
        elif tag == "li":
            self._close_list_item(("li",))
            self._close_p()
        elif tag in ("dd", "dt"):
            self._close_list_item(("dd", "dt"))
            self._close_p()
        elif tag == "a":
            for entry in reversed(self.active):
                if entry is _MARKER:
                    break
                if entry.tag == "a":
                    self._adoption_agency("a")
                    if entry in self.active:
                        self.active.remove(entry)
                    if entry in self.stack:
                        self.stack.remove(entry)
                    break
        elif tag in _TABLE_PARTS and not any(el.ns == "html" and el.tag == "table" for el in self.stack):
            return  # outside a table, HTML5 ignores these
        elif tag in ("option", "optgroup"):
            if self.current.tag == "option":
                self._pop()
            if tag == "optgroup" and self.current.tag == "optgroup":
                self._pop()
        if tag == "tr" and self.current.tag == "table":
            self._insert(_Element("tbody"), True)
        elif tag in ("td", "th"):
            if self.current.tag == "table":
                self._insert(_Element("tbody"), True)
            if self.current.tag in ("tbody", "thead", "tfoot"):
                self._insert(_Element("tr"), True)
        if tag not in _NO_RECONSTRUCT:
            self._reconstruct()
        el = _Element(tag, attrs)
        self._insert(el, tag not in _VOID)
        if tag in _FORMATTING:
            self.active.append(el)
        elif tag in _MARKER_TAGS:
            self.active.append(_MARKER)
        if tag in ("pre", "listing", "textarea"):
            self.skip_lf = True

    def _foreign(self, tag: str, attrs: list[tuple[str, str]], ns: str, self_closing: bool) -> None:
        if ns == "svg":
            tag = _SVG_TAGS.get(tag, tag)
            attrs = [(_SVG_ATTRS.get(k, k), v) for k, v in attrs]
        elif ns == "math":
            attrs = [("definitionURL" if k == "definitionurl" else k, v) for k, v in attrs]
        self._insert(_Element(tag, attrs, ns), not self_closing)

    def handle_endtag(self, tag: str) -> None:
        self.skip_lf = False
        if tag in ("html", "head", "body"):
            return
        if tag == "br":
            self._start("br", [], False)
            return
        if self._in_foreign():
            for el in reversed(self.stack[1:]):
                if el.ns != "html" and el.tag.lower() == tag:
                    self._pop_to(el)
                    return
                if el.ns == "html":
                    break
        if tag == "p":
            if self._in_button_scope("p") is None:
                self._reconstruct()
                self._insert(_Element("p"), False)
            else:
                self._close_p()
            return
        if tag in _HEADINGS:
            found = self._in_scope(_HEADINGS)
            if found is not None:
                self._pop_to(found)
            return
        if tag == "li":
            found = self._in_scope(("li",), ("ol", "ul"))
            if found is not None:
                self._pop_to(found)
            return
        if tag in _FORMATTING:
            self._adoption_agency(tag)
            return
        if tag in _SCOPED_END:
            found = self._in_scope((tag,))
            if found is not None:
                self._pop_to(found)
            return
        self._any_other_end_tag(tag)

    def handle_data(self, data: str) -> None:
        if self.skip_lf:
            self.skip_lf = False
            if data.startswith("\n"):
                data = data[1:]
        if not data:
            return
        self._reconstruct()
        cur = self.current
        if cur.children and isinstance(cur.children[-1], _Text):
            cur.children[-1].data += data
        else:
            cur.append(_Text(data))

    def handle_comment(self, data: str) -> None:
        self.skip_lf = False
        self.current.append(_Comment(data))

    def handle_pi(self, data: str) -> None:
        self.current.append(_Comment("?" + data))

    def handle_decl(self, decl: str) -> None:
        pass

    def unknown_decl(self, data: str) -> None:
        self.current.append(_Comment("[" + data + "]"))


def _parse_into(el: _Element, markup: str) -> None:
    markup = markup.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    if not markup:
        return
    parser = _FragmentParser(el)
    parser.feed(markup)
    parser.close()


def _fragment(markup: str) -> _Element:
    div = _Element("div")
    _parse_into(div, markup)
    return div


def _reserialize(markup: str) -> str:
    """div.innerHTML = markup; return div.innerHTML."""
    return _inner(_fragment(markup))


def _first_html_element(container: _Element) -> _Element:
    """getFirstHtmlElement: a card template must render one root element."""
    kids = container.element_children()
    if len(kids) != 1 or kids[0].ns != "html":
        raise ValueError("card must render a single HTML root element")
    return kids[0]


def _clean_dom(element: _Element, allowed: tuple[str, ...]) -> None:
    """kg-default-nodes cleanDOM: unwrap every element not in `allowed`."""
    i = 0
    while i < len(element.element_children()):
        child = element.element_children()[i]
        name = child.tag.upper() if child.ns == "html" else child.tag
        if name not in allowed:
            idx = element.children.index(child)
            moved = child.children
            child.children = []
            for m in moved:
                m.parent = element
            element.children[idx:idx + 1] = moved
            child.parent = None
            i -= 1
        else:
            _clean_dom(child, allowed)
        i += 1


def _clean_basic_html(markup: str, first_child_inner_content: bool = False) -> str:
    """@tryghost/kg-clean-basic-html with allowBr off, as the CTA card calls it."""
    r = re.sub(r"<br\s?/?>", " ", markup)
    r = re.sub(f"([{_JS_WS}]|&nbsp;){{2,}}", " ", r)
    r = _js_trim(re.sub(r"^&nbsp;|&nbsp\Z", "", _js_trim(r)))
    if r:
        body = _fragment(r)
        if body.text_content() == "":
            return ""
        for el in list(_iter_elements(body)):
            if not _js_trim(el.text_content()).replace("‌", ""):
                if el.text_content():
                    _replace_with(el, _Text(" "))
                else:
                    _detach(el)
        first = body.element_children()[0] if body.element_children() else None
        r = _js_trim(_inner(first)) if first_child_inner_content and first is not None else _js_trim(_inner(body))
    return r


# --- Visibility -------------------------------------------------------------

_ALL_MEMBERS = "status:free,status:-free"
_PAID_MEMBERS = "status:-free"
_FREE_MEMBERS = "status:free"
_NO_MEMBERS = ""
_MEMBER_SEGMENTS = (_NO_MEMBERS, _ALL_MEMBERS, _FREE_MEMBERS, _PAID_MEMBERS)


def _default_visibility() -> dict:
    return {"web": {"nonMember": True, "memberSegment": _ALL_MEMBERS},
            "email": {"memberSegment": _ALL_MEMBERS}}


def _is_old_visibility(v: dict) -> bool:
    web = v.get("web")
    email = v.get("email")
    return ("web" not in v or "email" not in v
            or not (isinstance(web, dict) and "nonMember" in web)
            or not isinstance(web, dict) or web.get("memberSegment") is None
            or not isinstance(email, dict) or email.get("memberSegment") is None)


def _migrate_visibility(v: Any) -> Any:
    """migrateOldVisibilityFormat."""
    if not _truthy(v) or not isinstance(v, dict) or not _is_old_visibility(v):
        return v
    new = json.loads(json.dumps(v))
    if not isinstance(new.get("web"), dict):
        new["web"] = {}
    if not isinstance(new.get("email"), dict):
        new["email"] = {}
    show_on_web, email_only = v.get("showOnWeb"), v.get("emailOnly")
    if show_on_web is None and email_only is None:
        new["web"] = _default_visibility()["web"]
    elif email_only is not None:
        new["web"]["nonMember"] = not _truthy(email_only)
        new["web"]["memberSegment"] = _NO_MEMBERS if _truthy(email_only) else _ALL_MEMBERS
    else:
        new["web"]["nonMember"] = show_on_web
        new["web"]["memberSegment"] = _ALL_MEMBERS if _truthy(show_on_web) else _NO_MEMBERS
    segment = v.get("segment")
    if v.get("showOnEmail") is None and email_only is None:
        new["email"] = _default_visibility()["email"]
    elif v.get("showOnEmail") is False:
        new["email"]["memberSegment"] = _NO_MEMBERS
    elif segment == "status:-free+status:-paid":
        new["email"]["memberSegment"] = _NO_MEMBERS
    elif segment == "status:free":
        new["email"]["memberSegment"] = _FREE_MEMBERS
    elif segment in ("status:paid", "status:-free"):
        new["email"]["memberSegment"] = _PAID_MEMBERS
    elif not _truthy(segment):
        new["email"]["memberSegment"] = _ALL_MEMBERS
    return new


def _visible_on_web(visibility: Any) -> bool:
    """renderWithVisibility for a public visitor of a site without members.

    Ghost hides a card the web can't show, and wraps a restricted one in a
    gated block that its server opens for visitors allowed to see it. A
    public visitor is allowed exactly when `nonMember` is true.
    """
    if not _truthy(visibility):
        return True
    migrated = _migrate_visibility(visibility) if isinstance(visibility, dict) else _default_visibility()
    web = migrated.get("web")
    if web is None:
        web = {"nonMember": True, "memberSegment": _ALL_MEMBERS}
    if not isinstance(web, dict):
        web = {}
    segment = web.get("memberSegment")
    valid = isinstance(segment, str) and segment in _MEMBER_SEGMENTS
    non_member = valid and web.get("nonMember") is True
    segment = segment if valid else _NO_MEMBERS
    if not non_member and segment == _NO_MEMBERS:
        return False
    if not non_member or segment != _ALL_MEMBERS:
        return non_member
    return True


def _with_visibility(output: str, visibility: Any) -> str:
    return output if _visible_on_web(visibility) else ""


# --- Card data --------------------------------------------------------------


def _props(node: dict, defaults: dict[str, Any], visibility: bool = True) -> dict[str, Any]:
    """A card's fields as generateDecoratorNode's constructor sets them."""
    out: dict[str, Any] = {}
    for name, default in defaults.items():
        value = node.get(name)
        if isinstance(default, str):
            out[name] = value if _truthy(value) else default
        else:
            out[name] = default if value is None else value
    if visibility:
        v = _migrate_visibility(node.get("visibility"))
        out["visibility"] = _default_visibility() if v is None else v
    return out


def _s(v: Any) -> str:
    return _js_string(v)


# --- Cards ------------------------------------------------------------------


def _card_image(node: dict) -> str:
    p = _props(node, {"src": "", "caption": "", "title": "", "alt": "", "cardWidth": "regular",
                      "width": None, "height": None, "href": ""})
    if not _truthy(p["src"]) or _js_trim(_s(p["src"])) == "":
        return ""
    classes = "kg-card kg-image-card"
    if p["cardWidth"] != "regular":
        classes += f" kg-width-{_s(p['cardWidth'])}"
    if _truthy(p["caption"]):
        classes += " kg-card-hascaption"
    figure = _el("figure", ("class", classes))
    img = _el("img", ("src", _s(p["src"])), ("class", "kg-image"), ("alt", _s(p["alt"])), ("loading", "lazy"))
    if _truthy(p["title"]):
        img.set("title", _s(p["title"]))
    if _truthy(p["width"]) and _truthy(p["height"]):
        img.set("width", _s(p["width"]))
        img.set("height", _s(p["height"]))
    # No srcset: Ghost adds one only for images it can resize (/content/images
    # with an image size configuration), which this site's media are not.
    if _truthy(p["href"]):
        a = figure.append(_el("a", ("href", _s(p["href"]))))
        a.append(img)
    else:
        figure.append(img)
    if _truthy(p["caption"]):
        figure.append(_el("figcaption")).set_inner(p["caption"])
    return _with_visibility(_outer(figure), p["visibility"])


def _is_positive_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v > 0


def _valid_gallery_image(image: Any) -> bool:
    if not isinstance(image, dict):
        return False
    row = image.get("row")
    return (isinstance(image.get("fileName"), str) and _js_trim(image["fileName"]) != ""
            and isinstance(image.get("src"), str) and _js_trim(image["src"]) != ""
            and _is_positive_number(image.get("width")) and _is_positive_number(image.get("height"))
            and isinstance(row, (int, float)) and not isinstance(row, bool)
            and math.isfinite(row) and float(row).is_integer() and row >= 0)


def _card_gallery(node: dict) -> str:
    p = _props(node, {"images": [], "caption": ""})
    images = [i for i in p["images"] if _valid_gallery_image(i)] if isinstance(p["images"], list) else []
    if not images:
        return ""
    figure = _el("figure", ("class", "kg-card kg-gallery-card kg-width-wide"))
    container = figure.append(_el("div", ("class", "kg-gallery-container")))
    rows: dict[int, list[dict]] = {}
    count = len(images)
    for idx, image in enumerate(images):
        row = int(image["row"])
        if count > 1 and count % 3 == 1 and idx == count - 2:
            row += 1
        rows.setdefault(row, []).append(image)
    for key in sorted(rows):
        row_div = container.append(_el("div", ("class", "kg-gallery-row")))
        for image in rows[key]:
            img_div = row_div.append(_el("div", ("class", "kg-gallery-image")))
            img = _el("img", ("src", image["src"]), ("width", _s(image["width"])),
                      ("height", _s(image["height"])), ("loading", "lazy"),
                      ("alt", _s(image.get("alt")) if _truthy(image.get("alt")) else ""))
            if _truthy(image.get("title")):
                img.set("title", _s(image["title"]))
            if _truthy(image.get("href")):
                img_div.append(_el("a", ("href", _s(image["href"])))).append(img)
            else:
                img_div.append(img)
    if _truthy(p["caption"]):
        figure.append(_el("figcaption")).set_inner(p["caption"])
        figure.set("class", figure.get("class") + " kg-card-hascaption")
    return _with_visibility(_outer(figure), p["visibility"])


def _card_bookmark(node: dict) -> str:
    metadata = node.get("metadata") if isinstance(node.get("metadata"), dict) else {}

    def meta(key: str) -> Any:
        v = metadata.get(key)
        return v if _truthy(v) else ""

    url = node.get("url") if _truthy(node.get("url")) else ""
    caption = node.get("caption") if _truthy(node.get("caption")) else ""
    visibility = _migrate_visibility(node.get("visibility"))
    if visibility is None:
        visibility = _default_visibility()
    if not _truthy(url) or _js_trim(_s(url)) == "":
        return ""
    cls = "kg-card kg-bookmark-card" + (" kg-card-hascaption" if _truthy(caption) else "")
    figure = _el("figure", ("class", cls))
    container = figure.append(_el("a", ("class", "kg-bookmark-container"), ("href", _s(url))))
    content = container.append(_el("div", ("class", "kg-bookmark-content")))
    content.append(_el("div", ("class", "kg-bookmark-title"))).set_text(meta("title"))
    content.append(_el("div", ("class", "kg-bookmark-description"))).set_text(meta("description"))
    metadata_div = content.append(_el("div", ("class", "kg-bookmark-metadata")))
    if _truthy(meta("icon")):
        metadata_div.append(_el("img", ("class", "kg-bookmark-icon"), ("src", _s(meta("icon"))), ("alt", "")))
    if _truthy(meta("publisher")):
        # The author and publisher classes are swapped on purpose, as in Ghost.
        metadata_div.append(_el("span", ("class", "kg-bookmark-author"))).set_text(meta("publisher"))
    if _truthy(meta("author")):
        metadata_div.append(_el("span", ("class", "kg-bookmark-publisher"))).set_text(meta("author"))
    if _truthy(meta("thumbnail")):
        thumb = container.append(_el("div", ("class", "kg-bookmark-thumbnail")))
        thumb.append(_el("img", ("src", _s(meta("thumbnail"))), ("alt", ""),
                         ("onerror", "this.style.display = 'none'")))
    if _truthy(caption):
        figure.append(_el("figcaption")).set_inner(caption)
    return _with_visibility(_outer(figure), visibility)


def _card_button(node: dict) -> str:
    p = _props(node, {"buttonText": "", "alignment": "center", "buttonUrl": ""})
    if not _truthy(p["buttonUrl"]) or _js_trim(_s(p["buttonUrl"])) == "":
        return ""
    classes = "kg-card kg-button-card"
    if _truthy(p["alignment"]):
        classes += f" kg-align-{_s(p['alignment'])}"
    div = _el("div", ("class", classes))
    a = div.append(_el("a", ("href", _s(p["buttonUrl"])), ("class", "kg-btn kg-btn-accent")))
    a.set_text(p["buttonText"] if _truthy(p["buttonText"]) else "Button Title")
    return _with_visibility(_outer(div), p["visibility"])


_CALLOUT_ALLOWED = ("A", "STRONG", "EM", "B", "I", "BR", "CODE", "MARK", "S", "DEL", "U", "SUP", "SUB")


def _card_callout(node: dict) -> str:
    text = node.get("calloutText") if _truthy(node.get("calloutText")) else ""
    emoji = node.get("calloutEmoji")
    emoji = "\U0001f4a1" if emoji is None else emoji
    bg = node.get("backgroundColor") if _truthy(node.get("backgroundColor")) else "blue"
    visibility = _migrate_visibility(node.get("visibility"))
    visibility = _default_visibility() if visibility is None else visibility
    if not isinstance(bg, str) or not re.fullmatch(r"[a-zA-Z\d-]+", bg):
        bg = "white"
    div = _el("div", ("class", f"kg-card kg-callout-card kg-callout-card-{bg}"))
    if _truthy(emoji):
        div.append(_el("div", ("class", "kg-callout-emoji"))).set_text(emoji)
    text_div = div.append(_el("div", ("class", "kg-callout-text")))
    temp = _fragment(_s(text))
    _clean_dom(temp, _CALLOUT_ALLOWED)
    text_div.set_inner(_inner(temp))
    return _with_visibility(_outer(div), visibility)


_TOGGLE_TEMPLATE = """
        <div class="kg-card kg-toggle-card" data-kg-toggle-state="close">
            <div class="kg-toggle-heading">
                <h4 class="kg-toggle-heading-text">${heading}</h4>
                <button class="kg-toggle-card-icon" aria-label="Expand toggle to read content">
                    <svg id="Regular" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                        <path class="cls-1" d="M23.25,7.311,12.53,18.03a.749.749,0,0,1-1.06,0L.75,7.311"></path>
                    </svg>
                </button>
            </div>
            <div class="kg-toggle-content">${content}</div>
        </div>
        """


def _card_toggle(node: dict) -> str:
    p = _props(node, {"heading": "", "content": ""})
    container = _fragment(_js_trim(_fill(_TOGGLE_TEMPLATE, heading=_s(p["heading"]), content=_s(p["content"]))))
    return _with_visibility(_outer(_first_html_element(container)), p["visibility"])


def _card_html(node: dict) -> str:
    p = _props(node, {"html": ""})
    if not _truthy(p["html"]):
        return ""
    return _with_visibility(f"\n<!--kg-card-begin: html-->\n{_s(p['html'])}\n<!--kg-card-end: html-->\n",
                            p["visibility"])


def _card_codeblock(node: dict) -> str:
    p = _props(node, {"code": "", "language": "", "caption": ""}, visibility=False)
    code_text = _s(p["code"])
    if not _truthy(p["code"]) or _js_trim(code_text) == "":
        return ""
    pre = _el("pre")
    code = pre.append(_el("code"))
    if _truthy(p["language"]):
        code.set("class", f"language-{_s(p['language'])}")
    code.append(_Text(code_text))
    if _truthy(p["caption"]):
        figure = _el("figure", ("class", "kg-card kg-code-card"))
        figure.append(pre)
        figure.append(_el("figcaption")).set_inner(p["caption"])
        return _outer(figure)
    return _outer(pre)


def _card_horizontalrule(node: dict) -> str:
    return "<hr>"


def _card_paywall(node: dict) -> str:
    return "<!--members-only-->"


def _card_nothing(node: dict) -> str:
    """Cards Ghost renders only into emails (email, email-cta)."""
    return ""


def _card_embed(node: dict) -> str:
    p = _props(node, {"url": "", "embedType": "", "html": "", "metadata": {}, "caption": ""}, visibility=False)
    figure = _el("figure", ("class", "kg-card kg-embed-card"))
    if p["embedType"] == "twitter":
        # Ghost's Twitter renderer only differs from the plain one in email,
        # and on the web it trims the embed code and skips the empty check.
        figure.set_inner(_js_trim(_s(p["html"])))
    else:
        if not _truthy(p["url"]) and not _truthy(p["html"]):
            return ""
        figure.set_inner(p["html"])
    if _truthy(p["caption"]):
        figure.append(_el("figcaption")).set_inner(p["caption"])
        figure.set("class", figure.get("class") + " kg-card-hascaption")
    return _outer(figure)


_TRANSPARENT_PIXEL = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
_VIDEO_TEMPLATE = """
        <figure class="${cardClasses}" data-kg-thumbnail="${thumbnail}" data-kg-custom-thumbnail="${customThumbnail}">
            <div class="kg-video-container">
                <video
                    src="${src}"
                    poster="${poster}"
                    width="${width}"
                    height="${height}"
                    ${autoplayAttr}
                    playsinline
                    preload="metadata"
                    style="aspect-ratio: ${aspectRatio}; background: transparent ${thumbnailUrl} 50% 50% / cover no-repeat;"
                ></video>
                <div class="kg-video-overlay">
                    <button class="kg-video-large-play-icon" aria-label="Play video">
                        <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                            <path d="M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z"/>
                        </svg>
                    </button>
                </div>
                <div class="kg-video-player-container${hideControlsClass}">
                    <div class="kg-video-player">
                        <button class="kg-video-play-icon" aria-label="Play video">
                            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                                <path d="M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z"></path>
                            </svg>
                        </button>
                        <button class="kg-video-pause-icon kg-video-hide" aria-label="Pause video">
                            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                                <rect x="3" y="1" width="7" height="22" rx="1.5" ry="1.5"></rect>
                                <rect x="14" y="1" width="7" height="22" rx="1.5" ry="1.5"></rect>
                            </svg>
                        </button>
                        <span class="kg-video-current-time">0:00</span>
                        <div class="kg-video-time">
                            /<span class="kg-video-duration">${duration}</span>
                        </div>
                        <input type="range" class="kg-video-seek-slider" max="100" value="0">
                        <button class="kg-video-playback-rate" aria-label="Adjust playback speed">1&#215;</button>
                        <button class="kg-video-unmute-icon" aria-label="Unmute">
                            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                                <path d="M15.189 2.021a9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 9.73 9.73 0 0 0 7.924 4.85h.06a1 1 0 0 0 1-1V3.02a1 1 0 0 0-1.06-.998Z"></path>
                            </svg>
                        </button>
                        <button class="kg-video-mute-icon kg-video-hide" aria-label="Mute">
                            <svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">
                                <path d="M16.177 4.3a.248.248 0 0 0 .073-.176v-1.1a1 1 0 0 0-1.061-1 9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h.114a.251.251 0 0 0 .177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 22a1 1 0 0 0 0 1.414l.009.009a1 1 0 0 0 1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 0 0 1 .177.075 10.081 10.081 0 0 0 6.5 2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z"></path>
                            </svg>
                        </button>
                        <input type="range" class="kg-video-volume-slider" max="100" value="100"/>
                    </div>
                </div>
            </div>
            ${figcaption}
        </figure>
    """


def _format_duration(duration: Any) -> str:
    d = _js_number(duration)
    if not math.isfinite(d):
        return "NaN:NaN"
    minutes = math.floor(d / 60)
    seconds = math.floor(d - minutes * 60)
    return f"{minutes}:{str(seconds).rjust(2, '0')}"


def _card_video(node: dict) -> str:
    p = _props(node, {"src": "", "caption": "", "fileName": "", "mimeType": "", "width": None,
                      "height": None, "duration": 0, "thumbnailSrc": "", "customThumbnailSrc": "",
                      "thumbnailWidth": None, "thumbnailHeight": None, "cardWidth": "regular",
                      "loop": False})
    if not _truthy(p["src"]) or _js_trim(_s(p["src"])) == "":
        return ""
    classes = ["kg-card kg-video-card"]
    if _truthy(p["cardWidth"]):
        classes.append(f"kg-width-{_escape_html(p['cardWidth'])}")
    if _truthy(p["caption"]):
        classes.append("kg-card-hascaption")
    width, height = p["width"], p["height"]
    if _is_positive_number(width) and _is_positive_number(height):
        aspect = f"{_s(width)} / {_s(height)}"
    else:
        aspect = "16 / 9"
    thumbnail = p["customThumbnailSrc"] if _truthy(p["customThumbnailSrc"]) else p["thumbnailSrc"]
    markup = _fill(
        _VIDEO_TEMPLATE,
        cardClasses=" ".join(classes),
        thumbnail=_escape_html(p["thumbnailSrc"]),
        customThumbnail=_escape_html(p["customThumbnailSrc"]),
        src=_escape_html(p["src"]),
        poster=_TRANSPARENT_PIXEL,
        width=_escape_html(_s(width)),
        height=_escape_html(_s(height)),
        autoplayAttr="loop autoplay muted" if _truthy(p["loop"]) else "",
        aspectRatio=aspect,
        thumbnailUrl=_css_url(thumbnail),
        hideControlsClass=" kg-video-hide" if _truthy(p["loop"]) else "",
        duration=_format_duration(p["duration"]),
        figcaption=f"<figcaption>{_s(p['caption'])}</figcaption>" if _truthy(p["caption"]) else "",
    )
    container = _fragment(_js_trim(markup))
    kids = container.element_children()
    if not kids:
        return ""
    return _with_visibility(_outer(kids[0]), p["visibility"])


_SVG_NS = "svg"
_AUDIO_ICON_PATHS = (
    "M7.5 15.33a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 1-4.5 0ZM15 13.83a.75.75 0 1 0 0 1.5.75.75 0 0 0 0-1.5Zm-2.25.75a2.25 2.25 0 1 1 4.5 0 2.25 2.25 0 0 1-4.5 0Z",
    "M14.486 6.81A2.25 2.25 0 0 1 17.25 9v5.579a.75.75 0 0 1-1.5 0v-5.58a.75.75 0 0 0-.932-.727.755.755 0 0 1-.059.013l-4.465.744a.75.75 0 0 0-.544.72v6.33a.75.75 0 0 1-1.5 0v-6.33a2.25 2.25 0 0 1 1.763-2.194l4.473-.746Z",
    "M3 1.5a.75.75 0 0 0-.75.75v19.5a.75.75 0 0 0 .75.75h18a.75.75 0 0 0 .75-.75V5.133a.75.75 0 0 0-.225-.535l-.002-.002-3-2.883A.75.75 0 0 0 18 1.5H3ZM1.409.659A2.25 2.25 0 0 1 3 0h15a2.25 2.25 0 0 1 1.568.637l.003.002 3 2.883a2.25 2.25 0 0 1 .679 1.61V21.75A2.25 2.25 0 0 1 21 24H3a2.25 2.25 0 0 1-2.25-2.25V2.25c0-.597.237-1.169.659-1.591Z",
)
_PLAY_PATH = "M23.14 10.608 2.253.164A1.559 1.559 0 0 0 0 1.557v20.887a1.558 1.558 0 0 0 2.253 1.392L23.14 13.393a1.557 1.557 0 0 0 0-2.785Z"
_UNMUTE_PATH = "M15.189 2.021a9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h1.794a.249.249 0 0 1 .221.133 9.73 9.73 0 0 0 7.924 4.85h.06a1 1 0 0 0 1-1V3.02a1 1 0 0 0-1.06-.998Z"
_MUTE_PATH = "M16.177 4.3a.248.248 0 0 0 .073-.176v-1.1a1 1 0 0 0-1.061-1 9.728 9.728 0 0 0-7.924 4.85.249.249 0 0 1-.221.133H5.25a3 3 0 0 0-3 3v2a3 3 0 0 0 3 3h.114a.251.251 0 0 0 .177-.073ZM23.707 1.706A1 1 0 0 0 22.293.292l-22 22a1 1 0 0 0 0 1.414l.009.009a1 1 0 0 0 1.405-.009l6.63-6.631A.251.251 0 0 1 8.515 17a.245.245 0 0 1 .177.075 10.081 10.081 0 0 0 6.5 2.92 1 1 0 0 0 1.061-1V9.266a.247.247 0 0 1 .073-.176Z"


def _svg(*attrs: tuple[str, str]) -> _Element:
    return _el("svg", *attrs, ns=_SVG_NS)


def _card_audio(node: dict) -> str:
    p = _props(node, {"duration": 0, "mimeType": "", "src": "", "title": "", "thumbnailSrc": ""})
    if not _truthy(p["src"]) or _js_trim(_s(p["src"])) == "":
        return ""
    has_thumb = _truthy(p["thumbnailSrc"])
    thumb_cls = "kg-audio-thumbnail" + ("" if has_thumb else " kg-audio-hide")
    empty_cls = "kg-audio-thumbnail placeholder" + (" kg-audio-hide" if has_thumb else "")
    card = _el("div", ("class", "kg-card kg-audio-card"))
    card.append(_el("img", ("src", _s(p["thumbnailSrc"])), ("alt", "audio-thumbnail"), ("class", thumb_cls)))
    empty = card.append(_el("div", ("class", empty_cls)))
    icon = empty.append(_svg(("width", "24"), ("height", "24"), ("fill", "none")))
    for d in _AUDIO_ICON_PATHS:
        icon.append(_el("path", ("fill-rule", "evenodd"), ("clip-rule", "evenodd"), ("d", d), ns=_SVG_NS))
    container = card.append(_el("div", ("class", "kg-audio-player-container")))
    container.append(_el("audio", ("src", _s(p["src"])), ("preload", "metadata")))
    container.append(_el("div", ("class", "kg-audio-title"))).set_text(p["title"])
    player = container.append(_el("div", ("class", "kg-audio-player")))
    play = player.append(_el("button", ("class", "kg-audio-play-icon"), ("aria-label", "Play audio")))
    play.append(_svg(("viewBox", "0 0 24 24"))).append(_el("path", ("d", _PLAY_PATH), ns=_SVG_NS))
    pause = player.append(_el("button", ("class", "kg-audio-pause-icon kg-audio-hide"),
                              ("aria-label", "Pause audio")))
    pause_svg = pause.append(_svg(("viewBox", "0 0 24 24")))
    for x in ("3", "14"):
        pause_svg.append(_el("rect", ("x", x), ("y", "1"), ("width", "7"), ("height", "22"),
                             ("rx", "1.5"), ("ry", "1.5"), ns=_SVG_NS))
    player.append(_el("span", ("class", "kg-audio-current-time"))).set_text("0:00")
    total = player.append(_el("div", ("class", "kg-audio-time")))
    total.set_text("/")
    total.append(_el("span", ("class", "kg-audio-duration"))).set_text(_s(p["duration"]))
    player.append(_el("input", ("type", "range"), ("class", "kg-audio-seek-slider"), ("max", "100"),
                      ("value", "0")))
    player.append(_el("button", ("class", "kg-audio-playback-rate"),
                      ("aria-label", "Adjust playback speed"))).set_text("1×")
    unmute = player.append(_el("button", ("class", "kg-audio-unmute-icon"), ("aria-label", "Unmute")))
    unmute.append(_svg(("viewBox", "0 0 24 24"))).append(_el("path", ("d", _UNMUTE_PATH), ns=_SVG_NS))
    mute = player.append(_el("button", ("class", "kg-audio-mute-icon kg-audio-hide"), ("aria-label", "Mute")))
    mute.append(_svg(("viewBox", "0 0 24 24"))).append(_el("path", ("d", _MUTE_PATH), ns=_SVG_NS))
    player.append(_el("input", ("type", "range"), ("class", "kg-audio-volume-slider"), ("max", "100"),
                      ("value", "100")))
    return _with_visibility(_outer(card), p["visibility"])


def _card_file(node: dict) -> str:
    p = _props(node, {"src": "", "fileTitle": "", "fileCaption": "", "fileName": "", "fileSize": 0})
    if not _truthy(p["src"]) or _js_trim(_s(p["src"])) == "":
        return ""

    def text_or_empty(v: Any) -> Any:
        return v if _truthy(v) else ""

    card = _el("div", ("class", "kg-card kg-file-card"))
    link = card.append(_el("a", ("class", "kg-file-card-container"), ("href", _s(p["src"])),
                           ("title", "Download"), ("download", "")))
    contents = link.append(_el("div", ("class", "kg-file-card-contents")))
    contents.append(_el("div", ("class", "kg-file-card-title"))).set_text(text_or_empty(p["fileTitle"]))
    contents.append(_el("div", ("class", "kg-file-card-caption"))).set_text(text_or_empty(p["fileCaption"]))
    meta = contents.append(_el("div", ("class", "kg-file-card-metadata")))
    meta.append(_el("div", ("class", "kg-file-card-filename"))).set_text(text_or_empty(p["fileName"]))
    meta.append(_el("div", ("class", "kg-file-card-filesize"))).set_text(_bytes_to_size(p["fileSize"]))
    icon = link.append(_el("div", ("class", "kg-file-card-icon")))
    svg = icon.append(_svg(("viewBox", "0 0 24 24")))
    svg.append(_el("defs", ns=_SVG_NS)).append(_el("style", ns=_SVG_NS)).set_text(
        ".a{fill:none;stroke:currentColor;stroke-linecap:round;stroke-linejoin:round;stroke-width:1.5px;}")
    svg.append(_el("title", ns=_SVG_NS)).set_text("download-circle")
    svg.append(_el("polyline", ("class", "a"), ("points", "8.25 14.25 12 18 15.75 14.25"), ns=_SVG_NS))
    svg.append(_el("line", ("class", "a"), ("x1", "12"), ("y1", "6.75"), ("x2", "12"), ("y2", "18"), ns=_SVG_NS))
    svg.append(_el("circle", ("class", "a"), ("cx", "12"), ("cy", "12"), ("r", "11.25"), ns=_SVG_NS))
    return _with_visibility(_outer(card), p["visibility"])


_HEADER_DEFAULTS: dict[str, Any] = {
    "size": "small", "style": "dark", "buttonEnabled": False, "buttonUrl": "", "buttonText": "",
    "header": "", "subheader": "", "backgroundImageSrc": "", "version": 1, "accentColor": "#FF1A75",
    "alignment": "center", "backgroundColor": "#000000", "backgroundImageWidth": None,
    "backgroundImageHeight": None, "backgroundSize": "cover", "textColor": "#FFFFFF",
    "buttonColor": "#ffffff", "buttonTextColor": "#000000", "layout": "full", "swapped": False,
}


def _js_or(v: Any) -> str:
    """A template value in Ghost's `html` tag, where falsy values print as ''."""
    return _s(v) if _truthy(v) else ""


def _header_v1(p: dict) -> str:
    if (not _truthy(p["header"]) and not _truthy(p["subheader"])
            and (not _truthy(p["buttonEnabled"]) or not _truthy(p["buttonUrl"]) or not _truthy(p["buttonText"]))):
        return ""
    header, subheader = p["header"], p["subheader"]
    has_subheader = _truthy(subheader) and _truthy(
        _js_trim(re.sub(r"(<br\s*/?>)+\Z", "", _s(subheader), flags=re.IGNORECASE)))
    button_enabled = _truthy(p["buttonEnabled"]) and _truthy(p["buttonUrl"]) and _truthy(p["buttonText"])
    bg_style = f"background-image: {_css_url(p['backgroundImageSrc'])}" if p["style"] == "image" else ""
    header_html = _oneline(
        "\n                <h2 class=\"kg-header-card-header\" id=\"" + _basic_slugify(header) + "\">\n"
        "                    " + _js_or(header) + "\n                </h2>\n            ") if _truthy(header) else ""
    subheader_html = _oneline(
        "\n                <h3 class=\"kg-header-card-subheader\" id=\"" + _basic_slugify(subheader) + "\">\n"
        "                    " + _js_or(subheader) + "\n                </h3>\n            ") if has_subheader else ""
    button_html = _oneline(
        "\n                <a class=\"kg-header-card-button\" href=\"" + _escape_html(p["buttonUrl"]) + "\">\n"
        "                    " + _js_or(_escape_html(p["buttonText"])) + "\n                </a>\n            "
    ) if button_enabled else ""
    markup = _oneline(
        "\n        <div\n"
        "            class=\"kg-card kg-header-card kg-width-full kg-size-" + _escape_html(p["size"])
        + " kg-style-" + _escape_html(p["style"]) + "\"\n"
        "            data-kg-background-image=\"" + _escape_html(p["backgroundImageSrc"]) + "\"\n"
        "            style=\"" + bg_style + "\"\n"
        "        >\n"
        "            " + header_html + "\n"
        "            " + subheader_html + "\n"
        "            " + button_html + "\n"
        "        </div>\n    ")
    return _with_visibility(_reserialize(markup), p["visibility"])


_HEADER_V2_TEMPLATE = """
        <div class="${cardClasses} ${backgroundAccent}" ${wrapperStyle} data-background-color="${backgroundColor}">
            ${outerImage}
            <div class="kg-header-card-content">
                ${innerImage}
                <div class="kg-header-card-text ${alignment}">
                    ${header}
                    ${subheader}
                    ${button}
                </div>
            </div>
        </div>
        """


def _split_card_classes(base: str, layout: Any, swapped: Any, background_size: Any) -> list[str]:
    classes = [base]
    if _truthy(layout) and layout != "split":
        classes.append(f"kg-width-{_escape_html(layout)}")
    if layout == "split":
        classes.append("kg-layout-split kg-width-full")
    if _truthy(swapped) and layout == "split":
        classes.append("kg-swapped")
    if _truthy(layout) and layout == "full":
        classes.append("kg-content-wide")
    if layout == "split" and background_size == "contain":
        classes.append("kg-content-wide")
    return classes


def _header_v2(p: dict) -> str:
    background = _sanitize_color(p["backgroundColor"])
    button_color = _sanitize_color(p["buttonColor"])
    text_color = _sanitize_color(p["textColor"])
    button_text_color = _sanitize_color(p["buttonTextColor"])
    layout = p["layout"]
    image_src = p["backgroundImageSrc"]
    classes = " ".join(_split_card_classes("kg-card kg-header-card kg-v2", layout, p["swapped"],
                                           p["backgroundSize"]))
    bg_accent = "kg-style-accent" if background == "accent" else ""
    button_accent = "kg-style-accent" if button_color == "accent" else ""
    button_style = f"background-color: {button_color};" if button_color != "accent" else ""
    alignment = "kg-align-center" if p["alignment"] == "center" else ""
    bg_style = (f"background-color: {background}"
                if background != "accent" and (not _truthy(image_src) or layout == "split") else "")
    img = ""
    if _truthy(image_src):
        img = ("\n            <picture><img class=\"kg-header-card-image\" src=\"" + _escape_html(image_src)
               + "\"  loading=\"lazy\" alt=\"\" /></picture>\n        ")
    header = p["header"]
    subheader = p["subheader"]
    header_html = (f'<h2 id="{_basic_slugify(header)}" class="kg-header-card-heading" style="color: {text_color};" '
                   f'data-text-color="{text_color}">{_s(header)}</h2>') if _truthy(header) else ""
    subheader_html = (f'<p id="{_basic_slugify(subheader)}" class="kg-header-card-subheading" '
                      f'style="color: {text_color};" data-text-color="{text_color}">{_s(subheader)}</p>'
                      ) if _truthy(subheader) else ""
    button_html = ""
    if _truthy(p["buttonEnabled"]) and _truthy(p["buttonUrl"]) and _js_trim(_s(p["buttonUrl"])) != "":
        button_html = (f'<a href="{_escape_html(p["buttonUrl"])}" class="kg-header-card-button {button_accent}" '
                       f'style="{button_style}color: {button_text_color};" data-button-color="{button_color}" '
                       f'data-button-text-color="{button_text_color}">{_escape_html(p["buttonText"])}</a>')
    markup = _fill(
        _HEADER_V2_TEMPLATE,
        cardClasses=classes, backgroundAccent=bg_accent,
        wrapperStyle=f'style="{bg_style};"' if bg_style else "",
        backgroundColor=background,
        outerImage=img if layout != "split" else "",
        innerImage=img if layout == "split" else "",
        alignment=alignment, header=header_html, subheader=subheader_html, button=button_html,
    )
    container = _fragment(_js_trim(markup))
    if header == "":
        found = _query_class(container, "kg-header-card-heading")
        if found is not None:
            _detach(found)
    if subheader == "":
        found = _query_class(container, "kg-header-card-subheading")
        if found is not None:
            _detach(found)
    return _with_visibility(_outer(_first_html_element(container)), p["visibility"])


def _card_header(node: dict) -> str:
    p = _props(node, _HEADER_DEFAULTS)
    version = p["version"]
    if isinstance(version, str) and version.isdigit():
        version = int(version)
    if version == 2:
        return _header_v2(p)
    if version == 1:
        return _header_v1(p)
    return ""


_STAR_ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M12.729,1.2l3.346,6.629,'
              '6.44.638a.805.805,0,0,1,.5,1.374l-5.3,5.253,1.965,7.138a.813.813,0,0,1-1.151.935L12,19.934,5.48,'
              '23.163a.813.813,0,0,1-1.151-.935L6.294,15.09.99,9.837a.805.805,0,0,1,.5-1.374l6.44-.638L11.271,1.2A'
              '.819.819,0,0,1,12.729,1.2Z"/></svg>')
_PRODUCT_TEMPLATE = """
        <div class="kg-card kg-product-card">
            <div class="kg-product-card-container">
                ${image}
                <div class="kg-product-card-title-container">
                    <h4 class="kg-product-card-title">${title}</h4>
                </div>
                ${rating}

                <div class="kg-product-card-description">${description}</div>
                ${button}
            </div>
        </div>
    """
_PRODUCT_RATING = """
                    <div class="kg-product-card-rating">
                        <span class="${star1} kg-product-card-rating-star">${icon}</span>
                        <span class="${star2} kg-product-card-rating-star">${icon}</span>
                        <span class="${star3} kg-product-card-rating-star">${icon}</span>
                        <span class="${star4} kg-product-card-rating-star">${icon}</span>
                        <span class="${star5} kg-product-card-rating-star">${icon}</span>
                    </div>
                """
_PRODUCT_BUTTON = """
                    <a href="${url}" class="kg-product-card-button kg-product-card-btn-accent" target="_blank" rel="noopener noreferrer"><span>${text}</span></a>
                """


def _card_product(node: dict) -> str:
    p = _props(node, {"productImageSrc": "", "productImageWidth": None, "productImageHeight": None,
                      "productImageAlt": "", "productTitle": "", "productDescription": "",
                      "productRatingEnabled": False, "productStarRating": 5, "productButtonEnabled": False,
                      "productButton": "", "productUrl": ""})
    button_filled = _truthy(p["productButtonEnabled"]) and _truthy(p["productUrl"]) and _truthy(p["productButton"])
    if (not _truthy(p["productTitle"]) and not _truthy(p["productDescription"]) and not button_filled
            and not _truthy(p["productImageSrc"]) and not _truthy(p["productRatingEnabled"])):
        return ""
    rating_number = _js_number(p["productStarRating"])
    stars = min(5, max(0, math.floor(rating_number if _truthy(rating_number) else 0)))
    image = ""
    if _truthy(p["productImageSrc"]):
        width = f'width="{_escape_html(_s(p["productImageWidth"]))}"' if _truthy(p["productImageWidth"]) else ""
        height = f'height="{_escape_html(_s(p["productImageHeight"]))}"' if _truthy(p["productImageHeight"]) else ""
        image = (f'<img src="{_escape_html(p["productImageSrc"])}" {width} {height} '
                 f'alt="{_escape_attribute(_s(p["productImageAlt"]))}" class="kg-product-card-image" loading="lazy" />')
    rating = ""
    if _truthy(p["productRatingEnabled"]):
        active = {f"star{i}": ("kg-product-card-rating-active" if stars >= i else "") for i in range(1, 6)}
        rating = _fill(_PRODUCT_RATING, icon=_STAR_ICON, **active)
    button = _fill(_PRODUCT_BUTTON, url=_escape_html(p["productUrl"]), text=_escape_html(p["productButton"])) \
        if _truthy(p["productButtonEnabled"]) else ""
    markup = _fill(_PRODUCT_TEMPLATE, image=image, title=_s(p["productTitle"]), rating=rating,
                   description=_s(p["productDescription"]), button=button)
    container = _fragment(_js_trim(markup))
    return _with_visibility(_outer(_first_html_element(container)), p["visibility"])


_SIGNUP_LOADING_ICON = """<svg xmlns="http://www.w3.org/2000/svg" height="24" width="24" viewBox="0 0 24 24">
        <g stroke-linecap="round" stroke-width="2" fill="currentColor" stroke="none" stroke-linejoin="round" class="nc-icon-wrapper">
            <g class="nc-loop-dots-4-24-icon-o">
                <circle cx="4" cy="12" r="3"></circle>
                <circle cx="12" cy="12" r="3"></circle>
                <circle cx="20" cy="12" r="3"></circle>
            </g>
            <style data-cap="butt">
                .nc-loop-dots-4-24-icon-o{--animation-duration:0.8s}
                .nc-loop-dots-4-24-icon-o *{opacity:.4;transform:scale(.75);animation:nc-loop-dots-4-anim var(--animation-duration) infinite}
                .nc-loop-dots-4-24-icon-o :nth-child(1){transform-origin:4px 12px;animation-delay:-.3s;animation-delay:calc(var(--animation-duration)/-2.666)}
                .nc-loop-dots-4-24-icon-o :nth-child(2){transform-origin:12px 12px;animation-delay:-.15s;animation-delay:calc(var(--animation-duration)/-5.333)}
                .nc-loop-dots-4-24-icon-o :nth-child(3){transform-origin:20px 12px}
                @keyframes nc-loop-dots-4-anim{0%,100%{opacity:.4;transform:scale(.75)}50%{opacity:1;transform:scale(1)}}
            </style>
        </g>
    </svg>"""
_SIGNUP_IMAGE = """
        <picture><img class="kg-signup-card-image" src="${src}" alt="" /></picture>
    """
_SIGNUP_FORM = """
        <form class="kg-signup-card-form" data-members-form="signup">
            ${labels}
            <div class="kg-signup-card-fields">
                <input class="kg-signup-card-input" id="email" data-members-email="" type="email" required="true" placeholder="jamie@example.com" />
                <button class="kg-signup-card-button ${buttonAccent}" style="${buttonStyle}color: ${buttonTextColor};" type="submit">
                    <span class="kg-signup-card-button-default">${buttonText}</span>
                    <span class="kg-signup-card-button-loading">${loadingIcon}</span>
                </button>
            </div>
            <div class="kg-signup-card-success" ${textStyle}>
                ${successMessage}
            </div>
            <div class="kg-signup-card-error" ${textStyle} data-members-error></div>
        </form>
        """
_SIGNUP_TEMPLATE = """
        <div class="${cardClasses} ${backgroundAccent}" data-lexical-signup-form style="${backgroundImageStyle}; display: none;">
            ${outerImage}
            <div class="kg-signup-card-content">
                ${innerImage}
                <div class="kg-signup-card-text ${alignment}">
                    <h2 class="kg-signup-card-heading" ${textStyle}>${header}</h2>
                    <p class="kg-signup-card-subheading" ${textStyle}>${subheader}</p>
                    ${form}
                    <p class="kg-signup-card-disclaimer" ${textStyle}>${disclaimer}</p>
                </div>
            </div>
        </div>
        """


def _card_signup(node: dict) -> str:
    def pick(key: str, default: Any) -> Any:
        v = node.get(key)
        return v if _truthy(v) else default

    raw_bg = node.get("backgroundColor")
    raw_layout = node.get("layout")
    raw_image = node.get("backgroundImageSrc")
    if raw_bg == "transparent" and (raw_layout == "split" or not _truthy(raw_image)):
        text_color_raw: Any = ""
    else:
        text_color_raw = pick("textColor", "#000000")
    labels = node.get("labels") if isinstance(node.get("labels"), list) else []
    layout = pick("layout", "wide")
    image_src = pick("backgroundImageSrc", "")
    background = _sanitize_color(pick("backgroundColor", "#F0F0F0"))
    button_color = _sanitize_color(pick("buttonColor", "accent"), "accent")
    text_color = _sanitize_color(text_color_raw)
    button_text_color = _sanitize_color(pick("buttonTextColor", "#FFFFFF"))
    header, subheader, disclaimer = pick("header", ""), pick("subheader", ""), pick("disclaimer", "")

    if layout == "split" and background == "accent":
        bg_accent = "kg-style-accent"
    elif layout != "split" and not _truthy(image_src) and background == "accent":
        bg_accent = "kg-style-accent"
    else:
        bg_accent = ""
    text_style = f'style="color: {text_color};"' if text_color else ""
    img = _fill(_SIGNUP_IMAGE, src=_escape_html(image_src)) if _truthy(image_src) else ""
    label_inputs = "\n".join(
        f'<input data-members-label type="hidden" value="{_escape_attribute("" if label is None else _s(label))}" />'
        for label in labels)
    form = _fill(
        _SIGNUP_FORM,
        labels=label_inputs,
        buttonAccent="kg-style-accent" if button_color == "accent" else "",
        buttonStyle=f"background-color: {button_color};" if button_color != "accent" else "",
        buttonTextColor=button_text_color,
        buttonText=_escape_html(pick("buttonText", "Subscribe")),
        loadingIcon=_SIGNUP_LOADING_ICON,
        textStyle=text_style,
        successMessage=_escape_html(pick("successMessage", "Email sent! Check your inbox to complete your signup.")),
    )
    markup = _fill(
        _SIGNUP_TEMPLATE,
        cardClasses=" ".join(_split_card_classes("kg-card kg-signup-card", layout, pick("swapped", False),
                                                 pick("backgroundSize", "cover"))),
        backgroundAccent=bg_accent,
        backgroundImageStyle=(f"background-color: {background}" if background != "accent"
                              and (not _truthy(image_src) or layout == "split") else ""),
        outerImage=img if layout != "split" else "",
        innerImage=img if layout == "split" else "",
        alignment="kg-align-center" if pick("alignment", "left") == "center" else "",
        textStyle=text_style, header=_s(header), subheader=_s(subheader), form=form, disclaimer=_s(disclaimer),
    )
    container = _fragment(_js_trim(markup))
    for value, cls in ((header, "kg-signup-card-heading"), (subheader, "kg-signup-card-subheading"),
                       (disclaimer, "kg-signup-card-disclaimer")):
        if value == "":
            found = _query_class(container, cls)
            if found is not None:
                _detach(found)
    return _outer(_first_html_element(container))


_CTA_TEMPLATE = """
        <div class="kg-card kg-cta-card kg-cta-bg-${backgroundColor} kg-cta-${layout} ${noDividers} ${hasImage} ${linkAccent} ${centered}" data-layout="${layout}">
            ${sponsor}
            <div class="kg-cta-content">
                ${image}
                ${inner}
            </div>
        </div>
    """
_CTA_SPONSOR = """
                <div class="kg-cta-sponsor-label-wrapper">
                    <div class="kg-cta-sponsor-label">
                        ${label}
                    </div>
                </div>
            """
_CTA_IMAGE = """
                    <div class="kg-cta-image-container">
                        ${image}
                    </div>
                """
_CTA_INNER = """
                    <div class="kg-cta-content-inner">
                    ${text}
                    ${button}
                    </div>
                """
_CTA_TEXT = """
                        <div class="kg-cta-text">
                            ${text}
                        </div>
                    """
_CTA_BUTTON = """
                        <a href="${url}" class="kg-cta-button ${accent}" ${style}>
                            ${text}
                        </a>
                        """
_CTA_COLOR = re.compile(r"(?:[a-zA-Z\d-]+|#(?:[a-fA-F\d]{3}|[a-fA-F\d]{6}))")


def _card_call_to_action(node: dict) -> str:
    p = _props(node, {"layout": "minimal", "alignment": "left", "textValue": "", "showButton": True,
                      "showDividers": True, "buttonText": "Learn more", "buttonUrl": "",
                      "buttonColor": "#000000", "buttonTextColor": "#ffffff", "hasSponsorLabel": True,
                      "sponsorLabel": '<p><span style="white-space: pre-wrap;">SPONSORED</span></p>',
                      "backgroundColor": "grey", "linkColor": "text", "imageUrl": "", "imageWidth": None,
                      "imageHeight": None})
    bg = p["backgroundColor"]
    if not isinstance(bg, str) or not _CTA_COLOR.fullmatch(bg):
        bg = "white"
    show_button = _truthy(p["showButton"]) and _truthy(p["buttonUrl"]) and _truthy(p["buttonText"])
    sponsor_label = p["sponsorLabel"]
    if _truthy(p["hasSponsorLabel"]):
        sponsor_label = _clean_basic_html(_s(sponsor_label), first_child_inner_content=True) or ""
    button_color = p["buttonColor"]
    if not isinstance(button_color, str) or not _CTA_COLOR.fullmatch(button_color):
        button_color = "accent"
    text_color = _sanitize_color(p["buttonTextColor"])
    if button_color == "accent":
        button_style = f'style="color: {text_color};"'
    else:
        button_style = f'style="background-color: {button_color}; color: {text_color};"'

    def wrap_with_link(content: str) -> str:
        return f'<a href="{_escape_html(p["buttonUrl"])}">{content}</a>' if show_button else content

    image = ""
    if _truthy(p["imageUrl"]):
        dims = ""
        if _truthy(p["imageWidth"]) and _truthy(p["imageHeight"]):
            dims = f'data-image-dimensions="{_escape_html(_s(p["imageWidth"]) + "x" + _s(p["imageHeight"]))}"'
        image = _fill(_CTA_IMAGE, image=wrap_with_link(
            f'<img src="{_escape_html(p["imageUrl"])}" alt="CTA Image" {dims}>'))
    inner = ""
    if _truthy(p["textValue"]) or _truthy(p["showButton"]):
        inner = _fill(
            _CTA_INNER,
            text=_fill(_CTA_TEXT, text=_s(p["textValue"])) if _truthy(p["textValue"]) else "",
            button=_fill(_CTA_BUTTON, url=_escape_html(p["buttonUrl"]),
                         accent="kg-style-accent" if button_color == "accent" else "", style=button_style,
                         text=_escape_html(p["buttonText"])) if show_button else "",
        )
    markup = _fill(
        _CTA_TEMPLATE,
        backgroundColor=bg, layout=_escape_html(p["layout"]),
        noDividers="" if _truthy(p["showDividers"]) else "kg-cta-no-dividers",
        hasImage="kg-cta-has-img" if _truthy(p["imageUrl"]) else "",
        linkAccent="kg-cta-link-accent" if p["linkColor"] == "accent" else "",
        centered="kg-cta-centered" if p["alignment"] == "center" else "",
        sponsor=_fill(_CTA_SPONSOR, label=_s(sponsor_label)) if _truthy(p["hasSponsorLabel"]) else "",
        image=image, inner=inner,
    )
    container = _fragment(_js_trim(markup))
    return _with_visibility(_outer(_first_html_element(container)), p["visibility"])


_TRANSISTOR_SCRIPT = (
    '(function initTransistorEmbed() {\n'
    '        const script = document.currentScript;\n'
    '        if (!script) {\n'
    '            return;\n'
    '        }\n'
    '\n'
    "        // The card's figure wrapper is not part of the published HTML, so\n"
    '        // several cards can share a parent. Each script only owns the iframe\n'
    '        // rendered directly before it.\n'
    '        const el = script.previousElementSibling;\n'
    "        if (!el || !el.matches('iframe[data-src]')) {\n"
    '            return;\n'
    '        }\n'
    '\n'
    '        // Set src with background color detection\n'
    "        const baseSrc = el.getAttribute('data-src');\n"
    '\n'
    '        // Colours are resolved from computed styles only. Reading canvas\n'
    '        // pixels back is unreliable: anti-fingerprinting browsers randomise\n'
    '        // getImageData, which sent a different colour on every page load.\n'
    '        function toChannels(match, max) {\n'
    '            const [r, g, b] = match.slice(1, 4).map(c => Math.round(Math.min(Math.max(Number(c) / max, 0), 1) * 255));\n'
    '            const a = match[4] === undefined ? 1 : Number(match[4]);\n'
    '            return [r, g, b, a].every(Number.isFinite) ? {r, g, b, a} : null;\n'
    '        }\n'
    '\n'
    '        function parseRgb(color) {\n'
    '            const match = color.match(/^rgba?\\(([^,]+), ([^,]+), ([^,]+?)(?:, ([^,]+))?\\)$/);\n'
    '            return match ? toChannels(match, 255) : null;\n'
    '        }\n'
    '\n'
    '        function parseSrgb(color) {\n'
    '            const match = color.match(/^color\\(srgb (\\S+) (\\S+) (\\S+?)(?: \\/ (\\S+))?\\)$/);\n'
    '            return match ? toChannels(match, 1) : null;\n'
    '        }\n'
    '\n'
    '        // Computed styles keep modern colour spaces such as oklch() as\n'
    '        // authored, so let CSS convert them to sRGB via color-mix().\n'
    '        function convertToSrgb(color) {\n'
    "            const probe = document.createElement('span');\n"
    '            probe.hidden = true;\n'
    "            probe.style.setProperty('background-color', 'color-mix(in srgb, ' + color + ' 100%, transparent)', 'important');\n"
    '            script.parentElement.appendChild(probe);\n'
    '            const converted = window.getComputedStyle(probe).backgroundColor;\n'
    '            probe.remove();\n'
    '            return parseSrgb(converted);\n'
    '        }\n'
    '\n'
    '        function findBackground() {\n'
    '            for (let node = el.parentElement; node; node = node.parentElement) {\n'
    '                const bg = window.getComputedStyle(node).backgroundColor;\n'
    "                if (bg === 'transparent') {\n"
    '                    // Older engines serialise transparent backgrounds as the keyword\n'
    '                    continue;\n'
    '                }\n'
    '                const color = parseRgb(bg) || parseSrgb(bg) || convertToSrgb(bg);\n'
    '                if (!color) {\n'
    '                    // Unknown format: let Transistor fall back to its default\n'
    '                    return null;\n'
    '                }\n'
    '                if (color.a > 0) {\n'
    '                    return color;\n'
    '                }\n'
    '            }\n'
    '            return null;\n'
    '        }\n'
    '\n'
    '        const background = findBackground();\n'
    '        if (background) {\n'
    "            const hex = [background.r, background.g, background.b].map(c => c.toString(16).padStart(2, '0')).join('');\n"
    '            const u = new URL(baseSrc);\n'
    "            u.searchParams.set('background', hex);\n"
    '            el.src = u.toString();\n'
    '        } else {\n'
    '            el.src = baseSrc;\n'
    '        }\n'
    '\n'
    '        // Listen for resize messages from the Transistor iframe\n'
    "        window.addEventListener('message', (event) => {\n"
    '            const isMessageFromValidSource = (\n'
    '                event.source === el.contentWindow &&\n'
    "                event.origin === 'https://partner.transistor.fm'\n"
    '            );\n'
    '            if (!isMessageFromValidSource) {\n'
    '                return;\n'
    '            }\n'
    '\n'
    '            const isDataValid = (\n'
    '                !!event.data &&\n'
    "                typeof event.data === 'object' &&\n"
    '                !Array.isArray(event.data) &&\n'
    "                'type' in event.data &&\n"
    "                event.data.type === 'resize' &&\n"
    "                'height' in event.data &&\n"
    "                typeof event.data.height === 'number' &&\n"
    '                Number.isSafeInteger(event.data.height) &&\n'
    '                event.data.height >= 1\n'
    '            );\n'
    '            if (!isDataValid) {\n'
    '                return;\n'
    '            }\n'
    '\n'
    "            el.style.height = event.data.height + 'px';\n"
    '        });\n'
    '    })()'
)


def _card_transistor(node: dict) -> str:
    visibility = _migrate_visibility(node.get("visibility"))
    if not _truthy(visibility):
        # Transistor cards default to members only: the embed needs a member.
        visibility = {"web": {"nonMember": False, "memberSegment": _ALL_MEMBERS},
                      "email": {"memberSegment": _ALL_MEMBERS}}
    embed_url = "https://partner.transistor.fm/ghost/embed/%7Buuid%7D"

    def iframe() -> _Element:
        return _el("iframe", ("width", "100%"), ("height", "370"), ("frameborder", "no"), ("scrolling", "no"),
                   ("seamless", ""))

    figure = _el("figure", ("class", "kg-card kg-transistor-card"))
    lazy = figure.append(iframe())
    lazy.set("title", "Transistor podcasts")
    lazy.set("data-src", embed_url)
    lazy.set("data-kg-transistor-embed", "")
    script = figure.append(_el("script"))
    script.append(_Text(_TRANSISTOR_SCRIPT))
    noscript = figure.append(_el("noscript"))
    fallback = noscript.append(iframe())
    fallback.set("src", embed_url)
    return _with_visibility(_inner(figure), visibility)


# --- Markdown card ------------------------------------------------------------
# Ghost renders markdown with markdown-it (html, breaks and linkify on, plus
# footnote, mark, sub, sup, lazy image loading and heading id plugins). This
# uses Python-Markdown with the closest extensions, then reshapes the output
# where the two differ in markup: footnotes, image attributes, table cell
# alignment, heading ids and bare links.


class _MarkImages(Treeprocessor):
    """Tag the images markdown makes, so raw HTML images don't get lazy loading."""

    def run(self, root: Any) -> None:
        for img in root.iter("img"):
            img.set("data-kg-md-img", "")


class _GhostInline(Extension):
    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.treeprocessors.register(_MarkImages(md), "kg_mark_images", 0)
        md.inlinePatterns.register(SimpleTagInlineProcessor(r"(~~)(.+?)~~", "s"), "kg_strike", 76)
        md.inlinePatterns.register(SimpleTagInlineProcessor(r"(==)(.+?)==", "mark"), "kg_mark", 75)
        md.inlinePatterns.register(SimpleTagInlineProcessor(r"(~)([^\s~]+?)~", "sub"), "kg_sub", 74)
        md.inlinePatterns.register(SimpleTagInlineProcessor(r"(\^)([^\s^]+?)\^", "sup"), "kg_sup", 73)


_LINKIFY = re.compile(
    r"(?P<url>(?:https?|ftp)://[^\s<>\"]+|mailto:[^\s<>\"]+)"
    r"|(?P<email>(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")


def _trim_url(url: str) -> str:
    while url and url[-1] in ".,;:!?'\"":
        url = url[:-1]
    while url.endswith(")") and url.count(")") > url.count("("):
        url = url[:-1]
    return url


def _linkify(el: _Element) -> None:
    for child in list(el.children):
        if isinstance(child, _Element):
            if child.tag not in ("a", "code", "pre", "script", "style"):
                _linkify(child)
            continue
        if not isinstance(child, _Text):
            continue
        text = child.data
        pieces: list[_Node] = []
        pos = 0
        for m in _LINKIFY.finditer(text):
            if m.start() < pos:
                continue
            found = _trim_url(m.group("url")) if m.group("url") else m.group("email")
            if not found:
                continue
            href = found if m.group("url") else "mailto:" + found
            if m.start() > pos:
                pieces.append(_Text(text[pos:m.start()]))
            a = _el("a", ("href", href))
            a.append(_Text(found))
            pieces.append(a)
            pos = m.start() + len(found)
        if not pieces:
            continue
        if pos < len(text):
            pieces.append(_Text(text[pos:]))
        idx = el.children.index(child)
        child.parent = None
        for piece in pieces:
            piece.parent = el
        el.children[idx:idx + 1] = pieces


def _ghostify_markdown(root: _Element) -> None:
    for el in list(_iter_elements(root)):
        if el.tag in _HEADINGS:
            el.attrs = [a for a in el.attrs if a[0] != "id"] + [["id", _kg_slugify(el.text_content())]]
        elif el.tag == "img" and el.get("data-kg-md-img") is not None:
            order = {"src": 0, "alt": 1, "title": 2}
            el.attrs = [a for a in el.attrs if a[0] != "data-kg-md-img"]
            el.attrs.sort(key=lambda a: order.get(a[0], 3))
            el.set("loading", "lazy")
        elif el.tag in ("ul", "ol") and el.parent is not None and el.parent.tag == "li":
            # markdown-it puts a newline before a list nested in a tight item
            siblings = el.parent.children
            prev = siblings[siblings.index(el) - 1] if siblings.index(el) > 0 else None
            if isinstance(prev, _Text) and not prev.data.endswith("\n"):
                prev.data += "\n"
            elif isinstance(prev, _Element) and prev.tag != "p":
                newline = _Text("\n")
                newline.parent = el.parent
                siblings.insert(siblings.index(el), newline)
        elif el.tag in ("th", "td"):
            style = el.get("style")
            if style:
                el.set("style", re.sub(r"text-align: (\w+);", r"text-align:\1", style))
        elif el.tag == "sup" and (el.get("id") or "").startswith("fnref-"):
            a = next(iter(el.element_children()), None)
            if a is not None:
                a.attrs = [["href", a.get("href") or ""], ["id", el.get("id") or ""]]
            el.attrs = [["class", "footnote-ref"]]
        elif el.tag == "div" and el.get("class") == "footnote":
            _ghostify_footnotes(el)
    _number_footnotes(root)
    _linkify(root)


def _ghostify_footnotes(div: _Element) -> None:
    hr = _el("hr", ("class", "footnotes-sep"))
    section = _el("section", ("class", "footnotes"))
    kids = [c for c in div.children if not (isinstance(c, _Element) and c.tag == "hr")]
    while kids and isinstance(kids[0], _Text) and kids[0].data.strip() == "":
        kids = kids[1:]
    section.append(_Text("\n"))
    for c in kids:
        c.parent = None
        section.append(c)
    for ol in section.element_children():
        if ol.tag == "ol":
            ol.set("class", "footnotes-list")
            for li in ol.element_children():
                li.set("class", "footnote-item")
                if li.children and isinstance(li.children[0], _Text) and li.children[0].data == "\n":
                    _detach(li.children[0])
                for a in _iter_elements(li):
                    if a.tag == "a" and a.get("class") == "footnote-backref":
                        a.attrs = [["href", a.get("href") or ""], ["class", "footnote-backref"]]
                        prev = a.parent.children[a.parent.children.index(a) - 1] if a.parent else None
                        if isinstance(prev, _Text) and prev.data.endswith(" "):
                            prev.data = prev.data[:-1] + " "
    parent = div.parent
    if parent is None:
        return
    idx = parent.children.index(div)
    div.parent = None
    hr.parent = section.parent = parent
    newline = _Text("\n")
    newline.parent = parent
    parent.children[idx:idx + 1] = [hr, newline, section]


def _number_footnotes(root: _Element) -> None:
    """markdown-it numbers footnote ids in order of first reference."""
    names: dict[str, str] = {}
    for el in _iter_elements(root):
        for attr in ("href", "id"):
            value = el.get(attr)
            if not value:
                continue
            m = re.fullmatch(r"(#?)(fnref|fn)-(.+)", value)
            if not m:
                continue
            if m.group(3) not in names:
                names[m.group(3)] = str(len(names) + 1)
            el.set(attr, f"{m.group(1)}{m.group(2)}{names[m.group(3)]}")


def _render_markdown(text: str) -> str:
    md = markdown.Markdown(
        extensions=["fenced_code", "tables", "footnotes", "sane_lists", "nl2br", _GhostInline()],
        extension_configs={"footnotes": {"SEPARATOR": "-", "BACKLINK_TEXT": "↩︎",
                                         "SUPERSCRIPT_TEXT": "[{}]", "BACKLINK_TITLE": ""}},
    )
    converted = md.convert(text)
    # markdown-it ends every block with a newline, except raw HTML that ends
    # the document without one.
    lines = text.rstrip(" \t").splitlines()
    ends_in_html = bool(lines) and lines[-1].lstrip().startswith("<") and not text.endswith("\n")
    if converted and not ends_in_html:
        converted += "\n"
    root = _fragment(converted)
    for child in root.children:  # markdown-it separates blocks with one newline
        if isinstance(child, _Text) and child.data.strip("\n") == "" and child.data:
            child.data = "\n"
    _ghostify_markdown(root)
    return _inner(root)


def _card_markdown(node: dict) -> str:
    p = _props(node, {"markdown": ""}, visibility=False)
    return _reserialize(_render_markdown(_s(p["markdown"]) if _truthy(p["markdown"]) else ""))


_CARDS: dict[str, Callable[[dict], str]] = {
    "image": _card_image,
    "gallery": _card_gallery,
    "bookmark": _card_bookmark,
    "button": _card_button,
    "callout": _card_callout,
    "toggle": _card_toggle,
    "html": _card_html,
    "markdown": _card_markdown,
    "codeblock": _card_codeblock,
    "horizontalrule": _card_horizontalrule,
    "paywall": _card_paywall,
    "embed": _card_embed,
    "video": _card_video,
    "audio": _card_audio,
    "file": _card_file,
    "header": _card_header,
    "product": _card_product,
    "signup": _card_signup,
    "call-to-action": _card_call_to_action,
    "transistor": _card_transistor,
    "email": _card_nothing,
    "email-cta": _card_nothing,
}


# --- Lexical text and elements --------------------------------------------------

_TEXT_TYPES = frozenset(("text", "extended-text", "tk", "tab", "zwnj", "hashtag"))
_LINK_TYPES = frozenset(("link", "autolink"))
_EDITOR_ONLY = frozenset(("at-link", "at-link-search"))
_FORMATS = (("bold", 1, "strong"), ("italic", 2, "em"), ("strikethrough", 4, "s"), ("underline", 8, "u"),
            ("code", 16, "code"), ("subscript", 32, "sub"), ("superscript", 64, "sup"),
            ("highlight", 128, "mark"))
_FORMAT_BITS = {name: bit for name, bit, _ in _FORMATS}
_FORMAT_TAGS = {name: tag for name, _, tag in _FORMATS}


def _children(node: dict) -> list[dict]:
    kids = node.get("children")
    return [k for k in kids if isinstance(k, dict)] if isinstance(kids, list) else []


def _is_element(node: dict) -> bool:
    return isinstance(node.get("children"), list) and node.get("type") not in _EDITOR_ONLY


def _is_linebreak(node: dict) -> bool:
    return node.get("type") == "linebreak"


def _is_link(node: dict) -> bool:
    return node.get("type") in _LINK_TYPES


def _is_text(node: dict) -> bool:
    t = node.get("type")
    if t in _TEXT_TYPES:
        return True
    return (t not in _CARDS and t not in _EDITOR_ONLY and not isinstance(node.get("children"), list)
            and isinstance(node.get("text"), str))


def _format_of(node: dict) -> int:
    f = node.get("format", 0)
    if isinstance(f, str):
        return _FORMAT_BITS.get(f, 0)
    if isinstance(f, bool) or not isinstance(f, (int, float)) or not math.isfinite(f):
        return 0
    return int(f)


def _text_of(node: dict) -> str:
    if node.get("type") == "zwnj":
        return ""
    text = node.get("text")
    return text if isinstance(text, str) else ("" if text is None else _js_string(text))


def _text_content(node: dict) -> str:
    """Lexical getTextContent() for paragraphs and headings."""
    if _is_linebreak(node):
        return "\n"
    if _is_text(node):
        return _text_of(node)
    if not _is_element(node):
        return ""
    kids = _children(node)
    out = []
    for i, child in enumerate(kids):
        out.append(_text_content(child))
        if _is_element(child) and not _is_link(child) and i != len(kids) - 1:
            out.append("\n\n")
    return "".join(out)


def _render_text_run(nodes: list[dict]) -> str:
    """TextContent.render(): text, line breaks and links with format tags.

    Format tags open in the order that keeps tags shared with later nodes
    outermost. This follows kg-lexical-html-renderer 1.5.7, whose closing
    rule is newer than the one in older releases.
    """
    root = _Element("div")
    current = root
    open_formats: list[str] = []
    for i, node in enumerate(nodes):
        if _is_linebreak(node):
            current.append(_Element("br"))
            continue
        if _is_link(node):
            anchor = _Element("a")
            if _truthy(node.get("url")):
                anchor.set("href", _s(node["url"]))
            if _truthy(node.get("rel")):
                anchor.set("rel", _s(node["rel"]))
            anchor.set_inner(_export_children(node))
            current.append(anchor)
            continue
        fmt = _format_of(node)
        if fmt == 0:
            current.append(_Text(_text_of(node)))
            continue
        to_open = [name for name, bit, _ in _FORMATS if fmt & bit and name not in open_formats]
        remaining = nodes[i + 1:]
        link_at = next((k for k, n in enumerate(remaining) if _is_link(n)), -1)
        sort_nodes = remaining if link_at == -1 else remaining[:link_at]
        sort_texts = [n for n in sort_nodes if _is_text(n)]

        def first_with(name: str) -> int:
            bit = _FORMAT_BITS[name]
            return next((k for k, n in enumerate(sort_texts) if _format_of(n) & bit), -1)

        def compare(a: str, b: str) -> int:
            a_index, b_index = first_with(a), first_with(b)
            if a_index == -1:
                return 1
            if b_index == -1:
                return -1
            return a_index - b_index

        _v8_sort(to_open, compare)
        for name in to_open:
            current = current.append(_Element(_FORMAT_TAGS[name]))
            open_formats.append(name)
        current.append(_Text(_text_of(node)))
        # Close the outermost format the next node lacks and every format
        # nested inside it; a link closes them all.
        next_node = next((n for n in remaining if _is_text(n) or _is_link(n)), None)
        first_to_close = next((k for k, name in enumerate(open_formats)
                               if next_node is None or _is_link(next_node)
                               or not (_format_of(next_node) & _FORMAT_BITS[name])), -1)
        if first_to_close != -1:
            for _ in open_formats[first_to_close:]:
                current = current.parent or root
            del open_formats[first_to_close:]
    return _inner(root)


def _export_children(node: dict) -> str:
    output: list[str] = []
    run: list[dict] = []
    for child in _children(node):
        inline = _is_linebreak(child) or _is_text(child) or _is_link(child)
        if run and not inline:
            output.append(_render_text_run(run))
            run = []
        if inline:
            run.append(child)
        elif _is_element(child):
            output.append(_export_children(child))
    if run:
        output.append(_render_text_run(run))
    return "".join(output)


def _generate_id(text: str, used: dict[str, int]) -> str:
    slug = _kg_slugify(text)
    if slug in used:
        deduped = f"{slug}-{used[slug]}"
        used[slug] += 1
        return deduped
    used[slug] = 1
    return slug


def _export_list(node: dict) -> str:
    list_type = node.get("listType")
    if list_type in ("bullet", "number", "check"):
        tag = "ol" if list_type == "number" else "ul"
    else:
        tag = "ol" if node.get("tag") == "ol" else "ul"
    start = node.get("start", 1)
    # Only a whole number is written as the start.
    whole = (isinstance(start, (int, float)) and not isinstance(start, bool)
             and math.isfinite(start) and float(start).is_integer())
    output: list[str] = []
    li_open = False
    for child in _children(node):
        if child.get("type") != "listitem":
            continue
        kids = _children(child)
        if kids and kids[0].get("type") == "list":
            output.append(_export_list(kids[0]))
            if li_open:
                output.append("</li>")
                li_open = False
        else:
            if li_open:
                output.append("</li>")
            output.append(f"<li>{_export_children(child)}")
            li_open = True
    if li_open:
        output.append("</li>")
    content = "".join(output)
    if whole and start != 1:
        return f'<{tag} start="{_s(start)}">{content}</{tag}>'
    return f"<{tag}>{content}</{tag}>"


def _export_top_level(node: dict, used_ids: dict[str, int]) -> str | None:
    t = node.get("type")
    card = _CARDS.get(t)
    if card is not None:
        return card(node)
    if not _is_element(node):
        return None
    if t == "paragraph":
        return f"<p>{_export_children(node)}</p>"
    if t in ("heading", "extended-heading"):
        tag = node.get("tag") if node.get("tag") in _HEADINGS else "h1"
        return f'<{tag} id="{_generate_id(_text_content(node), used_ids)}">{_export_children(node)}</{tag}>'
    if t == "list":
        return _export_list(node)
    if t in ("quote", "extended-quote"):
        return f"<blockquote>{_export_children(node)}</blockquote>"
    if t == "aside":
        return f'<blockquote class="kg-blockquote-alt">{_export_children(node)}</blockquote>'
    return _export_children(node)


def _is_simple_text(node: dict) -> bool:
    detail = node.get("detail")
    unmergeable = isinstance(detail, int) and not isinstance(detail, bool) and bool(detail & 2)
    return node.get("type") in ("text", "extended-text") and node.get("mode") == "normal" and not unmergeable


def _normalize_text_nodes(node: dict) -> None:
    """Lexical's text normalization when it loads a document.

    Empty text nodes go and adjacent ones with the same format, style and
    mode merge. It changes the output: format tags are ordered by looking at
    the following text nodes.
    """
    kids = node.get("children")
    if not isinstance(kids, list):
        return
    out: list = []
    for child in kids:
        if isinstance(child, dict):
            if _is_simple_text(child):
                if _text_of(child) == "":
                    continue
                prev = out[-1] if out else None
                if (isinstance(prev, dict) and _is_simple_text(prev) and prev.get("mode") == child.get("mode")
                        and _format_of(prev) == _format_of(child) and prev.get("style") == child.get("style")):
                    prev["text"] = _text_of(prev) + _text_of(child)
                    continue
            _normalize_text_nodes(child)
        out.append(child)
    node["children"] = out


def _remove_at_links(node: dict) -> None:
    """registerRemoveAtLinkNodesTransform: drop the editor's link search nodes.

    Ghost removes each one with one neighboring space, so the text around it
    doesn't end up with two.
    """
    kids = node.get("children")
    if not isinstance(kids, list):
        return
    i = 0
    while i < len(kids):
        child = kids[i]
        if isinstance(child, dict) and child.get("type") == "at-link":
            prev = kids[i - 1] if i > 0 else None
            nxt = kids[i + 1] if i + 1 < len(kids) else None
            if prev is not None:
                if isinstance(prev, dict) and _is_text(prev) and _text_of(prev).endswith(" "):
                    prev["text"] = _text_of(prev)[:-1]
            elif isinstance(nxt, dict) and _is_text(nxt) and _text_of(nxt).startswith(" "):
                nxt["text"] = _text_of(nxt)[1:]
            del kids[i]
            continue
        if isinstance(child, dict):
            _remove_at_links(child)
        i += 1


def render(lexical: str | dict) -> str:
    """Return the HTML Ghost renders for the web from a Lexical document.

    Accepts the stored JSON string or the parsed document. Never raises: a
    malformed document, or a node Ghost would fail on, renders as much as it
    can (an unreadable document renders as the empty string).
    """
    try:
        # Parse, or copy, so normalizing below leaves the caller's document alone.
        doc = json.loads(lexical if isinstance(lexical, (str, bytes, bytearray)) else json.dumps(lexical))
    except (ValueError, TypeError, RecursionError):
        return ""
    root = doc.get("root") if isinstance(doc, dict) else None
    if not isinstance(root, dict):
        return ""
    try:
        _normalize_text_nodes(root)
        _remove_at_links(root)
        _normalize_text_nodes(root)
    except RecursionError:
        pass  # absurdly deep nesting: render what each node can
    children = _children(root)
    used_ids: dict[str, int] = {}
    output: list[str] = []
    last_pushed = False
    for child in children:
        try:
            result = _export_top_level(child, used_ids)
        except Exception:  # one broken card should not take the post down
            result = None
        last_pushed = result is not None
        if last_pushed:
            output.append(result)
    # Koenig keeps an empty paragraph at the end of a document; Ghost drops it.
    if children and last_pushed:
        last = children[-1]
        if last.get("type") == "paragraph" and _js_trim(_text_content(last)) == "":
            output.pop()
    return "".join(output)
