"""The blog's public pages: a post or page at /<slug> (public.page looks
here after projects and the site's pages), the blog's index, tag and author
archives, previews, and RSS. Addresses follow Ghost's so links to a Ghost
site keep working once the Hub takes its place: /tag/<slug>, /author/<slug>,
/rss/, /p/<uuid>; Ghost's /page/<n>/ for its home becomes /blog/page/<n>.
"""
from __future__ import annotations

from datetime import timezone
from email.utils import format_datetime
from xml.sax.saxutils import escape as xml_escape

from flask import Blueprint, Response, abort, jsonify, redirect, render_template, request, url_for

from . import blog, site
from .models import Author, Post, Tag, db

bp = Blueprint("blog_public", __name__)

PER_PAGE = 12
TOPIC_POSTS = 7      # one large and six small, as Ghost's home shows


@bp.before_request
def _gate():
    """The blog follows the site's status, as the homepage does."""
    from .public import render_status, visitor_status
    state = visitor_status()
    return render_status(state) if state else None


def _renderer(preview: bool = False):
    from .public import _renderer as make
    return make(site.get("live"), preview)


def render_post(slug: str, preview: bool = False):
    """A post or a page at /<slug>, or None when nothing published is there."""
    p = Post.query.filter_by(slug=slug).first()
    if p is None or not blog.is_live(p):
        return None
    return _render(p)


def _render(p: Post, preview: bool = False):
    s = _renderer()
    v = blog.view(p)
    related = []
    if p.type == "post":
        tag_ids = [t["id"] for t in v["tags"] if t["visibility"] == "public"][:1]
        q = blog.live_query("post").filter(Post.id != p.id)
        if tag_ids:
            q = q.filter(Post.tags.any(Tag.id == tag_ids[0]))
        related = [blog.view(x, full=False) for x in q.limit(3)]
    return render_template("site/post.html", s=s, post=v, related=related, preview=preview)


@bp.route("/p/<uuid>")
def preview(uuid):
    """Ghost's preview link: the post as it would look, whatever its status,
    for anyone who has the address (it is a random one). Not for search
    engines."""
    p = Post.query.filter_by(uuid=uuid).first() or abort(404)
    resp = Response(_render(p, preview=True))
    resp.headers["X-Robots-Tag"] = "noindex"
    return resp


def _paged(query, page: int, per_page: int = PER_PAGE):
    total = query.count()
    pages = max(1, -(-total // per_page))
    if not 1 <= page <= pages:
        abort(404)
    rows = query.offset((page - 1) * per_page).limit(per_page).all()
    return [blog.view(p, full=False) for p in rows], {"page": page, "pages": pages, "total": total}


@bp.route("/blog")
@bp.route("/blog/page/<int:page>")
def index(page: int = 1):
    return render_index(site.get("live"), page)


def render_index(doc: dict, page: int = 1, preview: bool = False):
    """The blog's page: the newest posts, then the topics, as a Ghost home
    has them. Further pages carry on with older posts alone."""
    from .public import _renderer as make
    s = make(doc, preview)
    settings = s.blog_page
    posts, paging = _paged(blog.live_query("post"), page, settings["count"])
    return render_template("site/blog_home.html", s=s, settings=settings, posts=posts, paging=paging,
                           topics=_topics(settings["topics"]) if page == 1 else {"grid": [], "list": []})


def _topics(chosen: list[dict]) -> dict:
    """The tags under the newest posts and their posts: the owner's, or by
    default the most used, three with pictures and four as lists."""
    if chosen:
        picks = []
        for item in chosen:
            name = item["tag"].strip()
            t = Tag.query.filter(db.or_(Tag.slug == name.lower(), db.func.lower(Tag.name) == name.lower())).first()
            if t is not None and not t.internal:
                picks.append((t, item["look"]))
    else:
        live = {p.id for p in blog.live_query("post")}
        used = [(sum(p.id in live for p in t.posts), t) for t in Tag.query.all() if not t.internal]
        used = sorted((u for u in used if u[0]), key=lambda u: (-u[0], u[1].name.lower()))
        picks = [(t, "grid" if i < 3 else "list") for i, (_, t) in enumerate(used[:7])]
    out: dict[str, list] = {"grid": [], "list": []}
    for t, look in picks:
        rows = blog.live_query("post").filter(Post.tags.any(Tag.id == t.id)).limit(TOPIC_POSTS).all()
        if rows:
            out[look].append({"name": t.name, "url": f"/tag/{t.slug}",
                              "posts": [blog.view(p, full=False) for p in rows]})
    return out


@bp.route("/page/<int:page>")
def ghost_home_page(page):
    """Ghost pages its home at /page/<n>/; the Hub's home is its projects,
    and the blog's page may hold what Ghost spread over several."""
    per_page = _renderer().blog_page["count"]
    there = 1 < page <= -(-blog.live_query("post").count() // per_page)
    return redirect(url_for("blog_public.index", page=page) if there else url_for("blog_public.index"), 302)


@bp.route("/tag/<slug>")
@bp.route("/tag/<slug>/page/<int:page>")
def tag(slug, page: int = 1):
    t = Tag.query.filter_by(slug=slug).first()
    if t is None or t.internal:
        abort(404)
    posts, paging = _paged(blog.live_query("post").filter(Post.tags.any(Tag.id == t.id)), page)
    return render_template("site/postlist.html", s=_renderer(), posts=posts, paging=paging, kind="tag",
                           tag=blog.tag_view(t, with_counts=True), base=f"/tag/{t.slug}")


@bp.route("/author/<slug>")
@bp.route("/author/<slug>/page/<int:page>")
def author(slug, page: int = 1):
    a = Author.query.filter_by(slug=slug).first() or abort(404)
    posts, paging = _paged(blog.live_query("post").filter(Post.authors.any(Author.id == a.id)), page)
    return render_template("site/postlist.html", s=_renderer(), posts=posts, paging=paging, kind="author",
                           author=blog.author_view(a), base=f"/author/{a.slug}")


# ———————————————————————————— RSS ————————————————————————————

def _rss(title: str, link: str, description: str, query) -> Response:
    base = site.base_url()
    doc = site.get("live")
    items = []
    for p in query.limit(15):
        v = blog.view(p)
        url = f"{base}/{p.slug}"
        cats = "".join(f"<category><![CDATA[{t['name']}]]></category>" for t in v["tags"]
                       if t["visibility"] == "public")
        image = v["feature_image"]
        if image and image.startswith("/"):
            image = base + image
        media = f'<media:content url="{xml_escape(image)}" medium="image"/>' if image else ""
        content = v["html"].replace("]]>", "]]]]><![CDATA[>")
        if image:
            content = f'<img src="{xml_escape(image)}" alt="{xml_escape(v["feature_image_alt"] or v["title"])}">' + content
        when = p.published_at.replace(tzinfo=timezone.utc) if p.published_at else None
        items.append(
            f"<item><title><![CDATA[{v['title']}]]></title><description><![CDATA[{v['excerpt']}]]></description>"
            f"<link>{xml_escape(url)}</link><guid isPermaLink=\"false\">{p.uuid}</guid>{cats}"
            + "".join(f"<dc:creator><![CDATA[{a['name']}]]></dc:creator>" for a in v["authors"])
            + (f"<pubDate>{format_datetime(when)}</pubDate>" if when else "")
            + f"{media}<content:encoded><![CDATA[{content}]]></content:encoded></item>")
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:content="http://purl.org/rss/1.0/modules/content/" '
        'xmlns:atom="http://www.w3.org/2005/Atom" version="2.0" xmlns:media="http://search.yahoo.com/mrss/">'
        f"<channel><title><![CDATA[{title}]]></title><description><![CDATA[{description}]]></description>"
        f"<link>{xml_escape(link)}</link><generator>Flatout Hub</generator>"
        f'<atom:link href="{xml_escape(base + request.path)}" rel="self" type="application/rss+xml"/>'
        f"<ttl>60</ttl>{''.join(items)}</channel></rss>")
    return Response(xml, mimetype="application/rss+xml")


def _site_names():
    doc = site.get("live")
    r = site.Renderer(doc)
    return r.fill(doc["app"]["name"]), r.fill(doc["app"]["tagline"])


@bp.route("/rss/")
@bp.route("/rss")
def rss():
    name, tagline = _site_names()
    return _rss(name, site.base_url() + "/", tagline, blog.live_query("post"))


@bp.route("/tag/<slug>/rss/")
@bp.route("/tag/<slug>/rss")
def tag_rss(slug):
    t = Tag.query.filter_by(slug=slug).first()
    if t is None or t.internal:
        abort(404)
    name, _ = _site_names()
    return _rss(f"{t.name} - {name}", f"{site.base_url()}/tag/{t.slug}", t.description or name,
                blog.live_query("post").filter(Post.tags.any(Tag.id == t.id)))


@bp.route("/author/<slug>/rss/")
@bp.route("/author/<slug>/rss")
def author_rss(slug):
    a = Author.query.filter_by(slug=slug).first() or abort(404)
    name, _ = _site_names()
    return _rss(f"{a.name} - {name}", f"{site.base_url()}/author/{a.slug}", a.bio or name,
                blog.live_query("post").filter(Post.authors.any(Author.id == a.id)))


@bp.route("/search.json")
def search_index():
    """What the site's search looks through, in the visitor's browser: the
    projects shown on the site, every published post, and the tags and
    authors with posts. Small enough for a developer's site to send whole;
    Ghost's search does the same."""
    s = _renderer()
    posts = blog.live_query("post").all()
    live = {p.id for p in posts}
    out = {
        "projects": [{"name": p["name"], "url": p["href"], "external": p["external"],
                      "text": p["tagline"] or p["headline"], "topics": p["topics"], "icon": p["icon"],
                      "round": p["icon_round"], "color": p["color"], "ink": str(s.ink(p["color"]))}
                     for p in s.all_projects],
        "posts": [{"title": p.title, "url": f"/{p.slug}", "excerpt": blog.excerpt_of(p, 200),
                   "tags": [t.name for t in p.tags if not t.internal], "image": p.feature_image,
                   "date": s.date(blog.iso(p.published_at)) if p.published_at else ""} for p in posts],
        "tags": [{"name": t.name, "url": f"/tag/{t.slug}"} for t in Tag.query.order_by(Tag.name)
                 if not t.internal and any(x.id in live for x in t.posts)],
        "authors": [{"name": a.name, "url": f"/author/{a.slug}"}
                    for a in Author.query.order_by(Author.name) if any(x.id in live for x in a.posts)],
    }
    resp = jsonify(out)
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp
