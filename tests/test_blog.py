"""The blog: posts and pages, their history, tags, authors and snippets."""
import json
import re
from datetime import datetime, timedelta, timezone

LEX = json.dumps({"root": {"children": [{"type": "paragraph", "children": [
    {"type": "extended-text", "text": "Hello there", "format": 0, "detail": 0, "mode": "normal", "style": "",
     "version": 1}], "direction": None, "format": "", "indent": 0, "version": 1}],
    "direction": None, "format": "", "indent": 0, "type": "root", "version": 1}})


def h(csrf):
    return {"X-CSRF": csrf}


def make(client, csrf, **body):
    resp = client.post("/api/v1/posts", json=body, headers=h(csrf))
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()["post"]


def test_a_new_post_is_a_draft_with_its_writer_as_author(client, csrf, admin):
    p = make(client, csrf, title="My first post", lexical=LEX, html="<p>Hello there</p>")
    assert p["status"] == "draft" and p["slug"] == "my-first-post" and p["url"] == "/my-first-post"
    assert p["authors"][0]["email"] == admin["username"] and p["plaintext"] == "Hello there"
    assert p["reading_time"] == 1 and p["excerpt"] == "Hello there"
    revs = client.get(f"/api/v1/posts/{p['id']}/revisions").get_json()["revisions"]
    assert [r["reason"] for r in revs] == ["initial_revision"]


def test_slugs_dont_clash_with_projects_pages_or_the_hub(client, csrf, admin):
    client.post("/api/v1/projects", json={"github_repo": "me/hylki"}, headers=h(csrf))
    p = make(client, csrf, title="Hylki")
    assert p["slug"] == "hylki-2"
    resp = client.patch(f"/api/v1/posts/{p['id']}", json={"slug": "admin"}, headers=h(csrf))
    assert resp.status_code == 422 and "Hub" in resp.get_json()["errors"][0]["message"]
    resp = client.patch(f"/api/v1/posts/{p['id']}", json={"slug": "hylki"}, headers=h(csrf))
    assert resp.status_code == 422
    long = "bswiper-mass-delete-bluesky-posts-and-reposts-from-your-self-hosted-pds-ubuntu-22-04-guide"
    assert client.patch(f"/api/v1/posts/{p['id']}", json={"slug": long}, headers=h(csrf)).get_json()["post"]["slug"] == long


def test_tags_by_name_are_made_and_the_first_is_primary(client, csrf, admin):
    p = make(client, csrf, title="Tagged", tags=["Linux", "#internal", {"name": "Servers"}])
    assert [t["name"] for t in p["tags"]] == ["Linux", "#internal", "Servers"]
    assert p["primary_tag"]["slug"] == "linux" and p["tags"][1]["visibility"] == "internal"
    p = client.patch(f"/api/v1/posts/{p['id']}", json={"tags": ["Servers", "Linux"]}, headers=h(csrf)).get_json()["post"]
    assert [t["slug"] for t in p["tags"]] == ["servers", "linux"]
    tags = client.get("/api/v1/tags").get_json()["tags"]
    assert {t["slug"] for t in tags} == {"linux", "hash-internal", "servers"}


def test_publishing_scheduling_and_unpublishing(client, csrf, admin):
    p = make(client, csrf, title="Out soon", html="<p>x</p>")
    url = f"/api/v1/posts/{p['id']}"
    soon = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()
    v = client.patch(url, json={"status": "scheduled", "published_at": soon}, headers=h(csrf)).get_json()["post"]
    assert v["status"] == "scheduled"
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    assert client.patch(url, json={"status": "scheduled", "published_at": past}, headers=h(csrf)).status_code == 422
    v = client.patch(url, json={"status": "published"}, headers=h(csrf)).get_json()["post"]
    assert v["status"] == "published" and v["published_at"]
    v = client.patch(url, json={"status": "draft"}, headers=h(csrf)).get_json()["post"]
    assert v["status"] == "draft"
    reasons = [r["reason"] for r in client.get(url + "/revisions").get_json()["revisions"]]
    assert reasons[:2] == ["unpublished", "published"]


def test_a_save_from_an_older_copy_is_refused(client, csrf, admin):
    p = make(client, csrf, title="Two tabs")
    url = f"/api/v1/posts/{p['id']}"
    first = client.patch(url, json={"title": "Tab one", "updated_at": p["updated_at"]}, headers=h(csrf))
    assert first.status_code == 200
    second = client.patch(url, json={"title": "Tab two", "updated_at": p["updated_at"]}, headers=h(csrf))
    assert second.status_code == 409
    assert client.get(url).get_json()["post"]["title"] == "Tab one"


def test_history_keeps_explicit_saves_and_restores(client, csrf, admin):
    p = make(client, csrf, title="v1", lexical=LEX)
    url = f"/api/v1/posts/{p['id']}"
    client.patch(url, json={"title": "v2"}, headers=h(csrf))
    client.patch(url + "?save=autosave", json={"title": "v3"}, headers=h(csrf))     # within ten minutes: not kept
    revs = client.get(url + "/revisions").get_json()["revisions"]
    assert [r["title"] for r in revs] == ["v2", "v1"]
    v = client.post(f"{url}/revisions/{revs[1]['id']}/restore", json={}, headers=h(csrf)).get_json()["post"]
    assert v["title"] == "v1"


def test_copy_links_and_delete(client, csrf, admin):
    p = make(client, csrf, title="Original", tags=["Linux"], html="<p>Body</p>")
    c = client.post(f"/api/v1/posts/{p['id']}/copy", headers=h(csrf)).get_json()["post"]
    assert c["title"] == "Original (Copy)" and c["status"] == "draft" and c["tags"][0]["slug"] == "linux"
    client.patch(f"/api/v1/posts/{p['id']}", json={"status": "published"}, headers=h(csrf))
    groups = client.get("/api/v1/posts/links?q=orig").get_json()["groups"]
    assert groups[0]["items"][0]["url"] == "/original"
    assert client.delete(f"/api/v1/posts/{c['id']}", headers=h(csrf)).status_code == 200
    assert client.get(f"/api/v1/posts/{c['id']}").status_code == 404


def test_snippets_and_authors(client, csrf, admin):
    s = client.post("/api/v1/snippets", json={"name": "Sign-off", "value": LEX}, headers=h(csrf))
    assert s.status_code == 201
    client.post("/api/v1/snippets", json={"name": "Sign-off", "value": LEX}, headers=h(csrf))
    assert len(client.get("/api/v1/snippets").get_json()["snippets"]) == 1
    a = client.post("/api/v1/authors", json={"name": "Guest Writer"}, headers=h(csrf)).get_json()["author"]
    assert a["slug"] == "guest-writer"
    p = make(client, csrf, title="By a guest", authors=[a["id"]])
    assert [x["name"] for x in p["authors"]] == ["Guest Writer"]
    assert client.delete(f"/api/v1/authors/{a['id']}", headers=h(csrf)).status_code == 409


def _go_live(client, csrf):
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    client.patch("/api/v1/site/status", json={"status": "published"}, headers=h(csrf))


def test_a_published_post_is_on_the_site_and_a_draft_is_not(app, client, csrf, admin):
    _go_live(client, csrf)
    p = make(client, csrf, title="Hello world", html="<p>First words.</p>", tags=["Linux"],
             custom_excerpt="A short summary.")
    visitor = app.test_client()
    assert visitor.get("/hello-world").status_code == 404                # still a draft
    client.patch(f"/api/v1/posts/{p['id']}", json={"status": "published"}, headers=h(csrf))
    page = visitor.get("/hello-world")
    text = page.get_data(as_text=True)
    assert page.status_code == 200 and '<h1 class="gh-article-title">Hello world</h1>' in text
    assert '<a class="gh-article-tag" href="/tag/linux">Linux</a>' in text and "<p>First words.</p>" in text
    assert '<meta property="og:type" content="article">' in text and '"@type": "Article"' in text
    assert visitor.get("/hello-world/").status_code in (301, 308)       # Ghost's addresses end in a slash
    assert visitor.get(f"/p/{p['uuid']}").headers["X-Robots-Tag"] == "noindex"


def test_archives_feeds_and_the_sitemap(app, client, csrf, admin):
    _go_live(client, csrf)
    p = make(client, csrf, title="Feed me", html="<p>Body</p>", tags=["Servers"], status="published")
    visitor = app.test_client()
    assert "Feed me" in visitor.get("/blog").get_data(as_text=True)
    assert "Feed me" in visitor.get("/tag/servers").get_data(as_text=True)
    author = p["authors"][0]["slug"]
    assert "Feed me" in visitor.get(f"/author/{author}").get_data(as_text=True)
    assert visitor.get("/page/2").headers["Location"].endswith("/blog")          # one page holds them all
    rss = visitor.get("/rss/")
    assert rss.mimetype == "application/rss+xml" and "<title><![CDATA[Feed me]]></title>" in rss.get_data(as_text=True)
    assert "<category><![CDATA[Servers]]></category>" in visitor.get("/tag/servers/rss/").get_data(as_text=True)
    sitemap = visitor.get("/sitemap.xml").get_data(as_text=True)
    assert "/feed-me</loc>" in sitemap and "/tag/servers</loc>" in sitemap
    assert visitor.get("/tag/nope").status_code == 404


def test_scripts_in_a_post_run_under_the_content_policy(app, client, csrf, admin):
    _go_live(client, csrf)
    make(client, csrf, title="Scripted", status="published", html='<p>x</p><script>window.x = 1</script>',
         codeinjection_foot="<script src=\"https://example.org/a.js\"></script>")
    resp = app.test_client().get("/scripted")
    nonce = re.search(r"'nonce-([^']+)'", resp.headers["Content-Security-Policy"]).group(1)
    text = resp.get_data(as_text=True)
    assert f'<script nonce="{nonce}">window.x = 1</script>' in text
    assert f'<script nonce="{nonce}" src="https://example.org/a.js">' in text


def test_the_html_is_rendered_from_the_document_with_text_inside_cards(client, csrf, admin):
    doc = json.dumps({"root": {"type": "root", "version": 1, "direction": None, "format": "", "indent": 0, "children": [
        {"type": "callout", "version": 1, "calloutText": "<p dir=\"ltr\"><span>Watch out</span></p>",
         "calloutEmoji": "💡", "backgroundColor": "blue"}]}})
    p = make(client, csrf, title="Callout", lexical=doc, html="<p>stale browser html</p>")
    assert "Watch out" in p["html"] and "kg-callout-card-blue" in p["html"] and "stale" not in p["html"]
    assert p["plaintext"] == "💡\nWatch out" or "Watch out" in p["plaintext"]


def test_media_takes_video_audio_and_files_for_the_cards(app, client, csrf, admin):
    import io
    mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 200
    mp3 = b"ID3\x04\x00\x00" + b"\x00" * 200
    up = lambda data, name, q="": client.post(f"/api/v1/media{q}", data={"file": (io.BytesIO(data), name)},
                                              headers=h(csrf), content_type="multipart/form-data")
    v = up(mp4, "clip.mp4").get_json()["media"]
    a = up(mp3, "song.mp3").get_json()["media"]
    assert v["kind"] == "video" and v["mime"] == "video/mp4" and a["kind"] == "audio"
    assert up(b"<html><script>x</script></html>", "page.html").status_code == 400      # not without the file card
    f = up(b"<html><script>x</script></html>", "notes.html", "?kind=file").get_json()["media"]
    assert f["kind"] == "file" and f["url"].endswith(".html")
    got = app.test_client().get(f["url"])
    assert got.mimetype == "application/octet-stream" and "attachment" in got.headers["Content-Disposition"]
    assert "sandbox" in got.headers["Content-Security-Policy"]
    assert app.test_client().get(v["url"]).mimetype == "video/mp4"


def test_the_blogs_page_has_every_post_then_topics(app, client, csrf, admin):
    visitor = app.test_client()
    _go_live(client, csrf)
    assert ">Blog</a>" not in visitor.get("/").get_data(as_text=True)               # nothing published yet
    for i in range(9):
        make(client, csrf, title=f"Post {i}", html="<p>Body</p>", status="published",
             tags=[["Linux", "#x"], ["Servers"], ["Bluesky"], ["Windows"]][i % 4],
             published_at=f"2026-01-0{i + 1}T10:00:00Z")
    make(client, csrf, title="Not yet", tags=["Linux"])
    home = visitor.get("/").get_data(as_text=True)
    assert 'href="/blog">Blog</a>' in home
    page = visitor.get("/blog").get_data(as_text=True)
    latest, *topics = page.split('<section class="gh-topic ')[1:]
    assert all(f">Post {i}</h3>" in latest for i in range(9)) and "Not yet" not in page
    assert latest.index("Post 8<") < latest.index("Post 0<") and latest.count("gh-card large") == 1
    # By default the three most used tags with pictures, the rest as lists.
    assert [t.split('<a href="/tag/')[1].split('"')[0] for t in topics] == ["linux", "bluesky", "servers", "windows"]
    assert topics[3].startswith("gh-topic-minimal") and "gh-topic-grid" in topics[2]

    client.patch("/api/v1/site", json={"blog_page": {"nav_label": "", "title": "News", "count": 4, "topics": [
        {"tag": "windows", "look": "grid"}, {"tag": "Linux", "look": "list"}, {"tag": "gone"}, {"tag": "#x"}]}},
        headers=h(csrf))
    draft = client.get("/admin/preview/blog").get_data(as_text=True)
    assert ">News</h1>" in draft and "/tag/servers" not in draft and draft.index("/tag/windows") < draft.index("/tag/linux")
    assert ">News</h1>" not in visitor.get("/blog").get_data(as_text=True)           # until it is published
    client.post("/api/v1/site/publish", json={}, headers=h(csrf))
    assert 'href="/blog">Blog</a>' not in visitor.get("/").get_data(as_text=True)
    assert visitor.get("/page/2").headers["Location"].endswith("/blog/page/2")
    last = visitor.get("/blog/page/3").get_data(as_text=True)
    assert "Post 0" in last and "gh-topic-minimal" not in last
    assert visitor.get("/blog/page/4").status_code == 404


def test_a_site_saved_before_the_blogs_page_still_shows_it(app, client, csrf, admin):
    from flatout.models import SiteDocument, db
    _go_live(client, csrf)
    make(client, csrf, title="Older site", html="<p>x</p>", status="published")
    with app.app_context():
        row = db.session.get(SiteDocument, "live")
        doc = json.loads(row.data)
        doc.pop("blog_page")
        row.data = json.dumps(doc)
        db.session.commit()
    page = app.test_client().get("/blog").get_data(as_text=True)
    assert "Older site" in page and ">Latest</h1>" in page


def test_text_for_excerpts_reads_as_written():
    from flatout.blog import text_of
    assert text_of('<p>I use <a href="/x">Bluesky</a>, the <b>app</b>.</p><ul><li>One</li><li>Two</li></ul>') == \
        "I use Bluesky, the app.\nOne\nTwo"


def test_the_search_covers_apps_and_posts(app, client, csrf, admin):
    from flatout.models import Project, db
    _go_live(client, csrf)
    visitor = app.test_client()
    assert "data-search-open" not in visitor.get("/").get_data(as_text=True)         # nothing to find yet
    for repo in ("me/hylki", "me/secret"):
        client.post("/api/v1/projects", json={"github_repo": repo}, headers=h(csrf))
    with app.app_context():
        shown, hidden = Project.query.order_by(Project.id).all()
        shown.overrides = json.dumps({"name": "Hylki", "tagline": "An email client", "icon": "https://example.org/i.png"})
        hidden.visible = False
        db.session.commit()
    assert "data-search-open" in visitor.get("/").get_data(as_text=True)
    make(client, csrf, title="Found", html="<p>Body</p>", status="published", tags=["Linux", "#x"],
         feature_image="https://example.org/p.jpg", published_at="2026-08-10T12:00:00Z")
    make(client, csrf, title="A draft")
    index = visitor.get("/search.json").get_json()
    assert [(p["name"], p["text"], p["url"]) for p in index["projects"]] == [("Hylki", "An email client", "/hylki")]
    assert index["projects"][0]["icon"] == "https://example.org/i.png"
    assert [(p["title"], p["image"], p["date"]) for p in index["posts"]] == \
        [("Found", "https://example.org/p.jpg", "Aug 10, 2026")]
    assert [t["name"] for t in index["tags"]] == ["Linux"]
