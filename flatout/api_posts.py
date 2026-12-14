"""The API's blog endpoints, on the same blueprint as api.py: posts and
pages, their revisions, tags, authors and the editor's snippets.

A save names what it is (``?save=autosave`` for the editor's background
saves, anything else an explicit one), which decides whether it is kept in
the post's history. A save carries the ``updated_at`` it was made from; one
made from an older copy than the server has is refused (409), so two tabs
can't overwrite each other's work unseen.
"""
from __future__ import annotations

import json
import re

from flask import g, jsonify, request

from . import blog, lexical_html
from .api import ApiError, _missing, body, bp, needs
from .models import Author, Post, PostRevision, Snippet, Tag, db, utcnow

PAGE_SIZE = 50


def _post(post_id: int) -> Post:
    p = db.session.get(Post, post_id)
    if p is None:
        _missing("post")
    return p


def _apply(p: Post, data: dict) -> None:
    try:
        blog.apply(p, data, g.actor, getattr(g, "api_user", None))
    except blog.Invalid as err:
        db.session.rollback()
        if any(e.get("code") == "conflict" for e in err.errors):
            raise ApiError(409, "This post was saved somewhere else after you opened it. Reload it to carry on.",
                           err.errors)
        raise ApiError(422, "Some fields need another look.", err.errors)


# ———————————————————————————— Posts and pages ————————————————————————————

@bp.route("/posts")
@needs("read")
def posts_list():
    """?type=post|page, ?status=draft|published|scheduled|featured,
    ?tag=<slug>, ?author=<slug>, ?q=<words in the title>,
    ?order=newest|oldest|updated, ?page=N (50 a page)."""
    q = Post.query.filter(Post.type == (request.args.get("type") or "post"))
    status = request.args.get("status") or ""
    now = utcnow()
    if status == "published":
        q = q.filter(db.or_(Post.status == "published",
                            db.and_(Post.status == "scheduled", Post.published_at <= now)))
    elif status == "scheduled":
        q = q.filter(Post.status == "scheduled", Post.published_at > now)
    elif status == "draft":
        q = q.filter(Post.status == "draft")
    elif status == "featured":
        q = q.filter(Post.featured.is_(True))
    if request.args.get("tag"):
        q = q.filter(Post.tags.any(Tag.slug == request.args["tag"]))
    if request.args.get("author"):
        q = q.filter(Post.authors.any(Author.slug == request.args["author"]))
    if request.args.get("q"):
        q = q.filter(Post.title.ilike(f"%{request.args['q']}%"))
    order = request.args.get("order") or "newest"
    if order == "oldest":
        q = q.order_by(db.func.coalesce(Post.published_at, Post.created_at).asc(), Post.id)
    elif order == "updated":
        q = q.order_by(Post.updated_at.desc(), Post.id.desc())
    else:
        # Ghost's list: scheduled first, then drafts, then the rest, newest first.
        q = q.order_by(db.case((Post.status == "scheduled", 0), (Post.status == "draft", 1), else_=2),
                       db.func.coalesce(Post.published_at, Post.updated_at).desc(), Post.id.desc())
    page = max(1, request.args.get("page", 1, type=int))
    total = q.count()
    rows = q.offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    return jsonify(posts=[blog.view(p, full=False) for p in rows],
                   meta={"page": page, "pages": max(1, -(-total // PAGE_SIZE)), "total": total})


@bp.route("/posts", methods=["POST"])
@needs("posts")
def posts_create():
    """A new post or page (``"type": "page"``), a draft unless said otherwise.
    ``html`` alone is fine: the editor opens it from the HTML."""
    data = body()
    p = blog.new_post(data.get("type") or "post", g.actor)
    db.session.add(p)
    _apply(p, {k: v for k, v in data.items() if k != "updated_at"})
    db.session.flush()
    blog.save_revision(p, "initial_revision", g.actor)
    db.session.commit()
    return jsonify(post=blog.view(p)), 201


@bp.route("/posts/<int:post_id>")
@needs("read")
def posts_get(post_id):
    return jsonify(post=blog.view(_post(post_id)))


@bp.route("/posts/<int:post_id>", methods=["PATCH", "PUT"])
@needs("posts")
def posts_update(post_id):
    """Any of the post's fields. ``?save=autosave`` marks the editor's
    background saves. Publishing is a change of status: ``published``
    (with ``published_at`` to backdate), ``scheduled`` with a future
    ``published_at``, or back to ``draft``."""
    p = _post(post_id)
    data = body()
    was = blog.effective_status(p)
    _apply(p, data)
    db.session.flush()
    now = blog.effective_status(p)
    if was != now and now == "published":
        reason = "published"
    elif was == "published" and now != "published":
        reason = "unpublished"
    else:
        reason = "background_save" if request.args.get("save") == "autosave" else "explicit_save"
    blog.save_revision(p, reason, g.actor)
    db.session.commit()
    return jsonify(post=blog.view(p))


@bp.route("/posts/<int:post_id>", methods=["DELETE"])
@needs("posts")
def posts_delete(post_id):
    p = _post(post_id)
    db.session.delete(p)
    db.session.commit()
    return jsonify(deleted=post_id)


@bp.route("/posts/<int:post_id>/copy", methods=["POST"])
@needs("posts")
def posts_copy(post_id):
    """A draft copy, "(Copy)" after its title, as Ghost's Duplicate makes."""
    src = _post(post_id)
    p = blog.new_post(src.type, g.actor)
    for key in list(blog.POST_TEXT_FIELDS) + ["lexical", "html", "plaintext", "featured",
                                               "show_title_and_feature_image", "visibility"]:
        setattr(p, key, getattr(src, key))
    p.title = (src.title + " (Copy)")[:255]
    p.slug = blog.free_slug(p.title)
    db.session.add(p)
    db.session.flush()
    blog._set_order(p, "tags", list(src.tags))
    blog._set_order(p, "authors", list(src.authors))
    blog.save_revision(p, "initial_revision", g.actor)
    db.session.commit()
    return jsonify(post=blog.view(p)), 201


@bp.route("/posts/<int:post_id>/revisions")
@needs("read")
def posts_revisions(post_id):
    _post(post_id)
    rows = PostRevision.query.filter_by(post_id=post_id).order_by(PostRevision.id.desc()).all()
    return jsonify(revisions=[blog.revision_view(r) for r in rows])


@bp.route("/posts/<int:post_id>/revisions/<int:rev_id>/restore", methods=["POST"])
@needs("posts")
def posts_restore(post_id, rev_id):
    """Put an earlier version back: its title, content and feature image,
    with its HTML rendered again from the restored content."""
    p = _post(post_id)
    rev = PostRevision.query.filter_by(id=rev_id, post_id=post_id).first() or _missing("revision")
    data = body()
    p.title, p.lexical = rev.title, rev.lexical
    p.feature_image, p.feature_image_alt = rev.feature_image, rev.feature_image_alt
    p.feature_image_caption = rev.feature_image_caption
    if rev.lexical:
        p.html = lexical_html.render(rev.lexical)
    elif isinstance(data.get("html"), str):
        p.html = data["html"]
    p.plaintext = blog.text_of(p.html)
    p.updated_at, p.updated_by = utcnow(), g.actor
    blog.save_revision(p, "restored", g.actor)
    db.session.commit()
    return jsonify(post=blog.view(p))


@bp.route("/posts/links")
@needs("read")
def posts_links():
    """What the editor's link search lists (Koenig's searchLinks): posts,
    pages and tags whose names match ?q, or the latest posts."""
    term = (request.args.get("q") or "").strip()
    live = blog.live_query("post")
    if not term:
        items = [_link_item(p, "Latest posts") for p in live.limit(5)]
        return jsonify(groups=[{"label": "Latest posts", "key": "latest-posts", "items": items}] if items else [])
    groups = []
    posts = live.filter(Post.title.ilike(f"%{term}%")).limit(8).all()
    pages = blog.live_query("page").filter(Post.title.ilike(f"%{term}%")).limit(5).all()
    tags = Tag.query.filter(Tag.name.ilike(f"%{term}%"), ~Tag.name.startswith("#")).limit(5).all()
    if posts:
        groups.append({"label": "Posts", "key": "posts", "items": [_link_item(p, "Posts") for p in posts]})
    if pages:
        groups.append({"label": "Pages", "key": "pages", "items": [_link_item(p, "Pages") for p in pages]})
    if tags:
        groups.append({"label": "Tags", "key": "tags", "items": [
            {"id": f"tag-{t.id}", "groupName": "Tags", "title": t.name, "url": f"/tag/{t.slug}"} for t in tags]})
    return jsonify(groups=groups)


def _link_item(p: Post, group: str) -> dict:
    return {"id": str(p.id), "groupName": group, "title": p.title or "(Untitled)", "url": f"/{p.slug}",
            "metaText": p.published_at.strftime("%-d %b %Y") if p.published_at else ""}


# ———————————————————————————— Tags ————————————————————————————

TAG_FIELDS = {"name": 191, "description": 500, "feature_image": 2000, "accent_color": 7, "meta_title": 300,
              "meta_description": 500, "og_image": 2000, "og_title": 300, "og_description": 500,
              "twitter_image": 2000, "twitter_title": 300, "twitter_description": 500, "canonical_url": 2000,
              "codeinjection_head": None, "codeinjection_foot": None}


@bp.route("/tags")
@needs("read")
def tags_list():
    rows = Tag.query.order_by(db.func.lower(Tag.name)).all()
    return jsonify(tags=[blog.tag_view(t, with_counts=True) for t in rows])


def _tag_apply(t: Tag, data: dict) -> None:
    errors = []
    for key in set(data) - set(TAG_FIELDS) - {"slug"}:
        errors.append({"path": f"$.{key}", "message": "not a field a tag has"})
    for key, limit in TAG_FIELDS.items():
        if key in data:
            v = data[key] if data[key] is not None else ""
            if not isinstance(v, str) or (limit and len(v) > limit):
                errors.append({"path": f"$.{key}", "message": f"text, at most {limit} characters" if limit
                               else "expected text"})
    if "name" in data and not str(data.get("name") or "").strip():
        errors.append({"path": "$.name", "message": "a tag needs a name"})
    if data.get("accent_color") and not re.match(r"^#[0-9a-fA-F]{6}$", data["accent_color"]):
        errors.append({"path": "$.accent_color", "message": "a color like #1a2b3c"})
    slug = t.slug
    if "slug" in data:
        slug = blog.slugify(str(data["slug"] or ""), "")
        if not slug:
            errors.append({"path": "$.slug", "message": "Use lower-case letters, digits and dashes."})
        elif Tag.query.filter(Tag.slug == slug, Tag.id != t.id).first():
            errors.append({"path": "$.slug", "message": f"Another tag uses {slug}."})
    if errors:
        raise ApiError(422, "Some fields need another look.", errors)
    for key in TAG_FIELDS:
        if key in data:
            setattr(t, key, (data[key] or "").strip() if not key.startswith("codeinjection") else data[key] or "")
    t.slug = slug or blog.free_tag_slug(t.name, t.id)


@bp.route("/tags", methods=["POST"])
@needs("posts")
def tags_create():
    data = body()
    t = Tag(name="", slug="")
    _tag_apply(t, data)
    if Tag.query.filter(db.func.lower(Tag.name) == t.name.lower()).first():
        raise ApiError(409, f"There's already a tag called {t.name}.")
    db.session.add(t)
    db.session.commit()
    return jsonify(tag=blog.tag_view(t, with_counts=True)), 201


@bp.route("/tags/<int:tag_id>", methods=["PATCH", "PUT"])
@needs("posts")
def tags_update(tag_id):
    t = db.session.get(Tag, tag_id) or _missing("tag")
    _tag_apply(t, body())
    db.session.commit()
    return jsonify(tag=blog.tag_view(t, with_counts=True))


@bp.route("/tags/<int:tag_id>", methods=["DELETE"])
@needs("posts")
def tags_delete(tag_id):
    t = db.session.get(Tag, tag_id) or _missing("tag")
    db.session.delete(t)
    db.session.commit()
    return jsonify(deleted=tag_id)


# ———————————————————————————— Authors ————————————————————————————

AUTHOR_FIELDS = {"name": 191, "email": 191, "profile_image": 2000, "cover_image": 2000, "bio": 2000,
                 "website": 2000, "location": 150, "facebook": 2000, "twitter": 2000, "meta_title": 300,
                 "meta_description": 500}


@bp.route("/authors")
@needs("read")
def authors_list():
    if getattr(g, "api_user", None) is not None:
        blog.author_for_user(g.api_user)       # every account that can write has a byline
        db.session.commit()
    rows = Author.query.order_by(db.func.lower(Author.name)).all()
    return jsonify(authors=[blog.author_view(a) for a in rows])


def _author_apply(a: Author, data: dict) -> None:
    errors = []
    for key in set(data) - set(AUTHOR_FIELDS) - {"slug"}:
        errors.append({"path": f"$.{key}", "message": "not a field an author has"})
    for key, limit in AUTHOR_FIELDS.items():
        if key in data and (not isinstance(data[key] or "", str) or len(data[key] or "") > limit):
            errors.append({"path": f"$.{key}", "message": f"text, at most {limit} characters"})
    if "name" in data and not str(data.get("name") or "").strip():
        errors.append({"path": "$.name", "message": "an author needs a name"})
    slug = a.slug
    if "slug" in data:
        slug = blog.slugify(str(data["slug"] or ""), "")
        if not slug:
            errors.append({"path": "$.slug", "message": "Use lower-case letters, digits and dashes."})
        elif Author.query.filter(Author.slug == slug, Author.id != a.id).first():
            errors.append({"path": "$.slug", "message": f"Another author uses {slug}."})
    if errors:
        raise ApiError(422, "Some fields need another look.", errors)
    for key in AUTHOR_FIELDS:
        if key in data:
            setattr(a, key, (data[key] or "").strip())
    a.slug = slug or blog.free_author_slug(a.name, a.id)


@bp.route("/authors", methods=["POST"])
@needs("posts")
def authors_create():
    """A byline that needn't be an account here, such as a guest writer or
    an author brought over from Ghost."""
    a = Author(name="", slug="")
    _author_apply(a, body())
    db.session.add(a)
    db.session.commit()
    return jsonify(author=blog.author_view(a)), 201


@bp.route("/authors/<int:author_id>", methods=["PATCH", "PUT"])
@needs("posts")
def authors_update(author_id):
    a = db.session.get(Author, author_id) or _missing("author")
    _author_apply(a, body())
    db.session.commit()
    return jsonify(author=blog.author_view(a))


@bp.route("/authors/<int:author_id>", methods=["DELETE"])
@needs("posts")
def authors_delete(author_id):
    a = db.session.get(Author, author_id) or _missing("author")
    if any(len(p.authors) == 1 for p in a.posts):
        raise ApiError(409, f"{a.name} is the only author of some posts. Give them another author first.")
    db.session.delete(a)
    db.session.commit()
    return jsonify(deleted=author_id)


# ———————————————————————————— Snippets ————————————————————————————

def _snippet_view(s: Snippet) -> dict:
    return {"id": s.id, "name": s.name, "value": s.lexical, "created_at": blog.iso(s.created_at),
            "updated_at": blog.iso(s.updated_at)}


@bp.route("/snippets")
@needs("read")
def snippets_list():
    return jsonify(snippets=[_snippet_view(s) for s in Snippet.query.order_by(db.func.lower(Snippet.name))])


@bp.route("/snippets", methods=["POST"])
@needs("posts")
def snippets_save():
    """{"name", "value"}: the editor's snippet, as Lexical JSON. Saving one
    under a name already used replaces it, as the editor's own menu does."""
    data = body()
    name = str(data.get("name") or "").strip()[:191]
    value = data.get("value")
    if not name or not isinstance(value, str):
        raise ApiError(422, "A snippet needs a name and its content.")
    try:
        json.loads(value)
    except ValueError:
        raise ApiError(422, "The snippet's content isn't the editor's JSON.")
    s = Snippet.query.filter_by(name=name).first()
    if s is None:
        s = Snippet(name=name, lexical=value)
        db.session.add(s)
    else:
        s.lexical, s.updated_at = value, utcnow()
    db.session.commit()
    return jsonify(snippet=_snippet_view(s)), 201


@bp.route("/snippets/<int:snippet_id>", methods=["DELETE"])
@needs("posts")
def snippets_delete(snippet_id):
    s = db.session.get(Snippet, snippet_id) or _missing("snippet")
    db.session.delete(s)
    db.session.commit()
    return jsonify(deleted=snippet_id)


# ———————————————————————————— Embeds and bookmarks ————————————————————————————
# The editor's embed card asks for a link's oEmbed (a video, a post, a song)
# and its bookmark card for the link's preview: title, description, icon,
# image, author and publisher. Both are fetched here, server-side, as Ghost
# does: the browser can't read other sites.

from html import unescape as _unescape  # noqa: E402
from html.parser import HTMLParser  # noqa: E402
from urllib.parse import quote, urljoin, urlparse  # noqa: E402

from . import fetch  # noqa: E402

OEMBED_PROVIDERS = [
    (r"^(www\.|m\.)?youtube\.com$|^youtu\.be$", "https://www.youtube.com/oembed?format=json&url="),
    (r"^(www\.)?vimeo\.com$", "https://vimeo.com/api/oembed.json?url="),
    (r"^(www\.|mobile\.)?(twitter|x)\.com$", "https://publish.twitter.com/oembed?url="),
    (r"^open\.spotify\.com$", "https://open.spotify.com/oembed?url="),
    (r"^(www\.)?soundcloud\.com$", "https://soundcloud.com/oembed?format=json&url="),
    (r"^codepen\.io$", "https://codepen.io/api/oembed?format=json&url="),
    (r"^(www\.)?tiktok\.com$", "https://www.tiktok.com/oembed?url="),
    (r"^(www\.)?reddit\.com$", "https://www.reddit.com/oembed?url="),
    (r"^bsky\.app$", "https://embed.bsky.app/oembed?url="),
]


class _PageHead(HTMLParser):
    """The bits of a page's head a bookmark and an embed need."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.icons, self.title, self.oembed, self._in_title = {}, [], "", "", False

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "link":
            rel = a.get("rel", "").lower()
            if "icon" in rel and a.get("href"):
                size = max([int(x) for x in re.findall(r"(\d+)x\d+", a.get("sizes", ""))] or [0])
                self.icons.append((size or (180 if "apple" in rel else 32), a["href"]))
            elif "alternate" in rel and a.get("type", "").lower() == "application/json+oembed" and a.get("href"):
                self.oembed = self.oembed or a["href"]
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in ("head", "body"):
            raise StopIteration

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _page_head(url: str) -> tuple[_PageHead, str]:
    resp = fetch.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; FlatoutHub; +https://github.com/hyprlab/flatout-hub)"})
    head = _PageHead()
    try:
        head.feed(resp.text[:500_000])
    except StopIteration:
        pass
    return head, resp.url or url


def _oembed(url: str) -> dict | None:
    host = (urlparse(url).hostname or "").lower()
    endpoint = next((ep for pattern, ep in OEMBED_PROVIDERS if re.search(pattern, host)), "")
    if endpoint:
        endpoint += quote(url, safe="")
    else:
        head, final = _page_head(url)
        endpoint = urljoin(final, head.oembed) if head.oembed else ""
    if not endpoint:
        return None
    data = fetch.get(endpoint, accept="application/json").json()
    return data if isinstance(data, dict) and data.get("html") else None


def _bookmark(url: str) -> dict:
    head, final = _page_head(url)
    m = head.meta
    icon = max(head.icons)[1] if head.icons else "/favicon.ico"
    image = m.get("og:image") or m.get("twitter:image") or ""
    return {"version": "1.0", "type": "bookmark", "url": final, "metadata": {
        "url": final,
        "title": _unescape(m.get("og:title") or m.get("twitter:title") or head.title).strip()[:300],
        "description": (m.get("og:description") or m.get("description") or m.get("twitter:description") or "")[:500],
        "author": m.get("author") or m.get("article:author") or "",
        "publisher": m.get("og:site_name") or (urlparse(final).hostname or ""),
        "thumbnail": urljoin(final, image) if image else "",
        "icon": urljoin(final, icon),
    }}


@bp.route("/oembed")
@needs("posts")
def oembed():
    """?url=…&type=embed|bookmark: what the editor's embed and bookmark cards
    show for a link. An embed with nothing to embed answers 422, and the card
    offers to paste the link as a link instead."""
    url = (request.args.get("url") or "").strip()
    kind = request.args.get("type") or "embed"
    if not re.match(r"^https?://[^\s/]+", url):
        raise ApiError(422, "That isn't a web address.")
    try:
        if kind == "bookmark":
            return jsonify(_bookmark(url))
        data = _oembed(url)
    except (fetch.FetchError, ValueError) as err:
        raise ApiError(422, f"Couldn't read {url}: {err}")
    if data is None:
        raise ApiError(422, "There's nothing to embed at that address. Paste it as a link or a bookmark instead.")
    data.setdefault("url", url)
    return jsonify(data)


# ———————————————————————————— Importing from Ghost ————————————————————————————

@bp.route("/import/ghost", methods=["POST"])
@needs("posts")
def import_ghost():
    """Bring a Ghost blog over: {"site": "https://…", "key": "<Admin API key>"}
    reads it from Ghost, or a multipart upload of a Ghost export ("file",
    and "site" to fetch its pictures from when the export doesn't name it).
    Runs as a job (see /jobs/<id>); the key is kept in memory only. Running
    it again updates what it brought over."""
    import uuid as uuid_lib
    from pathlib import Path

    from flask import current_app
    from . import jobs
    from .api import _job_json
    if request.files.get("file"):
        folder = Path(current_app.config["DATA_DIR"]) / "imports"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"ghost-{uuid_lib.uuid4().hex}.json"
        request.files["file"].save(path)
        site = (request.form.get("site") or "").strip()
        if site and not re.match(r"^https?://[^\s/?#]+(/[^\s?#]*)?$", site):
            raise ApiError(422, "Give the Ghost site's address, such as https://example.org.")
        job = jobs.enqueue("ghost_import", {"kind": "file", "path": str(path), "site": site}, g.actor)
    else:
        data = body()
        site = str(data.get("site") or "").strip().rstrip("/")
        key = str(data.get("key") or "").strip()
        if not re.match(r"^https?://[^\s/?#]+(/[^\s?#]*)?$", site):
            raise ApiError(422, "Give the Ghost site's address, such as https://example.org.")
        if not re.match(r"^[0-9a-f]{24}:[0-9a-f]{64}$", key):
            raise ApiError(422, "That isn't a Ghost Admin API key. It looks like id:secret, from Ghost's "
                                "Settings → Integrations.")
        job = jobs.enqueue("ghost_import", {"kind": "api", "site": site}, g.actor, secret=key)
    return jsonify(job=_job_json(job, with_log=False)), 202

