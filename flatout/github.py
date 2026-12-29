"""What GitHub says about a developer's repositories.

The account (a user or an organization) and an optional token are settings
(Projects > GitHub in the admin, or GITHUB_USER and GITHUB_TOKEN). Without a
token GitHub allows 60 requests an hour, which a handful of projects synced
every half hour fits in, thanks to conditional requests; a token raises it to
5,000 and lets the Hub add webhooks to the repositories for itself.
"""
from __future__ import annotations

import re
from urllib.parse import quote, urljoin

from flask import current_app

from . import fetch
from .models import get_setting
from .sanitize import sanitize_html

API = "https://api.github.com"
# GitHub's own rules for names. Both end up in API paths that are sent with
# the Hub's token, so "." and ".." must never pass as a name.
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_OWNER = r"[A-Za-z0-9][A-Za-z0-9-]{0,38}"
_NAME = r"(?!\.\.?(?:$|[/?#]|\.git))[A-Za-z0-9_.-]+"
REPO_RE = re.compile(rf"^{_OWNER}/{_NAME}$")
URL_RE = re.compile(rf"^https?://(?:www\.)?github\.com/({_OWNER})/({_NAME}?)(?:\.git)?(?:[/?#].*)?$")
RELEASES_KEPT = 6
# A branch's name also ends up in API paths: git's own rules, near enough.
BRANCH_RE = re.compile(r"^(?![-/.])(?!.*(?:\.\.|//|/\.|@\{))[^\s\x00-\x1f\x7f~^:?*\[\\]{1,200}(?<![/.])$")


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
    if not OWNER_RE.match(owner or ""):
        raise fetch.FetchError(f"{owner!r} isn't a GitHub account name.", 404)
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


def releases_url(full_name: str, branch: str = "") -> str:
    # With a branch, look further back: another branch may have the newest ones.
    return f"{API}/repos/{full_name}/releases?per_page={RELEASES_KEPT * (5 if branch else 2)}"


def releases(full_name: str, etags: dict) -> list[dict]:
    """The newest published releases, drafts left out."""
    found = _json(releases_url(full_name), etags)
    return [_release(r) for r in found if not r.get("draft")][:RELEASES_KEPT]


def branch_releases(full_name: str, branch: str, known: list[int], etags: dict) -> tuple[list[dict], list[int]]:
    """The newest published releases whose tag is on ``branch``, and their
    ids. ``known`` are the ids an earlier sync found there, which aren't
    asked about again: each question is a request.

    A release's own target_commitish can't tell: for a tag that was there
    first, GitHub fills in the default branch whichever one it is on."""
    out, ids = [], []
    for r in _json(releases_url(full_name, branch), etags):
        if len(out) == RELEASES_KEPT:
            break
        if not r.get("draft") and (r["id"] in known or _on_branch(full_name, branch, r["tag_name"])):
            out.append(_release(r))
            ids.append(r["id"])
    return out, ids


def _on_branch(full_name: str, branch: str, tag: str) -> bool:
    # The second page leaves out the changed files, which can be megabytes.
    url = f"{API}/repos/{full_name}/compare/{quote(branch)}...{quote(tag)}?per_page=1&page=2"
    try:
        return _json(url).get("status") in ("behind", "identical")
    except fetch.FetchError as err:
        if err.status == 404:
            raise fetch.FetchError(f"{full_name} has no branch {branch}, or no tag {tag}", 404)
        raise


def _release(r: dict) -> dict:
    return {"version": (r.get("tag_name") or "").lstrip("v") or r.get("name", ""),
            "name": r.get("name") or "", "channel": "beta" if r.get("prerelease") else "stable",
            "published_at": r.get("published_at") or "", "url": r.get("html_url", ""),
            "notes_md": (r.get("body") or "")[:20000]}


def branches(full_name: str) -> list[str]:
    """The repository's branches, a hundred at most."""
    return [b["name"] for b in _json(f"{API}/repos/{full_name}/branches?per_page=100")]


# Raised when what readme() stores changes, so the next sync fetches every
# README again rather than keep the old shape behind an unchanged ETag.
README_FORMAT = 3


def readme(full_name: str, branch: str, etags: dict) -> dict:
    """The README as GitHub renders it, cleaned for the project page, and
    the pictures it opens with: projects often start their README with
    their icon, and a screenshot soon after, and often show more further
    down (the gallery)."""
    html = fetch.get(f"{API}/repos/{full_name}/readme", headers=_headers(), etags=etags,
                     accept="application/vnd.github.html+json").text
    raw = f"https://raw.githubusercontent.com/{full_name}/{branch}/"
    html = re.sub(r'(<img[^>]*?\ssrc=")(?!https?:|//|data:)([^"]+)"',
                  lambda m: f'{m.group(1)}{urljoin(raw, m.group(2).lstrip("./"))}"', html)
    html = re.sub(r'(<a[^>]*?\shref=")(?!https?:|//|#|mailto:)([^"]+)"',
                  lambda m: f'{m.group(1)}https://github.com/{full_name}/blob/{branch}/{m.group(2).lstrip("./")}"',
                  html)
    icon, shot, gallery = _pictures(html)
    return {"html": _body(_code_languages(html)), "icon": icon, "screenshot": shot, "gallery": gallery,
            "format": README_FORMAT}


_HIGHLIGHT = re.compile(r'(<div class="highlight highlight-(?:source|text)-([a-z0-9+#.-]+)[^"]*"[^>]*>\s*<pre)[^>]*>(.*?)</pre>',
                        re.S)


def _code_languages(html: str) -> str:
    """GitHub names a code block's language on the box around it
    (highlight-source-yaml); keep it on the block itself, as
    <code class="language-yaml">, where the site's coloring looks for it."""
    def keep(m):
        lang = "shell" if m.group(2).startswith("shell") else m.group(2)        # shell-session too
        return f'{m.group(1)}><code class="language-{lang}">{m.group(3)}</code></pre>'
    return _HIGHLIGHT.sub(keep, html)


GALLERY_MAX = 6


def _pictures(html: str) -> tuple[str, str, list[str]]:
    """The README's first small picture (an icon: under 200 px wide, or named
    icon), its first large bitmap (a screenshot), and up to six more large
    bitmaps after that one (the gallery). Badges are left out:
    shields.io and the like are words drawn as pictures, and GitHub serves
    them through its camo proxy, so the original address decides."""
    icon = shot = ""
    gallery: list[str] = []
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
        elif (width == 0 or width >= 400) and re.search(r"\.(png|jpe?g|webp|gif)(\?|$)", name):
            if not shot:
                shot = src
            elif src != shot and src not in gallery and len(gallery) < GALLERY_MAX:
                gallery.append(src)
    return icon, shot, gallery


def tree_icon(full_name: str, branch: str, etags: dict) -> dict:
    """The app's icon from the repository's files, for a README that doesn't
    open with one: a Linux app icon (hicolor), an icon or logo file, an
    apple-touch-icon, a favicon. The likeliest few are fetched to check
    they are square and big enough; one with transparent corners wins over
    an opaque square, which the site then rounds. One API request (the
    tree); the pictures come from raw.githubusercontent.com, which isn't
    rate limited."""
    tree = _json(f"{API}/repos/{full_name}/git/trees/{quote(branch)}?recursive=1", etags)
    paths = [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"]
    best, best_score = None, 0
    for score, path in _icon_candidates(paths, full_name)[:6]:
        url = raw_url(full_name, branch, path)
        try:
            shape = _measure(fetch.get(url).content, path)
        except fetch.FetchError:
            continue
        if not shape:
            continue
        score += (15 if shape["alpha"] else 0) + (5 if shape["size"] >= 256 else 0)
        if score > best_score:
            best, best_score = {"icon": url, "opaque": not shape["alpha"]}, score
    return best or {"icon": "", "opaque": False}


def raw_url(full_name: str, branch: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{full_name}/{quote(branch)}/{quote(path)}"


_trees: dict[str, tuple[str, list[str]]] = {}     # tree URL -> (ETag, its image paths)
IMAGE_EXTS = ("png", "svg", "webp", "jpg", "jpeg", "gif", "avif")
_NOT_PICTURES = re.compile(r"(^|/)(node_modules|vendor|third[_-]?party|\.git|site-packages|venv|\.venv)(/|$)")


def images(full_name: str, branch: str) -> list[str]:
    """Every picture in the repository, by path, for the admin's image
    chooser. The tree is kept between calls and asked for again with its
    ETag, which GitHub doesn't count against the rate limit when it hasn't
    changed."""
    url = f"{API}/repos/{full_name}/git/trees/{quote(branch)}?recursive=1"
    etag, known = _trees.get(url, ("", []))
    try:
        resp = fetch.get(url, headers=dict(_headers(), **({"If-None-Match": etag} if etag else {})))
    except fetch.Unchanged:
        return known
    found = [t["path"] for t in resp.json().get("tree", []) if t.get("type") == "blob"
             and t["path"].lower().rsplit(".", 1)[-1] in IMAGE_EXTS and not _NOT_PICTURES.search(t["path"])]
    if resp.headers.get("ETag"):
        if len(_trees) > 64:
            _trees.clear()
        _trees[url] = (resp.headers["ETag"], found)
    return found


def _screenshot_candidates(paths: list[str], dark: bool = False) -> list[tuple[int, str]]:
    """Pictures that may be screenshots, likeliest first: named so, or kept
    where READMEs keep theirs. Icons and logos are left out. For the dark
    screenshot, ones named dark come first."""
    out = []
    for path in paths:
        low = path.lower()
        folder, _, file = low.rpartition("/")
        stem, _, ext = file.rpartition(".")
        if ext in ("svg", "gif") or re.search(r"icon|logo|favicon|badge|wordmark|hicolor", low):
            continue
        if "screenshot" in stem:
            score = 60
        elif re.search(r"screenshots?|screens", folder):
            score = 55
        elif re.search(r"screen|shot|preview|hero|demo|window|overview|main", stem):
            score = 40
        elif re.search(r"(^|/)(\.github|data/repo|docs?|assets|media|images?)(/|$)", folder):
            score = 15
        else:
            continue
        is_dark = bool(re.search(r"dark|night", stem))
        score += (20 if is_dark else -5) if dark else (-15 if is_dark else 0)
        out.append((score - low.count("/"), path))
    return sorted(out, key=lambda c: -c[0])


_NOT_ICONS = re.compile(r"(^|/)(node_modules|vendor|third[_-]?party|tests?|fixtures|examples?|brands?|tech|flags|"
                        r"emoji|backgrounds?|screenshots?|symbolic|alt)(/|$)")
_NOT_ICON_NAMES = re.compile(r"white|black|mono|email|mail|wordmark|banner|social|og[-_]|preview|screenshot|"
                             r"placeholder|loading|spinner|tray|symbolic|badge|beta|devel|nightly|dark")


def _icon_candidates(paths: list[str], full_name: str) -> list[tuple[int, str]]:
    """Paths that may be the app's icon, likeliest first, judged by name and
    place alone. A picture named after the account but not the repository
    (the studio's own logo) is left out, as are UI glyph sets."""
    owner, name = (s.lower() for s in full_name.split("/", 1))
    tokens = [t for t in re.split(r"[-_.]", name) if len(t) >= 3] or [name]
    out = []
    for path in paths:
        low = path.lower()
        folder, _, file = low.rpartition("/")
        stem, _, ext = file.rpartition(".")
        if ext not in ("png", "svg", "webp") or _NOT_ICONS.search(folder) or _NOT_ICON_NAMES.search(stem):
            continue
        mine = name in stem or any(t in stem for t in tokens)
        if owner in stem and not mine:
            continue
        core = stem.replace(name, "")
        for t in tokens:
            core = core.replace(t, "")
        core = core.strip("-_. ")
        sized = re.search(r"/(\d+)x\1/", "/" + folder + "/")
        if re.search(r"(^|/)hicolor/(\d+x\d+|scalable)/apps$", folder):
            score = 60 + (min(int(sized.group(1)), 512) // 64 if sized else 9)
        elif re.fullmatch(r"(app[-_]?)?icon([-_]?\d+)?", core) or re.fullmatch(r"logo([-_]?\d+)?", core):
            score = 45 if (not core or core.startswith("logo")) else 50
            if folder in ("", ".github", "data/repo"):
                score += 30      # put there to be found
        elif core.startswith("apple-touch-icon"):
            score = 40
        elif core.startswith("favicon"):
            score = 30
        elif "icon" in folder.rsplit("/", 1)[-1] and mine:
            score = 35           # assets/icons/<app>-512.png
        elif "icon" in core or "logo" in core:
            score = 20
        else:
            continue
        if mine:
            score += 10
        out.append((score - low.count("/"), path))
    return sorted(out, key=lambda c: -c[0])


def _measure(data: bytes, path: str) -> dict | None:
    """Whether a picture is square enough to be an icon (and at least 64 px),
    how big it is and whether it has transparency. None if it isn't one."""
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "png" and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        w, h = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
        alpha = data[25] in (4, 6) or b"tRNS" in data[:4096]
    elif ext == "svg":
        head = data[:4096].decode("utf-8", "replace")
        tag = (re.search(r"<svg\b[^>]*>", head) or [""])[0]
        box = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)', tag)
        dims = [re.search(rf'\s{k}="([\d.]+)(px)?"', tag) for k in ("width", "height")]
        if box:
            w, h = float(box.group(1)), float(box.group(2))
        elif all(dims):
            w, h = float(dims[0].group(1)), float(dims[1].group(1))
        else:
            return None
        w, h, alpha = (512, 512 * h / w if w else 0, True)
    elif ext == "webp" and data[:4] == b"RIFF" and data[12:16] == b"VP8X":
        w, h = int.from_bytes(data[24:27], "little") + 1, int.from_bytes(data[27:30], "little") + 1
        alpha = bool(data[20] & 0x10)
    else:
        return None
    if not w or not h or min(w, h) < 64 or not 0.9 <= w / h <= 1.1:
        return None
    return {"size": min(w, h), "alpha": alpha}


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
