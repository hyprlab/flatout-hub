"""The Hub on GitHub: links to its releases and issues, and whether a release
is newer.

GitHub is asked only when an admin presses Check for updates in Settings >
About, never in the background. The repository is the one SOURCE_URL names;
with none, or one that isn't on GitHub, About shows none of this.
"""
from __future__ import annotations

import re

from flask import current_app

from . import github

_SEMVER = re.compile(r"v?(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?")


def repo() -> str:
    """SOURCE_URL's "owner/name", if it is a GitHub repository, else ""."""
    return github.repo_from_url(current_app.config["SOURCE_URL"])


def repo_page(page: str) -> str | None:
    """The repository's "releases" or "issues" page. Releases are linked as the
    list rather than one version's page, which is missing for a version not
    released yet and for a beta once the next one replaces it."""
    name = repo()
    return f"https://github.com/{name}/{page}" if name else None


def _rank(version: str) -> tuple | None:
    """A sort key in SemVer's order, or None for a tag that isn't a version."""
    match = _SEMVER.fullmatch(version)
    if not match:
        return None
    *numbers, pre = match.groups()
    # A prerelease comes before its release; numbers in it before words.
    parts = [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in pre.split(".")] if pre else []
    return (*map(int, numbers), not pre, parts)


def newer_than(current: str, tags: list[str]) -> str | None:
    """The newest of the tags, if it is newer than the current version. A beta
    follows betas and stable releases; a stable version only stable ones."""
    ranked = [(rank, tag) for tag in tags if (rank := _rank(tag)) and ("-" in current or "-" not in tag)]
    mine = _rank(current)
    if not ranked or not mine:
        return None
    rank, tag = max(ranked)
    return tag.removeprefix("v") if rank > mine else None


def newer() -> str | None:
    """The newest release on GitHub, if it is newer than this one. Raises
    fetch.FetchError when GitHub doesn't answer."""
    from . import __version__
    releases = github._json(f"{github.API}/repos/{repo()}/releases?per_page=100")
    return newer_than(__version__, [r.get("tag_name", "") for r in releases if isinstance(r, dict)])
