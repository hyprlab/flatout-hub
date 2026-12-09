"""First-run setup wizard.

Shown exactly once: while the instance has zero users, every request is steered
to /setup. The wizard creates the admin account, names the app, and seeds the
placeholder site in one POST, signs the admin in, and hands over to the app. There is
no seeded account and no default password.

Or the wizard restores a backup made on another Flatout Hub (backup.py): the
file arrives in pieces, small enough for a proxy that caps request bodies,
and replaces the fresh install's data once it is all in and intact. Every
step but the last status check needs the install to still be fresh.
"""
import json
import re
import shutil

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, url_for
from flask_login import login_user

from .auth import EMAIL_RE, MIN_PASSWORD, first_account_lock
from . import backup, chunks, site_schema
from .models import SiteDocument, User, db, set_setting

bp = Blueprint("setup", __name__)

# Once a user exists the answer can never go back to True, so cache it for the
# life of the process and skip the query on every request.
_completed = {"done": False}


def needs_setup() -> bool:
    if _completed["done"]:
        return False
    if db.session.query(User.id).first() is not None:
        _completed["done"] = True
        return False
    return True


@bp.route("/setup")
def wizard():
    if not needs_setup():
        return redirect(url_for("auth.login"))
    return render_template("setup.html")


@bp.route("/setup", methods=["POST"])
def submit():
    data = request.get_json(silent=True) or {}

    username = (data.get("username") or "").strip().lower()
    password = data.get("password") or ""
    if len(username) > 80 or not EMAIL_RE.match(username):
        return jsonify(error="Enter a valid email address."), 400
    if len(password) < MIN_PASSWORD:
        return jsonify(error=f"Passwords need at least {MIN_PASSWORD} characters."), 400

    app_name = (data.get("app_name") or "").strip()[:80]
    tagline = (data.get("app_tagline") or "").strip()[:160]
    public_url = (data.get("public_url") or "").strip().rstrip("/")
    if public_url and not re.match(r"^https?://[^\s/]+(/\S*)?$", public_url):
        return jsonify(error="The public address must start with https:// (or http://)."), 400
    github_user = (data.get("github_user") or "").strip().lstrip("@")
    if github_user and not re.match(r"^[A-Za-z0-9][A-Za-z0-9-]{0,38}$", github_user):
        return jsonify(error="That isn't a GitHub user or organization name."), 400

    # The zero-user check and the insert must be one act, or two concurrent
    # wizards would each make an admin.
    with first_account_lock:
        if not needs_setup():
            return jsonify(error="This instance is already set up."), 409
        admin = User(username=username, is_admin=True,
                     name=(data.get("name") or "").strip()[:120] or None)
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        _completed["done"] = True

    set_setting("registration_open", "1" if data.get("registration_open", False) else "0")
    if public_url:
        set_setting("public_url", public_url)
    _seed_site(app_name, tagline, admin.display_name)
    if github_user:
        from . import jobs
        set_setting("github_user", github_user)
        if data.get("github_auto") in ("all", "topic", "off"):
            set_setting("github_auto", data["github_auto"])
        doc_patch = {"app": {"source_url": f"https://github.com/{github_user}"}}
        for row_name in ("draft", "live"):
            row = db.session.get(SiteDocument, row_name)
            doc = json.loads(row.data)
            doc["app"].update(doc_patch["app"])
            row.data = json.dumps(doc)
        db.session.commit()
        jobs.enqueue("sync", {"discover": True}, admin.display_name)

    shutil.rmtree(backup.restore_dir(), ignore_errors=True)   # a restore begun, then abandoned
    login_user(admin)
    return jsonify(ok=True)


# ———————————————————————————— Restoring a backup ————————————————————————————

def _fresh_only():
    if not needs_setup():
        return jsonify(error="This instance is already set up. Restore a backup on a fresh install."), 409
    return None


def _restore_error(err: Exception):
    if isinstance(err, chunks.ChunkError):
        return jsonify(error=str(err), received=err.received), err.status
    return jsonify(error=str(err)), 400


RESTORE_ERRORS = (backup.BackupError, chunks.ChunkError)


@bp.route("/setup/restore", methods=["POST"])
def restore_start():
    """{"size": bytes} -> {"id", "chunk_size"}: where to send the pieces."""
    refused = _fresh_only()
    if refused:
        return refused
    data = request.get_json(silent=True) or {}
    try:
        started = backup.start_upload(int(data.get("size") or 0))
    except (TypeError, ValueError):
        return jsonify(error="Send the backup's size in bytes."), 400
    except RESTORE_ERRORS as err:
        return _restore_error(err)
    # A piece has to fit under the server's own request limit as well.
    started["chunk_size"] = chunks.chunk_size(current_app.config.get("MAX_CONTENT_LENGTH"))
    return jsonify(started), 201


@bp.route("/setup/restore/<upload_id>", methods=["PUT"])
def restore_chunk(upload_id):
    """One piece of the file, as the raw request body, at ?offset=N."""
    refused = _fresh_only()
    if refused:
        return refused
    try:
        offset = int(request.args.get("offset", ""))
        have = backup.add_chunk(upload_id, offset, request.stream, request.content_length)
    except ValueError:
        return jsonify(error="Say where the piece goes with ?offset=."), 400
    except RESTORE_ERRORS as err:
        return _restore_error(err)
    return jsonify(received=have)


@bp.route("/setup/restore/<upload_id>/check", methods=["POST"])
def restore_check(upload_id):
    """Open what has arrived with the passphrase: {"passphrase"} -> the
    backup's manifest, or why it can't be restored."""
    refused = _fresh_only()
    if refused:
        return refused
    data = request.get_json(silent=True) or {}
    try:
        manifest = backup.check(upload_id, str(data.get("passphrase") or ""))
    except RESTORE_ERRORS as err:
        return _restore_error(err)
    return jsonify(backup={k: manifest.get(k) for k in ("version", "created_at", "public_url")})


@bp.route("/setup/restore/<upload_id>/finish", methods=["POST"])
def restore_finish(upload_id):
    """Restore it, in the background: poll GET /setup/restore/<id>."""
    refused = _fresh_only()
    if refused:
        return refused
    data = request.get_json(silent=True) or {}
    try:
        backup.finish(current_app._get_current_object(), upload_id, str(data.get("passphrase") or ""),
                      inline=current_app.testing)
    except RESTORE_ERRORS as err:
        return _restore_error(err)
    return jsonify(backup.status(upload_id)), 202


@bp.route("/setup/restore/<upload_id>")
def restore_status(upload_id):
    """receiving (with "received"), restoring, done or failed (with "error")."""
    try:
        return jsonify(backup.status(upload_id))
    except RESTORE_ERRORS as err:
        return _restore_error(err)


def _seed_site(name: str, tagline: str, who: str) -> None:
    """The placeholder site with the Hub's own name in it, draft and live
    alike, so the homepage says the right name from the first visit."""
    doc = site_schema.default_document()
    if name:
        doc["app"]["name"] = name
    if tagline:
        doc["app"]["tagline"] = tagline
    data = json.dumps(doc)
    for row_name in ("draft", "live"):
        row = db.session.get(SiteDocument, row_name)
        if row is None:
            db.session.add(SiteDocument(name=row_name, data=data, updated_by=who))
        else:
            row.data, row.updated_by = data, who
    db.session.commit()
