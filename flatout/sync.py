"""Keeping the projects up to date.

A sync reads each project's GitHub repository (details, releases, README)
and its own site (a Flatout site's app card, or any page's head), stores what
they say in ``Project.synced`` and leaves what the owner set by hand alone.
With a GitHub account set it also finds new repositories to list, and with a
token it can add the Hub's webhook to each, so a push shows up within
seconds instead of at the next scheduled sync.

It runs as a job (jobs.HANDLERS["sync"]): on a schedule (worker.py), when a
webhook arrives (hooks.py), and when someone asks (the API).
"""
from __future__ import annotations

import json
from types import SimpleNamespace

from . import feeds, fetch, github, projects, sitecard
from .models import Project, db, end_worker_transaction, get_setting, utcnow

AUTO_MODES = ("off", "topic", "all")
DEFAULT_TOPIC = "flatout-hub"


def sync_all(lines: list, discover: bool = True) -> None:
    if discover:
        try:
            _discover(lines)
        except fetch.FetchError as err:
            lines.append(f"GitHub: {err}")
    for pid in [p.id for p in projects.ordered(visible_only=False)]:
        sync_project_id(pid, lines)
    feeds.refresh(lines)
    _webhooks(lines)


def sync_project_id(project_id: int, lines: list) -> None:
    p = db.session.get(Project, project_id)
    if p is None or p.removed:
        lines.append(f"Project {project_id} is gone.")
        return
    sync_project(p, lines)


def sync_project(p: Project, lines: list) -> None:
    """Refresh one project from its sources. Each source's last answer is
    kept when it can't be reached this time: a site that is down for a
    minute shouldn't empty its project. The fetches work on a copy of what
    they need, with no transaction open, so requests can write meanwhile."""
    pid = p.id
    snap = SimpleNamespace(github_repo=p.github_repo, flatout_url=p.flatout_url, synced=p.synced)
    branch = p.release_branch
    synced, etags, errors = projects.loads(p.synced), projects.loads(p.etags), []
    end_worker_transaction()
    repo = projects.github_repo(snap, synced.get("site", {}))
    if repo:
        _github_part(repo, synced, etags, errors, branch)
    site = projects.site_url(snap, synced.get("github", {}))
    if site:
        _site_part(site, synced, etags, errors)
    else:
        synced.pop("site", None)
    newly_known = projects.github_repo(snap, synced.get("site", {}))
    if newly_known and newly_known != repo:
        _github_part(newly_known, synced, etags, errors, branch)
    p = db.session.get(Project, pid)
    if p is None:
        return
    p.synced, p.etags = json.dumps(synced), json.dumps(etags)
    p.synced_at, p.sync_error = utcnow(), "; ".join(errors)
    db.session.commit()
    name = projects.view(p)["name"]
    lines.append(f"{name}: " + ("; ".join(errors) if errors else "up to date"))


def _github_part(repo: str, synced: dict, etags: dict, errors: list, branch: str = "") -> None:
    if (synced.get("readme") or {}).get("format") != github.README_FORMAT:
        etags.pop(f"{github.API}/repos/{repo}/readme", None)      # fetch it again in the new shape
    steps = (("github", lambda: github.repo(repo, etags)),
             ("releases", lambda: _releases(repo, branch, synced, etags)),
             ("readme", lambda: github.readme(repo, synced.get("github", {}).get("default_branch", "main"), etags)))
    for key, step in steps:
        try:
            synced[key] = step()
        except fetch.Unchanged:
            pass
        except fetch.FetchError as err:
            if err.status == 404 and key == "readme":
                synced.pop("readme", None)
            elif err.status == 404 and key == "github":
                errors.append(f"GitHub has no repository {repo}")
                return
            elif err.status in (403, 429):
                errors.append("GitHub's rate limit was reached; a token raises it")
                return
            else:
                errors.append(str(err))
    _tree_icon_part(repo, synced, etags, errors)


def _releases(repo: str, branch: str, synced: dict, etags: dict) -> list[dict]:
    """The repository's releases, or only those on one branch. Which are on
    it can change with any push (a merge brings in another branch's), so
    after one the list is read again even if it is the same."""
    seen, url = synced.get("releases_of") or {}, github.releases_url(repo, branch)
    of = {"repo": repo, "branch": branch}
    same = all(seen.get(k, "") == v for k, v in of.items())
    if branch:
        of["pushed_at"] = synced.get("github", {}).get("pushed_at", "")
    if not same or seen.get("pushed_at", "") != of.get("pushed_at", ""):
        etags.pop(url, None)
    try:
        if branch:
            found, of["ids"] = github.branch_releases(repo, branch, seen.get("ids", []) if same else [], etags)
        else:
            found = github.releases(repo, etags)
    except fetch.FetchError:
        etags.pop(url, None)      # the list came but not what is on the branch: ask for both next time
        raise
    synced["releases_of"] = of
    return found


def _tree_icon_part(repo: str, synced: dict, etags: dict, errors: list) -> None:
    """Without an icon at the top of its README, look through the
    repository's files for one, again only after something was pushed."""
    gh = synced.get("github", {})
    if (synced.get("readme") or {}).get("icon"):
        synced.pop("tree", None)
        return
    seen = synced.get("tree") or {}
    if seen.get("repo") == repo and seen.get("pushed_at") == gh.get("pushed_at"):
        return
    try:
        found = github.tree_icon(repo, gh.get("default_branch", "main"), etags)
    except fetch.Unchanged:
        found = {k: seen.get(k, "") for k in ("icon", "opaque")}
    except fetch.FetchError as err:
        if err.status not in (403, 404, 409, 429):    # 409: an empty repository
            errors.append(str(err))
        return
    synced["tree"] = dict(found, repo=repo, pushed_at=gh.get("pushed_at", ""))


def _site_part(site: str, synced: dict, etags: dict, errors: list) -> None:
    try:
        synced["site"] = sitecard.read(site, etags)
    except fetch.Unchanged:
        pass
    except fetch.FetchError as err:
        errors.append(str(err))


def auto_mode() -> str:
    mode = get_setting("github_auto") or "topic"
    return mode if mode in AUTO_MODES else "topic"


def auto_topic() -> str:
    return (get_setting("github_topic") or DEFAULT_TOPIC).strip().lower()


def wanted(repo: dict) -> bool:
    """Whether the automatic import lists a repository."""
    if repo["fork"] or repo["archived"] or repo["private"]:
        return False
    mode = auto_mode()
    return mode == "all" or (mode == "topic" and auto_topic() in repo["topics"])


def _discover(lines: list) -> None:
    owner = github.account()
    if not owner or auto_mode() == "off":
        return
    end_worker_transaction()
    repos = github.list_repos(owner)
    known = set().union(*(projects.repo_names(p) for p in Project.query.all()))
    pages = {pg["slug"] for pg in _page_slugs()}
    for r in repos:
        if not wanted(r) or r["full_name"].lower() in known:
            continue
        add_from_repo(r, pages)
        lines.append(f"Found {r['full_name']} on GitHub and added it.")
    db.session.commit()


def add_from_repo(r: dict, page_slugs: set[str], who_added: str = "github") -> Project:
    p = Project(slug=projects.free_slug(r["name"], page_slugs), github_repo=r["full_name"], origin=who_added,
                position=projects.next_position(), visible=True, featured=True,
                synced=json.dumps({"github": r}))
    db.session.add(p)
    db.session.flush()
    return p


def _page_slugs() -> list[dict]:
    from . import site
    return site.get("live").get("pages", [])


def _webhooks(lines: list) -> None:
    """With a token and a public address, give each project's repository
    the Hub's webhook, once."""
    from . import hooks
    if get_setting("github_webhooks") != "1" or not github.token():
        return
    base = (get_setting("public_url") or "").rstrip("/")
    if not base.startswith("https://"):
        lines.append("Webhooks: set the Hub's public address (https://) under Settings first.")
        return
    todo = []
    for p in projects.ordered(visible_only=False):
        synced = projects.loads(p.synced)
        repo = projects.github_repo(p, synced.get("site", {}))
        if repo and synced.get("webhook") != repo:
            todo.append((p.id, repo))
    secret = hooks.github_secret()
    end_worker_transaction()
    for pid, repo in todo:
        try:
            lines.append(f"{repo}: " + github.ensure_webhook(repo, base + "/hooks/github", secret))
            p = db.session.get(Project, pid)
            synced = projects.loads(p.synced)
            synced["webhook"] = repo
            p.synced = json.dumps(synced)
            db.session.commit()
        except fetch.FetchError as err:
            lines.append(f"{repo}: {err}")
