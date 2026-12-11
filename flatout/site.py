"""The site document: storage, publishing, and what templates need to render it.

There are two copies of the document (models.SiteDocument). The editor and the
API change the draft; visitors see the live one; publishing copies the draft
over it and records a revision. A preview renders the draft with the same
templates, so what the owner checks is what visitors get.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

import markdown as md_lib
from flask import request, url_for
from markupsafe import Markup, escape

from . import site_schema
from .icons import icon_svg
from .models import Media, SiteDocument, SiteRevision, db, get_setting, utcnow
from .sanitize import sanitize_html, url_is_safe

REVISIONS_KEPT = 100


# ———————————————————————————— Storage ————————————————————————————

def _row(name: str) -> SiteDocument:
    row = db.session.get(SiteDocument, name)
    if row is None:
        # A new install starts with the placeholder site, live and draft alike.
        data = json.dumps(site_schema.default_document())
        for n in ("draft", "live"):
            if db.session.get(SiteDocument, n) is None:
                db.session.add(SiteDocument(name=n, data=data, updated_by="Flatout Hub"))
        db.session.commit()
        row = db.session.get(SiteDocument, name)
    return row


def get(name: str = "live") -> dict:
    return json.loads(_row(name).data)


def meta(name: str = "draft") -> dict:
    row = _row(name)
    return {"updated_at": row.updated_at.isoformat() + "Z", "updated_by": row.updated_by}


def media_exists(url: str, kind: str) -> bool:
    """For validation: does an uploaded file with this address exist, of a
    kind that fits the field?"""
    filename = url.removeprefix("/media/")
    item = Media.query.filter_by(filename=filename).first()
    if item is None:
        return False
    return item.kind == "font" if kind == "font" else item.kind == "image"


def clean(doc) -> dict:
    """Validate a whole document; raises site_schema.Invalid."""
    return site_schema.validate(doc, media_ok=media_exists)


def save_draft(doc, who: str) -> dict:
    cleaned = clean(doc)
    row = _row("draft")
    row.data = json.dumps(cleaned)
    row.updated_by = who
    row.updated_at = utcnow()
    db.session.commit()
    return cleaned


def merge_patch(target, patch):
    """RFC 7396 JSON Merge Patch: objects merge, ``null`` deletes, anything
    else (lists included) replaces."""
    if not isinstance(patch, dict):
        return copy.deepcopy(patch)
    out = copy.deepcopy(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = merge_patch(out.get(key), value)
    return out


def has_changes() -> bool:
    return get("draft") != get("live")


def publish(who: str, note: str = "") -> dict:
    """Make the draft live. It is validated again first: an image it uses may
    have been deleted since it was saved."""
    doc = clean(get("draft"))
    data = json.dumps(doc)
    live = _row("live")
    live.data = data
    live.updated_by = who
    live.updated_at = utcnow()
    db.session.add(SiteRevision(data=data, published_by=who, note=(note or "")[:200]))
    db.session.flush()
    stale = (SiteRevision.query.order_by(SiteRevision.id.desc())
             .offset(REVISIONS_KEPT).all())
    for old in stale:
        db.session.delete(old)
    db.session.commit()
    return doc


def discard_draft(who: str) -> dict:
    row = _row("draft")
    row.data = _row("live").data
    row.updated_by = who
    row.updated_at = utcnow()
    db.session.commit()
    return json.loads(row.data)


def restore_revision(revision_id: int, who: str) -> dict | None:
    rev = db.session.get(SiteRevision, revision_id)
    if rev is None:
        return None
    doc = json.loads(rev.data)
    # Validated on the way in: the revision may name files deleted since.
    return save_draft(doc, who)


def revisions(limit: int = 50) -> list[dict]:
    rows = SiteRevision.query.order_by(SiteRevision.id.desc()).limit(limit).all()
    return [{"id": r.id, "published_at": r.published_at.isoformat() + "Z",
             "published_by": r.published_by, "note": r.note} for r in rows]


def media_in_use() -> set[str]:
    """Every /media/ address the draft, the live site or a kept revision uses,
    so the media library can refuse to delete one that is still needed."""
    used: set[str] = set()
    blobs = [_row("draft").data, _row("live").data]
    blobs += [r.data for r in SiteRevision.query.order_by(SiteRevision.id.desc()).limit(5)]
    for blob in blobs:
        used.update(re.findall(r'"(/media/[^"]+)"', blob))
    return used


# ———————————————————————————— Addresses ————————————————————————————

def base_url() -> str:
    """The site's public address, without a trailing slash. The admin can pin
    it (Settings > Hub); otherwise it is the address this request came in on,
    which is right whenever the proxy passes the Host header through."""
    pinned = (get_setting("public_url") or "").strip().rstrip("/")
    if pinned:
        return pinned
    try:
        return request.url_root.rstrip("/")
    except RuntimeError:
        return "http://localhost:8000"


# ———————————————————————————— Rendering ————————————————————————————

def showcase_sizes(layout: str, rows: str, repeat: str, count: int) -> list[int]:
    """How many surfaces each row of a showcase holds, for ``count``
    projects: a preset's rows (site_schema.SHOWCASE_PRESETS) or the section's
    own ("1 3 2"), started again or with the last row repeated once they
    run out."""
    pattern, again = site_schema.SHOWCASE_PRESETS.get(layout) or (rows, repeat)
    sizes = [int(c) for c in re.findall(r"[1-4]", pattern or "")] or [1, 2]
    out: list[int] = []
    while sum(out) < count:
        i = len(out)
        out.append(sizes[i] if i < len(sizes) else sizes[i % len(sizes)] if again == "all" else sizes[-1])
    return out


class Renderer:
    """Everything a site template needs, for one request and one document.

    Templates call ``s.fill(text)`` for plain text and ``s.md(text)`` for
    Markdown; both fill in the placeholders first.
    """

    def __init__(self, doc: dict, preview: bool = False):
        from . import projects

        self.doc = doc
        self.preview = preview
        self.visitor_status = None   # set by public._renderer for signed-in people
        self.visitor_redirect = ""
        self.base = base_url()
        self.project = None          # set on a project's page (set_project)
        # Hidden projects show in the admin's preview, marked, so a page can be checked first.
        self.all_projects = [projects.view(p) for p in projects.ordered(visible_only=not preview)]
        app = doc["app"]
        self.values = {
            "app_name": app["name"],
            "app_tagline": app["tagline"],
            "project_count": str(len(self.all_projects)),
            "site_url": self.base,
            "site_host": re.sub(r"^https?://", "", self.base),
            "source_url": app["source_url"],
            "issues_url": app["issues_url"],
            "project_name": "",
            "year": str(datetime.now(timezone.utc).year),
        }
        # Two passes, so a tagline may itself use {app_name}.
        for key in ("app_tagline",):
            self.values[key] = self._fill(self.values[key])

    @property
    def blog_page(self) -> dict:
        """Content > Blog page, with its defaults where the site was saved
        before it existed."""
        return {**site_schema.BLOG_PAGE.default_value(), **(self.doc.get("blog_page") or {})}

    def has_posts(self) -> bool:
        """Whether the blog has anything published, for the feed link."""
        if not hasattr(self, "_has_posts"):
            from . import blog
            try:
                self._has_posts = blog.live_query("post").first() is not None
            except Exception:
                self._has_posts = False
        return self._has_posts

    def trusted(self, html: str) -> Markup:
        """The owner's own HTML (a post, its code injection): scripts in it
        get this page's nonce, so they run under the content policy as they
        would on a Ghost site. Only people who can write posts can put it there."""
        from flask import g
        nonce = getattr(g, "csp_nonce", None)
        if nonce is None:
            from flask import current_app
            nonce = current_app.jinja_env.globals["csp_nonce"]()
        return Markup(re.sub(r"<script(?![^>]*\bnonce=)", f'<script nonce="{nonce}"', html or "", flags=re.I))

    def set_project(self, view: dict) -> None:
        self.project = view
        self.values["project_name"] = view["name"]

    def _fill(self, text: str) -> str:
        if not text or "{" not in text:
            return text or ""
        return re.sub(r"\{([a-z_]+)\}", lambda m: self.values.get(m.group(1), m.group(0)), text)

    def fill(self, text: str) -> str:
        return self._fill(text)

    def consent_key(self) -> str:
        """A fingerprint of the cookie notice's message and policy link: an
        answer given to another message doesn't count for this one."""
        c = self.doc.get("cookies") or {}
        seen = "\n".join((c.get("message") or "", c.get("policy_url") or ""))
        return hashlib.sha256(seen.encode()).hexdigest()[:10]

    def md(self, text: str) -> Markup:
        if not text:
            return Markup("")
        html = md_lib.markdown(self._fill(text), extensions=["extra", "sane_lists"])
        return Markup(sanitize_html(html, site=True))

    def md_parts(self, text: str) -> list[Markup]:
        """The Markdown, cut before each top-level heading: each heading with
        what follows it, for blocks that fade in one by one."""
        html = str(self.md(text))
        parts = [p for p in re.split(r"(?=<h[23][ >])", html) if p.strip()]
        return [Markup(p) for p in parts]

    def emphasis(self, text: str) -> Markup:
        """A headline with its *emphasis* set apart, and nothing else of
        Markdown: the text is escaped, then *these words* become <em>."""
        safe = str(escape(self._fill(text or "")))
        return Markup(re.sub(r"\*([^*\n]+)\*", r"<em>\1</em>", safe))

    def md_inline(self, text: str) -> Markup:
        """Markdown for text set inside a paragraph (a lead, a caption): the
        paragraph wrapper comes off, and several paragraphs are kept apart
        by a blank line, so the result stays valid inside the <p>."""
        html = str(self.md(text)).strip()
        para = r"<p>((?:(?!</?p[\s>]).)*)</p>"
        paras = re.findall(para, html, flags=re.S)
        if paras and re.fullmatch(r"(?:" + para + r"\s*)+", html, flags=re.S):
            html = "<br><br>".join(p.strip() for p in paras)
        return Markup(html)

    def plain(self, text: str) -> str:
        """Markdown as plain text, for a meta tag or a search result."""
        return Markup(str(self.md(text))).striptags()

    def link(self, url: str) -> str:
        """A button or link target, with placeholders filled. The scheme is
        checked *after* filling: a
        placeholder must not be able to smuggle in a javascript: address."""
        filled = self._fill(url or "").strip()
        return filled if url_is_safe(filled) else ""

    def is_elsewhere(self, url: str) -> bool:
        """Whether a link leaves this site: a web address on another host."""
        parts = urlsplit(self.link(url))
        return parts.scheme in ("http", "https") and parts.netloc.lower() != urlsplit(base_url()).netloc.lower()

    def icon(self, value: str, css_class: str = "") -> Markup:
        if value and value.startswith(("/media/", "https://", "http://")):
            return Markup(f'<img class="ico ico--img {escape(css_class)}" src="{escape(value)}" alt="">')
        return Markup(icon_svg(value, css_class))

    def section_value(self, sec: dict, key: str):
        """A section's field: the owner's value, or the built-in one for a
        site saved before the field existed."""
        if key in sec:
            return sec[key]
        return site_schema.SECTION_TYPES[sec["type"]].fields[key].default_value()

    def image_size(self, url: str) -> tuple[int, int] | None:
        """Width and height of an uploaded image, so a page can keep its room
        before it loads; None when it isn't known."""
        from .models import Media
        if not (url or "").startswith("/media/"):
            return None
        item = Media.query.filter_by(filename=url.removeprefix("/media/")).first()
        if not item or not item.width or not item.height:
            return None
        return item.width, item.height

    def image_ratio(self, url: str) -> float | None:
        """Width over height of an uploaded image, for layouts that size
        frames by their pictures; None when it isn't known."""
        size = self.image_size(url)
        return size[0] / size[1] if size else None

    def sections(self) -> list[dict]:
        """The sections to draw, in order. A section that shows projects or
        posts is left out while it has none to show."""
        out = []
        for section in self.doc["sections"]:
            if not section["enabled"]:
                continue
            if section["type"] in ("showcase", "projects") and not self.projects_for(section):
                continue
            if section["type"] == "blog" and not self.posts(section):
                continue
            out.append(section)
        return out

    def projects_for(self, sec: dict) -> list[dict]:
        """The projects a showcase or grid section shows."""
        which = sec.get("which", "all")
        if which == "featured":
            return [p for p in self.all_projects if p["featured"]]
        if which == "others":
            return [p for p in self.all_projects if not p["featured"]]
        return list(self.all_projects)

    def showcase_rows(self, sec: dict, shown: list[dict]) -> list[dict]:
        """The showcase's projects in rows, as its layout says. Each row:
        {"cols": surfaces it is laid out for, "align": stretch, center or
        start, "items": its projects, "flip": a wide one with its picture on
        the left}."""
        limit = int(sec.get("limit") or 0)
        shown = shown[:limit] if limit else shown
        sizes = showcase_sizes(sec.get("layout", "mixed"), sec.get("rows", ""), sec.get("repeat", "all"), len(shown))
        rows, at, wide_seen = [], 0, 0
        for size in sizes:
            items = shown[at:at + size]
            at += size
            full = len(items) == size
            leftover = sec.get("leftover", "stretch")
            cols = size if full or leftover != "stretch" else len(items)
            flip = cols == 1 and bool(sec.get("alternate")) and wide_seen % 2 == 1
            wide_seen += cols == 1
            rows.append({"cols": cols, "align": "stretch" if full else leftover, "items": items, "flip": flip})
        return rows

    def menu_projects(self) -> list[dict]:
        """The projects in the header's and footer's menus."""
        return self.all_projects

    def other_projects(self) -> list[dict]:
        """On a project's page: every project but this one, nor another
        listing of the same repository (one listed again after a rename)."""
        if not self.project:
            return list(self.all_projects)
        own = self.project
        return [p for p in self.all_projects
                if p["id"] != own["id"] and not (p["repo_name"] and p["repo_name"] == own["repo_name"])]

    def posts(self, sec: dict) -> list[dict]:
        from . import feeds
        return feeds.cached(sec.get("feed_url", "")).get("posts", [])[:sec.get("count", 3)]

    def blog_link(self, sec: dict) -> str:
        from . import feeds
        return self.link(sec.get("button_url")) or feeds.cached(sec.get("feed_url", "")).get("link", "")

    def project_href(self, p: dict) -> str:
        """Where a project's buttons go; its page in the preview stays in the preview."""
        if self.preview and p["href"] == p["page_url"]:
            return url_for("admin.preview_page", slug=p["slug"])
        return p["href"]

    def page_href(self, p: dict) -> str:
        if self.preview:
            return url_for("admin.preview_page", slug=p["slug"])
        return p["page_url"]

    @staticmethod
    def ink(hex_color: str) -> str:
        return _ink_for(hex_color) if site_schema.HEX_RE.match(hex_color or "") else "#ffffff"

    @staticmethod
    def year(iso: str) -> str:
        return (iso or "")[:4]

    @staticmethod
    def date(iso: str) -> str:
        """2026-12-08T… as Dec 8, 2026."""
        try:
            return datetime.fromisoformat((iso or "").replace("Z", "+00:00")).strftime("%b %-d, %Y")
        except ValueError:
            try:
                from email.utils import parsedate_to_datetime
                return parsedate_to_datetime(iso).strftime("%b %-d, %Y")
            except (TypeError, ValueError):
                return ""

    @staticmethod
    def compact(n: int) -> str:
        return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)

    def pages(self, where: str) -> list[dict]:
        return [p for p in self.doc["pages"] if p["published"] and p.get(where)]

    @property
    def icon_url(self) -> str:
        return self.doc["images"]["icon"] or "/static/site/placeholder-icon.svg"

    @property
    def favicon_url(self) -> str:
        return self.doc["images"]["favicon"] or self.icon_url

    def theme_css(self) -> Markup:
        return Markup(theme_css(self.doc["theme"]))


# ———————————————————————————— The theme as CSS ————————————————————————————

FONT_STACKS = {
    "cantarell": '"Cantarell", system-ui, -apple-system, "Segoe UI", sans-serif',
    "inter": '"Inter", system-ui, -apple-system, "Segoe UI", sans-serif',
    "system": 'system-ui, -apple-system, "Segoe UI", Roboto, "Noto Sans", sans-serif',
    "serif": 'ui-serif, Georgia, "Noto Serif", "Times New Roman", serif',
    "mono": 'ui-monospace, "SFMono-Regular", "JetBrains Mono", "DejaVu Sans Mono", monospace',
}
FONT_FORMATS = {"woff2": "woff2", "woff": "woff", "ttf": "truetype", "otf": "opentype"}

COLOR_VARS = {
    "accent": "--accent", "accent_text": "--accent-ink", "button": "--button",
    "button_text": "--button-ink", "highlight": "--highlight", "highlight_text": "--highlight-ink",
    "hero": "--hero-bg", "hero_text": "--hero-ink", "band": "--band-bg", "band_text": "--band-ink",
    "background": "--bg", "background_alt": "--bg-tint", "hover": "--hover", "chosen": "--chosen", "section_alt": "--tint-strong",
    "surface": "--surface", "text": "--ink", "text_muted": "--ink-soft", "border": "--line", "card_hover": "--card-hover-line",
    "code": "--code-bg", "code_text": "--code-fg", "code_border": "--code-line",
    "code_comment": "--tok-comment", "code_string": "--tok-string", "code_number": "--tok-number",
    "code_property": "--tok-property", "code_keyword": "--tok-keyword",
    "secondary": "--secondary", "secondary_text": "--secondary-ink", "secondary_border": "--secondary-line",
    "badge": "--badge", "badge_text": "--badge-ink",
    "hero_pill": "--hero-pill", "hero_pill_text": "--hero-pill-ink", "hero_pill_border": "--hero-pill-line",
}
# A shadow setting, at rest and under the pointer.
SHADOW_VARS = {"none": ("none", "none"), "soft": ("var(--shadow-sm)", "var(--shadow-md)"),
               "strong": ("var(--shadow-md)", "var(--shadow-lg)")}


def _button_vars(mode: dict) -> str:
    """Secondary buttons, the hero's buttons and its pill: opacities as
    percentages for color-mix(), the shadows, and the hero's buttons either
    as their own settings or following the hero as they always did."""
    def pct(key: str, default: int) -> int:
        v = mode.get(key, default)
        return v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 100 else default

    def shadow(key: str) -> tuple[str, str]:
        if mode.get(key) != "custom":
            return SHADOW_VARS.get(mode.get(key), SHADOW_VARS["soft"])
        base = site_schema.LIGHT

        def one(state: str) -> str:
            k = f"{key}{state}_"
            n = {}
            for p, _, lo, hi in site_schema.SHADOW_PARTS:
                v = mode.get(k + p)
                n[p] = v if isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi else base[k + p]
            ink = mode.get(k + "color")
            ink = ink if isinstance(ink, str) and site_schema.HEX_RE.match(ink) else base[k + "color"]
            return (f"{n['x']}px {n['y']}px {n['blur']}px {n['spread']}px "
                    f"color-mix(in srgb, {ink} {pct(k + 'opacity', base[k + 'opacity'])}%, transparent)")
        return one(""), one("_hover")

    rest, hover = shadow("secondary_shadow")
    out = [f"--secondary-alpha: {pct('secondary_opacity', 100)}%; --secondary-line-alpha: "
           f"{pct('secondary_border_opacity', 100)}%; --secondary-shadow: {rest}; --secondary-shadow-hover: {hover};",
           # The badge icon's box: shaded from lighter at the top, or flat.
           "--badge-fill: " + ("linear-gradient(160deg, color-mix(in srgb, var(--badge) 70%, white), var(--badge));"
                               if mode.get("badge_gradient", True) is not False else "var(--badge);"),
           f"--hero-pill-alpha: {pct('hero_pill_opacity', 16)}%; "
           f"--hero-pill-line-alpha: {pct('hero_pill_border_opacity', 0)}%; "
           f"--hero-pill-line-width: {min(pct('hero_pill_border_width', 1), 8)}px;"]
    if mode.get("hero_buttons_own") is True:
        bg, line = pct("hero_button_opacity", 12), pct("hero_button_border_opacity", 42)
        rest, hover = shadow("hero_button_shadow")
        out.append(
            f"--hero-primary: {mode['hero_primary']}; --hero-primary-ink: {mode['hero_primary_text']}; "
            f"--hero-btn: {mode['hero_button']}; --hero-btn-ink: {mode['hero_button_text']}; "
            f"--hero-btn-line: {mode['hero_button_border']}; "
            f"--hero-btn-alpha: {bg}%; --hero-btn-alpha-hover: {min(100, bg + 10)}%; "
            f"--hero-btn-line-alpha: {line}%; --hero-btn-line-alpha-hover: {min(100, line + 28)}%; "
            f"--hero-btn-shadow: {rest}; --hero-btn-shadow-hover: {hover};")
    else:
        out.append(
            "--hero-primary: var(--button); --hero-primary-ink: var(--button-ink); "
            "--hero-btn: var(--hero-ink); --hero-btn-ink: var(--hero-ink); --hero-btn-line: var(--hero-ink); "
            "--hero-btn-alpha: 12%; --hero-btn-alpha-hover: 22%; --hero-btn-line-alpha: 42%; "
            "--hero-btn-line-alpha-hover: 70%; --hero-btn-shadow: var(--shadow-sm); --hero-btn-shadow-hover: var(--shadow-md);")
    return " ".join(out)


def _font(value: str, faces: list[str]) -> str:
    if value in FONT_STACKS:
        return FONT_STACKS[value]
    if value.startswith("/media/"):
        family = "Site font " + re.sub(r"[^A-Za-z0-9]", "", value.rsplit("/", 1)[-1].split(".")[0])[:12]
        ext = value.rsplit(".", 1)[-1].lower()
        faces.append(
            f'@font-face {{ font-family: "{family}"; font-display: swap; font-weight: 100 900; '
            f'src: url("{value}") format("{FONT_FORMATS.get(ext, "woff2")}"); }}'
        )
        return f'"{family}", {FONT_STACKS["system"]}'
    return FONT_STACKS["system"]


def _ink_for(hex_color: str) -> str:
    """White, unless the color is so light that white falls under 2:1 on it
    (WCAG relative luminance); then a near-black. Icons are large graphics,
    and white glyphs on colored tiles is the look the palette is made for."""
    def channel(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    lum = 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)
    return "#ffffff" if 1.05 / (lum + 0.05) >= 2.0 else "#2a2000"


def theme_css(theme: dict) -> str:
    faces: list[str] = []
    body = _font(theme["font_body"], faces)
    heading = _font(theme["font_heading"], faces) if theme["font_heading"] != theme["font_body"] else "var(--font-body)"

    def colors(mode: dict) -> str:
        return " ".join([f"{COLOR_VARS[k]}: {v};" for k, v in mode.items() if k in COLOR_VARS]
                        + [_button_vars(mode)])

    # Each palette color with the ink that reads on it: dark on light colors
    # (the yellow), white on the rest.
    palette = " ".join(f"--c-{k}: {v}; --c-{k}-ink: {_ink_for(v)};" for k, v in theme["palette"].items())
    # Growing, the content takes 90% of a screen wider than the content
    # width, up to the widest width.
    maxw = (f"max({theme['width']}px, min({max(theme['max_width'], theme['width'])}px, 90vw))"
            if theme.get("wide_screens") == "grow" else f"{theme['width']}px")
    shared = (
        f"--font-body: {body}; --font-heading: {heading}; "
        f"--font-size: {theme['font_size']}px; --heading-weight: {theme['heading_weight']}; "
        f"--radius: {theme['radius']}px; --maxw: {maxw}; {palette}"
    )
    # A color the site hasn't saved yet (one added since) takes its default.
    light = colors({**site_schema.LIGHT, **theme["light"]})
    dark = colors({**site_schema.DARK, **theme["dark"]})
    # data-theme is always set by the head script; the media query covers a
    # visitor with scripts off, who still gets dark when the system is dark.
    # The owner's own CSS comes last, so it can override the theme. It sits
    # inside a <style> element: "</" is written as the CSS escape "<\\/" so
    # it can never close that element early.
    custom = (theme.get("custom_css") or "").replace("</", "<\\/")
    return "\n".join(faces + [
        f":root {{ {shared} {light} }}",
        f':root[data-theme="dark"] {{ {dark} }}',
        f'@media (prefers-color-scheme: dark) {{ :root:not([data-theme]) {{ {dark} }} }}'
        if theme["mode"] == "system" else "",
        custom,
    ])


# ———————————————————————————— Who sees the site ————————————————————————————
# Separate from publishing: Publish puts the draft's changes live; the status
# says whether visitors get the site at all. It is a setting, so a change
# applies at once. The API and the webhooks keep working whatever it is.

STATUSES = ("published", "maintenance", "unpublished", "off")
STATUS_LABELS = {"published": "Live", "maintenance": "Maintenance", "unpublished": "Unpublished", "off": "Off"}

STATUS_PAGE_DEFAULTS = {
    "maintenance": {
        "title": "Back soon",
        "message": "{app_name} is getting some care and will be back shortly.",
        "until": "",
    },
    "unpublished": {
        "title": "Coming soon",
        "message": "{app_name} is getting ready. Check back soon.",
    },
    # No website for now: a short page, or a redirect somewhere else.
    "off": {
        "title": "{app_name}",
        "message": "This site is closed for now.",
        "redirect": "",
    },
}
STATUS_LIMITS = {"title": 80, "message": 600, "redirect": 500}


def status() -> str:
    """The site's status. An install that never set one is unpublished until
    its first publish, published after it, so a new install doesn't show the
    placeholder site to the world."""
    stored = get_setting("site_status")
    if stored in STATUSES:
        return stored
    return "published" if SiteRevision.query.first() else "unpublished"


def status_pages() -> dict:
    stored = get_setting("site_status_pages")
    pages = copy.deepcopy(STATUS_PAGE_DEFAULTS)
    if stored:
        try:
            for name, values in json.loads(stored).items():
                if name in pages and isinstance(values, dict):
                    pages[name].update({k: v for k, v in values.items() if k in pages[name]})
        except ValueError:
            pass
    return pages


def status_json() -> dict:
    return {"status": status(), "pages": status_pages()}


def set_status(new_status: str | None = None, pages: dict | None = None) -> dict:
    """Change the status, the status pages' text, or both.
    Raises site_schema.Invalid with every problem; nothing is saved then."""
    from .models import set_setting
    errors = []
    if new_status is not None and new_status not in STATUSES:
        errors.append({"path": "$.status", "message": "one of: " + ", ".join(STATUSES)})
    current = status_pages()
    for name, values in (pages or {}).items():
        if name not in current or not isinstance(values, dict):
            errors.append({"path": f"$.pages.{name}", "message": "maintenance, unpublished or off"})
            continue
        for key, value in values.items():
            path = f"$.pages.{name}.{key}"
            if key not in current[name]:
                errors.append({"path": path, "message": "not a field here"})
            elif key == "until":
                value = str(value or "").strip()
                if value and not re.match(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:\d{2})$", value):
                    errors.append({"path": path, "message": "a date and time like 2026-10-08T14:00Z, or empty"})
                else:
                    current[name][key] = value
            elif key == "redirect":
                value = str(value or "").strip()
                if value and not re.match(r"^https?://[^\s<>\"]+$", value):
                    errors.append({"path": path, "message": "an address starting with https:// or http://, or empty"})
                elif len(value) > STATUS_LIMITS[key]:
                    errors.append({"path": path, "message": f"at most {STATUS_LIMITS[key]} characters"})
                else:
                    current[name][key] = value
            else:
                value = str(value or "").strip()
                if not value and key == "title":
                    errors.append({"path": path, "message": "a title is needed"})
                elif len(value) > STATUS_LIMITS[key]:
                    errors.append({"path": path, "message": f"at most {STATUS_LIMITS[key]} characters"})
                else:
                    current[name][key] = value
    if errors:
        raise site_schema.Invalid(errors)
    if pages:
        set_setting("site_status_pages", json.dumps(current))
    if new_status is not None:
        set_setting("site_status", new_status)
    return status_json()
