"""Configuration.

Everything an operator can change is an environment variable with a working
default, so the app starts with no configuration at all. Values an admin
changes while the app runs live in the ``settings`` table instead (see
``models.get_setting``); the variables here are only the fresh-install
defaults for those.
"""
import hashlib
import os
import secrets
from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
# Runtime state (the SQLite file, the generated secret key) lives here. In
# Docker it is the /data volume; locally it is ./var, which git ignores. The
# repository's own data/ directory holds tracked assets and is a different thing.
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR / "var"))
DATA_DIR.mkdir(parents=True, exist_ok=True)


def _secret_key() -> str:
    """SECRET_KEY from the environment, otherwise a generated one kept in the
    data directory, so sessions survive a restart."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    keyfile = DATA_DIR / ".secret_key"
    if keyfile.exists():
        return keyfile.read_text().strip()
    key = secrets.token_hex(32)
    keyfile.write_text(key)
    keyfile.chmod(0o600)
    return key


def _cookie_name(kind: str, key: str) -> str:
    """Named after the secret key, so each install has its own. Browsers share
    cookies between the ports of one host: under Flask's default names, any
    other app at the same address signed this one out when it set its own."""
    return f"flatout_hub_{kind}_{hashlib.blake2b(key.encode(), digest_size=4).hexdigest()}"


def _flag(name: str, default: str) -> bool:
    return os.environ.get(name, default).strip().lower() not in ("0", "false", "no", "")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


class Config:
    APP_NAME = os.environ.get("APP_NAME", "Flatout Hub")
    APP_TAGLINE = os.environ.get("APP_TAGLINE", "A self-hosted homepage for a developer's apps")
    # The repository About links to, for the source and, on GitHub, the
    # release notes, the issues and the update check. Empty hides them.
    SOURCE_URL = os.environ.get("SOURCE_URL", "https://github.com/hyprlab/flatout-hub")

    SECRET_KEY = _secret_key()
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{DATA_DIR / 'hub.db'}"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}

    # The session cookie. SESSION_COOKIE_SECURE stays off by default because
    # the app is often reached over plain HTTP on a LAN; turn it on behind TLS.
    SESSION_COOKIE_NAME = _cookie_name("session", SECRET_KEY)
    REMEMBER_COOKIE_NAME = _cookie_name("remember", SECRET_KEY)
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _flag("SESSION_COOKIE_SECURE", "0")
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    # A month, not Flask-Login's default year: a stolen remember-me cookie
    # should age out on its own.
    REMEMBER_COOKIE_DURATION = timedelta(days=30)

    # How many reverse proxies sit in front of the app (Cloudflare Tunnel,
    # Caddy, Traefik...). 0 trusts no X-Forwarded-* header at all. Setting it
    # higher than the real number lets a client spoof its own IP address.
    TRUST_PROXY = _int("TRUST_PROXY", 0)

    # Cloudflare Turnstile. Leave both unset to run without the challenge.
    TURNSTILE_SITE_KEY = os.environ.get("TURNSTILE_SITE_KEY", "")
    TURNSTILE_SECRET_KEY = os.environ.get("TURNSTILE_SECRET_KEY", "")

    # The largest upload accepted, in megabytes: an image, a font, or a piece
    # of a backup being restored.
    MAX_UPLOAD_MB = _int("MAX_UPLOAD_MB", 512)
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024

    # ——— Fresh-install defaults; an admin overrides these at runtime ———
    # Accounts are for the people who run the site, so sign-up starts closed.
    ALLOW_REGISTRATION = _flag("ALLOW_REGISTRATION", "0")
    # Fetch from loopback, LAN and other non-public addresses. Off by default:
    # a project's site, a page or a redirect could otherwise point the Hub at
    # services on its own network.
    ALLOW_PRIVATE_FETCHES = _flag("ALLOW_PRIVATE_FETCHES", "0")
    # How often, in minutes, the Hub checks GitHub and the projects' sites
    # for changes. 0 turns the periodic check off; webhooks still work.
    WORKER_MINUTES = _int("WORKER_MINUTES", 30)
    # The GitHub account (a user or an organization) whose repositories the
    # Hub lists, and a token for a higher rate limit and private details.
    # Both can be set in the admin instead, which wins.
    GITHUB_USER = os.environ.get("GITHUB_USER", "")
    GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")

    # Last, so the lines above still see the module's Path.
    DATA_DIR = str(DATA_DIR)
