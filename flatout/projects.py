"""A project as the site shows it.

Each value comes from the first place that has one: what the owner set by
hand, the project's Flatout site, its GitHub repository, a sensible default.
``view()`` does that merge, so templates, the API and the public feed all see
the same project. Nothing here fetches anything; sync.py fills ``synced``.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import site_schema
from .models import Project, db

SLUG_RE = site_schema.SLUG_RE

# Fields an owner may set by hand, with what each is for.
EDITABLE = {
    "name": ("text", 80), "tagline": ("text", 200), "headline": ("text", 200),
    "description": ("markdown", 20000), "icon": ("image", 2000), "color": ("color", 7),
    "color_dark": ("color", 7), "screenshot": ("image", 2000), "screenshot_dark": ("image", 2000),
    "gallery": ("gallery", 6),          # more screenshots, under the main one: a list of pictures
}
LINK_TO = ("page", "site", "github", "custom")
GALLERY_MAX = 6

# Surfaces for projects whose site doesn't say which color is theirs: deep
# enough for white text, picked by the project's name so it never changes.
SURFACES = ["#2f5bea", "#7c3aed", "#0f766e", "#c2410c", "#be123c", "#0369a1", "#4d7c0f", "#a21caf",
            "#1d4ed8", "#b45309"]
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def loads(text: str) -> dict:
    try:
        value = json.loads(text or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def ordered(visible_only: bool = True) -> list[Project]:
    q = Project.query.filter_by(removed=False)
    if visible_only:
        q = q.filter_by(visible=True)
    return q.order_by(Project.position, Project.id).all()


def by_slug(slug: str) -> Project | None:
    return Project.query.filter_by(slug=slug, removed=False).first()


def free_slug(wanted: str, taken_pages: set[str] | None = None, own_id: int | None = None) -> str:
    """A slug from ``wanted`` that no other project, page or route uses."""
    base = re.sub(r"[^a-z0-9-]+", "-", (wanted or "project").lower()).strip("-")[:40] or "project"
    if not base[0].isalnum():
        base = "p-" + base
    from .blog import post_slugs
    taken = {p.slug for p in Project.query.all() if p.id != own_id} | (taken_pages or set()) \
        | site_schema.RESERVED_SLUGS | post_slugs()
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    return slug


def slug_problem(slug: str, own_id: int | None, page_slugs: set[str]) -> str:
    """Why a slug can't be used, or ""."""
    if not SLUG_RE.match(slug or ""):
        return "Use lower-case letters, digits and dashes."
    if slug in site_schema.RESERVED_SLUGS:
        return f"/{slug} is used by the Hub itself."
    if slug in page_slugs:
        return f"/{slug} is one of your pages."
    other = Project.query.filter(Project.slug == slug, Project.id != own_id).first()
    if other:
        return f"/{slug} is used by another project."
    from .blog import post_slugs
    if slug in post_slugs():
        return f"/{slug} is one of your posts."
    return ""


def next_position() -> int:
    last = db.session.query(db.func.max(Project.position)).scalar()
    return (last or 0) + 1


def _first(*values):
    for v in values:
        if v:
            return v
    return values[-1] if values else None


def _pretty(repo_name: str) -> str:
    """A repository's name as a title: hyprfeed -> Hyprfeed, garage-logbook -> Garage Logbook."""
    words = re.split(r"[-_]+", repo_name or "")
    return " ".join(w[:1].upper() + w[1:] for w in words if w)


def surface_color(name: str) -> str:
    return SURFACES[int(hashlib.sha1((name or "").encode()).hexdigest(), 16) % len(SURFACES)]


# A site or repository set to NONE is turned off by hand: the project has
# none, whatever its other source says.
NONE = "none"


def site_url(p: Project, gh: dict | None = None) -> str:
    """The project's own site: set by hand, else its repository's homepage,
    unless that is an address on this Hub (its page here, most likely)."""
    if p.flatout_url == NONE:
        return ""
    if p.flatout_url:
        url = p.flatout_url.strip().rstrip("/")
    else:
        gh = gh if gh is not None else loads(p.synced).get("github", {})
        url = _homepage(gh)
    return url if url.startswith(("https://", "http://")) else ""


def _homepage(gh: dict) -> str:
    url = (gh.get("homepage") or "").strip().rstrip("/")
    if not url.startswith(("https://", "http://")) or on_this_hub(url):
        return ""
    return url


def _host(url: str) -> str:
    from urllib.parse import urlsplit
    host = urlsplit(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def on_this_hub(url: str) -> bool:
    """Whether an address is on the Hub itself: its public address (Settings,
    or the one this request came in on). A repository whose homepage is its
    page here has no site of its own to send visitors to."""
    from .site import base_url
    host = _host(url)
    return bool(host) and host == _host(base_url())


def repo_names(p: Project) -> set[str]:
    """The project's repository, lower case, by the name it is set to and the
    one GitHub answers with: they differ after a rename."""
    names = {github_repo(p).lower(), (loads(p.synced).get("github", {}).get("full_name") or "").lower()}
    return names - {""}


def github_repo(p: Project, site: dict | None = None) -> str:
    """owner/name: set by hand, else the one the project's site links to."""
    from .github import repo_from_url
    if p.github_repo == NONE:
        return ""
    site = site if site is not None else loads(p.synced).get("site", {})
    return p.github_repo or repo_from_url(site.get("source_url", ""))


def link_sources(p: Project) -> dict:
    """The site and repository the project's sources name, set by hand or not."""
    from .github import repo_from_url
    synced = loads(p.synced)
    return {"site_url": _homepage(synced.get("github", {})),
            "github_repo": repo_from_url(synced.get("site", {}).get("source_url", ""))}


def view(p: Project, sources_only: bool = False) -> dict:
    """Everything a template or the API shows about a project. With
    ``sources_only``, what it would show with nothing set by hand."""
    o, synced = ({} if sources_only else loads(p.overrides)), loads(p.synced)

    def own(key, *sources):
        """The owner's value when they set one, even an empty one; else the
        first source that has it."""
        return o[key] if key in o else _first(*sources)

    gh, site = synced.get("github", {}), synced.get("site", {})
    home = site_url(p, gh)
    if not p.flatout_url and on_this_hub((gh.get("homepage") or "").strip()):
        site = {}      # this Hub's own page, read before it was known to be one
    # A Flatout site describes its app on purpose; any other page's head
    # describes the page, which may be a blog or a list of apps, so it
    # comes after the repository.
    app = site if site.get("kind") == "flatout" else {}
    web = site if site.get("kind") == "web" else {}
    readme = synced.get("readme", {})
    tree = synced.get("tree", {})
    theme = site.get("theme", {})
    name = own("name", app.get("name"), _pretty(gh.get("name", "")), web.get("name"), p.slug) or p.slug
    color = _first(o.get("color"), theme.get("light", {}).get("hero"), surface_color(name))
    color = color if HEX_RE.match(color) else surface_color(name)
    # An empty dark color set by hand: one color in both modes.
    color_dark = color if o.get("color_dark") == "" else \
        _first(o.get("color_dark"), theme.get("dark", {}).get("hero"), color)
    # A branch chosen by hand is a choice of GitHub's releases: a Flatout
    # site doesn't say which branch its own came from.
    released = {} if p.release_branch and github_repo(p, site) else app
    stable = released.get("stable") or {}
    gh_releases = synced.get("releases", [])
    gh_stable = next((r for r in gh_releases if r["channel"] == "stable"), {})
    releases = released.get("recent") or gh_releases
    source = f"https://github.com/{github_repo(p, site)}" if github_repo(p, site) else ""
    # One source each, so the two never quietly repeat each other: the
    # tagline is the repository's description, the headline the Flatout
    # site's own.
    tagline = own("tagline", gh.get("description"), "")
    out = {
        "id": p.id, "slug": p.slug, "visible": p.visible, "featured": p.featured, "position": p.position,
        "origin": p.origin, "link_to": p.link_to, "link_url": p.link_url,
        "github_repo": github_repo(p, site), "repo_setting": p.github_repo, "site_setting": p.flatout_url,
        "release_branch": p.release_branch,
        # The repository as GitHub names it now, lower case: the same for two
        # listings of one repository, whatever name each was added under.
        "repo_name": (gh.get("full_name") or github_repo(p, site)).lower(),
        "name": name,
        "tagline": tagline,
        "headline": own("headline", app.get("headline"), ""),
        "description": own("description", app.get("subtitle"), app.get("description"), ""),
        "icon": own("icon", app.get("icon"), readme.get("icon"), tree.get("icon"), web.get("icon"), ""),
        "color": color,
        "color_dark": color_dark if HEX_RE.match(color_dark) else color,
        "accent": theme.get("light", {}).get("button") or theme.get("light", {}).get("accent") or "",
        "screenshot": own("screenshot", app.get("screenshot"), readme.get("screenshot"), ""),
        "screenshot_dark": own("screenshot_dark", app.get("screenshot_dark"), ""),
        "gallery": own("gallery", readme.get("gallery"), []),
        "site_url": home, "site_kind": site.get("kind", ""), "source_url": source,
        # What a Flatout site calls itself: not always the address it is
        # listed under here, when it answers on more than one domain.
        "app_url": app.get("url", "") if app.get("url", "").startswith(("https://", "http://")) else "",
        "version": _first(stable.get("version"), gh_stable.get("version"), ""),
        "released_at": _first(stable.get("published_at"), gh_stable.get("published_at"), ""),
        "beta": (released.get("beta") or {}).get("version", ""),
        "stars": gh.get("stars", 0), "forks": gh.get("forks", 0), "language": gh.get("language", ""),
        "license": gh.get("license", ""), "topics": gh.get("topics", []), "pushed_at": gh.get("pushed_at", ""),
        "archived": gh.get("archived", False),
        "formats": app.get("formats", []), "features": app.get("features", []),
        "releases": releases, "readme_html": readme.get("html", ""),
        "synced_at": p.synced_at.isoformat() + "Z" if p.synced_at else None, "sync_error": p.sync_error,
        "overrides": o,
    }
    # An opaque square icon found among the repository's files (an
    # apple-touch-icon, say) is drawn with rounded corners, as a phone would.
    out["icon_round"] = bool(out["icon"] and out["icon"] == tree.get("icon") and tree.get("opaque"))
    # The main screenshot isn't shown again below itself.
    gallery = out["gallery"] if isinstance(out["gallery"], list) else []
    out["gallery"] = [g for g in gallery if isinstance(g, str) and g and g != out["screenshot"]][:GALLERY_MAX]
    out["page_url"] = f"/{p.slug}"
    out["href"] = href(p.link_to, p.link_url, out)
    out["external"] = out["href"].startswith(("http://", "https://"))
    return out


def href(link_to: str, link_url: str, v: dict) -> str:
    """Where the project's buttons and menu entries go."""
    target = {"site": v["site_url"], "github": v["source_url"], "custom": link_url}.get(link_to, "")
    return target or v["page_url"]


def public_views() -> list[dict]:
    return [view(p) for p in ordered()]


def _picture_ok(value: str) -> bool:
    return value.startswith(("/media/", "https://", "http://"))


def _clean_gallery(value, limit: int) -> tuple[list[str], str]:
    """A list of up to ``limit`` pictures, in order; [] shows none on purpose."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return [], "a list of pictures"
    pictures = [v.strip() for v in value if v.strip()]
    if len(pictures) > limit:
        return [], f"at most {limit} pictures"
    if any(len(v) > 2000 or not _picture_ok(v) for v in pictures):
        return [], "each an uploaded image or an https:// address"
    return list(dict.fromkeys(pictures)), ""


def clean_overrides(data: dict) -> tuple[dict, list[dict]]:
    """Hand-set values checked against EDITABLE. An empty string is kept: the
    field is empty on purpose. None removes the override, so the field
    follows its sources again."""
    out, errors = {}, []
    for key, value in data.items():
        if key not in EDITABLE:
            errors.append({"path": f"$.overrides.{key}", "message": "not a field a project has"})
            continue
        if value is None:
            continue
        kind, limit = EDITABLE[key]
        if kind == "gallery":
            pictures, problem = _clean_gallery(value, limit)
            if problem:
                errors.append({"path": f"$.overrides.{key}", "message": problem})
            else:
                out[key] = pictures
            continue
        if value == "":
            out[key] = ""
            continue
        if not isinstance(value, str):
            errors.append({"path": f"$.overrides.{key}", "message": "expected text"})
        elif len(value) > limit:
            errors.append({"path": f"$.overrides.{key}", "message": f"at most {limit} characters"})
        elif kind == "color" and not HEX_RE.match(value):
            errors.append({"path": f"$.overrides.{key}", "message": "a color like #1a2b3c"})
        elif kind == "image" and not _picture_ok(value):
            errors.append({"path": f"$.overrides.{key}", "message": "an uploaded image or an https:// address"})
        elif kind == "text" and "\n" in value:
            errors.append({"path": f"$.overrides.{key}", "message": "one line only"})
        else:
            out[key] = value.strip() if kind != "markdown" else value
    return out, errors
