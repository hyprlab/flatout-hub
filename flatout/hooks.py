"""Webhooks: the reason a push shows up on the Hub within seconds.

``/hooks/github`` takes GitHub's webhook for a repository (or an
organization), signed with the Hub's secret, and queues a sync of the project
it concerns; a new repository in an organization queues a full sync, which
may list it. ``/hooks/flatout`` (also ``/api/v1/hooks/flatout``, where a
Flatout site sends it) takes the ping a Flatout site sends after it
publishes, and queues a sync of the project whose site it is. Neither runs
anything itself or fetches an address it is sent: a sync only ever reads the
sources the projects already name.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request

from . import jobs, projects
from .models import get_setting, set_setting

bp = Blueprint("hooks", __name__, url_prefix="/hooks")

REPO_EVENTS = {"push", "release", "repository", "public", "create"}


def github_secret() -> str:
    """The secret GitHub signs its deliveries with, made on first use."""
    secret = get_setting("github_webhook_secret")
    if not secret:
        secret = secrets.token_hex(24)
        set_setting("github_webhook_secret", secret)
    return secret


def _signed() -> bool:
    sent = request.headers.get("X-Hub-Signature-256", "")
    expected = "sha256=" + hmac.new(github_secret().encode(), request.get_data(), hashlib.sha256).hexdigest()
    return bool(sent) and hmac.compare_digest(sent, expected)


def _queue_sync(project_id: int | None) -> None:
    if jobs.pending("sync", project_id) is None:
        jobs.enqueue("sync", {"discover": project_id is None}, who="webhook", project_id=project_id)


@bp.route("/github", methods=["POST"])
def github_hook():
    if not _signed():
        return jsonify(error="The signature doesn't match the Hub's webhook secret."), 401
    event = request.headers.get("X-GitHub-Event", "")
    if event == "ping":
        return jsonify(ok=True, message="The Hub is listening.")
    if event not in REPO_EVENTS:
        return jsonify(ok=True, message=f"{event} events are ignored.")
    payload = request.get_json(silent=True) or {}
    repo = ((payload.get("repository") or {}).get("full_name") or "").lower()
    match = next((p for p in projects.ordered(visible_only=False)
                  if projects.github_repo(p).lower() == repo), None)
    if match is not None:
        _queue_sync(match.id)
        return jsonify(ok=True, queued=match.slug), 202
    if event == "repository" and payload.get("action") in ("created", "publicized", "edited"):
        _queue_sync(None)
        return jsonify(ok=True, queued="all"), 202
    return jsonify(ok=True, message="No project uses this repository."), 200


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


@bp.route("/flatout", methods=["POST"])
def flatout_hook():
    """A Flatout site saying it changed. Matched by its host against the
    projects' sites and what those sites call themselves, since one that
    answers on two domains may be listed here under the other; anything else
    is ignored."""
    url = str((request.get_json(silent=True) or {}).get("url") or "")
    host = _host(url)
    if not host:
        return jsonify(error="Send {\"url\": \"https://your-app.example.org\"}."), 400
    listed = projects.ordered(visible_only=False)
    match = (next((p for p in listed if _host(projects.site_url(p)) == host), None)
             or next((p for p in listed if _host(projects.view(p)["app_url"]) == host), None))
    if match is not None:
        _queue_sync(match.id)
        return jsonify(ok=True, queued=match.slug), 202
    return jsonify(error="No project on this Hub has that site."), 404
