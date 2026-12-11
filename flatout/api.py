"""The JSON API, version 1, under /api/v1.

One set of endpoints serves three kinds of caller:

* the admin pages, signed in with a session and sending the X-CSRF header;
* scripts and CI jobs, with an API token: ``Authorization: Bearer fo_…``;
* AI agents, through the MCP server (mcp.py), which calls these same handlers.

Errors are ``{"error": "a sentence"}``; a document that doesn't validate adds
``"errors": [{"path": "$.sections[2].title", "message": "…"}]`` with status 422.
The OpenAPI description is at /api/v1/openapi.json (openapi.py).
"""
from __future__ import annotations

import functools
import hashlib
import secrets
from datetime import timedelta

from flask import Blueprint, g, jsonify, request
from flask_login import current_user

from . import __version__, media, site, site_schema
from .models import ApiToken, Media, db, utcnow

bp = Blueprint("api", __name__, url_prefix="/api/v1")

#: What a token may be allowed to do. Every token can read.
SCOPES = {
    "read": "Read the site, the projects, media and settings",
    "site": "Change and publish the site, and upload or delete media",
    "projects": "Add, change, sync and remove projects, and change the GitHub settings",
    "posts": "Write, publish and delete blog posts and pages, and change tags, authors and snippets",
}
TOKEN_PREFIX = "fh_"


class ApiError(Exception):
    def __init__(self, status: int, message: str, errors: list | None = None, **extra):
        super().__init__(message)
        self.status, self.message, self.errors, self.extra = status, message, errors, extra


@bp.errorhandler(ApiError)
def _api_error(err: ApiError):
    body = {"error": err.message, **err.extra}
    if err.errors:
        body["errors"] = err.errors
    return jsonify(body), err.status


@bp.errorhandler(site_schema.Invalid)
def _invalid(err: site_schema.Invalid):
    first = err.errors[0]
    more = f" (and {len(err.errors) - 1} more)" if len(err.errors) > 1 else ""
    return jsonify(error=f"{first['path']}: {first['message']}{more}", errors=err.errors), 422


# ———————————————————————————— Who is calling ————————————————————————————

def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_from_header() -> str | None:
    header = request.headers.get("Authorization", "")
    if header[:7].lower() == "bearer ":
        return header[7:].strip()
    return None


def resolve_token(token: str) -> ApiToken | None:
    row = ApiToken.query.filter_by(token_hash=hash_token(token)).first()
    if row is None or (row.expires_at and row.expires_at < utcnow()):
        return None
    now = utcnow()
    # Written at most once a minute, so a busy script doesn't hold the lock.
    if row.last_used_at is None or now - row.last_used_at > timedelta(minutes=1):
        row.last_used_at = now
        db.session.commit()
    return row


def authenticate(scope: str) -> None:
    """Sets g.actor (a name for logs and history) or raises ApiError.

    A request with a bearer token is judged by the token alone, never by a
    session cookie riding along, so a token's scopes always hold.
    """
    token = token_from_header()
    if token is not None:
        row = resolve_token(token)
        if row is None:
            raise ApiError(401, "This API token is unknown, revoked or expired.")
        if scope != "read" and scope not in row.scope_set:
            raise ApiError(403, f'This token lacks the "{scope}" scope.')
        g.api_user = row.user
        g.actor = f"{row.user.display_name} (token {row.name})"
        return
    if not current_user.is_authenticated:
        raise ApiError(401, "Sign in, or send an API token: Authorization: Bearer <token>.")
    g.api_user = current_user._get_current_object()
    g.actor = current_user.display_name


def needs(scope: str):
    def wrap(view):
        @functools.wraps(view)
        def inner(*args, **kwargs):
            authenticate(scope)
            return view(*args, **kwargs)
        inner.api_scope = scope
        return inner
    return wrap


def body() -> dict:
    data = request.get_json(silent=True)
    if data is None:
        if request.data:
            raise ApiError(400, "The body isn't valid JSON.")
        return {}
    if not isinstance(data, dict):
        raise ApiError(400, "The body must be a JSON object.")
    return data


# ———————————————————————————— Index ————————————————————————————

@bp.route("")
@bp.route("/")
@needs("read")
def index():
    return jsonify(
        name="Flatout Hub", version=__version__,
        openapi=f"{site.base_url()}/api/v1/openapi.json",
        mcp=f"{site.base_url()}/mcp",
        you=g.actor,
    )


# ———————————————————————————— The site ————————————————————————————

def _site_response(name: str = "draft", doc: dict | None = None):
    return jsonify(
        version=name,
        document=doc if doc is not None else site.get(name),
        has_unpublished_changes=site.has_changes(),
        updated=site.meta(name),
        # Who sees the site: publishing changes doesn't change it.
        site_status=site.status(),
    )


@bp.route("/site/schema")
@needs("read")
def site_schema_view():
    return jsonify(site_schema.schema_json())


@bp.route("/site")
@needs("read")
def site_get():
    name = request.args.get("version", "draft")
    if name not in ("draft", "live"):
        raise ApiError(400, 'version is "draft" or "live".')
    return _site_response(name)


def _check_base() -> None:
    """Optional optimistic locking. A client that sends the draft's
    ``updated.updated_at`` it last saw as X-Draft-Base gets a 409, instead of
    overwriting, when someone else (a person, a script, an agent) has saved
    the draft since."""
    base = request.headers.get("X-Draft-Base")
    if base:
        current = site.meta("draft")
        if current["updated_at"] != base:
            raise ApiError(409, f"{current['updated_by']} changed the draft since you loaded it. "
                                "Reload to see their changes.")


@bp.route("/site", methods=["PUT"])
@needs("site")
def site_put():
    _check_base()
    doc = site.save_draft(body(), g.actor)
    return _site_response("draft", doc)


@bp.route("/site", methods=["PATCH"])
@needs("site")
def site_patch():
    """A JSON Merge Patch (RFC 7396) on the draft: objects merge, null
    removes a key (which then falls back to its default), lists replace."""
    _check_base()
    patched = site.merge_patch(site.get("draft"), body())
    doc = site.save_draft(patched, g.actor)
    return _site_response("draft", doc)


@bp.route("/site/publish", methods=["POST"])
@needs("site")
def site_publish():
    note = str(body().get("note") or "")
    doc = site.publish(g.actor, note)
    return _site_response("live", doc)


@bp.route("/site/status")
@needs("read")
def site_status_get():
    """Who sees the site: published, maintenance (a "back soon" page,
    answered 503), unpublished (a "coming soon" page) or off (no website: a
    short page about the repository, or a redirect to another address), and
    the text of those pages. The repository keeps serving whatever the status."""
    return jsonify(site.status_json())


@bp.route("/site/status", methods=["PATCH"])
@needs("site")
def site_status_set():
    """{"status": "maintenance"} switches at once. "pages" changes the status
    pages' text: {"maintenance": {"title", "message", "until" (ISO 8601 or
    empty), "updates_note"}, "unpublished": {"title", "message",
    "updates_note"}, "off": {"title", "message", "redirect" (an http(s)
    address visitors are sent to, or empty), "install_note"}}. Text may use
    placeholders such as {app_name}."""
    data = body()
    unknown = set(data) - {"status", "pages"}
    if unknown:
        raise ApiError(400, f"Not a field here: {', '.join(sorted(unknown))}.")
    pages = data.get("pages")
    if pages is not None and not isinstance(pages, dict):
        raise ApiError(400, "pages must be an object.")
    return jsonify(site.set_status(data.get("status"), pages))


@bp.route("/site/discard", methods=["POST"])
@needs("site")
def site_discard():
    doc = site.discard_draft(g.actor)
    return _site_response("draft", doc)


@bp.route("/site/revisions")
@needs("read")
def site_revisions():
    return jsonify(revisions=site.revisions(100))


@bp.route("/site/revisions/<int:revision_id>/restore", methods=["POST"])
@needs("site")
def site_restore(revision_id):
    doc = site.restore_revision(revision_id, g.actor)
    if doc is None:
        raise ApiError(404, "There is no revision with that id.")
    return _site_response("draft", doc)


@bp.route("/site/preview")
@needs("read")
def site_preview():
    """The draft homepage as HTML, so an agent can read what it changed."""
    from .public import render_home
    return render_home(site.get("draft"), preview=True)


# ——— Sections, one at a time ———

def _find_section(doc: dict, section_id: str) -> int:
    for i, s in enumerate(doc["sections"]):
        if s["id"] == section_id:
            return i
    raise ApiError(404, f'There is no section "{section_id}".')


@bp.route("/site/sections")
@needs("read")
def sections_list():
    doc = site.get("live" if request.args.get("version") == "live" else "draft")
    return jsonify(sections=[
        {"id": s["id"], "type": s["type"], "enabled": s["enabled"],
         "title": s.get("title") or s.get("eyebrow") or "",
         "type_label": site_schema.SECTION_TYPES[s["type"]].label}
        for s in doc["sections"]
    ], types={k: {"label": t.label, "description": t.description} for k, t in site_schema.SECTION_TYPES.items()})


@bp.route("/site/sections", methods=["POST"])
@needs("site")
def sections_add():
    """Add a section: {"type": "faq", "after": "features", "values": {...}}.
    Without "after" it goes at the end; "position": 0 puts it first."""
    data = body()
    stype = data.get("type")
    if stype not in site_schema.SECTION_TYPES:
        raise ApiError(400, "type is one of: " + ", ".join(site_schema.SECTION_TYPES))
    doc = site.get("draft")
    section = site_schema.new_section(stype, {s["id"] for s in doc["sections"]})
    if data.get("id"):
        section["id"] = str(data["id"])
    values = data.get("values") or {}
    if not isinstance(values, dict):
        raise ApiError(400, "values must be an object.")
    section = site.merge_patch(section, values)
    if "after" in data:
        at = _find_section(doc, str(data["after"])) + 1
    elif isinstance(data.get("position"), int):
        at = max(0, min(len(doc["sections"]), data["position"]))
    else:
        at = len(doc["sections"])
    doc["sections"].insert(at, section)
    doc = site.save_draft(doc, g.actor)
    return jsonify(section=doc["sections"][at], position=at), 201


@bp.route("/site/sections/<section_id>")
@needs("read")
def section_get(section_id):
    doc = site.get("draft")
    return jsonify(section=doc["sections"][_find_section(doc, section_id)])


@bp.route("/site/sections/<section_id>", methods=["PATCH"])
@needs("site")
def section_patch(section_id):
    doc = site.get("draft")
    i = _find_section(doc, section_id)
    patch = body()
    patch.pop("type", None)   # a section keeps its type; add a new one instead
    doc["sections"][i] = site.merge_patch(doc["sections"][i], patch)
    doc = site.save_draft(doc, g.actor)
    return jsonify(section=doc["sections"][i])


@bp.route("/site/sections/<section_id>", methods=["DELETE"])
@needs("site")
def section_delete(section_id):
    doc = site.get("draft")
    removed = doc["sections"].pop(_find_section(doc, section_id))
    site.save_draft(doc, g.actor)
    return jsonify(removed=removed)


@bp.route("/site/sections/order", methods=["POST"])
@needs("site")
def sections_order():
    """{"ids": [...]}: every section's id, in the new order."""
    ids = body().get("ids")
    doc = site.get("draft")
    current = [s["id"] for s in doc["sections"]]
    if not isinstance(ids, list) or sorted(map(str, ids)) != sorted(current):
        raise ApiError(400, "ids must list every section's id exactly once.")
    by_id = {s["id"]: s for s in doc["sections"]}
    doc["sections"] = [by_id[i] for i in ids]
    doc = site.save_draft(doc, g.actor)
    return jsonify(order=[s["id"] for s in doc["sections"]])


# ———————————————————————————— Media ————————————————————————————

@bp.route("/media")
@needs("read")
def media_list():
    query = Media.query
    if request.args.get("kind") in ("image", "font"):
        query = query.filter_by(kind=request.args["kind"])
    used = site.media_in_use()
    return jsonify(media=[media.as_json(m, used) for m in query.order_by(Media.id.desc())])


@bp.route("/media", methods=["POST"])
@needs("site")
def media_upload():
    """Multipart with a "file" field (and optional "alt"), or JSON
    {"filename": "...", "data_base64": "...", "alt": "..."} for clients that
    can't send multipart, agents among them."""
    import base64
    # Media are small; refuse a bigger body before reading it, so an
    # oversized request can't be used to exhaust memory. The limit leaves
    # room for base64 inflation and multipart framing.
    limit = media.MAX_ANY * 4 // 3 + 64 * 1024
    if (request.content_length or 0) > limit:
        raise ApiError(413, f"Media can be {media.MAX_IMAGE // (1024 * 1024)} MB at most.")
    if request.files.get("file"):
        upload = request.files["file"]
        data, name, alt = upload.read(), upload.filename or "", request.form.get("alt", "")
    else:
        payload = body()
        try:
            data = base64.b64decode(payload.get("data_base64") or "", validate=True)
        except ValueError:
            raise ApiError(400, "data_base64 isn't valid base64.")
        name, alt = str(payload.get("filename") or ""), str(payload.get("alt") or "")
    try:
        item = media.store(data, name, alt, allow_files=request.args.get("kind") == "file")
    except media.Rejected as err:
        raise ApiError(400, str(err))
    return jsonify(media=media.as_json(item, site.media_in_use())), 201


@bp.route("/media/<int:media_id>", methods=["PATCH"])
@needs("site")
def media_update(media_id):
    item = db.session.get(Media, media_id) or _missing("file")
    data = body()
    if "alt" in data:
        item.alt = str(data["alt"] or "")[:300]
    if "name" in data and str(data["name"]).strip():
        item.original_name = str(data["name"]).strip()[:255]
    db.session.commit()
    return jsonify(media=media.as_json(item, site.media_in_use()))


@bp.route("/media/<int:media_id>", methods=["DELETE"])
@needs("site")
def media_delete(media_id):
    item = db.session.get(Media, media_id) or _missing("file")
    if item.url in site.media_in_use():
        raise ApiError(409, "The site still uses this file. Remove it from the draft, publish, then delete it.")
    media.delete(item)
    return jsonify(deleted=media_id)


def _missing(what: str):
    raise ApiError(404, f"There is no {what} with that id.")


# ———————————————————————————— Tokens ————————————————————————————
# Managed from the admin with a session only: a token can't mint tokens.

def _token_json(t: ApiToken) -> dict:
    return {
        "id": t.id, "name": t.name, "prefix": t.prefix, "scopes": sorted(t.scope_set),
        "owner": t.user.display_name,
        "created_at": t.created_at.isoformat() + "Z",
        "last_used_at": t.last_used_at.isoformat() + "Z" if t.last_used_at else None,
        "expires_at": t.expires_at.isoformat() + "Z" if t.expires_at else None,
    }


def _session_only():
    if token_from_header() is not None:
        raise ApiError(403, "API tokens are managed in the admin, not with a token.")
    authenticate("read")


@bp.route("/tokens")
def tokens_list():
    _session_only()
    rows = ApiToken.query.order_by(ApiToken.created_at.desc()).all()
    if not g.api_user.is_admin:
        rows = [t for t in rows if t.user_id == g.api_user.id]
    return jsonify(tokens=[_token_json(t) for t in rows], scopes=SCOPES)


@bp.route("/tokens", methods=["POST"])
def tokens_create():
    _session_only()
    data = body()
    name = str(data.get("name") or "").strip()[:80]
    if not name:
        raise ApiError(400, "Give the token a name, such as the script or agent that will use it.")
    scopes = {"read"} | {s for s in (data.get("scopes") or []) if s in SCOPES}
    if scopes - {"read"} and not g.api_user.is_admin:
        # A writing token is as powerful as an admin's session; only admins mint one.
        raise ApiError(403, "Only an admin can mint a token that can change the site or the repository.")
    days = data.get("expires_in_days")
    expires = None
    if days not in (None, "", 0):
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise ApiError(400, "expires_in_days must be a number.")
        if not 1 <= days <= 3650:
            raise ApiError(400, "expires_in_days must be between 1 and 3650.")
        expires = utcnow() + timedelta(days=days)
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    row = ApiToken(user_id=g.api_user.id, name=name, prefix=token[:10], token_hash=hash_token(token),
                   scopes=" ".join(sorted(scopes)), expires_at=expires)
    db.session.add(row)
    db.session.commit()
    # The only time the token itself is ever sent.
    return jsonify(token=token, details=_token_json(row)), 201


@bp.route("/tokens/<int:token_id>", methods=["DELETE"])
def tokens_revoke(token_id):
    _session_only()
    row = db.session.get(ApiToken, token_id) or _missing("token")
    if not g.api_user.is_admin and row.user_id != g.api_user.id:
        _missing("token")   # don't confirm another user's token exists
    db.session.delete(row)
    db.session.commit()
    return jsonify(revoked=token_id)


# ———————————————————————————— Jobs ————————————————————————————

def _job_json(j, with_log: bool = True) -> dict:
    out = {"id": j.id, "kind": j.kind, "status": j.status, "project_id": j.project_id,
           "created_by": j.created_by, "created_at": j.created_at.isoformat() + "Z",
           "started_at": j.started_at.isoformat() + "Z" if j.started_at else None,
           "finished_at": j.finished_at.isoformat() + "Z" if j.finished_at else None}
    if with_log:
        out["log"] = j.log
    return out



@bp.route("/jobs")
@needs("read")
def jobs_list():
    from .models import Job
    limit = min(max(request.args.get("limit", 30, type=int), 1), 200)
    rows = Job.query.order_by(Job.id.desc()).limit(limit).all()
    return jsonify(jobs=[_job_json(j, with_log=False) for j in rows])


@bp.route("/jobs/<int:job_id>")
@needs("read")
def job_get(job_id):
    from .models import Job
    job = db.session.get(Job, job_id) or _missing("job")
    return jsonify(job=_job_json(job))


# ———————————————————————————— Backups ————————————————————————————
# A backup holds every account's password hash and token hash, so only
# an admin, signed in, makes or takes one: never an API token.

def _admin_session(message: str = "Only an admin can make or download backups."):
    _session_only()
    if not g.api_user.is_admin:
        raise ApiError(403, message)


def _backup_json() -> dict:
    from . import backup
    from .models import Job
    job = Job.query.filter_by(kind="backup").order_by(Job.id.desc()).first()
    return {"backup": backup.latest(), "job": _job_json(job) if job else None,
            "available": backup.gpg_available(), "min_passphrase": backup.MIN_PASSPHRASE}


@bp.route("/backup")
def backup_get():
    """The backup ready to download, if any, and the newest backup job."""
    _admin_session()
    return jsonify(_backup_json())


@bp.route("/backup", methods=["POST"])
def backup_create():
    """Make a new backup of everything: {"passphrase": "..."}. Runs as a job;
    the passphrase is never stored."""
    from . import backup, jobs
    from .models import Job
    _admin_session()
    passphrase = str(body().get("passphrase") or "")
    if len(passphrase) < backup.MIN_PASSPHRASE:
        raise ApiError(400, f"Use a passphrase of at least {backup.MIN_PASSPHRASE} characters.")
    if not backup.gpg_available():
        raise ApiError(503, "gpg isn't installed here. Run the Hub from its Docker image.")
    if Job.query.filter(Job.kind == "backup", Job.status.in_(("queued", "running"))).first():
        raise ApiError(409, "A backup is already being made.")
    job = jobs.enqueue("backup", {}, g.actor, secret=passphrase)
    return jsonify(job=_job_json(job), **{k: v for k, v in _backup_json().items() if k != "job"}), 202


@bp.route("/backup/download")
def backup_download():
    from flask import send_file
    from . import backup
    _admin_session()
    info = backup.latest()
    if info is None:
        raise ApiError(404, "There is no backup to download. Make one first.")
    return send_file(backup.backups_dir() / info["name"], as_attachment=True, download_name=info["name"],
                     mimetype="application/pgp-encrypted", conditional=True, max_age=0)


@bp.route("/backup", methods=["DELETE"])
def backup_delete():
    from . import backup
    _admin_session()
    if not backup.delete():
        raise ApiError(404, "There is no backup to delete.")
    return jsonify(_backup_json())


# ———————————————————————————— Updates ————————————————————————————

@bp.route("/updates")
def updates_check():
    """Whether GitHub has a newer release of the Hub: {"newer": "1.3.0"} or
    {"newer": null}. Asked only when an admin presses Check for updates."""
    from . import updates
    from .fetch import FetchError
    _admin_session("Only an admin can check for updates.")
    if not updates.repo():
        raise ApiError(404, "This Hub's source isn't a GitHub repository.")
    try:
        return jsonify(newer=updates.newer())
    except FetchError:
        raise ApiError(502, "Couldn't get the list of releases from GitHub. Try again later.")


# ———————————————————————————— The description ————————————————————————————

@bp.route("/openapi.json")
def openapi():
    """This API's OpenAPI 3.1 description. Public: it holds no data, and an
    agent needs it before it has a token to use."""
    from . import openapi as spec
    return jsonify(spec.spec())


# The project endpoints live in their own module, on this blueprint.
from . import api_projects  # noqa: E402,F401
from . import api_posts  # noqa: E402,F401
