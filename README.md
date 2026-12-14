<p align="center">
  <img src="flatout/static/img/icon.png" width="120" alt="Flatout Hub logo">
</p>

<h1 align="center">Flatout Hub</h1>

<p align="center">
  A self-hosted homepage for a developer's apps, kept up to date from GitHub and Flatout.
</p>

<p align="center">
  <a href="https://hyprlab.co">Website</a> ·
  <a href="docs/FEATURES.md">Features</a> ·
  <a href="docs/DOCUMENTATION.md">Documentation</a> ·
  <a href="https://github.com/hyprlab/flatout-hub/releases">Releases</a> ·
  <a href="https://hub.docker.com/r/hyprlab/flatout-hub">Docker Hub</a>
  <br>
  <img alt="License: AGPL-3.0" src="https://img.shields.io/badge/license-AGPL--3.0-blue">
</p>

<p align="center">
  <img src="data/repo/screenshot-home.png" width="49%" alt="The homepage: a headline with the projects' icons floating around it">
  <img src="data/repo/screenshot-projects.png" width="49%" alt="The Projects page in the admin: each project with its sources, its switches and when it last synced">
</p>

---

Flatout Hub is a homepage for everything one developer or studio makes. It
lists the apps from a GitHub account and from each app's own site, gives every
app a large surface on the homepage and a page of its own, and keeps all of it
up to date by itself. It is a fork of [Flatout](https://github.com/hyprlab/flatout),
whose site editor, admin, API and MCP server it keeps.

## Features

- Each project reads its GitHub repository and its own site. A Flatout site
  gives its app's name, headline, icon, colors, screenshot, features and
  releases; any other site gives its title, description and icon.
- Repositories with the topic `flatout-hub` are listed by themselves, or every
  public repository that isn't a fork.
- GitHub webhooks and Flatout sites tell the Hub when something changed, so
  changes show within seconds. A sync also runs on a schedule and on demand.
- The homepage shows each project on a surface in its own color, with its
  icon, name, headline, buttons, version and stars.
- Every project has a page in its own colors, with its screenshots, facts,
  features, README and recent releases.
- Every value a project shows can be set by hand in the admin and handed back
  to its sources later.
- The homepage's text, sections, colors, fonts and images are edited in the
  browser, with a live preview of the draft.
- A blog written in Ghost's own editor, with tags, authors, scheduling and
  RSS. Posts and pages import from a Ghost site and keep their addresses.
- A search of the apps and the posts, from the header of every page.
- An API and an MCP server with scoped tokens for scripts and AI agents, and a
  public JSON feed of the projects for other sites.
- Encrypted backups of everything, which a fresh install's setup can restore.

**[All features →](docs/FEATURES.md)**

## Installing

Flatout Hub needs Docker with Docker Compose:

```sh
mkdir flatout-hub && cd flatout-hub
curl -O https://raw.githubusercontent.com/hyprlab/flatout-hub/main/docker-compose.yml
curl -o .env https://raw.githubusercontent.com/hyprlab/flatout-hub/main/.env.example
docker compose up -d
```

Then open http://localhost:8111. The first visit opens the setup wizard, which
asks for your GitHub account; the Projects page in the admin does the rest.
Every setting in `.env` is optional. A public site behind a reverse proxy with
HTTPS also needs `TRUST_PROXY=1` and `SESSION_COOKIE_SECURE=1`
([all the settings](docs/DOCUMENTATION.md#the-env-file)).

To connect the pieces:

1. Give each repository its app's site in the homepage field on GitHub (the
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

[Projects](docs/DOCUMENTATION.md#projects),
[updating](docs/DOCUMENTATION.md#updating) and
[backups](docs/DOCUMENTATION.md#backups) are covered in the documentation.

## Documentation

| | |
| --- | --- |
| [Features](docs/FEATURES.md) | The full feature list |
| [Documentation](docs/DOCUMENTATION.md) | Setup, projects and syncing, the site, the blog, the API and MCP, configuration and backups |
| [Architecture](docs/ARCHITECTURE.md) · [Design system](docs/DESIGN.md) | How the pieces fit and why, the admin's components and the site's theme tokens |
| [Contributing](docs/CONTRIBUTING.md) · [Releasing](docs/RELEASING.md) | Commits, prose style and tests, and how a release is made |
| [Security](docs/SECURITY.md) · [Credits](docs/CREDITS.md) | Reporting a problem, and who made what |
| [Changelog](CHANGELOG.md) | What changed in each release |

## Privacy

Everything Flatout Hub stores stays in its Docker volume: the database and the
uploaded images and fonts. It sends no telemetry and counts no visitors. It
fetches only addresses its owner named: the GitHub API, each project's site,
the blog feeds, links in a post's embed and bookmark cards, and a Ghost site
being imported. It also contacts Cloudflare to confirm a sign-in when
Turnstile is on, and GitHub when an admin presses Check for updates. There is
more in [SECURITY.md](docs/SECURITY.md).

## AI notice

Flatout Hub is built by a human maintainer who uses generative AI as a
development tool. The maintainer decides what gets built, reviews the results,
tests every release and signs off on everything that ships. The app itself
contains no AI and makes no requests to AI services.

Bug reports and pull requests are welcome whether or not AI tools were
involved, and everything merged is reviewed by a person.

## Contributing

Flatout Hub is maintained by Hyprlab with the help of the open source
community. Bug reports, feature requests, design feedback and code are all
welcome, and a clear bug report is often as useful as a patch.
**[How to contribute →](docs/CONTRIBUTING.md)**

## Contact & support

- Website: [hyprlab.co](https://hyprlab.co)
- Issues: [github.com/hyprlab/flatout-hub/issues](https://github.com/hyprlab/flatout-hub/issues)
- Email: [hyprlab@proton.me](mailto:hyprlab@proton.me)
- Security issues: see [SECURITY.md](docs/SECURITY.md)
- [Buy me a coffee](https://buymeacoffee.com/hyprlab)

## License

Flatout Hub is free software, licensed under the **GNU Affero General Public
License v3.0 or later** ([AGPL-3.0-or-later](LICENSE)). The fonts, Ghost's
editor and React, which it bundles, are listed in
[docs/CREDITS.md](docs/CREDITS.md).

© 2026 Hyprlab
