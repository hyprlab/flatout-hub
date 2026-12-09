"""The admin pages.

Pages only: each one renders the shell (templates/admin/shell.html) and its
own content. What they do, they do through the JSON API (api.py) with the
session's CSRF token, the same endpoints an API token or an agent uses, so
anything the admin can do can be automated too.
"""
import json

from flask import Blueprint, abort, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from . import projects, public, site, site_schema
from .models import Job, User

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.before_request
@login_required
def _signed_in():
    """Every admin page needs an account."""
    return None


@bp.context_processor
def _admin_context():
    ctx = {"site_has_changes": site.has_changes(), "site_status": site.status_json(),
           "status_labels": site.STATUS_LABELS}
    if current_user.is_authenticated and current_user.is_admin:
        from .main import _turnstile_status
        ctx["admin_users"] = User.query.order_by(User.created_at).all()
        ctx["turnstile"] = _turnstile_status()
    return ctx


def _page(template, section, title, **kw):
    return render_template(template, section=section, page_title=title, **kw)


@bp.route("")
def home():
    views = [projects.view(p) for p in projects.ordered(visible_only=False)]
    last_sync = Job.query.filter_by(kind="sync", project_id=None).order_by(Job.id.desc()).first()
    return _page("admin/home.html", "home", "Overview",
                 draft_meta=site.meta("draft"), revisions=site.revisions(5), projects=views,
                 last_sync=last_sync)


@bp.route("/posts")
def posts_page():
    return _page("admin/posts.html", "posts", "Posts")


@bp.route("/tags")
def tags_page():
    return _page("admin/tags.html", "tags", "Tags")


@bp.route("/authors")
def authors_page():
    return _page("admin/authors.html", "authors", "Authors")


@bp.route("/posts/new")
def post_new():
    kind = "page" if request.args.get("type") == "page" else "post"
    return render_template("admin/post_editor.html", post_id="", kind=kind, page_title="New " + kind)


@bp.route("/posts/<int:post_id>")
def post_edit(post_id):
    from .models import Post, db
    p = db.session.get(Post, post_id) or abort(404)
    return render_template("admin/post_editor.html", post_id=p.id, kind=p.type,
                           page_title=p.title or "Untitled")


@bp.route("/projects")
def projects_page():
    return _page("admin/projects.html", "projects", "Projects", base_url=site.base_url())


def _editor(scope, section, title):
    # Inside a <script> element: "</" would end it early.
    schema = json.dumps(site_schema.schema_json()).replace("</", "<\\/")
    return _page("admin/editor.html", section, title, scope=scope, schema_json=schema)


@bp.route("/site", endpoint="site")
def site_editor():
    return _editor("site", "site", "Content")


@bp.route("/design")
def design():
    # Colors, fonts and sizes: the document's "theme" part, which keeps its
    # name in the API. Called Design here, leaving "theme" free for
    # whole ready-made looks later.
    return _editor("theme", "design", "Design")


@bp.route("/theme")
def theme_redirect():
    return redirect(url_for("admin.design"), 301)


@bp.route("/pages")
def pages():
    return _editor("pages", "pages", "Pages")


@bp.route("/media", endpoint="media")
def media_library():
    return _page("admin/media.html", "media", "Media")


def _draft() -> dict:
    """The draft a preview shows: the saved one, or, for a POST, the editor's
    copy as it is now, saved or not. The editor renders each change that way
    and patches it into the pane, so typing shows at once without a reload."""
    if request.method == "POST":
        return site.clean(request.get_json(silent=True))
    return site.get("draft")


@bp.errorhandler(site_schema.Invalid)
def _invalid_draft(err: site_schema.Invalid):
    # The editor keeps the last good preview; the save says what is wrong.
    return jsonify(error=err.errors[0]["message"], errors=err.errors), 422


@bp.route("/preview", methods=["GET", "POST"])
def preview():
    """The draft homepage, for the editor's preview pane."""
    return public.render_home(_draft(), preview=True)


@bp.route("/preview/status/<state>")
def preview_status(state):
    """A status page as visitors see it, with the text saved now. The off
    page shows even when visitors are sent elsewhere."""
    if state not in ("maintenance", "unpublished", "off"):
        abort(404)
    resp = public.render_status(state, follow_redirect=False)
    resp.status_code = 200
    return resp


@bp.route("/preview/blog", methods=["GET", "POST"])
def preview_blog():
    """The blog's page with the draft, for Content > Blog page."""
    from . import blog_public
    return blog_public.render_index(_draft(), preview=True)


@bp.route("/preview/<slug>", methods=["GET", "POST"])
def preview_page(slug):
    """A project's page or one of the owner's pages, with the draft."""
    doc = _draft()
    resp = public.render_project(doc, slug, preview=True) or public.render_page(doc, slug, preview=True)
    if resp is None:
        abort(404)
    return resp


@bp.route("/api")
def api():
    return _page("admin/api.html", "api", "API and agents", base_url=site.base_url())


@bp.route("/api/reference")
def api_reference():
    from . import openapi
    spec = openapi.spec()
    return _page("admin/api_reference.html", "api", "API reference", spec=spec,
                 base_url=site.base_url())


@bp.route("/settings")
def settings_redirect():
    return redirect(url_for("admin.home"))
