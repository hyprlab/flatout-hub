"""Server-side fetches reach public addresses only, and GitHub names can't
walk out of the API path they are put in."""
import http.server
import threading

import pytest

from flatout import fetch, ghost_import, github
from flatout.jobs import JobError


@pytest.fixture()
def local_server():
    """A web server on loopback that counts the requests reaching it."""
    hits = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            if self.path == "/hop":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{self.server.server_port}/secret")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"internal")

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("0.0.0.0", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port, hits
    server.shutdown()


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::ffff:127.0.0.1]", "2130706433", "0.0.0.0"])
def test_loopback_is_refused(app, local_server, host):
    port, hits = local_server
    with app.app_context(), pytest.raises(fetch.FetchError, match="not a public address"):
        fetch.get(f"http://{host}:{port}/")
    assert hits == []


@pytest.mark.parametrize("address", ["10.0.0.1", "172.17.0.1", "192.168.1.20", "169.254.169.254",
                                     "100.64.0.1", "::1", "fe80::1", "fd00::1"])
def test_non_public_addresses_are_private(address):
    assert fetch.is_private(address)


@pytest.mark.parametrize("address", ["140.82.112.6", "2606:4700::6810:84e5"])
def test_public_addresses_are_not(address):
    assert not fetch.is_private(address)


def test_a_redirect_to_loopback_is_refused(app, local_server, monkeypatch):
    port, hits = local_server
    real = fetch.is_private
    # 127.0.0.2 stands in for a public site that redirects inward.
    monkeypatch.setattr(fetch, "is_private", lambda a: a != "127.0.0.2" and real(a))
    with app.app_context(), pytest.raises(fetch.FetchError, match="not a public address"):
        fetch.get(f"http://127.0.0.2:{port}/hop")
    assert hits == ["/hop"]


def test_private_fetches_can_be_allowed(app, local_server):
    port, hits = local_server
    app.config["ALLOW_PRIVATE_FETCHES"] = True
    with app.app_context():
        assert fetch.get(f"http://127.0.0.1:{port}/").content == b"internal"
    assert hits == ["/"]


@pytest.mark.parametrize("name", ["../user", "..", "a/b", "-x", "x" * 40, ""])
def test_github_account_names_are_checked(app, name):
    with app.app_context(), pytest.raises(fetch.FetchError):
        github.list_repos(name)


def test_the_repository_list_refuses_a_path(client, csrf, admin):
    resp = client.get("/api/v1/github/repos?user=../user", headers={"X-CSRF": csrf})
    assert resp.status_code == 400


@pytest.mark.parametrize("repo, ok", [("hyprlab/flatout", True), ("a-b/c.d_e", True), ("../user", False),
                                      ("x/..", False), ("x/.", False), ("x/../y", False)])
def test_repository_names(repo, ok):
    assert bool(github.REPO_RE.match(repo)) is ok


@pytest.mark.parametrize("url, repo", [
    ("https://github.com/hyprlab/flatout", "hyprlab/flatout"),
    ("https://github.com/hyprlab/flatout.git", "hyprlab/flatout"),
    ("https://github.com/hyprlab/flatout/tree/main", "hyprlab/flatout"),
    ("https://github.com/../user", ""),
    ("https://github.com/x/..", ""),
])
def test_repository_from_url(url, repo):
    assert github.repo_from_url(url) == repo


@pytest.mark.parametrize("site, clean", [
    ("https://blog.example.org/", "https://blog.example.org"),
    ("https://example.org/blog", "https://example.org/blog"),
    ("http://10.0.0.5:8080/secret?x=", "http://10.0.0.5:8080/secret"),
    ("https://user:pw@example.org#frag", "https://example.org"),
    ("", ""),
])
def test_ghost_site_address_keeps_no_query(site, clean):
    assert ghost_import.site_address(site) == clean


def test_ghost_site_address_must_be_web(app):
    with pytest.raises(JobError):
        ghost_import.site_address("file:///etc/passwd")


def test_ghost_upload_refuses_a_site_with_a_query(client, csrf, admin):
    import io
    resp = client.post("/api/v1/import/ghost", data={
        "file": (io.BytesIO(b"{}"), "export.json"), "site": "http://10.0.0.5/x?y=",
    }, headers={"X-CSRF": csrf}, content_type="multipart/form-data")
    assert resp.status_code == 422
