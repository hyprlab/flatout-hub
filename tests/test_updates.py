"""Settings > About: the links to GitHub, and Check for updates.

GitHub is never called: github._json is replaced by a stand-in.
"""
import pytest

import flatout
from flatout import updates
from flatout.fetch import FetchError


@pytest.fixture()
def github(monkeypatch):
    """Answer with these tags, or raise; returns the URLs asked for."""

    def answer(tags=(), error=None):
        asked = []

        def get(url, *args, **kwargs):
            asked.append(url)
            if error:
                raise error
            return [{"tag_name": tag} for tag in tags]

        monkeypatch.setattr(updates.github, "_json", get)
        return asked

    return answer


@pytest.mark.parametrize("current, tags, newer", [
    ("1.2.0", [], None),
    ("1.2.0", ["v1.2.0", "v1.1.9"], None),
    ("1.2.0", ["v1.9.0", "v1.10.0", "v1.2.0"], "1.10.0"),
    ("1.2.0", ["v1.3.0-beta.1"], None),
    ("1.2.0", ["nightly", "v2"], None),
    ("1.3.0-beta.2", ["v1.3.0-beta.10", "v1.3.0-beta.9"], "1.3.0-beta.10"),
    ("1.3.0-beta.2", ["v1.3.0", "v1.3.0-beta.3"], "1.3.0"),
    ("1.3.0-beta.2", ["v1.2.9"], None),
    ("1.3.0-1", ["v1.3.0-beta"], "1.3.0-beta"),
    ("dev", ["v1.0.0"], None),
])
def test_which_release_is_newer(current, tags, newer):
    assert updates.newer_than(current, tags) == newer


@pytest.mark.parametrize("source, releases", [
    ("https://github.com/o/r", "https://github.com/o/r/releases"),
    ("https://github.com/o/r.git", "https://github.com/o/r/releases"),
    ("https://github.com/o/my.app/", "https://github.com/o/my.app/releases"),
    ("https://git.example.com/o/r", None),
    ("", None),
])
def test_the_releases_page(app, source, releases):
    app.config["SOURCE_URL"] = source
    with app.app_context():
        assert updates.repo_page("releases") == releases


def test_about_links_to_github(client, csrf, admin):
    html = client.get("/admin").data.decode()
    repo = "https://github.com/hyprlab/flatout-hub"
    for href in (f"{repo}/releases", repo, f"{repo}/issues", "https://hyprlab.co",
                 "https://www.gnu.org/licenses/agpl-3.0.html"):
        assert f'href="{href}" target="_blank"' in html
    assert f"What's new in {flatout.__version__}" in html and 'id="update-check"' in html


def test_checking(client, csrf, admin, github):
    asked = github(["v999.0.0"])
    assert client.get("/api/v1/updates").get_json() == {"newer": "999.0.0"}
    assert asked == ["https://api.github.com/repos/hyprlab/flatout-hub/releases?per_page=100"]
    github([f"v{flatout.__version__}"])
    assert client.get("/api/v1/updates").get_json() == {"newer": None}


def test_github_not_answering_is_said_in_words(client, csrf, admin, github):
    github(error=FetchError("api.github.com answered 403.", 403))
    resp = client.get("/api/v1/updates")
    assert resp.status_code == 502
    assert resp.get_json()["error"] == "Couldn't get the list of releases from GitHub. Try again later."


def test_only_admins_check_for_updates(app, client, csrf, second_user, github):
    asked = github(["v999.0.0"])
    other, _ = second_user
    assert 'id="update-check"' not in other.get("/admin").data.decode()
    assert other.get("/api/v1/updates").status_code == 403
    token = client.post("/api/v1/tokens", json={"name": "t", "scopes": ["read"]},
                        headers={"X-CSRF": csrf}).get_json()["token"]
    resp = app.test_client().get("/api/v1/updates", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 403
    assert asked == []


def test_about_without_a_github_repository(app, client, csrf, admin, github):
    asked = github(["v999.0.0"])
    app.config["SOURCE_URL"] = "https://git.example.com/o/r"
    html = client.get("/admin").data.decode()
    assert "Source code" in html and "What's new in" not in html
    assert "Report an issue" not in html and "update-check" not in html
    assert client.get("/api/v1/updates").status_code == 404
    app.config["SOURCE_URL"] = ""
    assert "Source code" not in client.get("/admin").data.decode()
    assert asked == []
