"""Blog posts for the homepage's Blog section.

Each Blog section names a feed (RSS 2.0 or Atom: a Ghost blog serves one at
/rss/). Every sync reads the feeds the live and draft sites use and keeps the
newest posts in a setting, so the homepage never waits on the blog.
"""
from __future__ import annotations

import hashlib
import json
import re
from html import unescape
from xml.etree import ElementTree

from . import fetch
from .models import end_worker_transaction, get_setting, set_setting

POSTS_KEPT = 12
ATOM = "{http://www.w3.org/2005/Atom}"
MEDIA = "{http://search.yahoo.com/mrss/}"


def _key(url: str) -> str:
    return "feed:" + hashlib.sha1(url.encode()).hexdigest()[:16]


def cached(url: str) -> dict:
    """The feed as last read: {"title", "link", "posts": [...], "fetched_at"}."""
    if not url:
        return {}
    try:
        return json.loads(get_setting(_key(url)) or "{}")
    except ValueError:
        return {}


def feed_urls() -> set[str]:
    from . import site
    urls = set()
    for name in ("live", "draft"):
        for sec in site.get(name).get("sections", []):
            if sec.get("type") == "blog" and sec.get("feed_url", "").startswith(("https://", "http://")):
                urls.add(sec["feed_url"])
    return urls


def refresh(lines: list) -> None:
    for url in sorted(feed_urls()):
        end_worker_transaction()
        try:
            data = parse(fetch.get(url, accept="application/rss+xml, application/atom+xml, text/xml").content)
        except (fetch.FetchError, ElementTree.ParseError) as err:
            lines.append(f"Blog feed {url}: {err}")
            continue
        from .models import utcnow
        data["fetched_at"] = utcnow().isoformat() + "Z"
        set_setting(_key(url), json.dumps(data))
        lines.append(f"Blog feed: {len(data['posts'])} posts.")


def _text(el, tag: str) -> str:
    found = el.find(tag)
    return (found.text or "").strip() if found is not None and found.text else ""


def _plain(html: str, limit: int = 240) -> str:
    text = unescape(re.sub(r"<[^>]+>", " ", html or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def _image(item, html: str) -> str:
    for tag in (f"{MEDIA}content", f"{MEDIA}thumbnail"):
        el = item.find(tag)
        if el is not None and el.get("url", "").startswith("https://"):
            return el.get("url")
    enc = item.find("enclosure")
    if enc is not None and enc.get("type", "").startswith("image/"):
        return enc.get("url", "")
    m = re.search(r'<img[^>]+src="(https://[^"]+)"', html or "")
    return m.group(1) if m else ""


def parse(xml: bytes) -> dict:
    root = ElementTree.fromstring(xml)
    if root.tag == f"{ATOM}feed":
        return _atom(root)
    channel = root.find("channel")
    if channel is None:
        raise ElementTree.ParseError("not an RSS or Atom feed")
    posts = []
    for item in channel.findall("item")[:POSTS_KEPT]:
        body = _text(item, "{http://purl.org/rss/1.0/modules/content/}encoded") or _text(item, "description")
        posts.append({"title": _plain(_text(item, "title"), 200), "url": _text(item, "link"),
                      "date": _text(item, "pubDate"), "summary": _plain(_text(item, "description")),
                      "image": _image(item, body)})
    return {"title": _text(channel, "title"), "link": _text(channel, "link"), "posts": posts}


def _atom(root) -> dict:
    def link(el):
        found = el.find(f"{ATOM}link[@rel='alternate']")
        if found is None:
            found = el.find(f"{ATOM}link")
        return found.get("href", "") if found is not None else ""
    posts = []
    for entry in root.findall(f"{ATOM}entry")[:POSTS_KEPT]:
        body = _text(entry, f"{ATOM}content") or _text(entry, f"{ATOM}summary")
        posts.append({"title": _plain(_text(entry, f"{ATOM}title"), 200), "url": link(entry),
                      "date": _text(entry, f"{ATOM}published") or _text(entry, f"{ATOM}updated"),
                      "summary": _plain(_text(entry, f"{ATOM}summary") or body), "image": _image(entry, body)})
    return {"title": _text(root, f"{ATOM}title"), "link": link(root), "posts": posts}
