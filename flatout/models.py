"""Database models.

Schema changes go through ``_migrate()`` in ``__init__.py``: ``ALTER TABLE``
guarded by a column check, no migration framework. SQLite in one volume is the
whole storage story (see docs/ARCHITECTURE.md).
"""
import hashlib
import threading
from datetime import datetime, timezone

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()

# Marks the job thread. In WAL mode a transaction that has only read can't
# start writing once another connection has written since; SQLite refuses at
# once ("database is locked") instead of waiting. So the job thread takes the
# write lock as its transactions begin (BEGIN IMMEDIATE), and ends them before
# every long wait (a fetch from GitHub or a project's site), so it never holds
# the lock while the network works and never writes from a stale snapshot.
worker = threading.local()


def end_worker_transaction() -> None:
    """In the job thread, commit what's pending and let the lock go before a
    long wait. Anywhere else, nothing: a request ends its own transaction."""
    if getattr(worker, "active", False):
        db.session.commit()


def utcnow() -> datetime:
    """Naive UTC. SQLite has no timezone type, so everything stored is UTC and
    every comparison goes through this."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# scrypt with OWASP's current work factor; the library default (2^15) is sound
# but soft. Hashes made earlier still verify: the parameters are stored in the
# hash.
PASSWORD_METHOD = "scrypt:131072:8:1"


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)  # an email address
    name = db.Column(db.String(120))
    password_hash = db.Column(db.String(256), nullable=False)
    is_admin = db.Column(db.Boolean, default=False, nullable=False)
    # Preferences live on the account, not in localStorage, so they follow the
    # user to another browser.
    theme = db.Column(db.String(10), default="system", nullable=False)     # system|light|dark
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    @property
    def display_name(self) -> str:
        return self.name or self.username

    def get_id(self) -> str:
        """What the session and the remember-me cookie hold: the id and a
        stamp of the password. A new password changes the stamp, so every
        other session and remember-me cookie of the account ends."""
        return f"{self.id}.{self.password_stamp}"

    @property
    def password_stamp(self) -> str:
        return hashlib.sha256(self.password_hash.encode()).hexdigest()[:12]

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password, method=PASSWORD_METHOD)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Setting(db.Model):
    """Instance-wide key/value settings an admin edits at runtime.

    A stored value always wins over the matching environment variable, which
    is only the fresh-install default.
    """
    __tablename__ = "settings"

    key = db.Column(db.String(50), primary_key=True)
    value = db.Column(db.Text, nullable=False)


def get_setting(key: str) -> str | None:
    row = db.session.get(Setting, key)
    return row.value if row else None


def int_setting(key: str, fallback: int) -> int:
    raw = get_setting(key)
    if raw is not None:
        try:
            return int(raw)
        except ValueError:
            pass
    return fallback


def set_setting(key: str, value: str) -> None:
    row = db.session.get(Setting, key)
    if row:
        row.value = value
    else:
        db.session.add(Setting(key=key, value=value))
    db.session.commit()


class SiteDocument(db.Model):
    """The public site as one JSON document (site_schema.py).

    Two rows: ``draft``, which the editor and the API change, and ``live``,
    which visitors see. Publishing copies the draft over the live one and keeps
    the old live document as a revision.
    """
    __tablename__ = "site_documents"

    name = db.Column(db.String(10), primary_key=True)   # draft | live
    data = db.Column(db.Text, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)
    updated_by = db.Column(db.String(120))


class SiteRevision(db.Model):
    """A published version of the site, newest last. Restoring one copies it
    into the draft, so it is reviewed and published like any other change."""
    __tablename__ = "site_revisions"

    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.Text, nullable=False)
    published_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    published_by = db.Column(db.String(120))
    note = db.Column(db.String(200), default="", nullable=False)


class Media(db.Model):
    """An uploaded file: an image or a font the site uses.

    Stored once under DATA_DIR/media, named by a hash of its content, and
    served at /media/<filename> with a long cache lifetime: a new file is a new
    address, so a cached copy is never stale.
    """
    __tablename__ = "media"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(80), unique=True, nullable=False)   # <sha256[:20]>.<ext>
    original_name = db.Column(db.String(255), nullable=False)
    kind = db.Column(db.String(10), nullable=False)                     # image | font | video | audio | file
    mime = db.Column(db.String(80), nullable=False)
    size = db.Column(db.Integer, nullable=False)
    width = db.Column(db.Integer)
    height = db.Column(db.Integer)
    alt = db.Column(db.String(300), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    @property
    def url(self) -> str:
        return f"/media/{self.filename}"


class Job(db.Model):
    """Background work, done one at a time by the job thread (jobs.py):
    a sync with GitHub and the projects' sites, or a backup."""
    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False)          # sync | backup
    project_id = db.Column(db.Integer, db.ForeignKey("projects.id", ondelete="SET NULL"))
    payload = db.Column(db.Text, default="{}", nullable=False)
    status = db.Column(db.String(10), default="queued", nullable=False, index=True)
    log = db.Column(db.Text, default="", nullable=False)
    created_by = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)


class Project(db.Model):
    """One app on the Hub.

    What a project shows comes from three places, in this order: what the
    owner set by hand (``overrides``), what its Flatout site says about it,
    and what its GitHub repository says (``synced``, refreshed by sync.py).
    projects.py merges them. A project found on GitHub by the automatic
    import remembers that (``origin``), so removing it hides it instead of
    letting the next sync add it again.
    """
    __tablename__ = "projects"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(48), unique=True, nullable=False)       # its page: /<slug>
    position = db.Column(db.Integer, default=0, nullable=False, index=True)
    visible = db.Column(db.Boolean, default=True, nullable=False)
    featured = db.Column(db.Boolean, default=True, nullable=False)     # a big surface on the homepage
    github_repo = db.Column(db.String(200), default="", nullable=False)   # owner/name
    release_branch = db.Column(db.String(200), default="", nullable=False)   # its releases from this branch; "": any
    flatout_url = db.Column(db.String(500), default="", nullable=False)   # its Flatout site, or any homepage
    link_to = db.Column(db.String(10), default="page", nullable=False)    # page | site | github | custom
    link_url = db.Column(db.String(500), default="", nullable=False)
    overrides = db.Column(db.Text, default="{}", nullable=False)       # JSON: field -> value set by hand
    synced = db.Column(db.Text, default="{}", nullable=False)          # JSON: {"github": {...}, "site": {...}}
    etags = db.Column(db.Text, default="{}", nullable=False)           # JSON: URL -> ETag, for cheap re-checks
    origin = db.Column(db.String(10), default="manual", nullable=False)   # manual | github
    removed = db.Column(db.Boolean, default=False, nullable=False)     # taken off by hand: the import leaves it be
    synced_at = db.Column(db.DateTime)
    sync_error = db.Column(db.Text, default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)

    def __init__(self, **kwargs):
        # The column defaults only apply on insert; a new project is read
        # (projects.view, the API's checks) before that.
        defaults = {"github_repo": "", "release_branch": "", "flatout_url": "", "link_to": "page",
                    "link_url": "", "overrides": "{}", "synced": "{}", "etags": "{}", "origin": "manual",
                    "removed": False, "visible": True, "featured": True, "sync_error": "", "position": 0}
        super().__init__(**{**defaults, **kwargs})


class ApiToken(db.Model):
    """A key for the API and the MCP server, made in the admin.

    Only a hash is kept; the token itself is shown once, when it is made. It
    acts with its owner's account and only within its scopes (api.SCOPES).
    """
    __tablename__ = "api_tokens"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    name = db.Column(db.String(80), nullable=False)
    prefix = db.Column(db.String(12), nullable=False)          # shown to tell tokens apart
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    scopes = db.Column(db.String(200), nullable=False)          # space-separated
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    last_used_at = db.Column(db.DateTime)
    expires_at = db.Column(db.DateTime)

    user = db.relationship("User", backref=db.backref("api_tokens", cascade="all, delete-orphan",
                                                      passive_deletes=True))

    @property
    def scope_set(self) -> set[str]:
        return set(self.scopes.split())


# ———————————————————————————— The blog ————————————————————————————
# Posts and pages as Ghost has them, so a Ghost export maps onto them field
# for field: the editor's document (Lexical JSON) and the HTML it renders to,
# tags (the first is the primary one; a name starting with # is internal),
# authors (profiles, which may or may not belong to an account here),
# revisions, and the editor's snippets.

post_tags = db.Table(
    "post_tags",
    db.Column("post_id", db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
    db.Column("sort_order", db.Integer, default=0, nullable=False),
)
post_authors = db.Table(
    "post_authors",
    db.Column("post_id", db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), primary_key=True),
    db.Column("author_id", db.Integer, db.ForeignKey("authors.id", ondelete="CASCADE"), primary_key=True),
    db.Column("sort_order", db.Integer, default=0, nullable=False),
)


class Post(db.Model):
    __tablename__ = "posts"
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, nullable=False)
    type = db.Column(db.String(10), default="post", nullable=False, index=True)       # post | page
    title = db.Column(db.String(255), default="", nullable=False)
    slug = db.Column(db.String(191), unique=True, nullable=False)
    lexical = db.Column(db.Text, default="", nullable=False)       # the editor's document
    html = db.Column(db.Text, default="", nullable=False)          # what it renders to
    plaintext = db.Column(db.Text, default="", nullable=False)     # for excerpts, search and reading time
    feature_image = db.Column(db.String(2000), default="", nullable=False)
    feature_image_alt = db.Column(db.String(191), default="", nullable=False)
    feature_image_caption = db.Column(db.Text, default="", nullable=False)   # HTML
    featured = db.Column(db.Boolean, default=False, nullable=False)
    status = db.Column(db.String(10), default="draft", nullable=False, index=True)   # draft | published | scheduled
    visibility = db.Column(db.String(10), default="public", nullable=False)
    custom_excerpt = db.Column(db.String(300), default="", nullable=False)
    meta_title = db.Column(db.String(300), default="", nullable=False)
    meta_description = db.Column(db.String(500), default="", nullable=False)
    og_image = db.Column(db.String(2000), default="", nullable=False)
    og_title = db.Column(db.String(300), default="", nullable=False)
    og_description = db.Column(db.String(500), default="", nullable=False)
    twitter_image = db.Column(db.String(2000), default="", nullable=False)
    twitter_title = db.Column(db.String(300), default="", nullable=False)
    twitter_description = db.Column(db.String(500), default="", nullable=False)
    canonical_url = db.Column(db.String(2000), default="", nullable=False)
    codeinjection_head = db.Column(db.Text, default="", nullable=False)
    codeinjection_foot = db.Column(db.Text, default="", nullable=False)
    show_title_and_feature_image = db.Column(db.Boolean, default=True, nullable=False)   # pages
    published_at = db.Column(db.DateTime, index=True)             # when it went out, or is to
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, nullable=False)   # set by hand: autosaves count
    created_by = db.Column(db.String(120))
    updated_by = db.Column(db.String(120))

    tags = db.relationship("Tag", secondary=post_tags, order_by=post_tags.c.sort_order, lazy="selectin",
                           back_populates="posts")
    authors = db.relationship("Author", secondary=post_authors, order_by=post_authors.c.sort_order,
                              lazy="selectin", back_populates="posts")


class Tag(db.Model):
    __tablename__ = "tags"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(191), nullable=False)
    slug = db.Column(db.String(191), unique=True, nullable=False)
    description = db.Column(db.String(500), default="", nullable=False)
    feature_image = db.Column(db.String(2000), default="", nullable=False)
    accent_color = db.Column(db.String(7), default="", nullable=False)
    meta_title = db.Column(db.String(300), default="", nullable=False)
    meta_description = db.Column(db.String(500), default="", nullable=False)
    og_image = db.Column(db.String(2000), default="", nullable=False)
    og_title = db.Column(db.String(300), default="", nullable=False)
    og_description = db.Column(db.String(500), default="", nullable=False)
    twitter_image = db.Column(db.String(2000), default="", nullable=False)
    twitter_title = db.Column(db.String(300), default="", nullable=False)
    twitter_description = db.Column(db.String(500), default="", nullable=False)
    canonical_url = db.Column(db.String(2000), default="", nullable=False)
    codeinjection_head = db.Column(db.Text, default="", nullable=False)
    codeinjection_foot = db.Column(db.Text, default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    posts = db.relationship("Post", secondary=post_tags, back_populates="tags", lazy="select")

    @property
    def internal(self) -> bool:
        return self.name.startswith("#")


class Author(db.Model):
    __tablename__ = "authors"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), unique=True)
    name = db.Column(db.String(191), nullable=False)
    slug = db.Column(db.String(191), unique=True, nullable=False)
    email = db.Column(db.String(191), default="", nullable=False)
    profile_image = db.Column(db.String(2000), default="", nullable=False)
    cover_image = db.Column(db.String(2000), default="", nullable=False)
    bio = db.Column(db.Text, default="", nullable=False)
    website = db.Column(db.String(2000), default="", nullable=False)
    location = db.Column(db.String(150), default="", nullable=False)
    facebook = db.Column(db.String(2000), default="", nullable=False)
    twitter = db.Column(db.String(2000), default="", nullable=False)
    meta_title = db.Column(db.String(300), default="", nullable=False)
    meta_description = db.Column(db.String(500), default="", nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)

    posts = db.relationship("Post", secondary=post_authors, back_populates="authors", lazy="select")


class PostRevision(db.Model):
    """A saved state of a post, for its history: Ghost keeps one per explicit
    save and one every ten minutes of autosaving."""
    __tablename__ = "post_revisions"
    id = db.Column(db.Integer, primary_key=True)
    post_id = db.Column(db.Integer, db.ForeignKey("posts.id", ondelete="CASCADE"), nullable=False, index=True)
    lexical = db.Column(db.Text, default="", nullable=False)
    title = db.Column(db.String(255), default="", nullable=False)
    feature_image = db.Column(db.String(2000), default="", nullable=False)
    feature_image_alt = db.Column(db.String(191), default="", nullable=False)
    feature_image_caption = db.Column(db.Text, default="", nullable=False)
    post_status = db.Column(db.String(10), default="draft", nullable=False)
    reason = db.Column(db.String(30), default="", nullable=False)   # initial_revision | explicit_save | background_save | published | unpublished | restored
    created_by = db.Column(db.String(120))
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)


class Snippet(db.Model):
    """A piece of the editor's content saved to insert again (Koenig snippets)."""
    __tablename__ = "snippets"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(191), unique=True, nullable=False)
    lexical = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, nullable=False)
