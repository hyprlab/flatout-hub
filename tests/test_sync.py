"""The sync: reading GitHub and the projects' sites, finding new
repositories, webhooks and blog feeds. Fetches are replaced by fakes."""
import hashlib
import hmac
import json

import pytest

from flatout import feeds, fetch, github, jobs, sitecard
from flatout.models import Project, db, set_setting

from .test_projects import CARD, GH, add, h


@pytest.fixture()
def sources(monkeypatch):
    """GitHub and the sites, as dictionaries a test fills in."""
    world = {"repos": {}, "sites": {}, "readme": {}, "trees": {}, "calls": []}

    def repo(full_name, etags):
        world["calls"].append(("repo", full_name))
        if full_name not in world["repos"]:
            raise fetch.FetchError("missing", 404)
        return world["repos"][full_name]

    def site(url, etags):
        world["calls"].append(("site", url))
        if url not in world["sites"]:
            raise fetch.FetchError(f"{url} could not be reached: the connection was refused")
        return world["sites"][url]

    monkeypatch.setattr(github, "repo", repo)
    monkeypatch.setattr(github, "releases", lambda full_name, etags: [])
    monkeypatch.setattr(github, "readme", lambda full_name, branch, etags: world["readme"].get(full_name) or
                        (_ for _ in ()).throw(fetch.FetchError("none", 404)))
    monkeypatch.setattr(github, "list_repos", lambda owner: list(world["repos"].values()))

    def tree_icon(full_name, branch, etags):
        world["calls"].append(("tree", full_name))
        return world["trees"].get(full_name) or {"icon": "", "opaque": False}
    monkeypatch.setattr(github, "tree_icon", tree_icon)
    monkeypatch.setattr(sitecard, "read", site)
    return world


def run(app):
    jobs.run_all_queued(app)


def test_a_new_project_fills_in_from_its_sources(app, client, csrf, admin, sources):
    sources["repos"]["me/garage-logbook"] = dict(GH, homepage="https://garage.example.org")
    sources["sites"]["https://garage.example.org"] = CARD
    p = add(client, csrf, github_repo="me/garage-logbook")
    run(app)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["name"] == "Garage" and v["site_kind"] == "flatout" and v["stars"] == 1234
    assert v["synced_at"] and v["sync_error"] == ""


def test_a_site_alone_is_enough(app, client, csrf, admin, sources):
    """The card names its repository, which the next step reads."""
    sources["sites"]["https://garage.example.org"] = CARD
    sources["repos"]["me/garage-logbook"] = GH
    p = add(client, csrf, site_url="https://garage.example.org")
    run(app)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["github_repo"] == "me/garage-logbook" and v["stars"] == 1234


def test_without_a_readme_icon_the_repositorys_files_give_one(app, client, csrf, admin, sources):
    sources["repos"]["me/garage-logbook"] = GH
    sources["trees"]["me/garage-logbook"] = {"icon": "https://raw.example/apple-touch-icon.png", "opaque": True}
    p = add(client, csrf, github_repo="me/garage-logbook")
    run(app)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["icon"] == "https://raw.example/apple-touch-icon.png" and v["icon_round"]
    # Nothing pushed since: the files aren't looked through again.
    client.post(f"/api/v1/projects/{p['id']}/sync", headers=h(csrf))
    run(app)
    assert sources["calls"].count(("tree", "me/garage-logbook")) == 1
    # A README that opens with an icon wins, and the files aren't read.
    sources["readme"]["me/garage-logbook"] = {"html": "", "icon": "https://raw.example/logo.png", "screenshot": ""}
    sources["repos"]["me/garage-logbook"] = dict(GH, pushed_at="2026-12-09T10:00:00Z")
    client.post(f"/api/v1/projects/{p['id']}/sync", headers=h(csrf))
    run(app)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["icon"] == "https://raw.example/logo.png" and not v["icon_round"]
    assert sources["calls"].count(("tree", "me/garage-logbook")) == 1


def test_the_likeliest_icon_files_come_first():
    paths = ["clients/desktop/assets/icons/about.svg", "app/static/img/icon_hyprlab.png", "static/img/favicon.png",
             "static/img/apple-touch-icon.png", "static/img/logo.png", "static/img/logo-white.svg",
             "data/icons/hicolor/512x512/apps/co.example.Garage.png", "data/icons/hicolor/16x16/apps/co.example.Garage.png",
             "data/icons/hicolor/scalable/apps/co.example.Garage.Beta.svg", "node_modules/x/icon.png",
             "static/garage-logbook_logo.svg", "README.md", "static/img/tech/python.svg"]
    ranked = [p for _, p in github._icon_candidates(paths, "hyprlab/garage-logbook")]
    assert ranked[0] == "data/icons/hicolor/512x512/apps/co.example.Garage.png"
    chosen = [p for _, p in github._icon_candidates(paths + [".github/icon.png"], "hyprlab/garage-logbook")]
    assert chosen[0] == ".github/icon.png"
    assert ranked.index("static/garage-logbook_logo.svg") < ranked.index("static/img/apple-touch-icon.png")
    assert ranked.index("static/img/apple-touch-icon.png") < ranked.index("static/img/favicon.png")
    for left_out in ("clients/desktop/assets/icons/about.svg", "app/static/img/icon_hyprlab.png", "README.md",
                     "static/img/logo-white.svg", "node_modules/x/icon.png", "static/img/tech/python.svg",
                     "data/icons/hicolor/scalable/apps/co.example.Garage.Beta.svg"):
        assert left_out not in ranked


def test_an_icon_must_be_square_and_big_enough():
    def png(w, h, color_type):
        return b"\x89PNG\r\n\x1a\n" + b"\0\0\0\rIHDR" + w.to_bytes(4, "big") + h.to_bytes(4, "big") + bytes([8, color_type])
    assert github._measure(png(512, 512, 6), "a.png") == {"size": 512, "alpha": True}
    assert github._measure(png(180, 180, 2), "a.png") == {"size": 180, "alpha": False}
    assert github._measure(png(32, 32, 6), "favicon.png") is None
    assert github._measure(png(1200, 600, 6), "logo.png") is None
    assert github._measure(b'<svg xmlns="x" viewBox="0 0 2048 2048">', "logo.svg")["alpha"]
    assert github._measure(b'<svg viewBox="0 0 114 24">', "wordmark.svg") is None


def test_a_source_that_is_down_keeps_what_it_said_last(app, client, csrf, admin, sources):
    sources["repos"]["me/garage-logbook"] = dict(GH, homepage="https://garage.example.org")
    sources["sites"]["https://garage.example.org"] = CARD
    p = add(client, csrf, github_repo="me/garage-logbook")
    run(app)
    del sources["sites"]["https://garage.example.org"]
    client.post(f"/api/v1/projects/{p['id']}/sync", headers=h(csrf))
    run(app)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["name"] == "Garage" and "connection was refused" in v["sync_error"]


def test_the_import_lists_repositories_with_the_topic(app, client, csrf, admin, sources):
    tagged = dict(GH, full_name="me/tagged", name="tagged", topics=["flatout-hub"])
    sources["repos"] = {"me/tagged": tagged, "me/plain": dict(GH, full_name="me/plain", name="plain"),
                        "me/forked": dict(tagged, full_name="me/forked", name="forked", fork=True)}
    with app.app_context():
        set_setting("github_user", "me")
    client.post("/api/v1/sync", headers=h(csrf))
    run(app)
    slugs = [p["slug"] for p in client.get("/api/v1/projects").get_json()["projects"]]
    assert slugs == ["tagged"]
    # Taken off by hand, it stays off.
    pid = client.get("/api/v1/projects").get_json()["projects"][0]["id"]
    client.delete(f"/api/v1/projects/{pid}", headers=h(csrf))
    client.post("/api/v1/sync", headers=h(csrf))
    run(app)
    assert client.get("/api/v1/projects").get_json()["projects"] == []
    client.patch("/api/v1/hub/settings", json={"github_auto": "all"}, headers=h(csrf))
    client.post("/api/v1/sync", headers=h(csrf))
    run(app)
    assert [p["slug"] for p in client.get("/api/v1/projects").get_json()["projects"]] == ["plain"]


def test_settings_keep_the_token_to_themselves(app, client, csrf, admin):
    s = client.patch("/api/v1/hub/settings", json={"github_user": "@me", "github_token": "ghp_secret",
                                                   "worker_minutes": 15}, headers=h(csrf)).get_json()
    assert s["github_user"] == "me" and s["has_token"] and "ghp_secret" not in json.dumps(s)
    assert s["webhook_secret"] and s["hooks"]["github"].endswith("/hooks/github")
    assert client.patch("/api/v1/hub/settings", json={"github_auto": "some"}, headers=h(csrf)).status_code == 400


def signed(app, body: bytes) -> str:
    from flatout import hooks
    with app.app_context():
        secret = hooks.github_secret()
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_a_github_push_queues_its_projects_sync(app, client, csrf, admin, sources):
    p = add(client, csrf, github_repo="me/garage-logbook")
    run(app)
    robot = app.test_client()
    body = json.dumps({"repository": {"full_name": "Me/Garage-Logbook"}}).encode()
    bad = robot.post("/hooks/github", data=body, headers={"X-GitHub-Event": "push", "X-Hub-Signature-256": "sha256=0",
                                                         "Content-Type": "application/json"})
    assert bad.status_code == 401
    good = robot.post("/hooks/github", data=body, headers={"X-GitHub-Event": "push", "Content-Type": "application/json",
                                                          "X-Hub-Signature-256": signed(app, body)})
    assert good.status_code == 202 and good.get_json()["queued"] == "garage-logbook"
    # A second delivery before the sync runs queues nothing more.
    robot.post("/hooks/github", data=body, headers={"X-GitHub-Event": "push", "Content-Type": "application/json",
                                                   "X-Hub-Signature-256": signed(app, body)})
    queued = [j for j in client.get("/api/v1/jobs").get_json()["jobs"] if j["status"] == "queued"]
    assert len(queued) == 1 and queued[0]["project_id"] == p["id"]


def test_a_flatout_site_pings_after_it_publishes(app, client, csrf, admin, sources):
    p = add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    run(app)
    robot = app.test_client()
    resp = robot.post("/hooks/flatout", json={"url": "https://GARAGE.example.org/"})
    assert resp.status_code == 202 and resp.get_json()["queued"] == "garage-logbook"
    assert robot.post("/hooks/flatout", json={"url": "https://other.example.org"}).status_code == 404
    assert robot.post("/hooks/flatout", json={}).status_code == 400
    # Where a Flatout site sends it.
    assert robot.post("/api/v1/hooks/flatout", json={"url": "https://garage.example.org"}).status_code == 202
    with app.app_context():
        assert db.session.get(Project, p["id"]) is not None


def test_a_flatout_site_on_two_domains_is_known_by_both(app, client, csrf, admin, sources):
    sources["sites"]["https://garage.example.org"] = {**CARD, "url": "https://garage.studio.example"}
    add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    run(app)
    robot = app.test_client()
    resp = robot.post("/api/v1/hooks/flatout", json={"url": "https://garage.studio.example"})
    assert resp.status_code == 202 and resp.get_json()["queued"] == "garage-logbook"
    listed = robot.get("/api/v1/public/projects").get_json()["projects"][0]
    assert listed["site"] == "https://garage.example.org" and listed["app_url"] == "https://garage.studio.example"


def test_a_page_head_describes_any_site():
    html = ('<html><head><title>Hylki — a full-featured email client</title>'
            '<meta name="description" content="An email client">'
            '<meta name="theme-color" content="#005bff">'
            '<link rel="apple-touch-icon" sizes="180x180" href="/static/touch.png">'
            '<meta property="og:image" content="https://hylki.app/social.png"></head><body>x</body></html>')
    card = sitecard._from_head(html, "https://hylki.app/")
    assert card["name"] == "Hylki" and "tagline" not in card        # its description isn't read
    assert card["icon"] == "https://hylki.app/static/touch.png" and card["theme"]["light"]["hero"] == "#005bff"


def test_a_flatout_card_is_trimmed_to_what_the_hub_uses():
    card = sitecard._clean_card({"flatout": "2.24.0", "name": "Hylki", "icon": "/media/i.png",
                                 "theme": {"light": {"hero": "#005bff", "evil": "url(x)"}, "dark": "no"},
                                 "features": [{"title": "Fast", "icon": "/media/f.svg"}, "junk"],
                                 "recent": [{"version": "2.0.0", "notes_md": "x"}, {"nope": 1}]},
                                "https://hylki.app")
    assert card["icon"] == "https://hylki.app/media/i.png" and card["theme"]["light"] == {"hero": "#005bff"}
    assert card["features"] == [{"title": "Fast", "body_md": "", "icon": "https://hylki.app/media/f.svg",
                                 "color": "purple"}]
    assert [r["version"] for r in card["recent"]] == ["2.0.0"]


def test_a_readmes_icon_and_screenshot_are_found_and_badges_skipped():
    html = ('<p><img src="https://raw.githubusercontent.com/me/a/main/logo.png" width="120"></p>'
            '<img src="https://camo.githubusercontent.com/x" data-canonical-src="https://img.shields.io/badge/a">'
            '<img src="https://raw.githubusercontent.com/me/a/main/screenshot.png" width="900">')
    assert github._pictures(html) == ("https://raw.githubusercontent.com/me/a/main/logo.png",
                                      "https://raw.githubusercontent.com/me/a/main/screenshot.png", [])
    # Large pictures after the first make the gallery: six at most, no repeats.
    more = "".join(f'<img src="https://raw.githubusercontent.com/me/a/main/shots/{i}.png">' for i in range(8))
    _, shot, gallery = github._pictures(html + more + '<img src="https://raw.githubusercontent.com/me/a/main/shots/1.png">')
    assert shot.endswith("screenshot.png") and [g.rsplit("/", 1)[1] for g in gallery] == [f"{i}.png" for i in range(6)]
    body = github._body('<h1>App</h1><p>badges</p><h2>Features</h2><p>Fast</p><script>x</script>')
    assert body.startswith("<h3>Features</h3>") or body.startswith("<h2>Features</h2>")
    assert "script" not in body and "badges" not in body


RSS = b"""<?xml version="1.0"?><rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/"><channel>
<title>Blog</title><link>https://blog.example.org/</link>
<item><title>Hello</title><link>https://blog.example.org/hello/</link><pubDate>Tue, 08 Dec 2026 10:00:00 GMT</pubDate>
<description>&lt;p&gt;First &lt;b&gt;post&lt;/b&gt;&lt;/p&gt;</description>
<media:content url="https://blog.example.org/img.jpg" medium="image"/></item></channel></rss>"""
ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Atom</title>
<link rel="alternate" href="https://a.example.org/"/><entry><title>One</title>
<link rel="alternate" href="https://a.example.org/one"/><updated>2026-12-01T00:00:00Z</updated>
<summary>Short</summary></entry></feed>"""


def test_blog_feeds_are_read_and_shown(app, client, csrf, admin, monkeypatch):
    assert feeds.parse(RSS)["posts"][0] == {"title": "Hello", "url": "https://blog.example.org/hello/",
                                            "date": "Tue, 08 Dec 2026 10:00:00 GMT", "summary": "First post",
                                            "image": "https://blog.example.org/img.jpg"}
    atom = feeds.parse(ATOM)
    assert atom["link"] == "https://a.example.org/" and atom["posts"][0]["url"] == "https://a.example.org/one"

    client.patch("/api/v1/site/sections/blog", json={"enabled": True, "feed_url": "https://blog.example.org/rss/"},
                 headers=h(csrf))
    assert "From the blog" not in client.get("/admin/preview").data.decode()   # nothing read yet
    monkeypatch.setattr(fetch, "get", lambda url, **kw: type("R", (), {"content": RSS})())
    client.post("/api/v1/sync", headers=h(csrf))
    jobs.run_all_queued(app)
    page = client.get("/admin/preview").data.decode()
    assert "From the blog" in page and "https://blog.example.org/hello/" in page and "Dec 8, 2026" in page


def test_the_chooser_lists_a_projects_pictures(app, client, csrf, admin, sources, monkeypatch):
    sources["repos"]["me/garage-logbook"] = dict(GH, homepage="https://garage.example.org")
    sources["sites"]["https://garage.example.org"] = CARD
    p = add(client, csrf, github_repo="me/garage-logbook")
    run(app)
    files = ["static/img/apple-touch-icon.png", "docs/screenshots/main.png", "docs/screenshots/main-dark.png",
             "static/img/tech/python.svg", "static/img/logo.png"]
    monkeypatch.setattr(github, "images", lambda full_name, branch: files)
    icons = client.get(f"/api/v1/projects/{p['id']}/images").get_json()
    assert icons["sources"] == [{"label": "Its Flatout site", "url": CARD["icon"]}]
    assert [x["path"] for x in icons["likely"]][:2] == ["static/img/logo.png", "static/img/apple-touch-icon.png"]
    assert icons["likely"][0]["url"] == "https://raw.githubusercontent.com/me/garage-logbook/main/static/img/logo.png"
    assert {x["path"] for x in icons["others"]} == set(files) - {x["path"] for x in icons["likely"]}
    shots = client.get(f"/api/v1/projects/{p['id']}/images?for=screenshot").get_json()
    assert shots["likely"][0]["path"] == "docs/screenshots/main.png"
    assert shots["sources"][0]["url"] == CARD["screenshot"]
    dark = client.get(f"/api/v1/projects/{p['id']}/images?for=screenshot_dark").get_json()
    assert dark["likely"][0]["path"] == "docs/screenshots/main-dark.png"
    gallery = client.get(f"/api/v1/projects/{p['id']}/images?for=gallery").get_json()
    assert gallery["likely"][0]["path"] == "docs/screenshots/main.png"
    assert client.get(f"/api/v1/projects/{p['id']}/images?for=banner").status_code == 400

    def limited(full_name, branch):
        raise fetch.FetchError("rate limited", 403)
    monkeypatch.setattr(github, "images", limited)
    assert "rate limit" in client.get(f"/api/v1/projects/{p['id']}/images").get_json()["error"]


def test_a_readme_keeps_its_code_blocks_languages():
    from flatout.github import _body, _code_languages
    html = ('<h2>Install</h2><div class="highlight highlight-source-yaml notranslate" dir="auto"><pre>'
            '<span class="pl-ent">services</span>: {}</pre><div class="zeroclipboard-container"></div></div>'
            '<div class="highlight highlight-text-shell-session"><pre>$ make</pre></div><pre>plain</pre>')
    out = _body(_code_languages(html))
    assert '<pre><code class="language-yaml">services: {}</code></pre>' in out
    assert '<pre><code class="language-shell">$ make</code></pre>' in out and "<pre>plain</pre>" in out


def test_a_readme_in_an_older_shape_is_fetched_again(monkeypatch):
    from flatout import github, sync
    seen = {}
    monkeypatch.setattr(github, "repo", lambda repo, etags: {"default_branch": "main"})
    monkeypatch.setattr(github, "releases", lambda repo, etags: [])
    def readme(repo, branch, etags):
        seen["etag"] = etags.get(f"{github.API}/repos/{repo}/readme")
        return {"html": "", "icon": "", "screenshot": "", "format": github.README_FORMAT}
    monkeypatch.setattr(github, "readme", readme)
    monkeypatch.setattr(sync, "_tree_icon_part", lambda *a: None)
    synced, etags = {"readme": {"html": "old"}}, {f"{github.API}/repos/me/a/readme": '"abc"'}
    sync._github_part("me/a", synced, etags, [])
    assert seen["etag"] is None                                   # asked afresh
    etags[f"{github.API}/repos/me/a/readme"] = '"def"'
    sync._github_part("me/a", synced, etags, [])
    assert seen["etag"] == '"def"'                                # the new shape is kept with its ETag


@pytest.fixture()
def two_branches(sources, monkeypatch):
    """me/garage-logbook releasing from main and marathon, as GitHub answers
    for it. Marathon has main merged into it, so main's tags are on both."""
    world = {"asked": [], "fail": 0, "on": {"main": ["v6.6.0", "v6.5.0"],
                                            "marathon": ["v6.6.0-marathon.1", "v6.6.0", "v6.5.0"]}}
    sources["repos"]["me/garage-logbook"] = dict(GH)
    releases = [{"id": n, "tag_name": tag, "name": tag, "draft": False, "prerelease": False, "html_url": "",
                 "target_commitish": "main", "published_at": f"2026-12-2{n}T10:00:00Z", "body": ""}
                for n, tag in ((8, "v6.6.0-marathon.1"), (7, "v6.6.0"), (6, "v6.5.0"))]

    def answer(url, etags=None, accept=""):
        if "/releases?" in url:
            if etags is not None and etags.get(url):
                raise fetch.Unchanged(url)
            if etags is not None:
                etags[url] = '"same"'
            return releases
        branch, tag = url.split("/compare/")[1].split("?")[0].split("...")
        world["asked"].append((branch, tag))
        if world["fail"]:
            raise fetch.FetchError("no", world["fail"])
        if branch not in world["on"]:
            raise fetch.FetchError("no", 404)
        return {"status": "behind" if tag in world["on"][branch] else "diverged"}
    monkeypatch.setattr(github, "_json", answer)
    monkeypatch.setattr(github, "releases", REAL_RELEASES)
    return world


REAL_RELEASES = github.releases


def test_the_version_comes_from_the_chosen_branch(app, client, csrf, admin, sources, two_branches):
    p = add(client, csrf, github_repo="me/garage-logbook")
    url = f"/api/v1/projects/{p['id']}"

    def shown():
        run(app)
        v = client.get(url).get_json()["project"]
        return v["version"], [r["version"] for r in v["releases"]], v["sync_error"]

    def choose(branch):
        resp = client.patch(url, json={"release_branch": branch}, headers=h(csrf))
        assert resp.status_code == 200 and resp.get_json()["project"]["job"]["status"] == "queued"
        return shown()

    every = ("6.6.0-marathon.1", ["6.6.0-marathon.1", "6.6.0", "6.5.0"], "")
    assert shown() == every and not two_branches["asked"]
    assert choose("main") == ("6.6.0", ["6.6.0", "6.5.0"], "")
    assert b"<dd>6.6.0</dd>" in client.get("/garage-logbook").data
    assert choose("marathon") == every
    assert choose("") == every
    assert choose("main")[0] == "6.6.0"

    # Nothing pushed: nothing is asked again. After a push only what wasn't
    # on the branch is, and a merge brings it in.
    two_branches["asked"].clear()
    client.post(url + "/sync", headers=h(csrf))
    assert shown()[0] == "6.6.0" and not two_branches["asked"]
    two_branches["on"]["main"].append("v6.6.0-marathon.1")
    sources["repos"]["me/garage-logbook"] = dict(GH, pushed_at="2026-12-28T10:00:00Z")
    client.post(url + "/sync", headers=h(csrf))
    assert shown() == every and two_branches["asked"] == [("main", "v6.6.0-marathon.1")]


def test_a_branch_that_cant_be_read_keeps_the_last_releases(app, client, csrf, admin, sources, two_branches):
    p = add(client, csrf, github_repo="me/garage-logbook", release_branch="main")
    url = f"/api/v1/projects/{p['id']}"
    run(app)

    def sync():
        client.post(url + "/sync", headers=h(csrf))
        run(app)
        return client.get(url).get_json()["project"]

    client.patch(url, json={"release_branch": "gone"}, headers=h(csrf))
    v = sync()
    assert v["version"] == "6.6.0" and "no branch gone" in v["sync_error"]
    # A failure halfway isn't taken for an answer: the next sync asks again.
    two_branches["fail"] = 403
    client.patch(url, json={"release_branch": "marathon"}, headers=h(csrf))
    v = sync()
    assert v["version"] == "6.6.0" and "rate limit" in v["sync_error"]
    two_branches["fail"] = 0
    v = sync()
    assert v["version"] == "6.6.0-marathon.1" and not v["sync_error"]


def test_a_chosen_branch_wins_over_a_flatout_card(app, client, csrf, admin, sources, two_branches):
    sources["sites"]["https://garage.example.org"] = CARD
    p = add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    url = f"/api/v1/projects/{p['id']}"
    run(app)
    assert client.get(url).get_json()["project"]["version"] == "1.4.0"
    client.patch(url, json={"release_branch": "main"}, headers=h(csrf))
    run(app)
    v = client.get(url).get_json()["project"]
    assert v["version"] == "6.6.0" and v["name"] == "Garage" and v["release_branch"] == "main"
    # Another repository has branches of its own.
    v = client.patch(url, json={"github_repo": "me/other"}, headers=h(csrf)).get_json()["project"]
    assert v["release_branch"] == ""


def test_the_branches_to_choose_from(app, client, csrf, admin, sources, monkeypatch):
    sources["repos"]["me/garage-logbook"] = GH
    p = add(client, csrf, github_repo="me/garage-logbook")
    url = f"/api/v1/projects/{p['id']}"
    run(app)
    monkeypatch.setattr(github, "branches", lambda full_name: ["demo", "main", "marathon"])
    assert client.get(url + "/branches").get_json()["branches"] == ["main", "demo", "marathon"]

    def limited(full_name):
        raise fetch.FetchError("no", 403)
    monkeypatch.setattr(github, "branches", limited)
    resp = client.get(url + "/branches")
    assert resp.status_code == 502 and "rate limit" in resp.get_json()["error"]
    for fine in ("main", "stable-1.2", "feature/x", "v2.x"):
        assert github.BRANCH_RE.match(fine), fine
    for bad in ("../../user", "a/../b", "/main", "main/", "-x", "a b", "me:main", "a//b", "a/.b", "x" * 201):
        resp = client.patch(url, json={"release_branch": bad}, headers=h(csrf))
        assert resp.status_code == 422 and resp.get_json()["errors"][0]["path"] == "$.release_branch", bad


def test_an_older_database_gets_the_branch_column(app):
    from sqlalchemy import inspect, text

    from flatout import _migrate
    with app.app_context():
        db.session.add(Project(slug="old"))
        db.session.commit()
        db.session.execute(text("ALTER TABLE projects DROP COLUMN release_branch"))
        db.session.commit()
        _migrate(app)
        _migrate(app)
        assert "release_branch" in {c["name"] for c in inspect(db.engine).get_columns("projects")}
        assert Project.query.filter_by(slug="old").one().release_branch == ""
