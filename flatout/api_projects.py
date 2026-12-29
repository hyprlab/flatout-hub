"""The API's project endpoints, on the same blueprint as api.py.

Projects are rows, not part of the site document: they change on their own
whenever a sync finds something new, and a draft of them would only be in
the way. A change made here shows on the site at once.
"""
from __future__ import annotations

import json
import re

from flask import g, jsonify, request

from . import fetch, github, jobs, projects, site, sync
from .api import ApiError, _job_json, _missing, body, bp, needs
from .models import Job, Project, db, get_setting, int_setting, set_setting


def _page_slugs() -> set[str]:
    return {p["slug"] for name in ("live", "draft") for p in site.get(name).get("pages", [])}


def _project_json(p: Project) -> dict:
    out = projects.view(p)
    bare = projects.view(p, sources_only=True)
    out["sources"] = {k: bare[k] for k in projects.EDITABLE} | projects.link_sources(p)
    job = Job.query.filter_by(project_id=p.id).order_by(Job.id.desc()).first()
    out["job"] = _job_json(job, with_log=False) if job else None
    return out


def _get(project_id: int) -> Project:
    p = db.session.get(Project, project_id)
    if p is None or p.removed:
        _missing("project")
    return p


def _queue(project_id: int | None = None, discover: bool = False) -> Job:
    return jobs.pending("sync", project_id) or jobs.enqueue(
        "sync", {"discover": discover}, g.actor, project_id=project_id)


@bp.route("/projects")
@needs("read")
def projects_list():
    rows = Project.query.order_by(Project.position, Project.id).all()
    running = Job.query.filter(Job.kind == "sync", Job.project_id.is_(None),
                               Job.status.in_(("queued", "running"))).order_by(Job.id).first()
    return jsonify(projects=[_project_json(p) for p in rows if not p.removed],
                   removed=[{"id": p.id, "name": projects.view(p)["name"], "github_repo": p.github_repo}
                            for p in rows if p.removed],
                   sync=_job_json(running, with_log=False) if running else None)


@bp.route("/projects/<int:project_id>")
@needs("read")
def project_get(project_id):
    return jsonify(project=_project_json(_get(project_id)))


def _apply(p: Project, data: dict) -> None:
    """Check every change first, then make them all: a request with one bad
    field changes nothing."""
    unknown = set(data) - {"slug", "visible", "featured", "github_repo", "release_branch", "site_url", "link_to",
                           "link_url", "overrides"}
    if unknown:
        raise ApiError(400, f"Not a project field: {', '.join(sorted(unknown))}.")
    errors = []
    if "slug" in data:
        problem = projects.slug_problem(str(data["slug"] or ""), p.id, _page_slugs())
        if problem:
            errors.append({"path": "$.slug", "message": problem})
    for key in ("visible", "featured"):
        if key in data and not isinstance(data[key], bool):
            errors.append({"path": f"$.{key}", "message": "expected true or false"})
    repo = str(data.get("github_repo", p.github_repo) or "").strip()
    repo = repo if repo == projects.NONE else github.repo_from_url(repo) or repo
    if repo and repo != projects.NONE and not github.REPO_RE.match(repo):
        errors.append({"path": "$.github_repo", "message": "owner/name, or the repository's github.com address"})
    branch = str(data.get("release_branch", p.release_branch) or "").strip()
    if branch and not github.BRANCH_RE.match(branch):
        errors.append({"path": "$.release_branch", "message": "a branch of the repository, or empty for every branch"})
    url = str(data.get("site_url", p.flatout_url) or "").strip().rstrip("/")
    if url and url != projects.NONE and not re.match(r"^https?://[^\s/]+(/\S*)?$", url):
        errors.append({"path": "$.site_url", "message": "an address starting with https://"})
    link_to = data.get("link_to", p.link_to)
    if link_to not in projects.LINK_TO:
        errors.append({"path": "$.link_to", "message": "one of: " + ", ".join(projects.LINK_TO)})
    link_url = str(data.get("link_url", p.link_url) or "").strip()
    if link_url and not re.match(r"^(https?://\S+|/\S*)$", link_url):
        errors.append({"path": "$.link_url", "message": "an address starting with https:// or /"})
    overrides = projects.loads(p.overrides)
    if "overrides" in data:
        if not isinstance(data["overrides"], dict):
            errors.append({"path": "$.overrides", "message": "expected an object"})
        else:
            cleaned, problems = projects.clean_overrides(data["overrides"])
            errors += problems
            overrides = {k: v for k, v in overrides.items() if k not in data["overrides"]} | cleaned
    if errors:
        raise ApiError(422, "Some fields need another look.", errors)
    if "slug" in data:
        p.slug = data["slug"]
    for key in ("visible", "featured"):
        if key in data:
            setattr(p, key, data[key])
    before = projects.github_repo(p).lower()
    p.github_repo, p.flatout_url, p.link_to, p.link_url = repo, url, link_to, link_url
    if "release_branch" not in data and projects.github_repo(p).lower() != before:
        branch = ""      # another repository, whose branches are its own
    p.release_branch = branch
    p.overrides = json.dumps(overrides)


@bp.route("/projects", methods=["POST"])
@needs("projects")
def projects_create():
    """{"github_repo": "owner/name"} or {"site_url": "https://…"}, or both,
    plus any field PATCH takes. A sync starts at once and fills in the rest."""
    data = body()
    if not (data.get("github_repo") or data.get("site_url")):
        raise ApiError(400, "Name a GitHub repository (owner/name) or the project's site address.")
    wanted = data.get("slug") or github.repo_from_url(str(data.get("github_repo") or "")).split("/")[-1] \
        or str(data.get("github_repo") or "").split("/")[-1] \
        or re.sub(r"^https?://(www\.)?|\..*$", "", str(data.get("site_url") or ""))
    p = Project(slug=projects.free_slug(wanted, _page_slugs()), position=projects.next_position())
    _apply(p, {k: v for k, v in data.items() if k != "slug"})
    if p.github_repo and p.github_repo != projects.NONE and \
            Project.query.filter(db.func.lower(Project.github_repo) == p.github_repo.lower()).first():
        raise ApiError(409, f"{p.github_repo} is already a project.")
    db.session.add(p)
    db.session.commit()
    _queue(p.id)
    return jsonify(project=_project_json(p)), 201


@bp.route("/projects/<int:project_id>", methods=["PATCH"])
@needs("projects")
def project_update(project_id):
    p = _get(project_id)
    before = (p.github_repo, p.flatout_url, p.release_branch)
    _apply(p, body())
    db.session.commit()
    if (p.github_repo, p.flatout_url, p.release_branch) != before:
        _queue(p.id)
    return jsonify(project=_project_json(p))


@bp.route("/projects/<int:project_id>", methods=["DELETE"])
@needs("projects")
def project_delete(project_id):
    """Takes the project off the Hub. It is kept as removed, so the automatic
    import doesn't bring it back, and POST …/restore undoes it."""
    p = _get(project_id)
    p.removed = True
    db.session.commit()
    return jsonify(removed=p.id)


@bp.route("/projects/<int:project_id>/restore", methods=["POST"])
@needs("projects")
def project_restore(project_id):
    p = db.session.get(Project, project_id) or _missing("project")
    p.removed = False
    p.position = projects.next_position()
    db.session.commit()
    return jsonify(project=_project_json(p))


@bp.route("/projects/order", methods=["POST"])
@needs("projects")
def projects_order():
    ids = body().get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise ApiError(400, "Send {\"ids\": [3, 1, 2]}, every project's id in the new order.")
    rows = {p.id: p for p in Project.query.filter_by(removed=False)}
    if set(ids) != set(rows):
        raise ApiError(400, "List every project once.")
    for n, pid in enumerate(ids, 1):
        rows[pid].position = n
    db.session.commit()
    return jsonify(ids=ids)


@bp.route("/projects/<int:project_id>/sync", methods=["POST"])
@needs("projects")
def project_sync(project_id):
    return jsonify(job=_job_json(_queue(_get(project_id).id))), 202


@bp.route("/projects/<int:project_id>/branches")
@needs("read")
def project_branches(project_id):
    """The branches of a project's repository, its default one first, to
    choose where its version and releases come from (release_branch)."""
    p = _get(project_id)
    repo = projects.github_repo(p)
    if not repo:
        return jsonify(repo="", branches=[])
    try:
        names = github.branches(repo)
    except fetch.FetchError as err:
        raise ApiError(502, "GitHub's rate limit was reached; a token raises it." if err.status in (403, 429)
                       else f"The repository's branches couldn't be listed: {err}")
    default = projects.loads(p.synced).get("github", {}).get("default_branch")
    return jsonify(repo=repo, branches=sorted(names, key=lambda n: (n != default, n.lower())))


IMAGE_FIELDS = ("icon", "screenshot", "screenshot_dark", "gallery")
LIKELY_KEPT, OTHERS_KEPT = 24, 400


@bp.route("/projects/<int:project_id>/images")
@needs("read")
def project_images(project_id):
    """Pictures to choose from for a project's icon or screenshots
    (?for=icon|screenshot|screenshot_dark|gallery): what its sources offer, the
    pictures in its repository likeliest first, and every other picture
    there."""
    p = _get(project_id)
    want = request.args.get("for") or "icon"
    if want not in IMAGE_FIELDS:
        raise ApiError(400, "for is icon, screenshot, screenshot_dark or gallery.")
    synced = json.loads(p.synced or "{}")
    gh, site_data = synced.get("github", {}), synced.get("site", {})
    readme, tree = synced.get("readme", {}), synced.get("tree", {})
    flatout_site = site_data.get("kind") == "flatout"
    offered = {
        "icon": [("Its Flatout site", site_data.get("icon") if flatout_site else ""),
                 ("Its README", readme.get("icon")), ("Found in its files", tree.get("icon")),
                 ("Its site's page head", "" if flatout_site else site_data.get("icon"))],
        "screenshot": [("Its Flatout site", site_data.get("screenshot") if flatout_site else ""),
                       ("Its README", readme.get("screenshot")),
                       ("Its site's sharing image", site_data.get("social_image"))],
        "screenshot_dark": [("Its Flatout site", site_data.get("screenshot_dark") if flatout_site else ""),
                            ("Its light screenshot", projects.view(p, sources_only=True)["screenshot"])],
        "gallery": [("Its README", url) for url in (readme.get("gallery") or [])]
                   + [("Its README's first screenshot", readme.get("screenshot"))],
    }[want]
    seen, sources = set(), []
    for label, url in offered:
        if url and url not in seen:
            seen.add(url)
            sources.append({"label": label, "url": url})

    repo = projects.github_repo(p, site_data)
    out = {"for": want, "sources": sources, "repo": repo, "likely": [], "others": [], "error": ""}
    if not repo:
        out["error"] = "No GitHub repository is set, so only what its sources offer is listed."
        return jsonify(out)
    branch = gh.get("default_branch") or "main"
    try:
        paths = github.images(repo, branch)
    except fetch.FetchError as err:
        out["error"] = ("GitHub's rate limit was reached; a token raises it." if err.status in (403, 429)
                        else f"The repository's files couldn't be listed: {err}")
        return jsonify(out)
    ranked = (github._icon_candidates(paths, repo) if want == "icon"
              else github._screenshot_candidates(paths, dark=want == "screenshot_dark"))      # gallery: as a screenshot
    likely = [path for _, path in ranked][:LIKELY_KEPT]
    taken = set(likely)
    out["likely"] = [{"path": path, "url": github.raw_url(repo, branch, path)} for path in likely]
    # Bitmaps before drawings for a screenshot; UI glyph sets last either way.
    def order(path: str):
        glyphs = bool(re.search(r"(^|/)(icons?|glyphs|symbols?|emoji|flags)/", path.lower()))
        drawing = path.lower().endswith(".svg") and want != "icon"
        return glyphs, drawing, path.lower()
    out["others"] = [{"path": path, "url": github.raw_url(repo, branch, path)}
                     for path in sorted(paths, key=order) if path not in taken][:OTHERS_KEPT]
    out["more"] = max(0, len(paths) - len(taken) - OTHERS_KEPT)
    return jsonify(out)


@bp.route("/sync", methods=["POST"])
@needs("projects")
def sync_everything():
    """Sync every project, look for new repositories and read the blog feeds."""
    return jsonify(job=_job_json(_queue(None, discover=True))), 202


# ———————————————————————————— GitHub and the schedule ————————————————————————————

def _settings_json() -> dict:
    from . import hooks
    from .site import base_url
    out = {
        "github_user": github.account(), "has_token": bool(github.token()),
        "github_auto": sync.auto_mode(), "github_topic": sync.auto_topic(),
        "github_webhooks": get_setting("github_webhooks") == "1",
        "public_url": get_setting("public_url") or "", "detected_url": base_url(),
        "worker_minutes": int_setting("worker_minutes", 30),
        "hooks": {"github": base_url() + "/hooks/github", "flatout": base_url() + "/api/v1/hooks/flatout"},
    }
    if getattr(g, "api_user", None) is not None and g.api_user.is_admin and not request.headers.get("Authorization"):
        out["webhook_secret"] = hooks.github_secret()
    return out


@bp.route("/hub/settings")
@needs("read")
def hub_settings_get():
    return jsonify(_settings_json())


@bp.route("/hub/settings", methods=["PATCH"])
@needs("projects")
def hub_settings_set():
    """Any of github_user, github_token (write only; "" removes it),
    github_auto (off, topic, all), github_topic, github_webhooks,
    public_url, worker_minutes (0 to 1440)."""
    data = body()
    unknown = set(data) - {"github_user", "github_token", "github_auto", "github_topic", "github_webhooks",
                           "public_url", "worker_minutes"}
    if unknown:
        raise ApiError(400, f"Not a setting: {', '.join(sorted(unknown))}.")
    changes = {}
    if "github_user" in data:
        user = str(data["github_user"] or "").strip().lstrip("@")
        if user and not re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$", user):
            raise ApiError(400, "github_user is a GitHub user or organization name.")
        changes["github_user"] = user
    if "github_token" in data:
        changes["github_token"] = str(data["github_token"] or "").strip()
    if "github_auto" in data:
        if data["github_auto"] not in sync.AUTO_MODES:
            raise ApiError(400, "github_auto is off, topic or all.")
        changes["github_auto"] = data["github_auto"]
    if "github_topic" in data:
        topic = str(data["github_topic"] or "").strip().lower()
        if topic and not re.match(r"^[a-z0-9][a-z0-9-]{0,49}$", topic):
            raise ApiError(400, "github_topic is a GitHub topic: lower-case letters, digits and dashes.")
        changes["github_topic"] = topic
    if "github_webhooks" in data:
        changes["github_webhooks"] = "1" if data["github_webhooks"] is True else ""
    if "public_url" in data:
        url = str(data["public_url"] or "").strip().rstrip("/")
        if url and not re.match(r"^https?://[^\s/]+(/\S*)?$", url):
            raise ApiError(400, "public_url must start with https:// (or http://).")
        changes["public_url"] = url
    if "worker_minutes" in data:
        try:
            minutes = int(data["worker_minutes"])
        except (TypeError, ValueError):
            raise ApiError(400, "worker_minutes must be a number.")
        if not 0 <= minutes <= 1440:
            raise ApiError(400, "worker_minutes must be between 0 and 1440.")
        changes["worker_minutes"] = str(minutes)
    for key, value in changes.items():
        set_setting(key, value)
    return jsonify(_settings_json())


@bp.route("/github/repos")
@needs("read")
def github_repos():
    """The account's repositories, for choosing which to list."""
    owner = request.args.get("user") or github.account()
    if not owner:
        raise ApiError(400, "Set the GitHub account first.")
    if not github.OWNER_RE.match(owner):
        raise ApiError(400, f"{owner} isn't a GitHub account name.")
    try:
        repos = github.list_repos(owner)
    except fetch.FetchError as err:
        raise ApiError(502, str(err) if err.status != 404 else f"GitHub has no account named {owner}.")
    known = {name: p for p in Project.query.all() for name in projects.repo_names(p)}
    for r in repos:
        p = known.get(r["full_name"].lower())
        r["project_id"] = p.id if p and not p.removed else None
        r["auto"] = sync.wanted(r)
    return jsonify(user=owner, repos=repos)


# ———————————————————————————— For other sites ————————————————————————————

@bp.route("/hooks/flatout", methods=["POST"])
def flatout_ping():
    """Where a Flatout site sends its ping: {hub}/api/v1/hooks/flatout. The
    same as /hooks/flatout."""
    from .hooks import flatout_hook
    return flatout_hook()


@bp.route("/public/projects")
def public_projects():
    """The projects as visitors see them, for a Flatout site's More projects
    menu or anything else. No token needed: it says only what the homepage
    says."""
    from .site import base_url
    base = base_url()
    doc = site.get("live")

    def absolute(url):
        return base + url if url.startswith("/") else url

    # The description is the line the projects menu here shows.
    out = [{"slug": v["slug"], "name": v["name"], "description": v["tagline"] or v["headline"],
            "icon": absolute(v["icon"]) or None,
            "url": absolute(v["href"]), "page": base + v["page_url"], "site": v["site_url"] or None,
            "app_url": v["app_url"] or None,
            "color": v["color"], "featured": v["featured"]}
           for v in projects.public_views()]
    resp = jsonify(hub={"name": doc["app"]["name"], "url": base}, projects=out)
    resp.headers["Access-Control-Allow-Origin"] = "*"
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp
