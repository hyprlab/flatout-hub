"""The site's finer controls: how sections lay out and move, the install
dialog's wording, the not-found page, Markdown's alignment and anchors, and
the owner's own CSS. All of it is in the document, so the editor, the API
and the MCP tools reach it like any other field."""

import pytest

from flatout import site_schema


def h(csrf):
    return {"X-CSRF": csrf}


def section(client, csrf, sid, **values):
    resp = client.patch(f"/api/v1/site/sections/{sid}", json=values, headers=h(csrf))
    assert resp.status_code == 200, resp.get_json()


def preview(client):
    return client.get("/admin/preview").data.decode()


@pytest.fixture()
def repo_state(monkeypatch):
    """A stable release on two machines, a beta, and an RPM built for
    Intel/AMD only, without a repository on disk."""
    from flatout import releases
    real = releases.public_info

    def build(version):
        return {"version": version, "published_at": "2026-01-01T00:00:00Z", "notes": "",
                "arches": ["x86_64", "aarch64"], "bundles": {"x86_64": False, "aarch64": False},
                "builds": {a: {"version": version, "published_at": "2026-01-01T00:00:00Z", "bundle": False}
                           for a in ("x86_64", "aarch64")},
                "behind": []}

    def info(doc, base):
        out = real(doc, base)
        out["stable"], out["beta"] = build("1.0.0"), build("1.1.0-beta.1")
        out["packages"]["rpm"]["stable"] = {"name": "gnomish", "version": "1.0.0",
                                            "downloads": {"x86_64": base + "/download/gnomish-x86_64.rpm"}}
        out["packages"]["deb"]["stable"] = {"name": "gnomish", "version": "1.0.0",
                                            "downloads": {"amd64": base + "/download/gnomish-amd64.deb"}}
        return out
    monkeypatch.setattr(releases, "public_info", info)


def test_new_fields_leave_a_site_as_it_was(client, csrf, admin):
    """Every control added here defaults to the look a site already had."""
    doc = site_schema.default_document()
    assert site_schema.validate(doc) == doc
    hero = doc["sections"][0]
    assert (hero["tilt"], hero["fade"]) == (False, False)
    page = preview(client)
    assert "data-tilt" not in page and "hero--fade" not in page and "prose__part" not in page


def test_the_hero_screenshot_can_tilt(client, csrf, admin):
    section(client, csrf, "top", tilt=True, screenshot="https://example.com/shot.png",
            announcement={"text": "**New name**, same app.", "link_label": "", "link_url": ""})
    page = preview(client)
    assert '<div class="shot__stage" data-tilt>' in page
    assert 'loading="eager"' in page                     # the first screen's picture isn't deferred
    assert "<strong>New name</strong>, same app." in page


def test_screenshots_in_one_row_by_width_share(client, csrf, admin):
    client.post("/api/v1/site/sections", json={"type": "gallery", "id": "screenshots"}, headers={"X-CSRF": csrf})
    section(client, csrf, "screenshots", enabled=True, layout="row", joined=True, items=[
        {"image": "https://example.com/a.png", "image_dark": "", "alt": "A", "title": "", "caption": "One",
         "share": 1000},
        {"image": "https://example.com/b.png", "image_dark": "", "alt": "B", "title": "", "caption": "Two",
         "share": 1325},
    ])
    page = preview(client)
    assert 'class="section section--joined"' in page
    assert "grid-template-columns: minmax(0, 1.000fr) minmax(0, 1.325fr)" in page
    assert 'style="--col: 2"' in page
    # Without shares, and without known picture shapes, it falls back to the grid.
    section(client, csrf, "screenshots", items=[
        {"image": "https://example.com/a.png", "image_dark": "", "alt": "A", "title": "", "caption": "", "share": 0},
        {"image": "https://example.com/b.png", "image_dark": "", "alt": "B", "title": "", "caption": "", "share": 0},
    ])
    assert "gallery gallery--2" in preview(client)


def test_a_text_section_s_width_buttons_and_fade(client, csrf, admin):
    section(client, csrf, "about", enabled=True, title="About", lead="Read the [license](/license).",
            body="### First {: .center }\n\nWords.\n\n### Second\n\nMore.", width=640, buttons_at="lead",
            buttons=[{"label": "Source", "url": "https://example.com", "icon": "", "style": "dark"}],
            reveal="headings")
    page = preview(client)
    block = page[page.index('id="about"'):]
    block = block[:block.index("</section>")]
    assert 'style="max-width: 688px"' in block                   # the text's width, plus the padding
    assert '<a href="/license">license</a>' in block               # links in the introduction
    assert block.index('class="actions reveal-me"') < block.index('class="prose"')   # buttons under it
    assert block.count('class="prose__part reveal-me"') == 2      # each heading fades in with its text
    assert '<h3 class="center">First</h3>' in block
    section(client, csrf, "about", reveal="none")
    block = preview(client).split('id="about"')[1].split("</section>")[0]
    assert "reveal-me" not in block


def test_the_footer_can_have_a_wordmark_of_its_own(client, csrf, admin):
    client.patch("/api/v1/site", json={"footer": {"wordmark": "https://example.com/wm.svg",
                                                  "wordmark_dark": "https://example.com/wm-dark.svg"}},
                 headers=h(csrf))
    page = preview(client)
    footer = page[page.index('<footer'):]
    assert 'class="brand__wordmark brand__wordmark--footer" src="https://example.com/wm.svg"' in footer
    assert 'srcset="https://example.com/wm-dark.svg"' in footer
    header = page[:page.index('<footer')]
    assert "wm.svg" not in header                       # the header keeps the name as text


def test_the_small_print_takes_links(client, csrf, admin):
    client.patch("/api/v1/site", json={"footer": {"legal": "© {year} [Hyprlab](https://hyprlab.co) · "
                                                           '<a href="https://example.com/license">AGPLv3</a>'}},
                 headers=h(csrf))
    footer = preview(client).split('class="container footer__legal"')[1]
    assert '<a href="https://hyprlab.co"' in footer and ">Hyprlab</a>" in footer
    assert '<a href="https://example.com/license"' in footer and ">AGPLv3</a>" in footer
    assert "&lt;a" not in footer and "<p><p>" not in footer


def test_the_not_found_page_s_wording(app, client, csrf, admin):
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    client.patch("/api/v1/site/status", json={"status": "published"}, headers=h(csrf))
    visitor = app.test_client()
    page = visitor.get("/no-such-page")
    assert page.status_code == 404 and b"It may have been moved or never existed." in page.data
    client.patch("/api/v1/site", json={"not_found": {"title": "Lost in the mail", "message": "Not here.",
                                                     "button": "Back to home"}}, headers=h(csrf))
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    page = visitor.get("/no-such-page").data.decode()
    assert "Lost in the mail" in page and "Not here." in page and "Back to home" in page


def test_markdown_may_align_a_block_and_name_a_heading_only():
    from flatout.sanitize import sanitize_html
    import markdown
    html = markdown.markdown("## Counts {#install-counts}\n\nA date.\n{: .note }\n\nOdd.\n{: .x }\n\n"
                             "### Bad {#Bad\" onmouseover=x}", extensions=["extra"])
    clean = sanitize_html(html, site=True)
    assert '<h2 id="install-counts">Counts</h2>' in clean and '<p class="note">A date.</p>' in clean
    assert 'class="x"' not in clean and "onmouseover" not in clean and 'id="Bad' not in clean
    # Foreign HTML (release notes) keeps none of it.
    assert "id=" not in sanitize_html(html) and "class=" not in sanitize_html(html)


def test_the_owner_s_css_comes_last_and_cannot_close_its_element(client, csrf, admin):
    resp = client.patch("/api/v1/site", json={"theme": {
        "custom_css": ".hero { color: red; }</style><script>alert(1)</script>"}}, headers=h(csrf))
    assert resp.status_code == 200
    page = preview(client)
    style = page[page.index('<style id="site-theme">'):page.index("</style>", page.index('<style id="site-theme">'))]
    assert style.rstrip().endswith(".hero { color: red; }<\\/style><script>alert(1)<\\/script>")
    assert "<script>alert(1)</script>" not in page


def test_the_chosen_install_option_has_a_color_of_its_own(client, csrf, admin):
    doc = client.get("/api/v1/site").get_json()["document"]
    assert (doc["theme"]["light"]["chosen"], doc["theme"]["dark"]["chosen"]) == ("#dee8ff", "#242559")
    resp = client.patch("/api/v1/site", json={"theme": {"light": {"chosen": "#ffe2c8"}}}, headers={"X-CSRF": csrf})
    assert resp.status_code == 200, resp.get_json()
    page = client.get("/admin/preview").data.decode()
    assert "--chosen: #ffe2c8;" in page and "--chosen: #242559;" in page
    bad = client.patch("/api/v1/site", json={"theme": {"dark": {"chosen": "orange"}}}, headers={"X-CSRF": csrf})
    assert bad.status_code == 422 and any("chosen" in e["path"] for e in bad.get_json()["errors"])


def test_a_button_shadow_can_be_set_measure_by_measure(app, client, csrf, admin):
    resp = client.patch("/api/v1/site", json={"theme": {"light": {
        "secondary_shadow": "custom", "secondary_shadow_x": -2, "secondary_shadow_y": 4,
        "secondary_shadow_blur": 12, "secondary_shadow_spread": 1, "secondary_shadow_color": "#102030",
        "secondary_shadow_opacity": 25, "secondary_shadow_hover_y": 14, "secondary_shadow_hover_opacity": 40,
        "hero_buttons_own": True, "hero_button_shadow": "custom", "hero_button_shadow_blur": 0}}}, headers=h(csrf))
    assert resp.status_code == 200, resp.get_json()
    light = client.get("/admin/preview").data.decode().split(':root[data-theme="dark"]', 1)[0]
    assert "--secondary-shadow: -2px 4px 12px 1px color-mix(in srgb, #102030 25%, transparent);" in light
    assert "--secondary-shadow-hover: 0px 14px 30px 0px color-mix(in srgb, #241a34 40%, transparent);" in light
    assert "--hero-btn-shadow: 0px 3px 0px 0px color-mix(in srgb, #241a34 8%, transparent);" in light
    # A measure out of range is refused, with its path.
    resp = client.patch("/api/v1/site", json={"theme": {"light": {"secondary_shadow_blur": 500}}}, headers=h(csrf))
    assert resp.status_code == 422
    assert any(e["path"].endswith("secondary_shadow_blur") for e in resp.get_json()["errors"])


def test_a_text_section_badge_can_have_its_own_look(app, client, csrf, admin):
    doc = client.get("/api/v1/site").get_json()["document"]
    doc["sections"].append({"id": "open", "type": "text", "icon": "github", "title": "Free and open source"})
    assert client.put("/api/v1/site", json=doc, headers=h(csrf)).status_code == 200
    doc = client.get("/api/v1/site").get_json()["document"]
    sec = next(s for s in doc["sections"] if s["id"] == "open")
    # Off by default: the theme's badge, as before.
    assert sec["badge"]["own"] is False
    page = client.get("/admin/preview").data.decode()
    assert '<div class="badge-icon reveal-me">' in page
    sec["badge"].update(own=True, box="#ffffff", box_dark="#212830", box_opacity=90, gradient=False,
                        icon="#212830", icon_dark="#f7df1e", border_opacity=40, border_width=2,
                        shadow="none", radius=20, size=96)
    assert client.put("/api/v1/site", json=doc, headers=h(csrf)).status_code == 200
    page = client.get("/admin/preview").data.decode()
    assert 'class="badge-icon badge-icon--own badge-icon--shadow-none reveal-me"' in page
    for part in ("--bl: #ffffff;", "--bd: #212830;", "--ba: 90%;", "--il: #212830;", "--id: #f7df1e;",
                 "--la: 40%;", "--lw: 2px;", "--br: 20px;", "--bz: 96px"):
        assert part in page, part
    # A value out of range is refused, with its path.
    sec["badge"]["size"] = 400
    resp = client.put("/api/v1/site", json=doc, headers=h(csrf))
    assert resp.status_code == 422
    assert any(e["path"].endswith(".badge.size") for e in resp.get_json()["errors"])
    assert site_schema.SECTION_TYPES["text"].fields["badge"].to_json()["switch"] == "own"


def test_a_text_section_stored_before_the_badge_look_still_renders(app, client, csrf, admin):
    import json as _json
    from flatout.models import SiteDocument, db
    doc = client.get("/api/v1/site").get_json()["document"]
    doc["sections"].append({"id": "open", "type": "text", "icon": "github", "title": "Free and open source"})
    assert client.put("/api/v1/site", json=doc, headers=h(csrf)).status_code == 200
    with app.app_context():
        row = db.session.get(SiteDocument, "draft")
        stored = _json.loads(row.data)
        for sec in stored["sections"]:
            sec.pop("badge", None)
        row.data = _json.dumps(stored)
        db.session.commit()
    resp = client.get("/admin/preview")
    assert resp.status_code == 200 and '<div class="badge-icon reveal-me">' in resp.data.decode()


