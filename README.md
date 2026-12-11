<p align="center">
  <img src="flatout/static/img/icon.png" width="96" alt="Flatout Hub icon">
</p>

<h1 align="center">Flatout Hub</h1>

<p align="center"><strong>A self-hosted homepage for a developer's apps, kept up to date from GitHub and Flatout</strong></p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="AGPL-3.0 license"></a>
  <img src="https://img.shields.io/badge/docker-one%20container%2C%20one%20volume-blue" alt="Docker, one container, one volume">
</p>

Flatout Hub is a homepage for everything one developer or studio makes. It
lists the apps from a GitHub account and from each app's own site, gives every
app a large surface on the homepage and a page of its own, and keeps all of it
up to date by itself. Push to a repository, publish a release or change an
app's Flatout site, and the Hub shows it. It is a fork of
[Flatout](https://github.com/hyprlab/flatout), whose site editor, admin, API
and MCP server it keeps.

<p align="center">
  <img src="data/repo/screenshot-home.png" width="49%" alt="The homepage: a headline with the projects' icons floating around it">
  <img src="data/repo/screenshot-projects.png" width="49%" alt="The Projects page in the admin: each project with its sources, its switches and when it last synced">
</p>

## Features

- **Projects that keep themselves current.** Each project reads its GitHub
  repository (description, stars, language, license, releases, README) and
  its own site. A Flatout site gives its app's name, headline, icon, colors,
  screenshot, features and releases ([from Flatout 2.27.0
  on](docs/DOCUMENTATION.md#flatout-sites)); any other site gives its title,
  description and icon.
- **New repositories listed by themselves.** Give a repository the topic
  `flatout-hub`, or list every public repository that isn't a fork.
- **Changes show within seconds.** GitHub webhooks and Flatout sites tell the
  Hub when something changed. With a token the Hub adds its webhook to each
  repository itself. A sync also runs on a schedule and on demand.
- **Big project surfaces.** The homepage shows each project on a surface in its
  own color, with its icon, name, headline, buttons, version and stars, with
  light that follows the pointer and art that moves as the page scrolls.
- **A page for every project**, in the project's colors, with its screenshot
  and up to six more, facts, features, README and recent releases. Its buttons can go there, to the
  project's own site, to its repository or anywhere else.
- **Projects menus** in the header and the footer, filled from the projects.
- **Anything by hand.** Every value a project shows can be set in the admin and
  handed back to its sources later.
- **A homepage you edit in the browser.** Change every section's text, which
  sections show and in what order, the colors for light and dark, the fonts and
  the images. A live preview shows the draft and nothing goes live until you
  publish.
- **A blog**, written in Ghost's own editor with all its cards, with tags,
  authors, scheduling, history and RSS. Posts and pages import from a Ghost site
  with their pictures and keep their addresses. The homepage can also show the
  newest posts of a blog elsewhere, from its RSS or Atom feed.
- **A search** of the apps and the posts, from the header of every page.
- **An API and an MCP server** with scoped tokens for scripts and AI agents,
  and a public JSON feed of the projects for other sites.
- **Encrypted backups** of everything. A fresh install's setup can restore them.
- Accounts, a first-run setup wizard, Cloudflare Turnstile for sign-in and light
  and dark themes.

## Install with Docker Compose

```sh
mkdir flatout-hub && cd flatout-hub
curl -O https://raw.githubusercontent.com/hyprlab/flatout-hub/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/hyprlab/flatout-hub/main/.env.example
docker compose up -d
```

The `.env` file holds the settings as one `NAME=value` per line with a comment
explaining each. All of them are optional. A public site behind a reverse proxy
with HTTPS also needs `TRUST_PROXY=1` and `SESSION_COOKIE_SECURE=1`
([all the settings](docs/DOCUMENTATION.md#the-env-file)).

Then open http://localhost:8111. The first visit opens the setup wizard, which
asks for your GitHub account; the Projects page in the admin does the rest.

## Connecting the pieces

1. Give each repository its app's site in the **homepage** field on GitHub (the
   gear beside About). The Hub follows it, and a Flatout site there lends the
   project everything it publishes.
2. Add the topic `flatout-hub` to the repositories you want listed, or choose
   them under Projects.
3. For changes within seconds, add a token under Projects and turn on
   webhooks, and set the Hub's address under each Flatout site's
   Settings > Flatout Hub (Flatout 2.27.0 or later).

A CI job can also ask for a sync after a release:

```sh
curl -fsS -X POST -H "Authorization: Bearer $HUB_TOKEN" https://example.org/api/v1/sync
```

Agents connect to the MCP server at `/mcp`:

```sh
claude mcp add --transport http flatout-hub https://example.org/mcp \
  --header "Authorization: Bearer YOUR_TOKEN"
```

## Documentation

| | |
| --- | --- |
| [Documentation](docs/DOCUMENTATION.md) | Setup, projects and syncing, the site, the API and MCP, configuration and backups |
| [Architecture](docs/ARCHITECTURE.md) | How the pieces fit and why |
| [Design system](docs/DESIGN.md) | The admin's components and the public site's theme tokens |
| [Contributing](docs/CONTRIBUTING.md) | Commits, prose style, tests |
| [Releasing](docs/RELEASING.md) | Versions, the beta and stable channels |
| [Security](docs/SECURITY.md) | What it defends against and how to report a problem |
| [Changelog](CHANGELOG.md) | What changed in each release |

## AI notice

Flatout Hub is built by a human maintainer who uses generative AI as a
development tool. The maintainer decides what gets built, reviews the results,
tests every release and signs off on everything that ships. Commits are made
under the maintainer's name. The tool is declared here once for the whole
repository instead of in a trailer on every commit. The app itself contains no
AI and makes no requests to AI services. Its MCP server is there for agents you
choose to connect.

## License

Flatout Hub is free software licensed under the **GNU Affero General Public
License v3.0 or later** ([AGPL-3.0-or-later](LICENSE)). Cantarell and Inter are
under the SIL Open Font License, and Ghost's editor and React under the MIT
License ([credits](docs/CREDITS.md)).

© 2026 Hyprlab
