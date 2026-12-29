# Documentation

Installing, configuring and running Flatout Hub.

## Installing

Flatout Hub runs as one Docker container with all its data in one volume: the
database, which holds the site, the projects and the settings, and the
uploaded images and fonts.

```sh
mkdir flatout-hub && cd flatout-hub
curl -O https://raw.githubusercontent.com/hyprlab/flatout-hub/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/hyprlab/flatout-hub/main/.env.example
docker compose up -d
```

Open `http://<host>:8111`. The first visit opens the setup wizard, which
creates your account, names the Hub and asks for the GitHub account whose
repositories it lists. There is no default account or password. The admin is
at `/admin`; the homepage is at `/`.

From a clone of the repository, `docker compose up -d --build` builds the
image from source instead: `docker-compose.override.yml` is picked up
automatically. Make the `.env` with `cp .env.example .env`.

### The .env file

Docker Compose reads a file named `.env` in the same folder as
`docker-compose.yml` and puts its values into the `${...}` placeholders of
the compose file, which hands them to the container. Every setting is
optional, so the file can stay as it comes, be empty or not exist at all.

- One setting per line, `NAME=value`, with no spaces around the `=`.
- Values need no quotes. An empty value (`SECRET_KEY=`) means the default.
- Lines starting with `#` are comments.

A public site behind a reverse proxy with HTTPS needs two lines changed:

```sh
TRUST_PROXY=1
SESSION_COOKIE_SECURE=1
```

After editing `.env`, run `docker compose up -d` to apply it;
`docker compose restart` does not read the file again.
[Configuration](#configuration) lists every setting.

## Projects

The Projects page in the admin lists every project in the order the site
shows them; drag a row to move it. Each row says where the project's
information comes from and when it was last synced, and has two switches:
**Shown** puts it on the site, and **Featured** gives it a large surface in
the homepage's Project showcase.

### Where a project's information comes from

A project has up to two sources:

- **Its GitHub repository**: the name, the description, the stars, the
  language, the license, the releases and the README. A README that opens
  with the app's icon, and has a screenshot further down, gives the project
  both; up to six more large pictures after that screenshot become the
  project's further screenshots, in a grid under the main one. Without an icon in the README, the Hub looks through the
  repository's files, after each push, for a square picture of at least 64
  pixels: a Linux app icon (`hicolor/…/apps/`), a file named `icon` or
  `logo` (or the repository's name with either), an `apple-touch-icon`, then
  a favicon. Pictures named after the account alone (the studio's logo),
  and white, dark, beta and symbolic variants, are passed over. To choose
  the icon, put it at `.github/icon.png` (or `.svg`) or
  `data/repo/icon.png`, or open the README with it.
- **Its site**: the repository's homepage field on GitHub, or an address set
  on the project. A **Flatout** site describes its app on purpose, through
  its public app card (`/api/v1/public/app`): its name, headline, subtitle,
  icon, hero and button colors, screenshot, feature cards and releases. Any
  other site gives what its page head says: the title, the icon and the
  theme color.

Each value comes from the first place that has it: what was set by hand, the
Flatout site, the repository, then a plain site. Two have one source each: the
tagline is the repository's description, and the headline is the Flatout
site's headline (without one, the tagline stands in for it). A project needs only one
source; a Flatout site's card names its repository, which the next step of the
same sync reads. A source that can't be reached keeps what it said last, and
the project's row says why.

### Releases from one branch

A project's version is its newest stable release on GitHub whichever branch
it was made from. For a repository that releases from more than one branch,
choose one in **Edit** under **Version and releases from**: the version, its
date and the list of releases then come only from releases whose tag is on
that branch. A branch that has another one merged into it has that one's
releases too. GitHub's releases are then used even when the project has a
Flatout site, whose card doesn't name a branch. The README and pictures still
come from the default branch. In the API the field is `release_branch`, with
`""` for every branch; `GET /api/v1/projects/{id}/branches` lists them.

### Flatout sites

The app card and Settings > Flatout Hub need Flatout 2.27.0 or later on the
app's site. An older one is read like any other site, from its page head, and
its project's releases, README and screenshot come from GitHub. Once it is
updated, the next sync uses its card; nothing changes on the Hub.

### Setting things by hand

**Edit** opens every value the project shows: its name, tagline, headline,
description (Markdown), icon, colors for light and dark, screenshots, and up
to six more screenshots for the grid under the main one. Each
field holds its value as text you can edit. One marked **Synced** follows the
project's sources and updates with them; editing it, or clearing it to leave
it empty, keeps your value instead, and **Follow the sources** hands it back.
With the tagline left empty, the projects menus show the headline, here and on
your Flatout sites.
The repository and the site work the same way: cleared, the project has none,
even if its repository names a homepage or its site names a repository. In
the API, an override of `""` leaves a field empty and `null` hands it back;
`site_url` or `github_repo` set to `"none"` turns one off, and `""` follows
the sources again. The icon and screenshot fields have
**Choose…**, which shows what the sources offer and every picture in the
project's repository, the likeliest first, with a filter by name and an
upload; `GET /api/v1/projects/{id}/images?for=icon` (or `screenshot`,
`screenshot_dark`, `gallery`) gives the same list. More screenshots shows its
pictures as thumbnails: **Add** opens the same window (several files can be
uploaded at once), the × on a thumbnail removes it, and dragging puts them in
order. In the API the override is `gallery`, a list of up to six addresses;
`[]` shows none. Content > Project pages > Show more screenshots turns the
grid off. The same window sets the project's
address on the site (`/hylki`), its repository and site, and where its buttons
go: its page here, its own site, its repository, or another address. Nothing
is kept until **Save**: from the first change, a bar at the bottom of the
window says there are unsaved changes and offers **Discard** and **Save**,
and the window won't close until one of them is chosen.

A project taken off with the bin button is kept as removed, so the automatic
import doesn't bring it back; **Bring back** under Removed projects undoes it.

### New repositories

With a GitHub account set (Projects > GitHub and syncing), every sync looks
for repositories to list:

- **Those with a topic** (the default): public repositories that aren't forks
  or archived, with the topic `flatout-hub` or another you choose.
- **Every public repository that isn't a fork** or archived.
- **None**: projects are only added by hand, with **Add a project**, which
  also lists the account's repositories to choose from.

### Syncing

A sync reads every project's sources, looks for new repositories and reads
the blog feeds. It runs:

- on a schedule, every 30 minutes unless set otherwise;
- when GitHub sends the Hub's webhook for a repository: a push, a release or a
  change to its details;
- when a Flatout site that has the Hub's address under Settings > Flatout Hub
  publishes its site or a release ([which versions](#flatout-sites));
- with **Sync now**, on the Overview or the Projects page, or one project's
  sync button;
- from a script: `POST /api/v1/sync` or `POST /api/v1/projects/{id}/sync`.

The Hub asks GitHub with the last answer's ETag, and an unchanged answer costs
nothing. Without a token GitHub allows 60 requests an hour, enough for a few
projects synced every half hour; a fine-grained token with read access to
public repositories raises the limit to 5,000.

### Webhooks

**GitHub.** With a token that may manage a repository's webhooks and the Hub's
public address set (https), turn on **Add the Hub's webhook to each
repository**; the next sync adds it where it is missing. To add one by hand
instead, in the repository's Settings > Webhooks: the payload URL from the
Projects page (`https://<hub>/hooks/github`), content type
`application/json`, the secret from the Projects page, and the push, release
and repository events. An organization can have one webhook for all its
repositories, which also lets a new repository be listed at once.

**Flatout.** In each Flatout site's admin, Settings > Flatout Hub, enter the
Hub's address. The site then tells the Hub whenever it publishes, and can fill
its own footer's More projects menu from the Hub's projects. This needs
Flatout 2.27.0 or later.

## The site

Everything around the projects is set in the admin, as in Flatout: Content,
Design, Pages and Media, with a live preview of the draft and nothing public
until **Publish**.

The homepage's sections that show projects:

- **Project showcase**: each featured project (or every visible one) on a
  surface of its own color with its icon, name, headline, buttons, version and
  stars, in rows of one wide surface (its screenshot beside it), or two,
  three or four side by side. **Layout** picks the rows: one wide then two or
  three across, every one wide, pairs, threes, fours, one wide and two or
  three taking turns, a mosaic of one, three and two, and others; or **My
  own rows**, a list such as `1 3 2` (one wide, three across, two side by
  side) that starts again or repeats its last row when it runs out. Other
  settings: where a last row that isn't full puts its projects (sharing the
  row, centered or at the start), at most how many to show, the surfaces'
  height and spacing, alternating the picture's side on wide surfaces, and
  screenshots on two side by side as well. Phones show one per row; four
  across becomes two on narrower screens. **Width** is **Same as the
  page**, **Extra wide** (30% wider than the page) or **Edge to edge** (the
  whole screen, with a small margin at its sides); the project grid has the
  same setting, and up to six columns. A card's main button says where it
  goes: **Learn more** for the project's page here, with **Visit site** beside
  it when the project has a site; **Visit site** alone when the project links
  to its own site. Each card also has a **GitHub button** to
  the project's repository (its icon alone on cards three or four across;
  an empty label hides it), and **Tilt the cards toward the pointer** can be
  turned off to keep the cards flat while their screenshots still lean.
- **Project grid**: a compact card for every visible project, or only those
  not featured, with its language and stars.
- **Hero**: **Float the projects' icons around the headline** sets up to ten
  of the projects' icons drifting around it; phones show six, above and below the headline.
  They move a little with the pointer, unless **The floating icons and the
  pointer** is set to stay put, when they only drift; either way an icon
  sharpens under the pointer and opens its project when clicked. With
  **Fade into the page** and no screenshot, **Lift the next section into
  the fade** (100% by default) raises the section below into the first
  screen, up through the blend, where a screenshot would otherwise rise. On
  a phone only its top 32 pixels show at first, whatever the percentage, and
  the blend starts below the screen.
  **Background** is the hero color alone, a gradient, or soft light behind
  the text.

Others: feature cards, screenshots, highlight band, text, questions, people,
a call to action, and **Blog**, which shows the newest posts from an RSS or
Atom feed, such as a Ghost blog's `/rss/`, read with every sync. A **Text**
section can show a **Photo** above its title, such as a portrait in an about
section: a circle, a rounded square or a square, 64 to 360 px, with a
description for screen readers.

**Design** sets the content's width; with **On wide screens: Grow with the
screen**, the whole page widens with a wide screen, taking nine tenths of
it, up to the widest width set there.

**Design > Code boxes** colors the code blocks of a project's README, for
light and dark separately: the background, the text and the border, and the
colors of comments, strings, numbers, keys and keywords. A block whose
language the README names (```` ```yaml ````) is colored by it; each has a
**Copy** button in its corner.

**Content > Header** has the same **Width**, which sets how far apart the
site's name and the menu sit; **Show the icon beside the name**, with its
size and its distance from the name, for the icon set under Images; and the
**Projects menu**, a button that unfolds into a panel of every visible project; on phones the projects are listed in the
header's menu. A link that goes to another site, such as a project's own, has
an icon that says so. **Content > Footer** has the same menu as **More projects**.
A project's page opens with its icon, its name and, under it, its GitHub
description (a Tagline set in Edit takes its place), on a flat field of the
project's color; without a screenshot, that field fills the first screen. **Content > Project pages** sets what each project's page shows and its
wording: the site and source buttons, the facts strip, the features, the
README, the number of recent releases and the list of other projects.

**Content > Cookie notice** shows a banner on every page until a visitor
answers it: a message, a link to the privacy policy (`/privacy` by default),
**Accept** and **Decline** (an empty Decline label leaves one button), across
the bottom of the page or in a bottom corner. The answer stays in the
visitor's browser (local storage, `site-consent`), and a changed message or
policy address asks again. The footer's **Cookie settings** link lets a
visitor change it. The site sets no cookies for visitors of its own, so the
notice gates nothing by itself; a script added later can read the answer
from `<html data-consent="accepted">` or the `site:consent` event.

Text can use placeholders, filled in when the page is shown: `{app_name}`,
`{project_count}` and others, listed in the editor.

### Who sees the site

The site status, under Site status in the sidebar, decides whether visitors
get the site at all: **Live**; **Maintenance**, a "back soon" page answered
with 503; **Unpublished**, a "coming soon" page; or **Off**, a short page or a
redirect to another address. A new install is unpublished until its first
publish. The API, the webhooks and the projects feed keep working whatever
the status.

## The blog

Posts and pages are written under **Posts** in the sidebar, in Ghost's own
editor (Koenig), so writing works as it does in Ghost: `/` or the + button for
cards (images, galleries, embeds, bookmarks, callouts, toggles, buttons,
headers, code, HTML, Markdown and the rest), Markdown shortcuts as you type,
snippets, and links to other posts by searching for them. The title and the
feature image (with its caption and alt text) sit above the content; the
panel button at the top right opens the settings: the address, publish date,
tags (the first is the primary one; a name starting with `#` is internal and
never shown), excerpt, authors, featured, the post's history, code injection,
meta data, and the X and Facebook cards.

A draft saves itself three seconds after the last change. **Publish** offers
right now or a time to schedule it for; once out, changes wait for
**Update**, and **Unpublish** (or **Unschedule**) turns it back into a draft.
Its settings save as soon as they change. **Preview** opens `/p/<id>`, the
post as it will look, whatever its status; the address is unguessable and
kept out of search engines. **Post history** keeps every save asked for and
one every ten minutes of autosaving, fifty in all, and restores any of them.
Two copies of a post open in different tabs can't overwrite each other: a
save made from an older copy is refused, with a note to reload.

On the site, addresses follow Ghost's, so links to a Ghost blog keep working
when the Hub takes its place: a post or page at `/<address>` (sharing one set
of addresses with projects and the site's pages; a project or page wins), the
blog at `/blog`, `/tag/<address>`, `/author/<address>`, RSS at `/rss/` and for
each tag and author at `…/rss/`, and Ghost's `/page/<n>/` sends visitors to
the same page of `/blog`, or to `/blog` when there is none.

`/blog` is the blog's home, laid out as a Ghost home is: the newest posts,
the first one large and the rest two across, then posts by topic, then short
lists of titles. **Content > Blog page** sets its title, how many of the
newest posts it holds (25; older ones follow on further pages) and its
topics, each a tag shown with pictures or as a list. With none chosen, the
three most used tags have pictures and the next four are lists. It also
names the **Blog** link in the header, which appears with the first
published post; an empty label hides it.

A post looks as it did in Ghost's Source theme: the tag, the
title, the byline beside it on a wide screen, the feature image, the content,
and three more posts under the same tag. Each has its sharing tags, Article
structured data and its code injection, and is listed in the sitemap.
A click on a picture, the feature image included, opens it over the page,
where another click shows it at full size; the arrows step through a gallery
or pictures placed one after another. A picture that is a link stays a link.
Scripts in a post (an HTML card, its code injection) run, as they do on a
Ghost site: anyone who can write posts is trusted with that. The search
button in the header, or `/` or Ctrl+K, looks through the projects shown on the
site, every published post, and the blog's tags and authors, in the visitor's
browser (`/search.json`).

The editor and React are included with the Hub (`static/vendor/`, MIT), so
nothing is fetched from elsewhere. Uploads go to Media: pictures, video
(MP4, WebM, MOV, up to 100 MB), audio (MP3, M4A, OGG, WAV, FLAC, up to 50 MB)
and, for the file card, any file up to 50 MB, which is always served as a
download rather than shown as a page of the site.

### Importing from Ghost

**Import from Ghost**, on the Posts page, brings a Ghost blog over: its
authors, tags, posts and pages, with their status, dates, settings and
history start, and every picture, audio, video and file they use copied into
Media with the addresses rewritten (Ghost's resized copies all become the
one original). Give the Ghost site's address and an Admin API key (Ghost's
Settings → Integrations → Add custom integration), or a Ghost export file
(Settings → Advanced → Import/Export). The key is kept in memory for the
import only; delete the integration in Ghost afterwards. A Ghost author
whose email is an account here becomes that account's byline. A Ghost page
whose address the Hub already uses (a project, one of the site's pages) is
skipped, so the Hub's own stays; a post whose address is taken moves to the
next free one; posts for members only become public. Running the import again
updates what it brought over, matched by Ghost's ids, so a blog can be
brought over early and refreshed just before the switch. The log shows
what happened to each.

## The API and MCP

Every admin action goes through the JSON API at `/api/v1`, described at
`/api/v1/openapi.json` and in the admin under API and agents. Tokens are made
there, with scopes: **read**, **site** (change and publish the site, upload
media), **projects** (add, change, sync and remove projects, and change the
GitHub settings) and **posts** (write, publish and delete posts and pages,
and change tags, authors and snippets).

```sh
# Sync everything, from a release workflow:
curl -fsS -X POST -H "Authorization: Bearer $HUB_TOKEN" https://example.org/api/v1/sync

# Add a project:
curl -fsS -H "Authorization: Bearer $HUB_TOKEN" -H "Content-Type: application/json" \
  -d '{"github_repo": "owner/app", "site_url": "https://app.example.org"}' https://example.org/api/v1/projects

# Feature it and set its color by hand:
curl -fsS -X PATCH -H "Authorization: Bearer $HUB_TOKEN" -H "Content-Type: application/json" \
  -d '{"featured": true, "overrides": {"color": "#2f5bea"}}' https://example.org/api/v1/projects/3
```

`GET /api/v1/public/projects` (also `/projects.json`) needs no token: the
visible projects as the homepage shows them, each with its name, a line about
it, its icon, its address and its color, its own site (`site`) and, for a
Flatout site, what that site calls itself (`app_url`), which differs when it
answers on two domains. Another site can build a menu from it; a Flatout site
does.

A script or an agent sets the showcase like any section:

```sh
curl -fsS -X PATCH -H "Authorization: Bearer $HUB_TOKEN" -H "Content-Type: application/json" \
  -d '{"layout": "custom", "rows": "1 3 2", "repeat": "all", "leftover": "center"}' \
  https://example.org/api/v1/site/sections/projects
```

The MCP server at `/mcp` gives agents the same actions as tools
(`list_projects`, `add_project`, `update_project`, `sync_projects`,
`update_section`, `publish_site` and the rest), with a token in the
`Authorization` header.

## Configuration

Everything is optional. Put values in the `.env` file next to
`docker-compose.yml` ([how](#the-env-file)), then `docker compose up -d`.

| Variable | Default | What it does |
| --- | --- | --- |
| `IMAGE_TAG` | `latest` | The image to run: `latest` for stable, `beta`, or a version to pin |
| `SECRET_KEY` | generated | Signs sessions. If unset, one is generated and kept in the volume. The sign-in cookies are named after it so that other apps at the same address don't sign this one out |
| `SESSION_COOKIE_SECURE` | `0` | Set to `1` when the site is served over HTTPS |
| `TRUST_PROXY` | `0` | How many reverse proxies are in front |
| `GITHUB_USER`, `GITHUB_TOKEN` | empty | The GitHub account and token; usually set under Projects instead, which wins |
| `WORKER_MINUTES` | `30` | Minutes between scheduled syncs; `0` turns the schedule off |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | empty | Cloudflare Turnstile for the sign-in page; usually set in Settings > Security |

Read too, but not in `docker-compose.yml` (add them under `environment:`):
`ALLOW_REGISTRATION` (`0`), `MAX_UPLOAD_MB` (`512`), `APP_NAME`
(`Flatout Hub`), `DATA_DIR` (`/data`), and `ALLOW_PRIVATE_FETCHES` (`0`):
set it to `1` to let the Hub fetch sites on loopback, the local network or
other non-public addresses, for a project that lives on your own network.

## Behind a reverse proxy

Set `TRUST_PROXY` to the number of proxies in front, usually `1`, so the Hub
takes the client's address, the scheme and the host from the `X-Forwarded-*`
headers; with HTTPS at the proxy, also set `SESSION_COOKIE_SECURE=1`. Set the
Hub's public address under Projects, so webhooks and the projects feed name
it correctly whatever address a request came in on.

### Moving a blog to a subdomain

To make the Hub a domain's homepage while keeping a blog (Ghost, say) on a
subdomain:

1. Point the subdomain (`blog.example.org`) at the blog, and change the blog's
   own address setting to it (Ghost's `url` in its configuration), then
   restart the blog.
2. Point the domain at the Hub.
3. In the Hub, add the blog to the header's links, and turn on a Blog section
   with the feed (`https://blog.example.org/rss/`).
4. Old blog post addresses on the main domain can be redirected by the
   reverse proxy to the same path on the subdomain.

## Updating

```sh
docker compose pull && docker compose up -d
```

Migrations run by themselves at startup.

In Settings > About, an admin can check GitHub for a newer release, and anyone
signed in can open the release notes. A beta is compared with betas and stable
releases, a stable version with stable ones only. The Hub never checks by
itself.

## Backups

Settings > Backup (admins only) makes one file with everything: the accounts,
the site and its media, the projects and the settings, encrypted with a
passphrase you choose, which the server forgets once the backup is made. To
restore, start a fresh install and choose **Restore from a backup** in its
setup, or copy the file into the volume and run
`docker exec -it flatout-hub flask restore-backup /data/<file>` then
`docker compose restart`. The file opens without the Hub too:
`gpg --decrypt <file> | tar -x`.

## Commands

Run inside the container (`docker exec -it flatout-hub …`):

| Command | What it does |
| --- | --- |
| `flask create-user EMAIL [--admin] [--name NAME]` | Create an account; asks for the password |
| `flask reset-password EMAIL` | Set a new password |
| `flask backup PATH` | Write a consistent copy of the database |
| `flask restore-backup FILE` | Restore a backup onto a fresh install; restart afterwards |
| `flask turnstile status`, `flask turnstile off` | Show whether Turnstile is on; turn it off |

`GET /healthz` answers `{"ok": true, "version": "..."}`.

## Troubleshooting

**A project says GitHub's rate limit was reached.** Add a token under
Projects; without one GitHub allows 60 requests an hour.

**A project shows the wrong name or icon, or no icon.** Its site is not a
Flatout site and its page head says something else, its README opens with
another picture, or its repository has no picture file the Hub takes for an
icon (one drawn inline in a template isn't found). Add `.github/icon.png`
to the repository, or set the value by hand under Edit.

**A Flatout site's changes take a while to show.** Set the Hub's address under
the site's Settings > Flatout Hub, so it tells the Hub when it publishes; the
site's app card is also cached for up to five minutes.

**A push doesn't show at once.** Check the repository's webhook deliveries on
GitHub: a 401 means the secret differs from the one on the Projects page.

**"Your session expired. Reload the page and try again."** Reload.
