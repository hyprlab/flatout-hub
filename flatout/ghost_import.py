"""Importing a Ghost blog: its authors, tags, posts and pages, from the
Ghost Admin API (a site's address and an Admin API key) or from a Ghost
export file.

It runs as a job (jobs.HANDLERS["ghost_import"]). The key never touches the
database: it waits in memory for its job, as a backup's passphrase does.
Running it again updates what it brought over before (posts are matched by
Ghost's uuid, tags and authors by their address), so a blog can be brought
over early and refreshed just before the switch.

Pictures, audio, video and files on the Ghost site (/content/images,
/content/media, /content/files) are downloaded into Media and every address
pointing at them, in the HTML, in the editor's document, in feature and
social images, is rewritten to the Media copy; Ghost's resized variants
(/size/w600/…) all point at the one original. One too big for Media keeps
its address, and the log says so.

A Ghost page whose address the Hub already uses (a project, a page of the
site) is skipped: the Hub's own takes its place. A post whose address is
taken gets the next free one, and the log says so.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from . import blog, fetch, media
from .jobs import JobError
from .models import Author, Post, Tag, User, db, end_worker_transaction, utcnow

PAGE = 50
API_VERSION = "v5.0"


# ———————————————————————————— Reading Ghost ————————————————————————————

def _token(key: str) -> str:
    """A Ghost Admin API token: a JWT signed with the key's secret, valid for
    five minutes."""
    try:
        kid, secret = key.strip().split(":")
        raw = bytes.fromhex(secret)
    except ValueError:
        raise JobError("That isn't a Ghost Admin API key. It looks like id:secret, from Settings → Integrations.")

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
    now = int(time.time())
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT", "kid": kid}, separators=(",", ":")).encode())
    body = b64(json.dumps({"iat": now, "exp": now + 300, "aud": "/admin/"}, separators=(",", ":")).encode())
    sig = b64(hmac.new(raw, f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def read_api(site: str, key: str, lines: list) -> dict:
    """Everything the import needs, page by page from the Admin API."""
    base = site.rstrip("/") + "/ghost/api/admin"
    out = {}
    for kind, query in (("users", "include=count.posts"), ("tags", ""),
                        ("posts", "formats=lexical,html&include=tags,authors"),
                        ("pages", "formats=lexical,html&include=tags,authors")):
        rows, page = [], 1
        while True:
            url = f"{base}/{kind}/?limit={PAGE}&page={page}" + (f"&{query}" if query else "")
            headers = {"Authorization": f"Ghost {_token(key)}", "Accept-Version": API_VERSION}
            try:
                data = fetch.get(url, headers=headers, accept="application/json", max_bytes=40 * 1024 * 1024).json()
            except fetch.FetchError as err:
                if err.status in (401, 403):
                    raise JobError("Ghost refused the key. Check the site's address and the Admin API key.")
                raise JobError(f"Couldn't read the {kind} from Ghost: {err}")
            rows += data.get(kind, [])
            pagination = data.get("meta", {}).get("pagination", {})
            if not pagination.get("next"):
                break
            page = pagination["next"]
        out[kind] = rows
        lines.append(f"Read {len(rows)} {kind} from {site}.")
    return out


def read_export(path: Path, lines: list) -> tuple[dict, str]:
    """A Ghost export file, in the shape the Admin API answers in, and the
    site's address it names (its pictures are fetched from there)."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as err:
        raise JobError(f"That isn't a Ghost export file: {err}")
    db_ = (raw.get("db") or [raw])[0]
    data = db_.get("data") or {}
    users = {u["id"]: u for u in data.get("users", [])}
    tags = {t["id"]: t for t in data.get("tags", [])}
    by_post_tags: dict[str, list] = {}
    for row in sorted(data.get("posts_tags", []), key=lambda r: r.get("sort_order") or 0):
        if row["tag_id"] in tags:
            by_post_tags.setdefault(row["post_id"], []).append(tags[row["tag_id"]])
    by_post_authors: dict[str, list] = {}
    for row in sorted(data.get("posts_authors", []), key=lambda r: r.get("sort_order") or 0):
        if row["author_id"] in users:
            by_post_authors.setdefault(row["post_id"], []).append(users[row["author_id"]])
    meta = {m["post_id"]: m for m in data.get("posts_meta", [])}
    posts, pages = [], []
    for p in data.get("posts", []):
        item = dict(p, **{k: v for k, v in meta.get(p["id"], {}).items() if k not in ("id", "post_id")})
        item["tags"] = by_post_tags.get(p["id"], [])
        item["authors"] = by_post_authors.get(p["id"], [])
        (pages if p.get("type") == "page" else posts).append(item)
    site = ""
    for s in data.get("settings", []):
        if s.get("key") == "url":
            site = s.get("value") or ""
    lines.append(f"Read {len(posts)} posts, {len(pages)} pages, {len(tags)} tags and {len(users)} authors "
                 "from the export.")
    return {"users": list(users.values()), "tags": list(tags.values()), "posts": posts, "pages": pages}, site


# ———————————————————————————— Pictures ————————————————————————————

class Pictures:
    """The Ghost site's pictures, each downloaded once into Media."""

    def __init__(self, site: str, lines: list):
        self.site = site.rstrip("/")
        self.host = urlparse(self.site).netloc
        self.lines = lines
        self.done: dict[str, str] = {}       # original path -> /media/… (or the full URL when it failed)
        self.failed = 0
        self.left: set[str] = set()          # audio, video and files, left where they are
        origin = re.escape(self.site) + "|" + re.escape(self.site.replace("https://", "http://")) if self.site else ""
        self.pattern = re.compile(
            r"(?:" + (origin + "|" if origin else "") + r"__GHOST_URL__)?(/content/(?:images|media|files)/[^\s\"'<>)\\,]+)")

    def original(self, path: str) -> str:
        """Ghost's resized and converted variants all come from one file."""
        path = re.sub(r"^/content/images/size/w\d+(?:h\d+)?/", "/content/images/", path)
        path = re.sub(r"^/content/images/format/\w+/", "/content/images/", path)
        return path

    def media_for(self, path: str) -> str:
        source = self.original(path)
        if source not in self.done:
            url = self.site + source
            try:
                data = fetch.get(url, max_bytes=media.MAX_ANY).content
                item = media.store(data, source.rsplit("/", 1)[-1], allow_files=source.startswith("/content/files/"))
                self.done[source] = item.url
            except (fetch.FetchError, media.Rejected) as err:
                self.failed += 1
                self.left.add(source)
                self.lines.append(f"Kept the address of {url}: {err}")
                self.done[source] = url
        return self.done[source]

    def rewrite(self, value):
        """Every Ghost picture address in a string, a list or a dict,
        pointed at its copy in Media."""
        if isinstance(value, str):
            if "/content/" not in value:
                return value
            return self.pattern.sub(lambda m: self.media_for(m.group(1)), value)
        if isinstance(value, list):
            return [self.rewrite(v) for v in value]
        if isinstance(value, dict):
            return {k: self.rewrite(v) for k, v in value.items()}
        return value


def _drop_srcset(html: str) -> str:
    """A picture in Media has no resized variants, so a srcset naming the
    same file at every width only gets in the way."""
    return re.sub(r'\s(?:srcset|sizes)="[^"]*/media/[^"]*"|\ssizes="[^"]*"(?=[^>]*src="/media/)', "", html or "")


# ———————————————————————————— Bringing it over ————————————————————————————

def _time(value) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt


def _text(value, limit: int | None = None) -> str:
    s = value if isinstance(value, str) else ""
    return s[:limit] if limit else s


def import_authors(users: list, pics: Pictures, lines: list) -> dict[str, Author]:
    """Ghost's staff, as bylines: one whose email is an account here becomes
    that account's byline."""
    out = {}
    for u in users:
        account = User.query.filter(db.func.lower(User.username) == (u.get("email") or "").lower()).first()
        a = (blog.author_for_user(account) if account else None) or Author.query.filter_by(slug=u.get("slug")).first()
        made = a is None
        if made:
            a = Author(name=u.get("name") or u.get("slug") or "Author", slug=blog.free_author_slug(u.get("slug") or u.get("name") or "author"))
            db.session.add(a)
        a.name = _text(u.get("name"), 191) or a.name
        # Keep Ghost's address, so /author/<slug>/ links go on working, even
        # for an account here whose byline had one of its own.
        slug = u.get("slug")
        if slug and a.slug != slug and Author.query.filter(Author.slug == slug, Author.id != a.id).first() is None:
            a.slug = slug
        for key, limit in (("email", 191), ("bio", 2000), ("website", 2000), ("location", 150), ("facebook", 2000),
                           ("twitter", 2000), ("meta_title", 300), ("meta_description", 500)):
            if u.get(key):
                setattr(a, key, _text(u[key], limit))
        for key in ("profile_image", "cover_image"):
            if u.get(key):
                setattr(a, key, pics.rewrite(u[key]))
        db.session.flush()
        out[u["id"]] = a
        lines.append(f"{'Added' if made else 'Updated'} the author {a.name}.")
    return out


TAG_KEYS = {"description": 500, "accent_color": 7, "meta_title": 300, "meta_description": 500, "og_title": 300,
            "og_description": 500, "twitter_title": 300, "twitter_description": 500, "canonical_url": 2000,
            "codeinjection_head": None, "codeinjection_foot": None}


def import_tags(tags: list, pics: Pictures, lines: list) -> dict[str, Tag]:
    out, made = {}, 0
    for t in tags:
        tag = Tag.query.filter_by(slug=t.get("slug")).first()
        if tag is None:
            tag = Tag(name=_text(t.get("name"), 191) or t.get("slug"), slug=t.get("slug") or blog.free_tag_slug(t.get("name") or "tag"))
            db.session.add(tag)
            made += 1
        tag.name = _text(t.get("name"), 191) or tag.name
        for key, limit in TAG_KEYS.items():
            setattr(tag, key, _text(t.get(key) or "", limit))
        for key in ("feature_image", "og_image", "twitter_image"):
            setattr(tag, key, pics.rewrite(t.get(key) or ""))
        db.session.flush()
        out[t["id"]] = tag
    lines.append(f"Tags: {made} added, {len(tags) - made} updated.")
    return out


POST_KEYS = {"title": 255, "custom_excerpt": 300, "meta_title": 300, "meta_description": 500, "og_title": 300,
             "og_description": 500, "twitter_title": 300, "twitter_description": 500, "canonical_url": 2000,
             "feature_image_alt": 191, "feature_image_caption": None, "codeinjection_head": None,
             "codeinjection_foot": None}


def import_posts(items: list, kind: str, authors: dict, tags: dict, pics: Pictures, lines: list, who: str) -> None:
    taken_elsewhere = blog.taken_slugs() - blog.post_slugs()     # projects, the site's pages, the Hub's routes
    counts = {"added": 0, "updated": 0, "skipped": 0}
    for g in items:
        end_worker_transaction()
        title = g.get("title") or "(Untitled)"
        slug = g.get("slug") or blog.slugify(title)
        p = Post.query.filter_by(uuid=g.get("uuid")).first() if g.get("uuid") else None
        if p is None and kind == "page" and slug in taken_elsewhere:
            lines.append(f"Skipped the page /{slug} ({title}): the Hub has its own there.")
            counts["skipped"] += 1
            continue
        made = p is None
        if made:
            p = blog.new_post(kind, who)
            p.uuid = g.get("uuid") or p.uuid
            if slug in blog.taken_slugs():
                new = blog.free_slug(slug)
                lines.append(f"The {kind} /{slug} ({title}) is at /{new}: /{slug} is in use here.")
                slug = new
            p.slug = slug
            db.session.add(p)
        content = pics.rewrite({"lexical": g.get("lexical") or "", "html": g.get("html") or "",
                                "feature_image": g.get("feature_image") or "", "og_image": g.get("og_image") or "",
                                "twitter_image": g.get("twitter_image") or ""})
        p.lexical = content["lexical"]
        p.html = _drop_srcset(content["html"])
        p.plaintext = blog.text_of(p.html)
        for key in ("feature_image", "og_image", "twitter_image"):
            setattr(p, key, content[key])
        for key, limit in POST_KEYS.items():
            setattr(p, key, _text(g.get(key) or "", limit))
        p.feature_image_caption = pics.rewrite(p.feature_image_caption)
        p.featured = bool(g.get("featured"))
        p.show_title_and_feature_image = g.get("show_title_and_feature_image", True) is not False
        status = g.get("status") or "draft"
        p.status = {"sent": "published"}.get(status, status if status in blog.STATUSES else "draft")
        if g.get("visibility") not in (None, "public"):
            lines.append(f"/{p.slug} was for {g['visibility']} members in Ghost; it is public here.")
        p.published_at = _time(g.get("published_at"))
        p.created_at = _time(g.get("created_at")) or p.created_at
        p.updated_at = _time(g.get("updated_at")) or utcnow()
        p.updated_by = who
        db.session.flush()
        blog._set_order(p, "tags", [tags[t["id"]] for t in g.get("tags", []) if t.get("id") in tags])
        rows = [authors[a["id"]] for a in g.get("authors", []) if a.get("id") in authors]
        if rows:
            blog._set_order(p, "authors", rows)
        blog.save_revision(p, "initial_revision" if made else "explicit_save", who)
        db.session.commit()
        counts["added" if made else "updated"] += 1
    lines.append(f"{kind.title()}s: {counts['added']} added, {counts['updated']} updated, {counts['skipped']} skipped.")


def site_address(site: str) -> str:
    """The Ghost site's address with nothing a path can be smuggled through:
    pictures are fetched as site + "/content/...", so a query or fragment
    in it would turn that path into text the request ignores."""
    site = (site or "").strip()
    if not site:
        return ""
    parts = urlparse(site)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise JobError(f"{site} isn't a web address, so the Ghost site's pictures can't be fetched from it.")
    host = parts.hostname if ":" not in parts.hostname else f"[{parts.hostname}]"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}".rstrip("/")


def run(source: dict, key: str | None, lines: list, who: str = "import") -> None:
    if source.get("kind") == "api":
        site = site_address(source.get("site") or "")
        if not key:
            raise JobError("The Admin API key was lost when the Hub restarted. Start the import again.")
        data = read_api(site, key, lines)
    else:
        path = Path(source.get("path") or "")
        data, site = read_export(path, lines)
        site = site_address(source.get("site") or site)
    pics = Pictures(site, lines)
    authors = import_authors(data.get("users", []), pics, lines)
    tags = import_tags(data.get("tags", []), pics, lines)
    import_posts(data.get("posts", []), "post", authors, tags, pics, lines, who)
    import_posts(data.get("pages", []), "page", authors, tags, pics, lines, who)
    db.session.commit()
    lines.append(f"Pictures and media: {len([u for u in pics.done.values() if u.startswith('/media/')])} copied into Media"
                 + (f", {pics.failed} could not be" if pics.failed else "") + ".")
    if pics.left:
        lines.append(f"{len(pics.left)} links still point at {site}: "
                     + ", ".join(sorted(pics.left)[:10]) + ("…" if len(pics.left) > 10 else ""))
    if source.get("kind") == "file":
        try:
            Path(source["path"]).unlink()
        except OSError:
            pass
