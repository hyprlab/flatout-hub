"""The blog: posts and pages written in Ghost's editor (Koenig), modelled on
Ghost so its features and its exports carry over.

A post keeps the editor's document (Lexical JSON) and the HTML the editor
renders it to, both sent by the editor on every save; the HTML is what the
site shows. A post made through the API with HTML only is opened by the
editor from that HTML. Published means published now: a scheduled post
counts as published once its time has come, whether or not the background
pass has flipped its status yet.
"""
from __future__ import annotations

import html as html_lib
import json
import math
import re
import uuid as uuid_lib
from datetime import datetime, timezone

from . import lexical_html, site_schema
from .models import Author, Post, PostRevision, Tag, User, db, utcnow

POST_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,190}$")
STATUSES = ("draft", "published", "scheduled")
TYPES = ("post", "page")
# Ghost keeps one revision per explicit save, and while autosaving one per
# ten minutes.
REVISION_EVERY = 600
REVISIONS_KEPT = 50


# ———————————————————————————— Addresses ————————————————————————————

def slugify(text: str, fallback: str = "untitled") -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:185]
    return s or fallback


def taken_slugs(own_id: int | None = None) -> set[str]:
    """Every address a post can't take: other posts and pages, projects, the
    site's own pages and the Hub's routes."""
    from . import site
    from .models import Project
    taken = {p.slug for p in Post.query.with_entities(Post.id, Post.slug) if p.id != own_id}
    taken |= {p.slug for p in Project.query.with_entities(Project.slug)}
    taken |= {pg["slug"] for name in ("live", "draft") for pg in site.get(name).get("pages", [])}
    return taken | site_schema.RESERVED_SLUGS


def free_slug(wanted: str, own_id: int | None = None) -> str:
    base = slugify(wanted)
    taken = taken_slugs(own_id)
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def slug_problem(slug: str, own_id: int | None) -> str:
    if not POST_SLUG_RE.match(slug or ""):
        return "Use lower-case letters, digits and dashes."
    if slug in site_schema.RESERVED_SLUGS:
        return f"/{slug} is used by the Hub itself."
    if slug in taken_slugs(own_id):
        return f"/{slug} is already in use by a project, a page or another post."
    return ""


def post_slugs() -> set[str]:
    return {p.slug for p in Post.query.with_entities(Post.slug)}


# ———————————————————————————— Reading ————————————————————————————

def is_live(p: Post, now: datetime | None = None) -> bool:
    """Published now, a scheduled post included once its time has come."""
    now = now or utcnow()
    if p.status == "published":
        return True
    return p.status == "scheduled" and p.published_at is not None and p.published_at <= now


def live_query(kind: str = "post"):
    now = utcnow()
    return Post.query.filter(Post.type == kind).filter(
        db.or_(Post.status == "published", db.and_(Post.status == "scheduled", Post.published_at <= now))
    ).order_by(Post.published_at.desc(), Post.id.desc())


def effective_status(p: Post) -> str:
    return "published" if p.status == "scheduled" and is_live(p) else p.status


def text_of(html: str) -> str:
    """The words of some HTML, for excerpts, search and reading time."""
    text = re.sub(r"<(script|style|figcaption)[^>]*>.*?</\1>", " ", html or "", flags=re.S | re.I)
    # A block starts a new line; a link or bold ends without a gap, so
    # "<a>Bluesky</a>, the" reads as written.
    text = re.sub(r"</?(?:p|h[1-6]|li|ul|ol|dl|dt|dd|blockquote|pre|div|figure|section|aside|header|footer|table|tr|td|th"
                  r"|hr|br|img|iframe|video|audio|button|svg)\b[^>]*>", "\n", text, flags=re.I)
    text = html_lib.unescape(re.sub(r"<[^>]+>", "", text))
    lines = [re.sub(r"[ \t ]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def reading_time(html: str) -> int:
    """Minutes, as Ghost works them out: 275 words a minute, and 12 seconds
    for the first image, one less for each after, down to 3."""
    words = len(re.findall(r"\S+", text_of(html)))
    seconds = words / (275 / 60)
    for i in range(len(re.findall(r"<img\b", html or "", flags=re.I))):
        seconds += max(12 - i, 3)
    return max(1, round(seconds / 60))


def excerpt_of(p: Post, length: int = 500) -> str:
    """The custom excerpt, else the start of the text (Ghost's 500 characters)."""
    if p.custom_excerpt:
        return p.custom_excerpt
    text = " ".join((p.plaintext or "").split())
    if len(text) <= length:
        return text
    cut = text[:length].rsplit(" ", 1)[0]
    return cut


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def tag_view(t: Tag, with_counts: bool = False) -> dict:
    out = {k: getattr(t, k) for k in ("id", "name", "slug", "description", "feature_image", "accent_color",
                                      "meta_title", "meta_description", "og_image", "og_title", "og_description",
                                      "twitter_image", "twitter_title", "twitter_description", "canonical_url",
                                      "codeinjection_head", "codeinjection_foot")}
    out["visibility"] = "internal" if t.internal else "public"
    out["url"] = f"/tag/{t.slug}"
    out["created_at"] = iso(t.created_at)
    if with_counts:
        out["count"] = {"posts": sum(1 for p in t.posts if p.type == "post" and is_live(p))}
    return out


def author_view(a: Author) -> dict:
    out = {k: getattr(a, k) for k in ("id", "name", "slug", "email", "profile_image", "cover_image", "bio",
                                      "website", "location", "facebook", "twitter", "meta_title",
                                      "meta_description", "user_id")}
    out["url"] = f"/author/{a.slug}"
    return out


def view(p: Post, full: bool = True) -> dict:
    """A post as the API and the templates see it."""
    tags = list(p.tags)
    authors = list(p.authors)
    out = {
        "id": p.id, "uuid": p.uuid, "type": p.type, "title": p.title, "slug": p.slug,
        "url": f"/{p.slug}", "status": effective_status(p), "featured": p.featured, "visibility": p.visibility,
        "feature_image": p.feature_image, "feature_image_alt": p.feature_image_alt,
        "feature_image_caption": p.feature_image_caption,
        "custom_excerpt": p.custom_excerpt, "excerpt": excerpt_of(p),
        "meta_title": p.meta_title, "meta_description": p.meta_description,
        "og_image": p.og_image, "og_title": p.og_title, "og_description": p.og_description,
        "twitter_image": p.twitter_image, "twitter_title": p.twitter_title,
        "twitter_description": p.twitter_description, "canonical_url": p.canonical_url,
        "codeinjection_head": p.codeinjection_head, "codeinjection_foot": p.codeinjection_foot,
        "show_title_and_feature_image": p.show_title_and_feature_image,
        "published_at": iso(p.published_at), "created_at": iso(p.created_at), "updated_at": iso(p.updated_at),
        "created_by": p.created_by, "updated_by": p.updated_by,
        "reading_time": reading_time(p.html),
        "word_count": len(re.findall(r"\S+", p.plaintext or "")),
        "tags": [tag_view(t) for t in tags], "authors": [author_view(a) for a in authors],
        "primary_tag": tag_view(tags[0]) if tags and not tags[0].internal else None,
        "primary_author": author_view(authors[0]) if authors else None,
    }
    if full:
        out["lexical"] = p.lexical
        out["html"] = p.html
        out["plaintext"] = p.plaintext
    return out


# ———————————————————————————— Writing ————————————————————————————

POST_TEXT_FIELDS = {
    # field: max length (None: no limit)
    "title": 255, "feature_image": 2000, "feature_image_alt": 191, "feature_image_caption": 5000,
    "custom_excerpt": 300, "meta_title": 300, "meta_description": 500, "og_image": 2000, "og_title": 300,
    "og_description": 500, "twitter_image": 2000, "twitter_title": 300, "twitter_description": 500,
    "canonical_url": 2000, "codeinjection_head": None, "codeinjection_foot": None,
}
IMAGE_FIELDS = ("feature_image", "og_image", "twitter_image")


class Invalid(Exception):
    def __init__(self, errors: list[dict]):
        super().__init__("Some fields need another look.")
        self.errors = errors


def _image_ok(value: str) -> bool:
    return not value or value.startswith(("/media/", "/content/", "https://", "http://"))


def new_post(kind: str = "post", who: str = "") -> Post:
    return Post(uuid=str(uuid_lib.uuid4()), type=kind if kind in TYPES else "post", title="", slug="",
                lexical="", html="", plaintext="", status="draft", visibility="public", featured=False,
                show_title_and_feature_image=True, created_by=who, updated_by=who, created_at=utcnow(),
                updated_at=utcnow(), **{k: "" for k in POST_TEXT_FIELDS if k != "title"})


def apply(p: Post, data: dict, who: str, user: User | None = None) -> None:
    """Check a change to a post, then make it; one bad field changes nothing.
    Status changes (publishing, scheduling, unpublishing) go through here too."""
    errors = []

    def err(path, message):
        errors.append({"path": f"$.{path}", "message": message})

    known = set(POST_TEXT_FIELDS) | {"slug", "lexical", "html", "featured", "status", "published_at", "tags",
                                     "authors", "show_title_and_feature_image", "type", "visibility",
                                     "updated_at"}
    for key in set(data) - known:
        err(key, "not a field a post has")
    for key, limit in POST_TEXT_FIELDS.items():
        if key in data:
            value = data[key]
            if value is None:
                value = data[key] = ""
            if not isinstance(value, str):
                err(key, "expected text")
            elif limit and len(value) > limit:
                err(key, f"at most {limit} characters")
            elif key in IMAGE_FIELDS and not _image_ok(value):
                err(key, "an uploaded image or an https:// address")
    if "canonical_url" in data and data["canonical_url"] and not str(data["canonical_url"]).startswith(("https://", "http://", "/")):
        err("canonical_url", "an address starting with https:// or /")
    for key in ("lexical", "html"):
        if key in data and not isinstance(data[key], str):
            err(key, "expected text")
    if data.get("lexical"):
        try:
            if not isinstance(json.loads(data["lexical"]).get("root"), dict):
                raise ValueError
        except (ValueError, AttributeError):
            err("lexical", "not a Lexical document")
    for key in ("featured", "show_title_and_feature_image"):
        if key in data and not isinstance(data[key], bool):
            err(key, "expected true or false")
    if "type" in data and data["type"] not in TYPES:
        err("type", "post or page")
    if "visibility" in data and data["visibility"] != "public":
        err("visibility", "only public, for now")
    slug = p.slug
    if "slug" in data:
        slug = slugify(str(data["slug"] or ""), "")
        problem = slug_problem(slug, p.id)
        if problem:
            err("slug", problem)
    status = data.get("status", p.status)
    if status not in STATUSES:
        err("status", "draft, published or scheduled")
    published_at = p.published_at
    if "published_at" in data:
        published_at = _parse_time(data["published_at"])
        if data["published_at"] and published_at is None:
            err("published_at", "an ISO 8601 date and time")
    if status == "scheduled" and (published_at is None or published_at <= utcnow()):
        err("published_at", "a time in the future, to schedule")
    tag_rows = None
    if "tags" in data:
        tag_rows = _tags_from(data["tags"], errors)
    author_rows = None
    if "authors" in data:
        author_rows = _authors_from(data["authors"], errors)
    # Unchanged since the editor loaded it? A save made from an older copy
    # would lose what another tab saved meanwhile.
    if data.get("updated_at") and p.id and iso(p.updated_at) != data["updated_at"]:
        errors.append({"path": "$.updated_at", "message": "changed elsewhere since this copy was opened",
                       "code": "conflict"})
    if errors:
        raise Invalid(errors)

    was = p.status
    for key in POST_TEXT_FIELDS:
        if key in data:
            keep_as_is = key.startswith("codeinjection") or key == "feature_image_caption"
            setattr(p, key, data[key] if keep_as_is else data[key].strip())
    for key in ("featured", "show_title_and_feature_image", "type", "visibility"):
        if key in data:
            setattr(p, key, data[key])
    # The HTML is rendered here from the editor's document, by a port of
    # Ghost's own renderer, as Ghost does: what the browser could export
    # misses the text inside cards (a callout's, a caption). HTML sent alone
    # (the API, an import) is kept as it is.
    if "lexical" in data:
        p.lexical = data["lexical"] or ""
    if data.get("lexical"):
        p.html = lexical_html.render(p.lexical)
    elif "html" in data:
        p.html = data["html"] or ""
    if "lexical" in data or "html" in data:
        p.plaintext = text_of(p.html)
    if not p.slug or "slug" in data:
        p.slug = slug or free_slug(p.title or "untitled", p.id)
    elif p.status == "draft" and not p.published_at and slug.startswith("untitled") and p.title:
        p.slug = free_slug(p.title, p.id)      # a draft started untitled takes its title's address
    # Publishing takes the moment it goes out, unless a date was given (a
    # backdated post); a draft keeps any date set for it.
    if status == "published" and was != "published" and "published_at" not in data:
        published_at = utcnow()
    elif status == "published" and published_at is None:
        published_at = utcnow()
    p.status, p.published_at = status, published_at
    if tag_rows is not None:
        _set_order(p, "tags", tag_rows)
    if author_rows is not None:
        _set_order(p, "authors", author_rows)
    if not p.authors:
        me = author_for_user(user)
        if me:
            _set_order(p, "authors", [me])
    p.updated_at, p.updated_by = utcnow(), who


def _parse_time(value) -> datetime | None:
    """An ISO 8601 time as naive UTC; one without a zone is taken as UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _tags_from(items, errors) -> list[Tag]:
    """Tags by id, slug or name; a new name makes a new tag, as Ghost's tag
    field does."""
    if not isinstance(items, list):
        errors.append({"path": "$.tags", "message": "expected a list"})
        return []
    out = []
    for i, item in enumerate(items):
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, dict):
            errors.append({"path": f"$.tags[{i}]", "message": "expected a tag"})
            continue
        tag = None
        if item.get("id"):
            tag = db.session.get(Tag, item["id"])
        if tag is None and item.get("slug"):
            tag = Tag.query.filter_by(slug=item["slug"]).first()
        name = str(item.get("name") or "").strip()
        if tag is None and name:
            tag = Tag.query.filter(db.func.lower(Tag.name) == name.lower()).first()
            if tag is None:
                tag = Tag(name=name[:191], slug=free_tag_slug(name))
                db.session.add(tag)
        if tag is None:
            errors.append({"path": f"$.tags[{i}]", "message": "no such tag"})
        elif tag not in out:
            out.append(tag)
    return out


def free_tag_slug(name: str, own_id: int | None = None) -> str:
    base = slugify(name.lstrip("#"), "tag")
    if name.startswith("#"):
        base = "hash-" + base
    taken = {t.slug for t in Tag.query.with_entities(Tag.id, Tag.slug) if t.id != own_id}
    taken |= {t.slug for t in db.session.new if isinstance(t, Tag)}
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def _authors_from(items, errors) -> list[Author]:
    if not isinstance(items, list):
        errors.append({"path": "$.authors", "message": "expected a list"})
        return []
    out = []
    for i, item in enumerate(items):
        if isinstance(item, (int, str)):
            item = {"id": item} if isinstance(item, int) else {"slug": item}
        a = None
        if isinstance(item, dict):
            if item.get("id"):
                a = db.session.get(Author, item["id"])
            if a is None and item.get("slug"):
                a = Author.query.filter_by(slug=item["slug"]).first()
        if a is None:
            errors.append({"path": f"$.authors[{i}]", "message": "no such author"})
        elif a not in out:
            out.append(a)
    if not out and not errors:
        errors.append({"path": "$.authors", "message": "a post needs at least one author"})
    return out


def _set_order(p: Post, rel: str, rows: list) -> None:
    """Replace a post's tags or authors, keeping the order given (the first
    tag is the primary one, the first author the primary author)."""
    from .models import post_authors, post_tags
    table, col = (post_tags, "tag_id") if rel == "tags" else (post_authors, "author_id")
    setattr(p, rel, [])
    db.session.flush()
    if p.id is None:
        db.session.add(p)
        db.session.flush()
    for i, row in enumerate(rows):
        if row.id is None:
            db.session.flush()
        db.session.execute(table.insert().values(post_id=p.id, **{col: row.id}, sort_order=i))
    db.session.expire(p, [rel])


def author_for_user(user: User | None) -> Author | None:
    """The author profile of an account, made the first time it writes."""
    if user is None:
        return None
    a = Author.query.filter_by(user_id=user.id).first()
    if a is None:
        name = user.name or user.username.split("@")[0]
        a = Author(user_id=user.id, name=name, slug=free_author_slug(name), email=user.username)
        db.session.add(a)
        db.session.flush()
    return a


def free_author_slug(name: str, own_id: int | None = None) -> str:
    base = slugify(name, "author")
    taken = {a.slug for a in Author.query.with_entities(Author.id, Author.slug) if a.id != own_id}
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


# ———————————————————————————— History ————————————————————————————

def save_revision(p: Post, reason: str, who: str, force: bool = False) -> PostRevision | None:
    """Keep the post's state for its history: always for a save someone
    asked for, and for autosaves at most every ten minutes."""
    last = PostRevision.query.filter_by(post_id=p.id).order_by(PostRevision.id.desc()).first()
    if last and last.lexical == p.lexical and last.title == p.title and last.feature_image == p.feature_image \
            and reason in ("background_save", "explicit_save"):
        return None
    if reason == "background_save" and last and not force and \
            (utcnow() - last.created_at).total_seconds() < REVISION_EVERY:
        return None
    rev = PostRevision(post_id=p.id, lexical=p.lexical, title=p.title, feature_image=p.feature_image,
                       feature_image_alt=p.feature_image_alt, feature_image_caption=p.feature_image_caption,
                       post_status=p.status, reason=reason if last or reason != "background_save"
                       else "initial_revision", created_by=who)
    db.session.add(rev)
    db.session.flush()
    old = PostRevision.query.filter_by(post_id=p.id).order_by(PostRevision.id.desc()).offset(REVISIONS_KEPT).all()
    for o in old:
        db.session.delete(o)
    return rev


def revision_view(r: PostRevision) -> dict:
    return {"id": r.id, "post_id": r.post_id, "title": r.title, "lexical": r.lexical,
            "feature_image": r.feature_image, "feature_image_alt": r.feature_image_alt,
            "feature_image_caption": r.feature_image_caption, "post_status": r.post_status,
            "reason": r.reason, "created_by": r.created_by, "created_at": iso(r.created_at)}


def publish_due() -> int:
    """Flip scheduled posts whose time has come to published (the background
    pass); they show as published from their time on regardless."""
    due = Post.query.filter(Post.status == "scheduled", Post.published_at <= utcnow()).all()
    for p in due:
        p.status = "published"
    return len(due)
