"""Projects: the API, the merge of hand-set values over synced ones, the
public feed, and the pages that show them. Nothing here reaches the network:
the sync's fetches are replaced (see test_sync.py for those)."""
import json

import pytest

from flatout import jobs, projects
from flatout.models import Project, db


def h(token):
    return {"X-CSRF": token}


def add(client, csrf, **body):
    resp = client.post("/api/v1/projects", json=body, headers=h(csrf))
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["project"]


def give(app, pid, **synced):
    """Put synced data on a project as a sync would have."""
    with app.app_context():
        p = db.session.get(Project, pid)
        p.synced = json.dumps(synced)
        db.session.commit()


GH = {"name": "garage-logbook", "full_name": "me/garage-logbook", "description": "A car maintenance tracker",
      "html_url": "https://github.com/me/garage-logbook", "homepage": "", "stars": 1234, "forks": 3,
      "language": "Python", "topics": [], "license": "AGPL-3.0", "archived": False, "fork": False,
      "private": False, "default_branch": "main", "pushed_at": "2026-12-01T10:00:00Z", "created_at": ""}
CARD = {"kind": "flatout", "name": "Garage", "tagline": "Every car, every service", "headline": "Keep your cars running",
        "subtitle": "A short line under it.", "icon": "https://garage.example.org/media/icon.png",
        "screenshot": "https://garage.example.org/media/shot.png", "screenshot_dark": "",
        "theme": {"light": {"hero": "#123456", "button": "#fec11e"}, "dark": {"hero": "#0a1a2a"}},
        "stable": {"version": "1.4.0", "published_at": "2026-11-30T12:00:00Z"}, "beta": None,
        "recent": [{"version": "1.4.0", "channel": "stable", "published_at": "2026-11-30T12:00:00Z",
                    "notes_md": "- Faster"}],
        "formats": ["flatpak"], "features": [{"title": "Reminders", "body_md": "On time", "icon": "bolt",
                                              "color": "blue"}], "source_url": "https://github.com/me/garage-logbook"}


@pytest.fixture()
def no_sync(monkeypatch):
    """Projects are added without the sync job running."""
    monkeypatch.setattr(jobs, "_wake", type("W", (), {"set": lambda self: None, "wait": lambda *a, **k: None,
                                                      "clear": lambda self: None})())


def test_a_project_is_added_from_its_repository(client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="https://github.com/me/garage-logbook")
    assert p["slug"] == "garage-logbook" and p["github_repo"] == "me/garage-logbook"
    assert p["name"] == "garage-logbook" and p["visible"] and p["featured"]
    assert p["job"]["kind"] == "sync" and p["job"]["status"] == "queued"
    again = client.post("/api/v1/projects", json={"github_repo": "me/garage-logbook"}, headers=h(csrf))
    assert again.status_code == 409
    assert client.post("/api/v1/projects", json={}, headers=h(csrf)).status_code == 400


def test_values_come_from_the_card_then_the_repository_then_by_hand(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["name"] == "Garage Logbook" and v["tagline"] == "A car maintenance tracker"
    assert v["stars"] == 1234 and v["language"] == "Python" and v["color"].startswith("#")

    give(app, p["id"], github=GH, site=CARD)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["name"] == "Garage" and v["headline"] == "Keep your cars running"
    assert v["color"] == "#123456" and v["color_dark"] == "#0a1a2a" and v["accent"] == "#fec11e"
    assert v["version"] == "1.4.0" and v["features"][0]["title"] == "Reminders"

    resp = client.patch(f"/api/v1/projects/{p['id']}", json={"overrides": {"name": "Garage Pro", "color": "#ff0000"}},
                        headers=h(csrf))
    v = resp.get_json()["project"]
    assert v["name"] == "Garage Pro" and v["color"] == "#ff0000" and v["sources"]["name"] == "Garage"
    v = client.patch(f"/api/v1/projects/{p['id']}", json={"overrides": {"name": None}},       # null hands it back
                     headers=h(csrf)).get_json()["project"]
    assert v["name"] == "Garage" and v["color"] == "#ff0000"
    v = client.patch(f"/api/v1/projects/{p['id']}", json={"overrides": {"color_dark": ""}},   # one color for both
                     headers=h(csrf)).get_json()["project"]
    assert v["color_dark"] == "#ff0000" and v["sources"]["color_dark"] == "#0a1a2a"


def test_a_plain_websites_title_doesnt_beat_the_repository(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH, site={"kind": "web", "name": "My blog", "tagline": "Posts", "icon": "",
                                        "theme": {}})
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["name"] == "Garage Logbook" and v["tagline"] == "A car maintenance tracker"


def test_changes_are_checked_whole(client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/app")
    resp = client.patch(f"/api/v1/projects/{p['id']}", json={
        "slug": "admin", "link_to": "elsewhere", "overrides": {"color": "red", "nope": "x"}}, headers=h(csrf))
    assert resp.status_code == 422
    paths = {e["path"] for e in resp.get_json()["errors"]}
    assert {"$.slug", "$.link_to", "$.overrides.color", "$.overrides.nope"} <= paths
    assert client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]["slug"] == "app"
    assert client.patch(f"/api/v1/projects/{p['id']}", json={"slug": "privacy"},
                        headers=h(csrf)).status_code == 422   # a page has it


def test_remove_restore_and_order(client, csrf, admin, no_sync):
    a, b = add(client, csrf, github_repo="me/a"), add(client, csrf, github_repo="me/b")
    assert client.delete(f"/api/v1/projects/{a['id']}", headers=h(csrf)).status_code == 200
    listed = client.get("/api/v1/projects").get_json()
    assert [p["slug"] for p in listed["projects"]] == ["b"] and listed["removed"][0]["id"] == a["id"]
    client.post(f"/api/v1/projects/{a['id']}/restore", headers=h(csrf))
    assert client.post("/api/v1/projects/order", json={"ids": [a["id"]]}, headers=h(csrf)).status_code == 400
    client.post("/api/v1/projects/order", json={"ids": [a["id"], b["id"]]}, headers=h(csrf))
    assert [p["slug"] for p in client.get("/api/v1/projects").get_json()["projects"]] == ["a", "b"]


def test_where_a_projects_buttons_go(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    give(app, p["id"], github=GH)
    v = client.get(f"/api/v1/projects/{p['id']}").get_json()["project"]
    assert v["href"] == "/garage-logbook" and v["site_url"] == "https://garage.example.org"
    for link_to, href in (("site", "https://garage.example.org"), ("github", "https://github.com/me/garage-logbook")):
        v = client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": link_to}, headers=h(csrf)).get_json()["project"]
        assert v["href"] == href and v["external"]


def test_the_public_feed(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH, site=CARD)
    hidden = add(client, csrf, github_repo="me/secret")
    client.patch(f"/api/v1/projects/{hidden['id']}", json={"visible": False}, headers=h(csrf))
    resp = app.test_client().get("/api/v1/public/projects")
    assert resp.headers["Access-Control-Allow-Origin"] == "*"
    data = resp.get_json()
    assert [x["name"] for x in data["projects"]] == ["Garage"]
    assert data["projects"][0]["url"] == "http://localhost/garage-logbook"
    assert data["projects"][0]["icon"] == CARD["icon"] and data["hub"]["name"]
    assert app.test_client().get("/projects.json").get_json() == data


def test_the_homepage_and_a_project_page(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH, site=CARD)
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    client.patch("/api/v1/site/status", json={"status": "published"}, headers=h(csrf))
    visitor = app.test_client()
    home = visitor.get("/").data.decode()
    assert 'class="surface surface--wide' in home and "Keep your cars running" in home
    assert 'href="/garage-logbook"' in home and "data-projects" in home
    page = visitor.get("/garage-logbook")
    text = page.data.decode()
    assert page.status_code == 200 and '<h1 class="hero__title">Garage</h1>' in text
    assert '<p class="hero__sub">A car maintenance tracker</p>' in text            # the GitHub description
    assert "hero__eyebrow" not in text and "hero--glow" not in text
    client.patch(f"/api/v1/projects/{p['id']}", json={"overrides": {"tagline": "My own line"}}, headers=h(csrf))
    assert '<p class="hero__sub">My own line</p>' in visitor.get("/garage-logbook").data.decode()
    assert "--hero-bg: #123456" in text and "Reminders" in text and "1.4.0" in text
    assert "https://garage.example.org/media/shot.png" in text

    client.patch(f"/api/v1/projects/{p['id']}", json={"visible": False}, headers=h(csrf))
    assert visitor.get("/garage-logbook").status_code == 404
    assert "Hidden: only you see this page" in client.get("/admin/preview/garage-logbook").data.decode()


def test_a_page_cant_take_a_projects_address(app, client, csrf, admin, no_sync):
    add(client, csrf, github_repo="me/privacy-tool")
    with app.app_context():
        assert projects.free_slug("privacy", {"privacy"}) == "privacy-2"
        assert projects.slug_problem("privacy-tool", None, set()) == "/privacy-tool is used by another project."


def test_showcase_layouts_make_rows():
    from flatout.site import showcase_sizes
    assert showcase_sizes("mixed", "", "all", 5) == [1, 2, 2]
    assert showcase_sizes("wide-threes", "", "all", 7) == [1, 3, 3]
    assert showcase_sizes("mosaic", "", "all", 12) == [1, 3, 2, 1, 3, 2]
    assert showcase_sizes("cascade", "", "all", 9) == [1, 2, 3, 3]
    assert showcase_sizes("custom", "2, 1 4", "last", 12) == [2, 1, 4, 4, 4]
    assert showcase_sizes("custom", "2 1", "all", 6) == [2, 1, 2, 1]
    assert showcase_sizes("custom", "", "all", 2) == [1, 2]      # nothing usable: the default
    assert showcase_sizes("wide", "", "all", 0) == []


def test_a_showcase_lays_out_its_rows(app, client, csrf, admin, no_sync):
    for name in ("a", "b", "c", "d", "e"):
        add(client, csrf, github_repo=f"me/{name}")
    resp = client.patch("/api/v1/site/sections/projects", json={"layout": "custom", "rows": "1 x 3"}, headers=h(csrf))
    assert resp.status_code == 422 and "1 3 2" in json.dumps(resp.get_json())
    resp = client.patch("/api/v1/site/sections/projects", json={
        "layout": "custom", "rows": "1 3", "repeat": "last", "leftover": "center", "alternate": True,
        "size": "compact", "gap": "roomy", "limit": 5}, headers=h(csrf))
    assert resp.status_code == 200, resp.get_json()
    page = client.get("/admin/preview").data.decode()
    assert page.count('class="surface-row ') == 3
    assert 'surface-row surface-row--3 surface-row--center' in page      # the last row: one of three, centered
    assert "surfaces--compact surfaces--gap-roomy" in page
    client.patch("/api/v1/site/sections/projects", json={"layout": "wide", "limit": 3}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert page.count("surface--wide") == 3 and page.count("surface--flip") == 1


def test_wide_screens_and_full_width_sections(app, client, csrf, admin, no_sync):
    add(client, csrf, github_repo="me/a")
    b = add(client, csrf, github_repo="me/b")
    client.patch(f"/api/v1/projects/{b['id']}", json={"featured": False}, headers=h(csrf))   # for the grid
    page = client.get("/admin/preview").data.decode()
    assert "--maxw: 1120px" in page and "container container--page" in page
    client.patch("/api/v1/site", json={"theme": {"wide_screens": "grow", "max_width": 2000}}, headers=h(csrf))
    client.patch("/api/v1/site/sections/projects", json={"width": "full"}, headers=h(csrf))
    client.patch("/api/v1/site/sections/everything", json={"width": "wide", "columns": "6"}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert "--maxw: max(1120px, min(2000px, 90vw))" in page
    assert "container container--full" in page and "container container--wide" in page and "tiles--6" in page
    assert "container container--page nav__inner" in page
    client.patch("/api/v1/site", json={"nav": {"width": "full"}}, headers=h(csrf))
    assert "container container--full nav__inner" in client.get("/admin/preview").data.decode()


def test_a_fading_hero_lifts_the_next_section(app, client, csrf, admin, no_sync):
    hero = next(x["id"] for x in client.get("/api/v1/site/sections").get_json()["sections"] if x["type"] == "hero")
    client.patch(f"/api/v1/site/sections/{hero}", json={"fade": True, "lift": 75}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert "hero--lift" in page and "--hero-lift: 0.75" in page
    client.patch(f"/api/v1/site/sections/{hero}", json={"screenshot": "https://example.org/shot.png"}, headers=h(csrf))
    assert "hero--lift" not in client.get("/admin/preview").data.decode()     # the screenshot rises instead
    client.patch(f"/api/v1/site/sections/{hero}", json={"screenshot": "", "lift": 0}, headers=h(csrf))
    assert "hero--lift" not in client.get("/admin/preview").data.decode()


def test_the_floating_icons_can_ignore_the_pointer(app, client, csrf, admin, no_sync):
    add(client, csrf, github_repo="me/a")
    hero = next(x["id"] for x in client.get("/api/v1/site/sections").get_json()["sections"] if x["type"] == "hero")
    client.patch(f"/api/v1/site/sections/{hero}", json={"orbit": True}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert 'class="orbit" aria-hidden="true" data-orbit' in page
    client.patch(f"/api/v1/site/sections/{hero}", json={"orbit_pointer": "ignore"}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert 'class="orbit orbit--still"' in page and "data-orbit" not in page


def test_showcase_cards_link_to_github_and_can_stay_flat(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH)
    page = client.get("/admin/preview").data.decode()
    assert 'surface__btn--github" href="https://github.com/me/garage-logbook"' in page
    assert "surfaces--flat" not in page
    client.patch("/api/v1/site/sections/projects", json={"github_label": "", "tilt": False}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert "surface__btn--github" not in page and "surfaces--flat" in page
    # A project whose buttons already go to GitHub gets no second one.
    client.patch("/api/v1/site/sections/projects", json={"github_label": "Source"}, headers=h(csrf))
    client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": "github"}, headers=h(csrf))
    assert "surface__btn--github" not in client.get("/admin/preview").data.decode()


def test_a_cards_main_button_says_where_it_goes(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    give(app, p["id"], github=GH)

    def buttons():
        import re
        page = client.get("/admin/preview").data.decode()
        return [re.sub(r"<[^>]+>", "", b).strip()
                for b in re.findall(r'<a class="btn surface__btn[^"]*"[^>]*>(.*?)</a>', page, re.S)]
    assert buttons() == ["Learn more", "Visit site", "GitHub"]
    client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": "site"}, headers=h(csrf))
    assert buttons() == ["Visit site", "GitHub"]
    client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": "github"}, headers=h(csrf))
    assert buttons() == ["GitHub", "Visit site"]


def test_the_header_can_show_the_icon(app, client, csrf, admin, no_sync):
    page = client.get("/admin/preview").data.decode()
    assert "nav__brand-icon" not in page
    client.patch("/api/v1/site", json={"images": {"icon": "https://example.org/icon.png"},
                                       "nav": {"show_icon": True, "icon_size": 56, "icon_gap": 4}}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert 'class="brand__icon nav__brand-icon" src="https://example.org/icon.png"' in page
    assert 'style="--brand-icon: 56"' in page
    assert 'style="--brand-gap: 4"' in page
    assert client.patch("/api/v1/site", json={"nav": {"icon_size": 200}}, headers=h(csrf)).status_code == 422


def test_menu_links_to_other_sites_are_marked(app, client, csrf, admin, no_sync):
    import re
    p = add(client, csrf, github_repo="me/garage-logbook", site_url="https://garage.example.org")
    give(app, p["id"], github=GH)
    client.patch("/api/v1/site", json={"nav": {"links": [
        {"label": "Forum", "url": "https://forum.example.org"}, {"label": "Ours", "url": "http://localhost/ours"},
        {"label": "About", "url": "/#about"}, {"label": "Write", "url": "mailto:me@example.org"}]}}, headers=h(csrf))

    def marked():
        head = re.search(r"<header.*?</header>", client.get("/admin/preview").data.decode(), re.S).group()
        links = re.findall(r"<a [^>]*>(.*?)</a>", head, re.S)
        return [re.sub(r"<[^>]+>|\(another site\)", "", a).split()[0] for a in links if 'class="leaves"' in a]
    client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": "page"}, headers=h(csrf))
    assert marked() == ["Forum"]
    client.patch(f"/api/v1/projects/{p['id']}", json={"link_to": "site"}, headers=h(csrf))
    assert len(marked()) == 3   # in the panel, in the phone menu, and the forum


def test_menus_show_the_headline_when_the_tagline_is_empty(app, client, csrf, admin, no_sync):
    import re
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH)

    def menu_and_feed(**overrides):
        r = client.patch(f"/api/v1/projects/{p['id']}", json={"overrides": overrides}, headers=h(csrf))
        assert r.status_code == 200, r.get_json()
        page = client.get("/admin/preview").data.decode()
        feed = client.get("/api/v1/public/projects").get_json()["projects"][0]["description"]
        return set(re.findall(r'project__desc">([^<]*)<', page)), feed, "surface__tagline" in page
    assert menu_and_feed(tagline="Short", headline="Longer") == ({"Short"}, "Short", True)
    assert menu_and_feed(tagline="", headline="Longer") == ({"Longer"}, "Longer", False)
    assert menu_and_feed(tagline="", headline="") == (set(), "", False)


def test_a_text_section_can_show_a_photo(app, client, csrf, admin, no_sync):
    r = client.post("/api/v1/site/sections", json={"type": "text", "title": "Jason"}, headers=h(csrf))
    sid = r.get_json()["section"]["id"]
    assert "text-block__photo" not in client.get("/admin/preview").data.decode()
    client.patch(f"/api/v1/site/sections/{sid}", json={"photo": "https://example.org/me.jpg", "photo_alt": "Me",
                                                      "photo_shape": "rounded", "photo_size": 200}, headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert 'text-block__photo text-block__photo--rounded' in page
    assert 'src="https://example.org/me.jpg" alt="Me"' in page and "--photo: 200px" in page
    assert client.patch(f"/api/v1/site/sections/{sid}", json={"photo_size": 900},
                        headers=h(csrf)).status_code == 422


def test_code_boxes_take_their_colors_from_the_theme(app, client, csrf, admin, no_sync):
    page = client.get("/admin/preview").data.decode()
    assert "--code-line: #3d334c" in page and "--tok-string: #69cfa4" in page      # the defaults
    client.patch("/api/v1/site", json={"theme": {"light": {"code": "#ffffff", "code_text": "#111111",
                                                           "code_border": "#dddddd", "code_keyword": "#aa00aa"}}},
                 headers=h(csrf))
    page = client.get("/admin/preview").data.decode()
    assert "--code-bg: #ffffff" in page and "--code-fg: #111111" in page
    assert "--code-line: #dddddd" in page and "--tok-keyword: #aa00aa" in page
    assert client.patch("/api/v1/site", json={"theme": {"dark": {"code_comment": "grey"}}},
                        headers=h(csrf)).status_code == 422


def test_a_field_can_be_emptied_or_handed_back(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH, site=CARD)
    url = f"/api/v1/projects/{p['id']}"
    v = client.patch(url, json={"overrides": {"tagline": "", "icon": "", "name": ""}}, headers=h(csrf)).get_json()["project"]
    assert v["tagline"] == "" and v["icon"] == "" and v["overrides"]["tagline"] == ""
    assert v["name"] == "garage-logbook"                     # a name can't be empty: the address stands in
    v = client.patch(url, json={"overrides": {"tagline": None, "icon": None, "name": None}}, headers=h(csrf)).get_json()["project"]
    assert v["tagline"] == GH["description"] and v["icon"] == CARD["icon"] and "tagline" not in v["overrides"]


def test_a_site_or_repository_a_source_names_can_be_turned_off(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=dict(GH, homepage="https://studio.example.org"))
    url = f"/api/v1/projects/{p['id']}"
    v = client.get(url).get_json()["project"]
    assert v["site_url"] == "https://studio.example.org" and v["sources"]["site_url"] == "https://studio.example.org"
    v = client.patch(url, json={"site_url": "none"}, headers=h(csrf)).get_json()["project"]
    assert v["site_url"] == "" and v["site_setting"] == "none"
    v = client.patch(url, json={"site_url": ""}, headers=h(csrf)).get_json()["project"]
    assert v["site_url"] == "https://studio.example.org"         # following GitHub again
    v = client.patch(url, json={"github_repo": "none"}, headers=h(csrf)).get_json()["project"]
    assert v["github_repo"] == "" and v["source_url"] == ""


def test_signed_in_pages_link_to_where_they_are_edited(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=GH, site=CARD)
    post = client.post("/api/v1/posts", json={"title": "Oil change", "html": "<p>Hi</p>", "tags": ["Cars"]},
                       headers=h(csrf)).get_json()["post"]
    client.patch(f"/api/v1/posts/{post['id']}", json={"status": "published"}, headers=h(csrf))
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    client.patch("/api/v1/site/status", json={"status": "published"}, headers=h(csrf))
    author = post["authors"][0]["slug"]
    expected = {
        "/": ('href="/admin/site"', "Edit homepage"),
        "/garage-logbook": ('href="/admin/projects#edit/garage-logbook"', "Edit project"),
        "/oil-change": (f'href="/admin/posts/{post["id"]}"', "Edit post"),
        "/blog": ('href="/admin/site#group/blog_page"', "Edit blog page"),
        "/tag/cars": ('href="/admin/tags#edit/cars"', "Edit tag"),
        f"/author/{author}": (f'href="/admin/authors#edit/{author}"', "Edit author"),
        "/nothing-here": ('href="/admin/site#group/not_found"', "Edit page"),
    }
    visitor = app.test_client()
    for path, (href, label) in expected.items():
        text = client.get(path).data.decode()
        pill = text[text.index('class="edit-pill'):]
        pill = pill[:pill.index("</a>")]
        assert href in pill and label in pill, path
        assert "edit-pill" not in visitor.get(path).data.decode(), path
    # The editor's own preview has no way out to the editor.
    assert "edit-pill" not in client.get("/admin/preview/garage-logbook").data.decode()


def test_tile_arrows_say_whether_a_project_leaves_the_site(app, client, csrf, admin, no_sync):
    a = add(client, csrf, github_repo="me/garage-logbook")
    b = add(client, csrf, github_repo="me/privacy-tool")
    give(app, a["id"], github=GH, site=CARD)
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    client.patch("/api/v1/site/status", json={"status": "published"}, headers=h(csrf))
    other = lambda: client.get(f"/{a['slug']}").data.decode().split('class="tiles tiles--3"')[1]
    assert "tile__arrow--out" not in other() and "M5 12h14" in other()
    client.patch(f"/api/v1/projects/{b['id']}", json={"link_to": "custom", "link_url": "https://b.example.org"},
                 headers=h(csrf))
    assert "tile__arrow--out" in other() and "(another site)" in other()


def test_a_homepage_on_the_hub_itself_is_no_site_of_its_own(app, client, csrf, admin, no_sync):
    client.patch("/api/v1/hub/settings", json={"public_url": "https://www.hub.example.org"}, headers=h(csrf))
    p = add(client, csrf, github_repo="me/garage-logbook")
    give(app, p["id"], github=dict(GH, homepage="https://hub.example.org/garage-logbook"),
         site={"kind": "web", "url": "https://hub.example.org/garage-logbook", "name": "Garage Logbook · Hub"})
    url = f"/api/v1/projects/{p['id']}"
    client.patch(url, json={"link_to": "site"}, headers=h(csrf))
    v = client.get(url).get_json()["project"]
    assert v["site_url"] == "" and v["sources"]["site_url"] == "" and v["site_kind"] == ""
    assert v["href"] == "/garage-logbook"                     # no site: its page here
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    assert "Visit site" not in client.get("/garage-logbook").data.decode()
    # Set by hand, it is the owner's choice.
    v = client.patch(url, json={"site_url": "https://hub.example.org/garage-logbook"}, headers=h(csrf)).get_json()["project"]
    assert v["site_url"] == "https://hub.example.org/garage-logbook"
    # Anywhere else, the homepage is the project's site, as before.
    give(app, p["id"], github=dict(GH, homepage="https://garage.example.org"))
    client.patch(url, json={"site_url": ""}, headers=h(csrf))
    assert client.get(url).get_json()["project"]["site_url"] == "https://garage.example.org"


def test_more_projects_leaves_out_this_one_listed_again_after_a_rename(app, client, csrf, admin, no_sync):
    old = add(client, csrf, github_repo="me/homepage-gui")
    new = add(client, csrf, github_repo="me/tiles")
    third = add(client, csrf, github_repo="me/garage-logbook")
    renamed = dict(GH, name="tiles", full_name="me/tiles")
    give(app, old["id"], github=renamed)
    give(app, new["id"], github=renamed)
    give(app, third["id"], github=GH)
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    more = client.get("/tiles").data.decode().split('class="tiles tiles--3"')[1].split("</section>")[0]
    assert 'href="/garage-logbook"' in more and 'href="/homepage-gui"' not in more and 'href="/tiles"' not in more
    with app.app_context():
        assert projects.repo_names(db.session.get(Project, old["id"])) == {"me/homepage-gui", "me/tiles"}


def test_more_screenshots_come_from_the_readme_or_by_hand(app, client, csrf, admin, no_sync):
    p = add(client, csrf, github_repo="me/garage-logbook")
    shots = [f"https://raw.githubusercontent.com/me/garage-logbook/main/docs/{i}.png" for i in range(3)]
    give(app, p["id"], github=GH, readme={"html": "<p>x</p>", "screenshot": shots[0], "gallery": shots})
    url = f"/api/v1/projects/{p['id']}"
    v = client.get(url).get_json()["project"]
    assert v["gallery"] == shots[1:]                    # the main screenshot isn't repeated under itself
    assert v["sources"]["gallery"] == shots[1:]

    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    page = client.get("/garage-logbook").data.decode()
    assert 'class="gallery gallery--2"' in page and page.count('data-zoom-set="shots"') == 3

    # By hand: uploads or addresses, in the owner's order, six at most.
    mine = ["/media/a.png", "https://example.org/b.png"]
    v = client.patch(url, json={"overrides": {"gallery": mine}}, headers=h(csrf)).get_json()["project"]
    assert v["gallery"] == mine and v["overrides"]["gallery"] == mine
    for bad in ([f"/media/{i}.png" for i in range(7)], ["javascript:alert(1)"], "a.png"):
        assert client.patch(url, json={"overrides": {"gallery": bad}}, headers=h(csrf)).status_code == 422
    v = client.patch(url, json={"overrides": {"gallery": []}}, headers=h(csrf)).get_json()["project"]
    assert v["gallery"] == []                            # none, on purpose
    assert 'class="gallery' not in client.get("/garage-logbook").data.decode()
    v = client.patch(url, json={"overrides": {"gallery": None}}, headers=h(csrf)).get_json()["project"]
    assert v["gallery"] == shots[1:]                     # the README's again

    # A site saved before the switch existed shows the grid.
    with app.app_context():
        from flatout.models import SiteDocument
        row = SiteDocument.query.filter_by(name="live").first()
        doc = json.loads(row.data)
        doc["project_page"].pop("show_gallery", None)
        row.data = json.dumps(doc)
        db.session.commit()
    assert 'class="gallery gallery--2"' in client.get("/garage-logbook").data.decode()

    # Content > Project pages can turn the grid off.
    resp = client.patch("/api/v1/site", json={"project_page": {"show_gallery": False}}, headers=h(csrf))
    assert resp.status_code == 200, resp.get_json()
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    assert 'class="gallery' not in client.get("/garage-logbook").data.decode()
