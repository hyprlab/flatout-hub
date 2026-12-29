"""What the shell guarantees.

These cover what is easy to break while reshaping the app and expensive to
notice later: the setup gate, CSRF, the admin guard, sign-in, and the error
shapes the client depends on. Add to them rather than replacing them.
"""


def test_fresh_install_steers_to_setup(client):
    resp = client.get("/")
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/setup")


def test_api_before_setup_answers_json(client):
    resp = client.get("/api/v1/site")
    assert resp.status_code == 503 and "set up" in resp.get_json()["error"]


def test_health_answers_before_setup(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json()["ok"] is True


def test_setup_runs_once_and_names_the_app(client, csrf, admin):
    home = client.get("/")
    assert home.status_code == 200 and b"Gnomish" in home.data
    assert client.get("/admin").status_code == 200
    again = client.post("/setup", json={"username": "x@example.com", "password": "password1"},
                        headers={"X-CSRF": csrf})
    assert again.status_code == 409


def test_setup_closes_sign_up_by_default(app, client, csrf):
    client.post("/setup", json={"username": "a@example.com", "password": "password1"}, headers={"X-CSRF": csrf})
    resp = app.test_client().get("/register")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")


def test_post_without_csrf_is_refused(client, csrf, admin):
    resp = client.post("/api/v1/site/publish", json={})
    assert resp.status_code == 400
    assert "error" in resp.get_json()


def test_admin_pages_need_an_account(app, admin):
    stranger = app.test_client()
    for path in ("/admin", "/admin/site", "/admin/preview", "/admin/projects"):
        resp = stranger.get(path)
        assert resp.status_code == 302 and "/login" in resp.headers["Location"], path


def test_every_admin_page_renders(client, admin):
    for path in ("/admin", "/admin/site", "/admin/design", "/admin/pages", "/admin/media", "/admin/preview",
                 "/admin/projects", "/admin/api", "/admin/api/reference"):
        assert client.get(path).status_code == 200, path
    # Design was called Theme; the old address still leads there.
    moved = client.get("/admin/theme")
    assert moved.status_code == 301 and moved.headers["Location"].endswith("/admin/design")
    assert ">Design</span>" in client.get("/admin").data.decode()


def test_admin_routes_refuse_a_plain_account(second_user):
    other, token = second_user
    assert other.post("/settings/registration", json={"open": False},
                      headers={"X-CSRF": token}).status_code == 403


def test_admin_cannot_delete_or_demote_itself(client, csrf, admin):
    h = {"X-CSRF": csrf}
    assert client.post("/settings/users", json={"username": "b@example.com", "password": "password1"},
                       headers=h).status_code == 200
    assert client.post("/settings/users/1/delete", headers=h).status_code == 400
    assert client.post("/settings/users/1/toggle-admin", headers=h).status_code == 400


def test_deleting_a_user_deletes_their_tokens(client, csrf, admin, second_user):
    other, token = second_user
    assert other.post("/api/v1/tokens", json={"name": "theirs"}, headers={"X-CSRF": token}).status_code == 201
    assert client.post("/settings/users/2/delete", headers={"X-CSRF": csrf}).status_code == 200
    from flatout.models import ApiToken
    with client.application.app_context():
        assert ApiToken.query.count() == 0


def test_registration_can_be_closed(client, csrf, admin, app):
    client.post("/settings/registration", json={"open": False}, headers={"X-CSRF": csrf})
    stranger = app.test_client()
    resp = stranger.get("/register")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/login")


def test_login_next_cannot_leave_the_site(client, csrf, admin):
    client.post("/logout", headers={"X-CSRF": csrf})
    for bad in ("https://example.net/", "//example.net/", "/\\example.net"):
        resp = client.post(f"/login?next={bad}", data={
            "_csrf": csrf, "username": admin["username"], "password": admin["password"],
        })
        assert resp.headers["Location"] in ("/admin", "http://localhost/admin"), bad
        client.post("/logout", headers={"X-CSRF": csrf})


def test_failed_sign_ins_are_throttled(client, csrf, admin):
    client.post("/logout", headers={"X-CSRF": csrf})
    data = {"_csrf": csrf, "username": admin["username"], "password": "wrong-password"}
    codes = [client.post("/login", data=data).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429


def test_errors_are_json_for_the_api_and_the_site_404_for_people(client, csrf, admin):
    api = client.get("/api/v1/releases/999", headers={"X-CSRF": csrf})
    assert api.status_code == 404 and "error" in api.get_json()
    page = client.get("/no-such-page")
    assert page.status_code == 404 and b"It may have been moved or never existed." in page.data
    admin_page = client.get("/admin/no-such-page")
    assert admin_page.status_code == 404 and b"error-code" in admin_page.data


def test_a_trailing_slash_goes_to_the_address_without_it(client, admin):
    resp = client.get("/admin/")
    assert resp.status_code == 308 and resp.headers["Location"] == "/admin"
    resp = client.get("/admin/site/?x=1")
    assert resp.status_code == 308 and resp.headers["Location"] == "/admin/site?x=1"
    assert client.get("/admin/", follow_redirects=True).status_code == 200
    # Nothing at the address without it either: still a 404.
    assert client.get("/admin/no-such-page/").status_code == 404
    assert client.post("/admin/").status_code != 308       # only a GET or HEAD is sent on


def test_signed_out_api_calls_get_json_401(app, admin):
    stranger = app.test_client()
    resp = stranger.get("/api/v1/site")
    assert resp.status_code == 401 and "error" in resp.get_json()


def test_security_headers(client, admin):
    resp = client.get("/login", follow_redirects=True)
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["Cache-Control"] == "no-store"
    # The editor frames its own preview.
    assert client.get("/admin/preview").headers["X-Frame-Options"] == "SAMEORIGIN"


def test_turnstile_can_load_where_it_is_turned_on(app, client, admin, second_user):
    """Settings runs a real challenge before saving the keys, so an admin's
    pages allow Cloudflare's origin while Turnstile is still off; nobody
    else's do until it is on."""
    assert "challenges.cloudflare.com" in client.get("/admin").headers["Content-Security-Policy"]
    other, _ = second_user
    assert "challenges.cloudflare.com" not in other.get("/admin").headers["Content-Security-Policy"]
    assert "challenges.cloudflare.com" not in app.test_client().get("/login").headers["Content-Security-Policy"]


def test_html_carries_a_csp_and_the_page_own_scripts_its_nonce(client, admin):
    import re
    resp = client.get("/admin")
    policy = resp.headers["Content-Security-Policy"]
    nonce = re.search(r"script-src 'self' 'nonce-([^']+)'", policy).group(1)
    assert f'nonce="{nonce}"' in resp.get_data(as_text=True)
    # Same-origin for the app's own scripts, and for the editor's preview frame.
    assert "frame-src 'self'" in policy
    assert "object-src 'none'" in policy and "frame-ancestors 'self'" in policy
    # Image fields accept http:// as well as https:// addresses, and the post
    # editor previews uploads as blob: images; a post's embeds are frames.
    assert "img-src 'self' data: blob: https: http:" in policy
    assert "media-src 'self' blob: https:" in policy and "frame-src 'self' https:" in policy


def test_hsts_only_when_cookies_are_secure(app, admin):
    client = app.test_client()
    assert "Strict-Transport-Security" not in client.get("/login").headers
    app.config["SESSION_COOKIE_SECURE"] = True
    assert "max-age" in client.get("/login").headers["Strict-Transport-Security"]


def test_the_database_is_readable_only_by_the_app(app, client, csrf, admin, tmp_path):
    import stat
    # Write something so the WAL exists too.
    client.patch("/api/v1/site", json={"app": {"name": "Permed"}}, headers={"X-CSRF": csrf})
    for name in ("hub.db", "hub.db-wal", "hub.db-shm"):
        path = tmp_path / name
        if path.exists():
            assert stat.S_IMODE(path.stat().st_mode) == 0o600, name


def test_a_database_the_app_cant_chmod_still_starts(app, monkeypatch, caplog):
    """A file owned by another user but writable by the app (a NAS share)
    refuses chmod; the app logs that and keeps starting."""
    from pathlib import Path
    from flatout import _guard_db_permissions

    def refuse(self, mode):
        raise PermissionError(1, "Operation not permitted", str(self))
    monkeypatch.setattr(Path, "chmod", refuse)
    with app.app_context():
        _guard_db_permissions()
    assert "couldn't make" in caplog.text


def test_a_client_that_accepts_anything_is_sent_to_sign_in(app, admin):
    resp = app.test_client().get("/admin", headers={"Accept": "*/*"})
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_sign_out_asks_first(client, admin):
    html = client.get("/admin").get_data(as_text=True)
    assert 'popovertarget="sign-out-ask"' in html and "Sign out of Flatout Hub?" in html
    assert "ui/js/popover.js" in html  # what places the question over the account card
