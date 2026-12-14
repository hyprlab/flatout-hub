"""Fetching from GitHub and from the projects' sites.

One place for the timeouts, the size limit, the User-Agent and conditional
requests: a URL fetched before is asked for again with its ETag, and an
unchanged answer (304) costs nothing against GitHub's rate limit.

Only public addresses are fetched. Some addresses come from outside the
Hub (a project's site can redirect, a page names its embed endpoint, a
repository names its homepage), so loopback, private, link-local and other
non-public destinations are refused on every connection, redirects
included, unless ALLOW_PRIVATE_FETCHES is set for a site on the owner's own
network.
"""
from __future__ import annotations

import ipaddress
import os
import socket

import requests
from flask import current_app, has_app_context
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection, HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool

from . import __version__
from .jobs import JobError
from .models import end_worker_transaction

TIMEOUT = (5, 15)            # connect, read
MAX_BYTES = 4 * 1024 * 1024  # a README or a homepage; anything bigger is not what we want
USER_AGENT = f"FlatoutHub/{__version__} (+https://github.com/hyprlab/flatout-hub)"

PRIVATE_ADDRESS = "it is not a public address, and this Hub only fetches public ones"


class _PrivatePeer(Exception):
    # Deliberately not an OSError, so urllib3 neither retries nor rewraps it.
    pass


def private_allowed() -> bool:
    if has_app_context():
        return bool(current_app.config.get("ALLOW_PRIVATE_FETCHES"))
    return os.environ.get("ALLOW_PRIVATE_FETCHES", "0").lower() in ("1", "true", "yes", "on")


def is_private(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%", 1)[0])
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return not ip.is_global or ip.is_multicast


class _GuardedConnection:
    """Checked on every new connection, so redirects are covered, and on the
    connected socket itself, so DNS rebinding can't slip past the lookup."""

    def _new_conn(self):
        if private_allowed():
            return super()._new_conn()
        try:
            resolved = {info[4][0] for info in socket.getaddrinfo(
                self._dns_host, self.port, type=socket.SOCK_STREAM)}
        except socket.gaierror:
            resolved = set()  # urllib3 reports the failed lookup itself
        if any(is_private(address) for address in resolved):
            raise _PrivatePeer(self.host)
        sock = super()._new_conn()
        if is_private(sock.getpeername()[0]):
            sock.close()
            raise _PrivatePeer(self.host)
        return sock


class _GuardedHTTPConnection(_GuardedConnection, HTTPConnection):
    pass


class _GuardedHTTPSConnection(_GuardedConnection, HTTPSConnection):
    pass


class _GuardedHTTPPool(HTTPConnectionPool):
    ConnectionCls = _GuardedHTTPConnection


class _GuardedHTTPSPool(HTTPSConnectionPool):
    ConnectionCls = _GuardedHTTPSConnection


class _GuardedAdapter(HTTPAdapter):
    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {"http": _GuardedHTTPPool, "https": _GuardedHTTPSPool}


_session = requests.Session()
_session.headers["User-Agent"] = USER_AGENT
_session.mount("http://", _GuardedAdapter())
_session.mount("https://", _GuardedAdapter())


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
    except _PrivatePeer:
        raise FetchError(f"{url} could not be fetched: {PRIVATE_ADDRESS}.")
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
    except _PrivatePeer:
        raise FetchError(f"{url} could not be fetched: {PRIVATE_ADDRESS}.")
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
