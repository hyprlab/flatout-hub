"""Importing a Ghost blog, from an export file; the pictures' downloads are faked."""
import base64
import json

from flatout import fetch, ghost_import, media
from flatout.models import Post, Tag, db

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def h(csrf):
    return {"X-CSRF": csrf}


class FakeResp:
    def __init__(self, data):
        self.content = data


def export(tmp_path):
    lex = json.dumps({"root": {"type": "root", "version": 1, "children": [
        {"type": "image", "version": 1, "src": "__GHOST_URL__/content/images/2026/08/shot.png", "caption": "A shot"},
        {"type": "paragraph", "version": 1, "children": [{"type": "extended-text", "text": "Hello", "format": 0,
                                                          "version": 1}]}]}})
    data = {"db": [{"data": {
        "settings": [{"key": "url", "value": "https://old.example.org"}],
        "users": [{"id": "u1", "name": "Jason", "slug": "jason", "email": "jason@example.org", "bio": "Writes things",
                   "profile_image": "__GHOST_URL__/content/images/2023/06/me.jpg"}],
        "tags": [{"id": "t1", "name": "Linux", "slug": "linux", "description": "Penguins"},
                 {"id": "t2", "name": "#project", "slug": "hash-project"}],
        "posts": [
            {"id": "p1", "uuid": "11111111-2222-3333-4444-555555555555", "type": "post", "title": "A post",
             "slug": "a-post", "status": "published", "lexical": lex, "visibility": "public",
             "html": '<figure class="kg-card kg-image-card"><img src="__GHOST_URL__/content/images/2026/08/shot.png" '
                     'srcset="__GHOST_URL__/content/images/size/w600/2026/08/shot.png 600w, '
                     '__GHOST_URL__/content/images/2026/08/shot.png 1200w" sizes="(min-width: 720px) 720px">'
                     '</figure><p>Hello</p>',
             "feature_image": "__GHOST_URL__/content/images/size/w1200/2026/08/shot.png",
             "published_at": "2026-08-10T12:00:00.000Z", "created_at": "2026-08-01T10:00:00.000Z",
             "updated_at": "2026-08-10T12:00:00.000Z", "featured": 1},
            {"id": "p2", "uuid": "66666666-2222-3333-4444-555555555555", "type": "post", "title": "Old draft",
             "slug": "old-draft", "status": "draft", "lexical": None, "html": "<p>From the old editor</p>"},
            {"id": "p3", "uuid": "77777777-2222-3333-4444-555555555555", "type": "page", "title": "Hylki",
             "slug": "hylki", "status": "published", "html": "<p>Old project page</p>"},
            {"id": "p4", "uuid": "88888888-2222-3333-4444-555555555555", "type": "page", "title": "Now",
             "slug": "now", "status": "published", "html": "<p>What I'm doing</p>"},
        ],
        "posts_tags": [{"post_id": "p1", "tag_id": "t1", "sort_order": 0}, {"post_id": "p1", "tag_id": "t2", "sort_order": 1}],
        "posts_authors": [{"post_id": "p1", "author_id": "u1", "sort_order": 0}],
        "posts_meta": [{"post_id": "p1", "meta_title": "A post, for search", "feature_image_caption": "Caption"}],
    }}]}
    path = tmp_path / "ghost.json"
    path.write_text(json.dumps(data))
    return path


def test_a_ghost_export_comes_over_with_its_pictures(app, client, csrf, admin, tmp_path, monkeypatch):
    client.post("/api/v1/projects", json={"github_repo": "me/hylki"}, headers=h(csrf))
    with app.app_context():                                          # the same person, with an account here
        from flatout import blog
        from flatout.models import User
        user = User(username="jason@example.org", name="Jason M")
        user.set_password("a-Long-Password-1")
        db.session.add(user)
        db.session.commit()
        assert blog.author_for_user(user).slug == "jason-m"
        db.session.commit()
    fetched = []
    monkeypatch.setattr(fetch, "get", lambda url, **kw: (fetched.append(url), FakeResp(PNG))[1])
    path = export(tmp_path)
    lines = []
    with app.app_context():
        ghost_import.run({"kind": "file", "path": str(path)}, None, lines)
        post = Post.query.filter_by(slug="a-post").first()
        assert post.uuid == "11111111-2222-3333-4444-555555555555" and post.status == "published" and post.featured
        assert post.feature_image.startswith("/media/") and post.feature_image in post.html
        assert "__GHOST_URL__" not in post.html + post.lexical and "srcset" not in post.html
        assert post.feature_image in post.lexical
        assert [t.slug for t in post.tags] == ["linux", "hash-project"] and Tag.query.filter_by(slug="hash-project").first().internal
        assert post.meta_title == "A post, for search" and post.authors[0].bio == "Writes things"
        assert post.authors[0].profile_image.startswith("/media/")
        assert post.authors[0].slug == "jason"                       # /author/jason/ keeps working
        assert post.published_at.isoformat().startswith("2026-08-10T12:00")
        draft = Post.query.filter_by(slug="old-draft").first()
        assert draft.status == "draft" and draft.lexical == "" and draft.html == "<p>From the old editor</p>"
        assert Post.query.filter_by(slug="hylki").first() is None            # the Hub's project page stays
        assert Post.query.filter_by(slug="now", type="page").first() is not None
    # The original once, not once per size; the export file is removed afterwards.
    assert fetched.count("https://old.example.org/content/images/2026/08/shot.png") == 1
    assert not path.exists()
    assert any("Skipped the page /hylki" in line for line in lines)

    # Again: updated, not doubled.
    path = export(tmp_path)
    with app.app_context():
        ghost_import.run({"kind": "file", "path": str(path)}, None, [])
        assert Post.query.filter_by(type="post").count() == 2


def test_the_api_takes_a_key_without_storing_it(app, client, csrf, admin):
    bad = client.post("/api/v1/import/ghost", json={"site": "https://example.org", "key": "nope"}, headers=h(csrf))
    assert bad.status_code == 422
    key = "a" * 24 + ":" + "b" * 64
    resp = client.post("/api/v1/import/ghost", json={"site": "https://example.org", "key": key}, headers=h(csrf))
    assert resp.status_code == 202
    from flatout.models import Job
    with app.app_context():
        job = db.session.get(Job, resp.get_json()["job"]["id"])
        assert key not in job.payload and "b" * 64 not in job.payload
