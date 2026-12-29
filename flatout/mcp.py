"""An MCP server, so AI agents can run the Hub: its projects and its site.

It speaks the Model Context Protocol's Streamable HTTP transport at /mcp:
each POST carries one JSON-RPC message and gets one JSON answer (the
transport allows a plain JSON response instead of an event stream, and none
of these tools needs to stream). It is stateless, so it needs no session id.

Every tool is a thin wrapper over one REST endpoint (api.py), called inside
this process with the caller's own token. Scopes, validation and error
messages are therefore exactly the API's, and anything an agent can do, a
script can do too.
"""
from __future__ import annotations

import json
import re

from flask import Blueprint, Response, current_app, jsonify, request

from . import __version__, site
from .api import resolve_token, token_from_header
from .sanitize import strip_tags

bp = Blueprint("mcp", __name__)

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

INSTRUCTIONS = """Flatout Hub is a developer's homepage: every app they make, each on a big
surface of its own on the homepage and on a page of its own, kept up to date from the
app's GitHub repository and its own site (a Flatout site, or any homepage).

Projects are rows that change at once: list_projects, add_project (a GitHub repository
or a site address; a sync fills in the rest), update_project, remove_project,
reorder_projects. A project's name, tagline, headline, description, icon, colors,
screenshot and gallery (up to six more screenshots) come from its sources; update_project's "overrides" sets any of them by
hand: a value, an empty string to leave it empty, or null to hand it back to its sources.
site_url or github_repo "none" turns off a site or repository a source names; "" follows the sources. link_to says where the
project's buttons go: its page here, its site, GitHub, or a custom address.
sync_projects asks GitHub and every site again; get_job shows how it went.

The site around the projects is one JSON document with a draft and a live copy.
Every change goes to the draft; nothing is public until publish_site. Before editing,
call get_site_schema to learn the fields and section types (the showcase and project
grid sections show the projects; the blog section shows a feed), then get_site or
list_sections. A showcase's layout is rows of 1 to 4 surfaces: a preset, or
{"layout": "custom", "rows": "1 3 2", "repeat": "all"} for one wide, three across, two
side by side, again and again. Prefer update_section and update_site (JSON merge patches) over
replace_site. Images must be uploaded first (upload_media), then referenced by the
/media/... address it returns. preview_site shows the draft's text before publishing."""


# ———————————————————————————— Tools ————————————————————————————

def _obj(props: dict, required: list | None = None) -> dict:
    out = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        out["required"] = required
    return out


S = {"type": "string"}
I = {"type": "integer"}
B = {"type": "boolean"}

POST_FIELDS = {
    "type": {"type": "string", "enum": ["post", "page"]}, "title": S, "slug": S, "html": S, "lexical": S,
    "status": {"type": "string", "enum": ["draft", "published", "scheduled"]}, "published_at": S, "featured": B,
    "tags": {"type": "array", "items": {}}, "authors": {"type": "array", "items": {}},
    "custom_excerpt": S, "feature_image": S, "feature_image_alt": S, "feature_image_caption": S,
    "meta_title": S, "meta_description": S, "canonical_url": S, "og_image": S, "og_title": S, "og_description": S,
    "twitter_image": S, "twitter_title": S, "twitter_description": S, "codeinjection_head": S,
    "codeinjection_foot": S, "show_title_and_feature_image": B,
}
TAG_FIELDS = {k: S for k in ("name", "slug", "description", "feature_image", "accent_color", "meta_title",
                             "meta_description", "og_image", "og_title", "og_description", "twitter_image",
                             "twitter_title", "twitter_description", "canonical_url", "codeinjection_head",
                             "codeinjection_foot")}
AUTHOR_FIELDS = {k: S for k in ("name", "slug", "email", "profile_image", "cover_image", "bio", "website",
                                "location", "facebook", "twitter", "meta_title", "meta_description")}

# name: (description, input schema, method, path template, how to build the body, read-only?, destructive?)
TOOLS = {
    "get_site": ("Read the site document: the draft (default) or the live version.",
                 _obj({"version": {"type": "string", "enum": ["draft", "live"]}}),
                 "GET", "/site?version={version}", None, True, False),
    "get_site_schema": ("The site document's fields and section types, with labels, limits and defaults. Read this before editing.",
                        _obj({}), "GET", "/site/schema", None, True, False),
    "update_site": ("Change the draft with a JSON merge patch (RFC 7396): objects merge, null removes a key, lists are replaced whole. "
                    "For one section, update_section is simpler.",
                    _obj({"patch": {"type": "object", "description": "For example {\"app\": {\"name\": \"Gnomish\"}}"}}, ["patch"]),
                    "PATCH", "/site", "patch", False, False),
    "replace_site": ("Replace the whole draft document. Fields left out take their defaults.",
                     _obj({"document": {"type": "object"}}, ["document"]), "PUT", "/site", "document", False, True),
    "list_sections": ("The draft homepage's sections, in order, with their ids and types.",
                      _obj({}), "GET", "/site/sections", None, True, False),
    "get_section": ("One section of the draft, every field.", _obj({"id": S}, ["id"]),
                    "GET", "/site/sections/{id}", None, True, False),
    "update_section": ("Change fields of one section in the draft (a merge patch). \"enabled\": false hides it.",
                       _obj({"id": S, "values": {"type": "object"}}, ["id", "values"]),
                       "PATCH", "/site/sections/{id}", "values", False, False),
    "add_section": ("Add a section to the draft. type is one of the section types in get_site_schema.",
                    _obj({"type": S, "after": {"type": "string", "description": "The id of the section to insert after"},
                          "position": {"type": "integer", "description": "0 puts it first"},
                          "id": S, "values": {"type": "object"}}, ["type"]),
                    "POST", "/site/sections", "*", False, False),
    "delete_section": ("Remove a section from the draft.", _obj({"id": S}, ["id"]),
                       "DELETE", "/site/sections/{id}", None, False, True),
    "reorder_sections": ("Set the order of the draft's sections. ids must list every section once.",
                         _obj({"ids": {"type": "array", "items": S}}, ["ids"]), "POST", "/site/sections/order", "*", False, False),
    "preview_site": ("The draft homepage as visitors would read it, as plain text.",
                     _obj({}), "GET", "/site/preview", None, True, False),
    "get_site_status": ("Who sees the site (published, maintenance, unpublished or off) and the text of the "
                        "maintenance, coming-soon and off pages.", _obj({}), "GET", "/site/status", None, True, False),
    "set_site_status": ("Put the site in maintenance, unpublish it, turn it off (a short page or a redirect), "
                        "or publish it again, and change the text visitors see meanwhile.",
                        _obj({"status": {"type": "string", "enum": list(site.STATUSES)},
                              "pages": {"type": "object", "description": "{\"maintenance\": {\"title\", \"message\", "
                                        "\"until\" (ISO 8601), \"updates_note\"}, \"unpublished\": {\"title\", \"message\"}, "
                                        "\"off\": {\"title\", \"message\", \"redirect\" (https address or empty), "
                                        "\"install_note\"}}"}}),
                        "PATCH", "/site/status", "*", False, False),
    "publish_site": ("Make the draft live.", _obj({"note": {"type": "string", "description": "What changed, for the history"}}),
                     "POST", "/site/publish", "*", False, False),
    "discard_draft": ("Throw away the draft's changes and go back to the live version.", _obj({}),
                      "POST", "/site/discard", "*", False, True),
    "list_revisions": ("Published versions of the site, newest first.", _obj({}), "GET", "/site/revisions", None, True, False),
    "restore_revision": ("Put a published version back in the draft (publish it afterwards).", _obj({"id": I}, ["id"]),
                         "POST", "/site/revisions/{id}/restore", "*", False, False),
    "list_media": ("Uploaded images and fonts, with the /media/... address to use in the site.",
                   _obj({"kind": {"type": "string", "enum": ["image", "font"]}}), "GET", "/media?kind={kind}", None, True, False),
    "upload_media": ("Upload an image or a font, base64-encoded. Returns its /media/... address.",
                     _obj({"filename": S, "data_base64": S, "alt": S}, ["filename", "data_base64"]),
                     "POST", "/media", "*", False, False),
    "update_media": ("Change an upload's description (alt text) or name.", _obj({"id": I, "alt": S, "name": S}, ["id"]),
                     "PATCH", "/media/{id}", "*", False, False),
    "delete_media": ("Delete an upload the site no longer uses.", _obj({"id": I}, ["id"]),
                     "DELETE", "/media/{id}", None, False, True),
    "list_projects": ("Every project, in order, with what it shows and where each value came from, and the "
                      "removed ones (restore_project brings one back).", _obj({}), "GET", "/projects", None, True, False),
    "get_project": ("One project, every field.", _obj({"id": I}, ["id"]), "GET", "/projects/{id}", None, True, False),
    "add_project": ("Add a project from its GitHub repository (owner/name) or its site's address, or both. A sync "
                    "starts at once and fills in its name, icon, colors and the rest.",
                    _obj({"github_repo": S, "site_url": S, "slug": S, "featured": B, "visible": B}),
                    "POST", "/projects", "*", False, False),
    "update_project": ("Change a project: its address here (slug), whether it is shown (visible) and gets a big "
                       "surface (featured), its repository, its site, where its buttons go (link_to: page, site, "
                       "github or custom, with link_url), and overrides: name, tagline, headline, description "
                       "(Markdown), icon, color, color_dark, screenshot, screenshot_dark, and gallery: a list of "
                       "up to six picture addresses, shown under the screenshot ([] shows none). An override of \"\" leaves "
                       "the field empty (color_dark \"\" uses color in both modes); null hands it back to the project's sources. site_url or github_repo "
                       "\"none\" turns off what a source names; \"\" follows the sources. release_branch "
                       "takes the version and releases only from that branch of the repository (see "
                       "list_project_branches); \"\" is every branch.",
                       _obj({"id": I, "slug": S, "visible": B, "featured": B, "github_repo": S, "release_branch": S,
                             "site_url": S, "link_to": {"type": "string", "enum": ["page", "site", "github", "custom"]},
                             "link_url": S, "overrides": {"type": "object"}}, ["id"]),
                       "PATCH", "/projects/{id}", "*", False, False),
    "remove_project": ("Take a project off the Hub. It is kept as removed, so the automatic import leaves it be.",
                       _obj({"id": I}, ["id"]), "DELETE", "/projects/{id}", None, False, True),
    "restore_project": ("Bring a removed project back.", _obj({"id": I}, ["id"]),
                        "POST", "/projects/{id}/restore", "*", False, False),
    "reorder_projects": ("Set the projects' order. ids lists every project once.",
                         _obj({"ids": {"type": "array", "items": I}}, ["ids"]), "POST", "/projects/order", "*", False, False),
    "sync_projects": ("Ask GitHub and every project's site for changes, look for new repositories and read the "
                      "blog feeds. Runs as a job; see get_job.", _obj({}), "POST", "/sync", "*", False, False),
    "sync_project": ("Ask one project's repository and site for changes.", _obj({"id": I}, ["id"]),
                     "POST", "/projects/{id}/sync", "*", False, False),
    "list_project_branches": ("The branches of a project's repository, its default one first, for update_project's "
                              "release_branch.", _obj({"id": I}, ["id"]), "GET", "/projects/{id}/branches", None,
                              True, False),
    "list_project_images": ("Pictures to set as a project's icon or screenshots (for: icon, screenshot, "
                            "screenshot_dark or gallery): what its sources offer, the pictures in its repository "
                            "likeliest first, then every other one. Set one with update_project, "
                            "overrides.<field> = its url (for gallery, a list of urls).",
                            _obj({"id": I, "for": {"type": "string", "enum": ["icon", "screenshot", "screenshot_dark",
                                                                             "gallery"]}},
                                 ["id"]), "GET", "/projects/{id}/images?for={for}", None, True, False),
    "list_posts": ("Blog posts, or pages with type=page, newest first with scheduled and drafts on top. Filters: "
                   "status (draft, published, scheduled, featured), tag and author (slugs), q (words in the title), "
                   "order (newest, oldest, updated), page (50 a page). Content is left out; get_post has it.",
                   _obj({"type": {"type": "string", "enum": ["post", "page"]}, "status": S, "tag": S, "author": S,
                         "q": S, "order": S, "page": I}),
                   "GET", "/posts?type={type}&status={status}&tag={tag}&author={author}&q={q}&order={order}&page={page}",
                   None, True, False),
    "get_post": ("One post or page, every field: its editor document (lexical), its HTML and its settings.",
                 _obj({"id": I}, ["id"]), "GET", "/posts/{id}", None, True, False),
    "create_post": ("Write a post (or a page with type=page), a draft unless status says otherwise. Give the "
                    "content as html (the editor opens it from that) or as a Lexical document. tags and authors "
                    "are lists of names, slugs or {\"id\"}; a new tag name makes the tag; the first tag is the "
                    "primary one. status published publishes now (or at published_at, to backdate); scheduled "
                    "needs a future published_at (ISO 8601).", _obj(POST_FIELDS),
                    "POST", "/posts", "*", False, False),
    "update_post": ("Change a post or page: any field create_post takes. Publishing, scheduling and unpublishing "
                    "are a change of status.", _obj({"id": I, **POST_FIELDS}, ["id"]),
                    "PATCH", "/posts/{id}", "*", False, False),
    "delete_post": ("Delete a post or page and its history, for good.", _obj({"id": I}, ["id"]),
                    "DELETE", "/posts/{id}", None, False, True),
    "copy_post": ("Make a draft copy of a post, \"(Copy)\" after its title.", _obj({"id": I}, ["id"]),
                  "POST", "/posts/{id}/copy", "*", False, False),
    "list_post_revisions": ("A post's saved versions, newest first.", _obj({"id": I}, ["id"]),
                            "GET", "/posts/{id}/revisions", None, True, False),
    "restore_post_revision": ("Put a saved version of a post back (its title, content and feature image).",
                              _obj({"id": I, "revision_id": I}, ["id", "revision_id"]),
                              "POST", "/posts/{id}/revisions/{revision_id}/restore", "*", False, False),
    "list_tags": ("The blog's tags, with how many published posts each has. A name starting with # is internal: "
                  "never shown on the site.", _obj({}), "GET", "/tags", None, True, False),
    "create_tag": ("Make a tag.", _obj(TAG_FIELDS, ["name"]), "POST", "/tags", "*", False, False),
    "update_tag": ("Change a tag: its name, address (slug), description, image, color and sharing settings.",
                   _obj({"id": I, **TAG_FIELDS}, ["id"]), "PATCH", "/tags/{id}", "*", False, False),
    "delete_tag": ("Delete a tag; posts keep their other tags.", _obj({"id": I}, ["id"]),
                   "DELETE", "/tags/{id}", None, False, True),
    "list_authors": ("The blog's authors: the accounts here that write, and bylines of their own (guests, or "
                     "authors brought over from Ghost).", _obj({}), "GET", "/authors", None, True, False),
    "create_author": ("Make a byline that isn't an account here.", _obj(AUTHOR_FIELDS, ["name"]),
                      "POST", "/authors", "*", False, False),
    "update_author": ("Change an author's profile: name, address (slug), picture, cover, bio, website, location, "
                      "social links.", _obj({"id": I, **AUTHOR_FIELDS}, ["id"]), "PATCH", "/authors/{id}", "*", False, False),
    "import_ghost": ("Bring a Ghost blog's authors, tags, posts and pages over, with its pictures copied into "
                     "Media: site is its address, key an Admin API key (Ghost's Settings → Integrations). Runs as "
                     "a job; see get_job. Running it again updates what it brought over.",
                     _obj({"site": S, "key": S}, ["site", "key"]), "POST", "/import/ghost", "*", False, False),
    "list_github_repos": ("The GitHub account's repositories, with which are already projects.",
                          _obj({"user": S}), "GET", "/github/repos?user={user}", None, True, False),
    "get_hub_settings": ("The GitHub account, the automatic import, webhooks, the public address and how often "
                         "the Hub syncs.", _obj({}), "GET", "/hub/settings", None, True, False),
    "update_hub_settings": ("Change the GitHub account (github_user), its token, the automatic import (github_auto: "
                            "off, topic or all, and github_topic), webhooks, the public address or how often to "
                            "sync (worker_minutes).",
                            _obj({"github_user": S, "github_token": S, "github_auto": {"type": "string", "enum": ["off", "topic", "all"]},
                                  "github_topic": S, "github_webhooks": B, "public_url": S, "worker_minutes": I}),
                            "PATCH", "/hub/settings", "*", False, False),
    "get_job": ("A job's status and log.", _obj({"id": I}, ["id"]), "GET", "/jobs/{id}", None, True, False),
}


def tool_list() -> list[dict]:
    out = []
    for name, (desc, schema, method, _path, _body, read_only, destructive) in TOOLS.items():
        out.append({
            "name": name, "description": desc, "inputSchema": schema,
            "annotations": {"readOnlyHint": read_only, "destructiveHint": destructive, "openWorldHint": False},
        })
    return out


def _path(template: str, args: dict) -> str:
    path, _, query = template.partition("?")

    def fill(m):
        value = args.get(m.group(1))
        if value is None:
            raise ValueError(f'"{m.group(1)}" is required.')
        return str(value)

    path = re.sub(r"\{(\w+)\}", fill, path)
    if query:
        pairs = []
        for part in query.split("&"):
            key, _, ref = part.partition("=")
            value = args.get(ref.strip("{}"))
            if value is not None and value != "":
                pairs.append(f"{key}={value}")
        if pairs:
            path += "?" + "&".join(pairs)
    return "/api/v1" + path


def call_tool(name: str, args: dict, auth: str) -> tuple[str, bool]:
    if name not in TOOLS:
        raise KeyError(name)
    _desc, _schema, method, template, body_spec, _ro, _d = TOOLS[name]
    try:
        path = _path(template, args)
    except ValueError as err:
        return str(err), True
    if body_spec == "*":
        body = {k: v for k, v in args.items() if f"{{{k}}}" not in template}
    elif body_spec == "generate":
        body = {"action": "generate", **args}
    elif body_spec:
        body = args.get(body_spec)
    else:
        body = None
    client = current_app.test_client()
    kwargs = {"headers": {"Authorization": auth, "Accept": "application/json"}}
    if body is not None:
        kwargs["json"] = body
    resp = client.open(path, method=method, **kwargs)
    if name == "preview_site" and resp.status_code == 200:
        text = strip_tags(resp.get_data(as_text=True))
        return re.sub(r"\n{3,}", "\n\n", text).strip()[:30000], False
    try:
        data = resp.get_json()
    except Exception:
        data = None
    if name == "get_site_schema" and isinstance(data, dict):
        data["icons"] = sorted(data.get("icons", {}))   # names are enough; the SVG is noise here
    text = json.dumps(data if data is not None else {"status": resp.status_code}, indent=1, ensure_ascii=False)
    return text, resp.status_code >= 400


# ———————————————————————————— The transport ————————————————————————————

def _rpc_error(msg_id, code: int, message: str, status: int = 200):
    return jsonify(jsonrpc="2.0", id=msg_id, error={"code": code, "message": message}), status


def _unauthorized(message: str):
    resp = jsonify(jsonrpc="2.0", id=None, error={"code": -32001, "message": message})
    resp.status_code = 401
    resp.headers["WWW-Authenticate"] = 'Bearer realm="Flatout Hub", error="invalid_token"'
    return resp


@bp.route("/mcp", methods=["POST"])
def endpoint():
    # Browsers send Origin; a page on another site must not reach this
    # endpoint through a visitor's browser (DNS rebinding).
    origin = request.headers.get("Origin")
    if origin and re.sub(r"^https?://", "", origin).rstrip("/") != request.host:
        return Response("Origin not allowed.", status=403)
    token = token_from_header()
    if token is None:
        return _unauthorized("Send an API token: Authorization: Bearer <token>. Tokens are made in the Hub's admin under API and agents.")
    if resolve_token(token) is None:
        return _unauthorized("This API token is unknown, revoked or expired.")
    msg = request.get_json(silent=True)
    if isinstance(msg, list):
        return _rpc_error(None, -32600, "Batches aren't supported; send one message per request.", 400)
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or "method" not in msg:
        return _rpc_error(msg.get("id") if isinstance(msg, dict) else None, -32600, "Not a JSON-RPC 2.0 message.", 400)
    method, msg_id, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if msg_id is None:
        # A notification (initialized, cancelled): acknowledged, no answer.
        return Response(status=202)

    if method == "initialize":
        asked = params.get("protocolVersion")
        version = asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
        result = {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "flatout-hub", "title": "Flatout Hub", "version": __version__},
            "instructions": INSTRUCTIONS,
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": tool_list()}
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return _rpc_error(msg_id, -32602, "arguments must be an object.")
        try:
            text, is_error = call_tool(name, args, request.headers["Authorization"])
        except KeyError:
            return _rpc_error(msg_id, -32602, f"There is no tool called {name}.")
        result = {"content": [{"type": "text", "text": text}], "isError": is_error}
    else:
        return _rpc_error(msg_id, -32601, f"{method} isn't supported.")
    return jsonify(jsonrpc="2.0", id=msg_id, result=result)


@bp.route("/mcp", methods=["GET", "DELETE"])
def no_stream():
    """No server-initiated stream and no sessions to end."""
    return Response("This MCP server answers POST requests only.", status=405, headers={"Allow": "POST"})
