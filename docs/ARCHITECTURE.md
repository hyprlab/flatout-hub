# Architecture

One Flask process, SQLite in one volume, server-rendered HTML, and plain
JavaScript with no build step. This page is how the pieces fit and why.
Flatout Hub is a fork of Flatout and keeps its site editor, admin, API and
MCP server; what it adds is the projects and the sync that keeps them
current.

## Layout

```
flatout/
  __init__.py      the app factory: database, sessions, CSRF, setup gate,
                   headers, error pages, template globals, migrations, threads
  config.py        every environment variable, each with a working default
  models.py        the models, and the runtime settings helpers
  projects.py      a project as the site shows it: the merge of hand-set
                   values over what its sources say
  sync.py          keeping the projects current: GitHub, the projects' sites,
                   new repositories, webhooks, blog feeds
  github.py        what GitHub says about a repository, and its README
  sitecard.py      what a project's site says: a Flatout app card, or a page head
  fetch.py         every outgoing request: timeouts, size limit, ETags
  feeds.py         RSS and Atom feeds for the Blog section
  hooks.py         the webhooks GitHub and Flatout sites send
  site_schema.py   the public site as data: every field, section type, default
  site.py          the site document: draft, live, publishing, rendering helpers
  public.py        the homepage, project pages, pages, uploaded media
  media.py         storing uploaded images and fonts
  icons.py         the icon set the editor offers
  jobs.py          the thread that runs syncs and backups, one at a time
  backup.py        encrypted backups of everything, and restoring one
  chunks.py        large files sent in pieces, for proxies that cap bodies
  api.py           the JSON API under /api/v1, and its tokens
  api_projects.py  the API's project, sync and GitHub endpoints, and the
                   public projects feed
  openapi.py       the API's OpenAPI description, built from the code
  mcp.py           the MCP server at /mcp, a wrapper over the API
  admin.py         the admin pages
  auth.py          sign in, sign up, sign out, Turnstile, the sign-in throttle
  setup.py         the first-run wizard
  main.py          health, the account, and account administration
  cli.py           flask commands: create-user, reset-password, backup,
                   restore-backup
  worker.py        the schedule: a sync every few minutes, and tidying up
  updates.py       the About section's links to the releases and issues on
                   GitHub, and the check for a newer release
  sanitize.py      allowlist HTML sanitizer, stdlib only
  static/          css, js (app.js, editor.js, admin.js, projects.js), fonts,
                   the site's assets (site.css, surfaces.css, hub.css, site.js,
                   hub.js)
  templates/       the admin shell and pages, the public site, auth, setup
tools/             release tooling
tests/             pytest
```

## Decisions

**Projects are rows, not part of the site document.** The site document has
a draft and a live copy because a person edits it and checks it before it
goes public. Projects change on their own, whenever a repository or a site
does, and a draft of them would only be in the way: a change made to one by
hand shows at once. The document says how projects are shown (the showcase
and grid sections, the menus, the project pages); the rows say what each is.

**Hand-set values sit over synced ones.** A project keeps what its sources
said (`synced`, one part per source) apart from what the owner set
(`overrides`), and `projects.view()` merges them on every read: the override,
then a Flatout site's card, then the repository, then a plain site's head.
A sync never touches an override, and clearing one hands the field back.
A plain site comes after the repository because its page head describes the
page (a blog, a list of apps), where a Flatout card describes its app on
purpose.

**A source that fails keeps its last answer.** Each source is fetched with
the ETag of its last answer and stored on its own, so a 304 or an error
leaves that part as it was; the error goes on the project, for the admin.
GitHub doesn't count a 304 against its rate limit, which is what lets a
handful of projects sync every half hour without a token.

**Syncs run in the job thread, and never hold the write lock across a
fetch.** A sync takes seconds of network time. It runs as a job (one at a
time, with a log), reads what it needs, commits, fetches with no transaction
open (`fetch.get` ends the job thread's transaction itself), then writes in
a short transaction of its own. Requests that change something take the
write lock as they begin (`BEGIN IMMEDIATE`), so they wait for the job
thread's short writes instead of failing.

**Webhooks only ever ask for a sync.** GitHub's webhook is checked against
the Hub's secret; a Flatout site's ping needs none, because it can only
queue a sync of a project whose site has that host, and a sync only reads
addresses the projects already name. A burst of deliveries queues one sync.

**The Flatout app card is the contract between the two.** A Flatout site
publishes `/api/v1/public/app` and pings the Hub after it publishes; the Hub
publishes `/api/v1/public/projects`, which a Flatout site reads for its
footer's More projects menu. Neither needs a token from the other.

**The site is one JSON document, declared once.** `site_schema.py` declares
every field (its type, label, limit and default) and every section type. The
same declaration fills in a new install, validates every change, builds the
editor's forms (the editor reads it as JSON), and becomes the API's JSON
Schema. A new field is one line there and one use in a template; nothing else
needs to learn about it.

**A draft and a live copy.** Editing never touches what visitors see. The
editor saves the whole draft a moment after each change; publishing validates
it again (an image it uses may have been deleted since), copies it over the
live one, and keeps the result as a revision. Restoring a revision goes
through the draft too, so every change is reviewed the same way.

**Optimistic locking, optional.** A person, a script and an agent may all
edit the draft. A client that sends `X-Draft-Base` with the draft's
`updated_at` gets a 409 instead of overwriting someone else's save; the
editor always sends it. Scripts that don't are last-write-wins.

**One API for three callers.** The admin pages call `/api/v1` with the
session and its CSRF token; scripts call it with a bearer token; the MCP
server calls it in-process with the agent's token. A bearer request is judged
by its token alone, never by a session cookie riding along, so a token's
scopes always hold. Anything the admin can do can be automated, through the
same validation and with the same error messages.

**The theme is CSS variables.** The site's stylesheet only uses tokens; the
page head carries a small `<style>` with the theme's values for light and
dark. Changing a color is a change to the document, not to a file, and the
preview shows it at once.

**The preview is patched, not reloaded.** A moment after each change the
editor posts the draft in memory to the preview's own address, which renders
it without saving, and applies the difference to the page in the frame. It
diffs the new render against the previous render, not against the page, so
what `site.js` did to the page (reveals, code coloring, an open dialog) stays
wherever the render didn't change; a part that did change comes in new and
`FlatoutSite.enhance` sets it up. A click in the preview is matched back to
the field whose text it shows, by comparing the clicked element's text with
the draft's. On the Design page it is matched by the site's classes instead
(`DESIGN_PICKS` in `editor.js`), to the color that paints the part.

**One gunicorn worker, eight threads.** The job thread and the schedule's
thread must each exist exactly once, and SQLite is happiest with one writing
process. Threads carry the concurrency.

**SQLite in WAL mode.** Readers don't wait for the writer, and
`busy_timeout` makes a writer wait for the lock instead of failing. The
sqlite3 driver's own transaction handling is turned off on connect and
SQLAlchemy emits `BEGIN` itself, so savepoints roll back as they should.

One case `busy_timeout` doesn't cover: a transaction that has only read can't
start writing once another connection has written since, and SQLite refuses
at once. So the job thread begins its transactions with `BEGIN IMMEDIATE`
(the write lock up front) and ends them before every long wait, in
`repo.run()` and before a download (`models.end_worker_transaction`). A
request that takes in a large file does the same by hand: the upload endpoint
ends its read before receiving the bundle and writes its row after storing it.
Any request that queues a job or writes rows for one ends its read first too
(`jobs.enqueue`, `api._write_fresh`): the job thread is often still publishing
the file uploaded just before.

**No migration framework.** Schema changes are steps in `_migrate()`: an
`ALTER TABLE` guarded by a column check, run at every boot, safe to run twice.
New tables come from `create_all`.

**Server-rendered HTML, plain JavaScript.** Jinja renders every page. `app.js`
is the admin shell (dialogs, settings, toasts); `editor.js` builds the site
editor and the media library from the schema; `projects.js` runs the Projects
page and `admin.js` the API page. The public site has its own small `site.js`,
and `hub.js` moves the project surfaces with the pointer and the scroll.
Nothing is compiled.

**Uploads are named by their content.** A media file is stored under a hash
of its bytes and served with a year-long cache: a new file is a new address.
Its type comes from its first bytes, not its name; an SVG with script in it
is refused, and SVGs are served with a sandboxing policy in case one is
opened directly.

**JSON errors for the API, pages for people.** Requests under `/api/`,
`/hooks/` and `/mcp`, or that sent `X-CSRF` or JSON, get `{"error": "..."}`; anything else
gets a page: the site's own 404 in its theme for public addresses, the admin's
error page elsewhere.

**Two kinds of setting.** Environment variables are fresh-install defaults.
Anything changed while the Hub runs is a row in `settings`, and the stored
value wins: the public address, the GitHub account and token, the import
mode and topic, the sync cadence, the webhook secret, and the blog feeds as
last read. They live there rather than in the site document, so they take
effect at once instead of on the next publish.

**The blog uses Ghost's editor, and renders like Ghost.** Posts are written
in Koenig, Ghost's own editor, vendored with React under `static/vendor/` and
loaded through an import map, so there is still no build step. A post keeps
the editor's document (Lexical JSON); the server turns it into HTML with
`lexical_html.py`, a port of Ghost's renderer, as Ghost does. The browser
could export HTML itself, but its cards with editors inside them (a
callout's text, a caption) export what they were opened with, not what was
typed. A post given as HTML alone (through the API, or imported) keeps that
HTML, and the editor opens it from the HTML. Rows, not the site document,
for the same reason as projects: a post is published on its own, not with
the site.

**The first account is the admin.** No seeded account, no default password.
While there are no accounts every page goes to `/setup`, and the API and MCP
answer 503.

## A request

1. `ProxyFix` rewrites the client address, scheme and host, if `TRUST_PROXY`
   is set.
2. `steer_to_setup` sends everything to `/setup` while there are no users.
   Static files and `/healthz` are exempt.
3. `check_csrf` rejects a mutating request authenticated by the session
   without its token. Bearer-token, MCP and webhook requests are exempt: no
   browser sends those on its own, and a webhook carries its own signature.
4. The route runs. Admin pages need a session; API routes take a session or a
   token (`api.needs`); the public site, the projects feed and the webhooks
   are open.
5. `headers` adds `no-store` to HTML and the security headers. Frames are
   refused, except the editor's own preview of the draft.

## Where state lives

| | |
| --- | --- |
| `DATA_DIR/hub.db` | Accounts, settings, the site document and its revisions, media, projects and what their sources said, jobs, tokens |
| `DATA_DIR/media/` | Uploaded images and fonts |
| `DATA_DIR/.secret_key` | The generated session key |
| `DATA_DIR/backups/` | The newest backup made in Settings, waiting to be downloaded |
| `DATA_DIR/restore/` | A backup arriving in the setup wizard, and what it unpacks to |

`DATA_DIR` is `/data` in Docker and `./var` locally. A backup (Settings >
Backup) is that directory, less `backups/` and `restore/`, with a consistent copy of the database (see
[DOCUMENTATION.md](DOCUMENTATION.md#backups)).
