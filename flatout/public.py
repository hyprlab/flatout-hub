"""The public site: the homepage, the project pages, the owner's pages, and
uploaded media.

Everything here renders the live site document (site.py). The admin's preview
uses the same templates with the draft (admin.preview).
"""
from datetime import datetime, timezone
from xml.sax.saxutils import escape as _xml_escape

from flask import (Blueprint, Response, abort, current_app, make_response, redirect, render_template, request,
                   send_from_directory)
from flask_login import current_user

from . import media, site

bp = Blueprint("public", __name__)


def _renderer(doc: dict, preview: bool = False) -> "site.Renderer":
    s = site.Renderer(doc, preview=preview)
    # Signed-in people see the site whatever its status, with a bar saying
    # what visitors get instead.
    state = site.status()
    s.visitor_status = state if state != "published" and not preview else None
    s.visitor_redirect = site.status_pages()["off"]["redirect"] if s.visitor_status == "off" else ""
    return s


def render_home(doc: dict, preview: bool = False):
    return render_template("site/home.html", s=_renderer(doc, preview), hero_page=True)


def render_page(doc: dict, slug: str, preview: bool = False):
    page = next((p for p in doc["pages"] if p["slug"] == slug and (p["published"] or preview)), None)
    if page is None:
        return None
    return render_template("site/page.html", s=_renderer(doc, preview), page=page)


def render_project(doc: dict, slug: str, preview: bool = False):
    """A project's page, or None when no visible project has this address.
    The preview shows hidden projects too, so a page can be checked first."""
    from . import projects
    p = projects.by_slug(slug)
    if p is None or not (p.visible or preview):
        return None
    s = _renderer(doc, preview)
    s.set_project(projects.view(p))
    return render_template("site/project.html", s=s, p=s.project, project_page=True)


def visitor_status() -> str | None:
    """maintenance, unpublished or off when this request should get the
    status page instead of the site; None when it gets the site."""
    state = site.status()
    if state == "published" or current_user.is_authenticated:
        return None
    return state


def render_status(state: str, follow_redirect: bool = True):
    """The maintenance, coming-soon or off page, in the site's own theme.
    With the site off and an address to send visitors to, a redirect there
    instead (but not for the admin's preview of the page)."""
    page = site.status_pages()[state]
    if state == "off" and page["redirect"] and follow_redirect:
        resp = redirect(page["redirect"], 302)
        resp.headers["Cache-Control"] = "no-store"   # the address may change, or the site come back
        return resp
    doc = site.get("live")
    s = site.Renderer(doc)
    resp = make_response(render_template("site/status.html", s=s, state=state, page=page))
    if state == "maintenance":
        # 503 with Retry-After: search engines keep the site's pages rather
        # than indexing "back soon" or dropping them.
        resp.status_code = 503
        resp.headers["Retry-After"] = str(_retry_after(page.get("until", "")))
    else:
        resp.headers["X-Robots-Tag"] = "noindex"
    return resp


def _retry_after(until: str) -> int:
    try:
        when = datetime.fromisoformat(until.replace("Z", "+00:00"))
        seconds = int((when - datetime.now(timezone.utc)).total_seconds())
        return max(60, min(seconds, 86400))
    except ValueError:
        return 3600


@bp.before_request
def _gate():
    """The homepage and the pages honor the status; media stays served (the
    status page shows the icon), and robots and the sitemap follow it on
    their own."""
    if request.endpoint in ("public.home", "public.page"):
        state = visitor_status()
        if state == "off" and request.endpoint == "public.page":
            slug = (request.view_args or {}).get("slug")
            from . import projects
            from .blog import is_live
            from .models import Post
            post = Post.query.filter_by(slug=slug).first()
            if not any(p["slug"] == slug and p["published"] for p in site.get("live")["pages"]) \
                    and projects.by_slug(slug) is None and not (post and is_live(post)):
                return None   # nothing here: the 404 handler answers with the page, as a 404
        if state:
            return render_status(state)
    return None


@bp.route("/")
def home():
    return render_home(site.get("live"))


@bp.route("/media/<path:filename>")
def media_file(filename):
    """Uploaded images and fonts. Their names are hashes of their content, so
    they never change and can be cached for good."""
    if "/" in filename or filename.startswith("."):
        abort(404)
    from .models import Media
    item = Media.query.filter_by(filename=filename).first()
    if item is not None and item.kind == "file":
        # Any type, from a post's file card: a download, never a page of this site.
        resp = send_from_directory(media.media_dir(), filename, max_age=31536000, as_attachment=True,
                                   download_name=item.original_name, mimetype="application/octet-stream")
        resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    else:
        mimetype = item.mime if item is not None else None
        resp = send_from_directory(media.media_dir(), filename, max_age=31536000, mimetype=mimetype)
    resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    resp.headers["Access-Control-Allow-Origin"] = "*"   # fonts load cross-origin from a CDN
    if filename.endswith(".svg"):
        # An SVG opened on its own could run script on this origin; this
        # policy stops that while <img> keeps working.
        resp.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return resp


@bp.route("/robots.txt")
def robots():
    if site.status() != "published":
        return Response("User-agent: *\nDisallow: /\n", mimetype="text/plain")
    return Response(
        "User-agent: *\nDisallow: /admin\nDisallow: /api/\n"
        f"Sitemap: {site.base_url()}/sitemap.xml\n",
        mimetype="text/plain",
    )


@bp.route("/sitemap.xml")
def sitemap():
    base = site.base_url()
    doc = site.get("live")
    from . import projects
    from . import blog
    from .models import Author, Tag
    posts = blog.live_query("post").all() + blog.live_query("page").all()
    urls = [base + "/"] + [f"{base}/{p.slug}" for p in projects.ordered()] \
        + [f"{base}/{p['slug']}" for p in doc["pages"] if p["published"]] \
        + [f"{base}/{p.slug}" for p in posts]
    if posts:
        live_ids = {p.id for p in posts}
        urls += [base + "/blog"]
        urls += [f"{base}/tag/{t.slug}" for t in Tag.query.all()
                 if not t.internal and any(p.id in live_ids for p in t.posts)]
        urls += [f"{base}/author/{a.slug}" for a in Author.query.all() if any(p.id in live_ids for p in a.posts)]
    if site.status() != "published":
        urls = []
    body = "".join(f"<url><loc>{_xml_escape(u)}</loc></url>" for u in urls)
    return Response(
        f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>',
        mimetype="application/xml",
    )


# Werkzeug ranks fixed routes (/admin, /healthz) above this one, and slugs
# can't take a name the Hub uses (site_schema.RESERVED_SLUGS). A project and
# a page can't share a slug either; the project is looked for first.
@bp.route("/<slug>")
def page(slug):
    from .blog_public import render_post
    doc = site.get("live")
    resp = render_project(doc, slug) or render_page(doc, slug) or render_post(slug)
    if resp is None:
        abort(404)
    return resp


@bp.route("/projects.json")
def feed():
    """The projects for scripts; the same as /api/v1/public/projects."""
    from .api_projects import public_projects
    return public_projects()


def not_found_page():
    """The site's own 404, in its theme. Falls back to None (the plain error
    page) if the site itself can't render."""
    try:
        state = visitor_status()
        if state == "off":
            resp = render_status(state)
            if resp.status_code == 200:
                resp.status_code = 404   # the off page, but nothing is at this address
            return resp
        if state:
            return render_status(state)
        return render_template("site/not_found.html", s=_renderer(site.get("live")))
    except Exception:
        current_app.logger.exception("the site's 404 page failed to render")
        return None


# Addresses that aren't the website: the admin, the API, webhooks and files.
NOT_THE_SITE = ("/admin", "/api/", "/mcp", "/hooks/", "/setup", "/login", "/register", "/logout",
                "/media/", "/static/")


def is_public_path() -> bool:
    return not request.path.startswith(NOT_THE_SITE)
