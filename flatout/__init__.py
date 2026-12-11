"""Application factory.

Everything the shell needs is assembled here: the database, sessions, CSRF,
the first-run gate, security headers, error pages, the template globals the
layout reads, migrations and the background worker. Blueprints hold the routes.
"""
import logging
import os
import secrets
import threading
import time
from datetime import datetime

from flask import Flask, Response, g, jsonify, redirect, render_template, request, session, url_for
from flask_login import LoginManager, current_user
from sqlalchemy import event
from sqlalchemy.engine import Engine
from werkzeug.exceptions import HTTPException

from .config import Config
from .models import User, db, utcnow

#: The single source of truth for the version. tools/bump-version.sh edits this
#: line; the About section, /healthz, the release scripts and the Docker tags all
#: read it from here.
__version__ = "1.5.0"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("hub")

_worker_lock = threading.Lock()
_worker_running = False


@event.listens_for(Engine, "connect")
def _sqlite_pragmas(dbapi_conn, _record):
    """WAL lets the web threads read while the worker writes; busy_timeout makes
    a writer wait for the lock instead of failing at once; SQLite leaves foreign
    keys off unless asked."""
    if type(dbapi_conn).__module__.startswith("sqlite3"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=5000")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()
        # The sqlite3 driver starts transactions its own way, which breaks
        # SAVEPOINT: releasing one would commit it. With the driver's handling
        # off, SQLAlchemy begins each transaction itself (below), and
        # db.session.begin_nested() rolls back as it should.
        dbapi_conn.isolation_level = None


@event.listens_for(Engine, "begin")
def _sqlite_begin(conn):
    """The job thread and any request that changes something take the write
    lock as their transaction begins. In WAL mode a transaction that read
    first can't start writing once another connection has written since:
    SQLite refuses at once instead of waiting. Taken up front, the lock is
    waited for (busy_timeout) instead, and the job thread never holds it for
    long (it commits before every fetch, sync.py)."""
    if conn.dialect.name == "sqlite":
        from flask import has_request_context, request as req
        from .models import worker
        writing = getattr(worker, "active", False) or (
            has_request_context() and req.method not in ("GET", "HEAD", "OPTIONS"))
        conn.exec_driver_sql("BEGIN IMMEDIATE" if writing else "BEGIN")


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__)
    app.config.from_object(config_class)

    if app.config["TRUST_PROXY"] > 0:
        from werkzeug.middleware.proxy_fix import ProxyFix
        hops = app.config["TRUST_PROXY"]
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)

    db.init_app(app)

    login_manager = LoginManager(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = None   # the sign-in page explains itself

    @login_manager.user_loader
    def load_user(user_id):
        # "7.<password stamp>" (User.get_id): a sign-in from before the
        # password changed is no longer anyone's.
        raw_id, _, stamp = str(user_id).partition(".")
        try:
            user = db.session.get(User, int(raw_id))
        except ValueError:
            return None
        return user if user is not None and stamp and user.password_stamp == stamp else None

    @login_manager.unauthorized_handler
    def unauthorized():
        if _wants_json():
            return jsonify(error="You are signed out. Reload the page to sign in again."), 401
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    from . import admin, api, auth, cli, hooks, main, mcp, public, setup
    app.register_blueprint(auth.bp)
    app.register_blueprint(main.bp)
    app.register_blueprint(setup.bp)
    app.register_blueprint(admin.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(hooks.bp)
    app.register_blueprint(mcp.bp)
    # Last: its /<slug> pages must not shadow anything above.
    from . import blog_public
    app.register_blueprint(blog_public.bp)
    app.register_blueprint(public.bp)
    cli.register(app)

    @app.before_request
    def steer_to_setup():
        """A fresh install (zero users) goes to the wizard, nowhere else."""
        if request.endpoint in ("static", "main.healthz") \
                or (request.endpoint or "").startswith("setup."):
            return None
        if setup.needs_setup():
            if _is_machine_path():
                return jsonify(error="The Hub isn't set up yet. Open it in a browser to create the first account."), 503
            return redirect(url_for("setup.wizard"))
        return None

    # ———— CSRF: a session token, no extension ————
    # Forms post it as a hidden _csrf field; the JSON API sends it as X-CSRF.

    def csrf_token() -> str:
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_hex(16)
        return session["_csrf"]

    @app.before_request
    def check_csrf():
        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None
        # CSRF protects requests a session cookie authenticates. A bearer token
        # is never sent by a browser on its own, so it can't be forged across
        # sites; and a machine request with neither gets the API's own 401,
        # which says what to send, rather than a confusing CSRF error.
        if _is_machine_path() and (
                request.headers.get("Authorization", "")[:7].lower() == "bearer "
                or request.path.startswith(("/mcp", "/hooks/"))
                or not current_user.is_authenticated):
            return None
        sent = request.headers.get("X-CSRF") or request.form.get("_csrf") or ""
        expected = session.get("_csrf", "")
        if not expected or not secrets.compare_digest(sent, expected):
            return jsonify(error="Your session expired. Reload the page and try again."), 400
        return None

    @app.after_request
    def headers(resp):
        # Dynamic pages must never be replayed from the browser cache: a stale
        # page briefly shows records the user has since changed or deleted.
        if resp.mimetype == "text/html":
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Content-Security-Policy"] = _content_security_policy()
        if app.config["SESSION_COOKIE_SECURE"]:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        # The editor shows its preview of the draft in a frame on the same site.
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN" if request.path.startswith("/admin/preview") else "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return resp

    def _content_security_policy() -> str:
        """Inline scripts must carry this request's nonce, so injected markup
        can no longer run even if a sanitizer miss ever let it in; the site's
        own scripts come from the same origin. Turnstile's origin is allowed
        while the challenge is on, and for admins, whose Settings run a real
        challenge before turning it on."""
        admin = current_user.is_authenticated and current_user.is_admin
        turnstile = " https://challenges.cloudflare.com" if admin or auth.turnstile_config() else ""
        return (
            "default-src 'self'"
            f"; script-src 'self' 'nonce-{csp_nonce()}'{turnstile}"
            "; style-src 'self' 'unsafe-inline'"   # style attributes would need a nonce each
            "; img-src 'self' data: blob: https: http:"   # the owner may point images anywhere, as the schema allows;
                                                          # blob: is the post editor's preview of an upload
            "; media-src 'self' blob: https:"        # a post's audio and video cards
            "; font-src 'self' data:"
            f"; connect-src 'self'{turnstile}"
            # The editor frames its own preview, and a post's embeds (a video,
            # a song) are frames from wherever they live.
            f"; frame-src 'self' https:{turnstile}"
            "; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'self'"
        )

    # ———— Errors: JSON for the API, a page for people ————

    @app.errorhandler(HTTPException)
    def http_error(err):
        # /admin/ for /admin: an address typed or linked with a trailing slash
        # goes to the one without it, when that one exists.
        if err.code == 404 and request.method in ("GET", "HEAD") and len(request.path) > 1 \
                and request.path.endswith("/"):
            bare = request.path.rstrip("/")
            try:
                app.url_map.bind_to_environ(request.environ).match(bare, method=request.method)
            except HTTPException:
                pass
            else:
                qs = request.query_string.decode()
                return redirect(bare + ("?" + qs if qs else ""), 308)
        if _wants_json():
            return jsonify(error=err.description or err.name), err.code
        if err.code == 404 and public.is_public_path() and not setup.needs_setup():
            page = public.not_found_page()
            if isinstance(page, Response):
                return page          # the status page, with its own code
            if page is not None:
                return page, 404
        return render_template("error.html", code=err.code, title=err.name,
                               message=_ERROR_TEXT.get(err.code, err.description)), err.code

    @app.errorhandler(Exception)
    def server_error(err):
        log.exception("unhandled error on %s %s", request.method, request.path)
        db.session.rollback()
        if _wants_json():
            return jsonify(error="Something went wrong on the server."), 500
        return render_template("error.html", code=500, title="Server error",
                               message=_ERROR_TEXT[500]), 500

    # ———— Template globals ————

    @app.template_global()
    def csp_nonce() -> str:
        """One value per request, stamped on the page's own inline scripts so
        the content policy can tell them from injected ones."""
        if "csp_nonce" not in g:
            g.csp_nonce = secrets.token_urlsafe(16)
        return g.csp_nonce

    @app.template_global()
    def static_url(filename: str) -> str:
        """Static URL with an mtime cache-buster, so a redeploy invalidates
        browser caches at once."""
        try:
            version = int(os.path.getmtime(os.path.join(app.static_folder, filename)))
        except OSError:
            version = 0
        return url_for("static", filename=filename, v=version)

    @app.context_processor
    def inject_globals():
        from . import updates
        return {
            "csrf_token": csrf_token,
            "turnstile_site_key": (auth.turnstile_config() or {}).get("site_key", ""),
            "allow_registration": auth.registration_open(),
            "app_name": app.config["APP_NAME"],
            "app_tagline": app.config["APP_TAGLINE"],
            "source_url": app.config["SOURCE_URL"],
            "releases_url": updates.repo_page("releases"),
            "issues_url": updates.repo_page("issues"),
            "app_version": __version__,
            # The container's name in the compose file, for commands the admin shows.
            "app_package": "flatout-hub",
        }

    @app.template_filter("ago")
    def ago(dt: datetime) -> str:
        seconds = int((utcnow() - dt).total_seconds())
        if seconds < 60:
            return "now"
        minutes = seconds // 60
        if minutes < 60:
            return f"{minutes}m ago"
        hours = minutes // 60
        if hours < 24:
            return f"{hours}h ago"
        days = hours // 24
        if days < 7:
            return f"{days}d ago"
        if days < 365:
            return dt.strftime("%b %-d")
        return dt.strftime("%b %-d, %Y")

    with app.app_context():
        db.create_all()
        _migrate(app)
        _guard_db_permissions()

    _start_worker(app)
    if not app.config.get("TESTING") and not (app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true"):
        from . import jobs
        jobs.start(app)
    return app


_ERROR_TEXT = {
    400: "The request did not make sense to the server.",
    403: "Your account does not have access to this.",
    404: "There is nothing at this address.",
    405: "That action is not available here.",
    429: "Too many attempts. Wait a few minutes and try again.",
    500: "Something went wrong on the server. It has been logged.",
}


def _is_machine_path() -> bool:
    return request.path.startswith(("/api/", "/mcp", "/hooks/"))


def _wants_json() -> bool:
    """API callers get JSON errors; page loads get the error page."""
    if _is_machine_path() or request.headers.get("X-CSRF") or request.is_json:
        return True
    # HTML first: a client that accepts anything (curl, */*) gets the page;
    # only one that asks for JSON by name gets JSON.
    best = request.accept_mimetypes.best_match(["text/html", "application/json"])
    return best == "application/json"


def _guard_db_permissions() -> None:
    """The database holds every password hash and token hash; only the app's
    own user may read it. SQLite needs the same for its WAL companions. A
    file another user owns (a NAS share, an edit made as root) can't be
    changed; that is logged rather than stopping the app from starting."""
    from flask import current_app
    url = db.engine.url
    if url.get_backend_name() != "sqlite" or not url.database:
        return
    from pathlib import Path
    main = Path(url.database)
    for candidate in (main, *(main.parent / f"{main.name}{s}" for s in ("-wal", "-shm", "-journal"))):
        if candidate.exists():
            try:
                candidate.chmod(0o600)
            except OSError as err:
                current_app.logger.warning("couldn't make %s private to the app's user: %s", candidate, err)


def _migrate(app: Flask) -> None:
    """In-place migrations for databases created by older versions.

    Every step inspects the schema first, so it is safe to run on every boot
    and safe to run twice. Add new steps at the end and never edit an old one:
    an install that has already run it will not run it again. A step that makes
    the database unreadable to the previous version is a MAJOR release
    (docs/RELEASING.md).
    """
    from sqlalchemy import inspect, text  # noqa: F401 (text is for the steps to come)

    inspector = inspect(db.engine)

    def columns(table: str) -> set[str]:
        return {c["name"] for c in inspector.get_columns(table)}

    # The shape every step takes, kept as the pattern for the first real one:
    #
    # if "new_column" not in columns("users"):
    #     db.session.execute(text("ALTER TABLE users ADD COLUMN new_column ..."))
    #     db.session.commit()
    #     app.logger.info("migrated: added users.new_column")


def _start_worker(app: Flask) -> None:
    """Background thread for periodic work (worker.py).

    Gunicorn runs one worker with threads on purpose (see the Dockerfile): this
    thread must start exactly once, and SQLite prefers a single writing process.
    """
    global _worker_running
    if app.config["WORKER_MINUTES"] <= 0 or app.config.get("TESTING"):
        return
    # Avoid a double start under the werkzeug reloader's parent process.
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return
    with _worker_lock:
        if _worker_running:
            return
        _worker_running = True

    from .models import int_setting
    from .worker import run_once

    def loop():
        time.sleep(20)  # let the app finish booting first
        while True:
            # An admin can change the cadence at runtime; re-read it each cycle.
            with app.app_context():
                minutes = int_setting("worker_minutes", app.config["WORKER_MINUTES"])
            if minutes > 0:
                try:
                    run_once(app)
                except Exception:
                    log.exception("background work failed")
            time.sleep(max(minutes, 1) * 60)

    threading.Thread(target=loop, daemon=True, name="hub-worker").start()
