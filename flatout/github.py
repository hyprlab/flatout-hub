"""What GitHub says about a developer's repositories.

The account (a user or an organization) and an optional token are settings
(Projects > GitHub in the admin, or GITHUB_USER and GITHUB_TOKEN). Without a
token GitHub allows 60 requests an hour, which a handful of projects synced
every half hour fits in, thanks to conditional requests; a token raises it to
5,000 and lets the Hub add webhooks to the repositories for itself.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from flask import current_app

from . import fetch
from .models import get_setting
from .sanitize import sanitize_html

API = "https://api.github.com"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
URL_RE = re.compile(r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?$")
RELEASES_KEPT = 6


def account() -> str:
    return (get_setting("github_user") or current_app.config.get("GITHUB_USER") or "").strip()


def token() -> str:
    return (get_setting("github_token") or current_app.config.get("GITHUB_TOKEN") or "").strip()


def repo_from_url(url: str) -> str:
    """owner/name from a github.com address, or ""."""
    m = URL_RE.match((url or "").strip())
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def _headers() -> dict:
    out = {"X-GitHub-Api-Version": "2022-11-28"}
    if token():
        out["Authorization"] = f"Bearer {token()}"
    return out


def _json(url: str, etags: dict | None = None, accept: str = "application/vnd.github+json"):
    return fetch.get(url, headers=_headers(), etags=etags, accept=accept).json()


def list_repos(owner: str) -> list[dict]:
    """The account's public repositories, newest push first, as repo_info()
    describes them. Forks and archived ones are marked, not left out: the
    import list shows them, and the automatic import skips them."""
    out, page = [], 1
    while page <= 5:     # 500 repositories is plenty for one homepage
        batch = _json(f"{API}/users/{owner}/repos?per_page=100&type=owner&sort=pushed&page={page}")
        out += [repo_info(r) for r in batch]
        if len(batch) < 100:
            break
        page += 1
    return out


def repo_info(r: dict) -> dict:
    """The parts of GitHub's repository object the Hub uses."""
    lic = r.get("license") or {}
    return {
        "full_name": r.get("full_name", ""),
        "name": r.get("name", ""),
        "description": (r.get("description") or "").strip(),
        "html_url": r.get("html_url", ""),
        "homepage": (r.get("homepage") or "").strip(),
        "stars": r.get("stargazers_count", 0),
        "forks": r.get("forks_count", 0),
        "language": r.get("language") or "",
        "topics": r.get("topics") or [],
        "license": lic.get("spdx_id") if lic.get("spdx_id") not in (None, "NOASSERTION") else (lic.get("name") or ""),
        "archived": bool(r.get("archived")),
        "fork": bool(r.get("fork")),
        "private": bool(r.get("private")),
        "default_branch": r.get("default_branch") or "main",
        "pushed_at": r.get("pushed_at") or "",
        "created_at": r.get("created_at") or "",
    }


def repo(full_name: str, etags: dict) -> dict:
    return repo_info(_json(f"{API}/repos/{full_name}", etags))


def releases(full_name: str, etags: dict) -> list[dict]:
    """The newest published releases, drafts left out."""
    found = _json(f"{API}/repos/{full_name}/releases?per_page={RELEASES_KEPT * 2}", etags)
    out = []
    for r in found:
        if r.get("draft"):
            continue
        out.append({"version": (r.get("tag_name") or "").lstrip("v") or r.get("name", ""),
                    "name": r.get("name") or "", "channel": "beta" if r.get("prerelease") else "stable",
                    "published_at": r.get("published_at") or "", "url": r.get("html_url", ""),
                    "notes_md": (r.get("body") or "")[:20000]})
    return out[:RELEASES_KEPT]


def readme(full_name: str, branch: str, etags: dict) -> dict:
    """The README as GitHub renders it, cleaned for the project page, and
    the pictures it opens with: projects often start their README with
    their icon, and a screenshot soon after."""
    html = fetch.get(f"{API}/repos/{full_name}/readme", headers=_headers(), etags=etags,
                     accept="application/vnd.github.html+json").text
    raw = f"https://raw.githubusercontent.com/{full_name}/{branch}/"
    html = re.sub(r'(<img[^>]*?\ssrc=")(?!https?:|//|data:)([^"]+)"',
                  lambda m: f'{m.group(1)}{urljoin(raw, m.group(2).lstrip("./"))}"', html)
    html = re.sub(r'(<a[^>]*?\shref=")(?!https?:|//|#|mailto:)([^"]+)"',
                  lambda m: f'{m.group(1)}https://github.com/{full_name}/blob/{branch}/{m.group(2).lstrip("./")}"',
                  html)
    icon, shot = _pictures(html)
    return {"html": _body(html), "icon": icon, "screenshot": shot}


def _pictures(html: str) -> tuple[str, str]:
    """The README's first small picture (an icon: under 200 px wide, or named
    icon) and its first large bitmap (a screenshot). Badges are left out:
    shields.io and the like are words drawn as pictures, and GitHub serves
    them through its camo proxy, so the original address decides."""
    icon = shot = ""
    for tag in re.findall(r"<img[^>]+>", html):
        src = (re.search(r'\ssrc="([^"]+)"', tag) or [None, ""])[1]
        original = (re.search(r'\sdata-canonical-src="([^"]+)"', tag) or [None, src])[1]
        if not src.startswith("https://") or re.search(r"shields\.io|badge|/workflows/|codecov|badgen|"
                                                       r"buymeacoffee|ko-fi|discord", original, re.I):
            continue
        width = re.search(r'\swidth="(\d+)', tag)
        width = int(width.group(1)) if width else 0
        name = original.rsplit("/", 1)[-1].lower()
        if not icon and not shot and ((0 < width <= 200) or "icon" in name) and "wordmark" not in name:
            icon = src
        elif not shot and (width == 0 or width >= 400) and re.search(r"\.(png|jpe?g|webp|gif)(\?|$)", name):
            shot = src
    return icon, shot


def _body(html: str) -> str:
    """The README without the title block it opens with (the project page
    has its own), sanitized like everything else shown on the site."""
    first_h2 = re.search(r"(?:<div class=\"markdown-heading\"[^>]*>\s*)?<h2", html)
    if first_h2 and re.search(r"<h1", html[:first_h2.start()]):
        html = html[first_h2.start():]
    html = re.sub(r'<a [^>]*class="anchor"[^>]*>.*?</a>', "", html, flags=re.S)
    return sanitize_html(html, site=True)


def ensure_webhook(full_name: str, hook_url: str, secret: str) -> str:
    """Add the Hub's webhook to a repository, once. Needs a token that may
    manage the repository's hooks. Returns what happened, for the log."""
    hooks = _json(f"{API}/repos/{full_name}/hooks")
    if any(h.get("config", {}).get("url") == hook_url for h in hooks):
        return "has the webhook"
    resp = fetch.post_json(f"{API}/repos/{full_name}/hooks", {
        "name": "web", "active": True, "events": ["push", "release", "repository"],
        "config": {"url": hook_url, "content_type": "json", "secret": secret},
    }, headers=_headers())
    if resp.status_code >= 400:
        raise fetch.FetchError(f"GitHub refused the webhook for {full_name} ({resp.status_code}).", resp.status_code)
    return "webhook added"
