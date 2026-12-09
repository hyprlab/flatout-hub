"""What a project's own site says about it.

A Flatout site answers ``/api/v1/public/app`` with its app card: name,
headline, icon, colors, screenshot, features and releases, straight from
what its owner publishes there. Any other site is read the way a link
preview reads it: its title, description, icon and sharing image from the
page's head. Either way the Hub never needs telling twice.
"""
from __future__ import annotations

import re
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin

from . import fetch

CARD_PATH = "/api/v1/public/app"


def read(site_url: str, etags: dict) -> dict:
    """The site's card: a Flatout site's own, else what its page head says.
    Raises fetch.Unchanged when the answer hasn't changed since last time."""
    base = site_url.rstrip("/")
    try:
        resp = fetch.get(base + CARD_PATH, etags=etags, accept="application/json")
        data = resp.json()
        if isinstance(data, dict) and "flatout" in data and data.get("name"):
            return {"kind": "flatout", **_clean_card(data, base)}
    except fetch.FetchError:
        pass
    except ValueError:      # not JSON: some other app at that path
        pass
    resp = fetch.get(base + "/", etags=etags, accept="text/html")
    return {"kind": "web", **_from_head(resp.text, resp.url or base)}


def _clean_card(data: dict, base: str) -> dict:
    """A Flatout card, trimmed to known keys with the expected types."""
    def text(key, limit=600):
        v = data.get(key)
        return v.strip()[:limit] if isinstance(v, str) else ""

    def link(key):
        v = text(key, 2000)
        return urljoin(base + "/", v) if v else ""

    theme = data.get("theme") if isinstance(data.get("theme"), dict) else {}
    hexes = {}
    for mode in ("light", "dark"):
        colors = theme.get(mode) if isinstance(theme.get(mode), dict) else {}
        hexes[mode] = {k: v for k, v in colors.items()
                       if k in ("hero", "hero_text", "accent", "accent_text", "button", "button_text")
                       and isinstance(v, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", v)}
    rel = data.get("releases") if isinstance(data.get("releases"), dict) else {}
    return {
        "status": text("status", 20), "url": link("url") or base, "name": text("name", 80),
        "tagline": text("tagline", 200), "description": text("description", 600),
        "headline": text("headline", 200), "subtitle": text("subtitle", 800),
        "icon": link("icon"), "screenshot": link("screenshot"), "screenshot_dark": link("screenshot_dark"),
        "social_image": link("social_image"), "theme": hexes,
        "source_url": text("source_url", 500),
        "stable": _release(rel.get("stable")), "beta": _release(rel.get("beta")),
        "recent": [r for r in (_release(x, notes=True) for x in (data.get("recent") or [])[:10]) if r],
        "formats": [f for f in (data.get("formats") or []) if isinstance(f, str)][:10],
        "features": [f for f in (_feature(x, base) for x in (data.get("features") or [])[:12]) if f],
        "updated_at": text("updated_at", 40),
    }


def _release(r, notes: bool = False) -> dict | None:
    if not isinstance(r, dict) or not isinstance(r.get("version"), str):
        return None
    out = {"version": r["version"][:60], "published_at": str(r.get("published_at") or "")[:40],
           "channel": r.get("channel") if r.get("channel") in ("stable", "beta") else "stable"}
    if notes:
        out["notes_md"] = str(r.get("notes_md") or "")[:20000]
    return out


def _feature(f, base: str) -> dict | None:
    if not isinstance(f, dict) or not isinstance(f.get("title"), str):
        return None
    icon = str(f.get("icon") or "")[:2000]
    if icon.startswith("/"):
        icon = urljoin(base + "/", icon)
    return {"title": f["title"][:120], "body_md": str(f.get("body_md") or "")[:1200], "icon": icon,
            "color": str(f.get("color") or "purple")[:20]}


class _Head(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.icons, self.title, self._in_title = {}, [], "", False

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "link" and "icon" in a.get("rel", "").lower() and a.get("href"):
            size = max([int(x) for x in re.findall(r"(\d+)x\d+", a.get("sizes", ""))] or [0])
            apple = "apple-touch-icon" in a["rel"].lower()
            self.icons.append((size or (180 if apple else 16), a["href"]))
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag == "head":
            raise _Done

    def handle_data(self, data):
        if self._in_title:
            self.title += data


class _Done(Exception):
    pass


def _from_head(html: str, page_url: str) -> dict:
    head = _Head()
    try:
        head.feed(html[:400_000])
    except _Done:
        pass
    m = head.meta
    title = unescape(m.get("og:site_name") or m.get("og:title") or head.title).strip()
    icon = max(head.icons)[1] if head.icons and max(head.icons)[0] >= 64 else ""
    color = m.get("theme-color", "")
    return {
        "url": page_url.rstrip("/"), "name": re.split(r"\s*[|:]\s+|\s+[–—-]\s+", title)[0][:80] if title else "",
        "tagline": (m.get("description") or m.get("og:description") or "")[:200],
        "description": (m.get("og:description") or m.get("description") or "")[:600],
        "icon": urljoin(page_url, icon) if icon else "",
        "social_image": urljoin(page_url, m["og:image"]) if m.get("og:image") else "",
        "theme": {"light": {"hero": color}} if re.fullmatch(r"#[0-9a-fA-F]{6}", color) else {},
    }
