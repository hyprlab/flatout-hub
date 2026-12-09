"""Fetching from GitHub and from the projects' sites.

One place for the timeouts, the size limit, the User-Agent and conditional
requests: a URL fetched before is asked for again with its ETag, and an
unchanged answer (304) costs nothing against GitHub's rate limit. Every
address fetched here was set by the Hub's owner (a repository, a project's
site, a blog feed), so a site on the owner's own network is allowed.
"""
from __future__ import annotations

import requests

from . import __version__
from .jobs import JobError
from .models import end_worker_transaction

TIMEOUT = (5, 15)            # connect, read
MAX_BYTES = 4 * 1024 * 1024  # a README or a homepage; anything bigger is not what we want
USER_AGENT = f"FlatoutHub/{__version__} (+https://github.com/hyprlab/flatout-hub)"

_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT


class Unchanged(Exception):
    """The answer is the one fetched last time (304 Not Modified)."""


class FetchError(JobError):
    """A fetch that failed, worded for the person reading the sync log."""

    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


def get(url: str, headers: dict | None = None, etags: dict | None = None, accept: str = "",
        max_bytes: int = MAX_BYTES) -> requests.Response:
    """GET ``url``. With ``etags`` (URL -> ETag), sends the one stored for this
    URL and raises Unchanged on a 304; a new ETag is stored on success.
    Raises FetchError for anything but a 2xx."""
    end_worker_transaction()   # never hold the database's write lock across a fetch
    sent = dict(headers or {})
    if accept:
        sent["Accept"] = accept
    if etags is not None and etags.get(url):
        sent["If-None-Match"] = etags[url]
    try:
        resp = _session.get(url, headers=sent, timeout=TIMEOUT, stream=True)
        body = resp.raw.read(max_bytes + 1, decode_content=True)
    except requests.RequestException as err:
        raise FetchError(f"{url} could not be reached: {_reason(err)}")
    if len(body) > max_bytes:
        raise FetchError(f"{url} answered with more than {max_bytes // (1024 * 1024)} MB.")
    resp._content = body
    if resp.status_code == 304:
        raise Unchanged(url)
    if resp.status_code >= 400:
        raise FetchError(f"{url} answered {resp.status_code}.", resp.status_code)
    if etags is not None and resp.headers.get("ETag"):
        etags[url] = resp.headers["ETag"]
    return resp


def post_json(url: str, data: dict, headers: dict | None = None) -> requests.Response:
    end_worker_transaction()
    try:
        return _session.post(url, json=data, headers=headers or {}, timeout=TIMEOUT)
    except requests.RequestException as err:
        raise FetchError(f"{url} could not be reached: {_reason(err)}")


def _reason(err: Exception) -> str:
    text = str(err)
    for known, plain in (("timed out", "it took too long to answer"),
                         ("Name or service not known", "the name doesn't resolve"),
                         ("nodename nor servname", "the name doesn't resolve"),
                         ("Connection refused", "the connection was refused"),
                         ("CERTIFICATE_VERIFY_FAILED", "its certificate isn't valid")):
        if known in text:
            return plain
    return text[:200]
