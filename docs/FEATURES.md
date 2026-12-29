# Features

Everything Flatout Hub does. The [README](../README.md) has the short
version, and [DOCUMENTATION.md](DOCUMENTATION.md) covers setting things up.

**Contents**

- [Projects](#projects)
- [The site](#the-site)
- [The blog](#the-blog)
- [Automation](#automation)
- [Running it](#running-it)

## Projects

- Projects keep themselves current. Each project reads its GitHub repository
  (description, stars, language, license, releases, README) and its own site.
  A Flatout site gives its app's name, headline, icon, colors, screenshot,
  features and releases ([from Flatout 2.27.0
  on](DOCUMENTATION.md#flatout-sites)); any other site gives its title,
  description and icon.
- New repositories are listed by themselves. Give a repository the topic
  `flatout-hub`, or list every public repository that isn't a fork.
- Changes show within seconds. GitHub webhooks and Flatout sites tell the Hub
  when something changed. With a token the Hub adds its webhook to each
  repository itself. A sync also runs on a schedule and on demand.
- A version from the branch you choose. For a repository that releases from
  more than one branch, a project can show the version and releases of one.
- Anything by hand: every value a project shows can be set in the admin and
  handed back to its sources later.

## The site

- Big project surfaces. The homepage shows each project on a surface in its
  own color, with its icon, name, headline, buttons, version and stars, with
  light that follows the pointer and art that moves as the page scrolls.
- A page for every project, in the project's colors, with its screenshot and
  up to six more, facts, features, README and recent releases. Its buttons can
  go there, to the project's own site, to its repository or anywhere else.
- Projects menus in the header and the footer, filled from the projects.
- A homepage you edit in the browser. Change every section's text, which
  sections show and in what order, the colors for light and dark, the fonts
  and the images. A live preview shows the draft and nothing goes live until
  you publish.
- A search of the apps and the posts, from the header of every page.

## The blog

- A blog, written in Ghost's own editor with all its cards, with tags,
  authors, scheduling, history and RSS.
- Posts and pages import from a Ghost site with their pictures and keep their
  addresses.
- The homepage can also show the newest posts of a blog elsewhere, from its
  RSS or Atom feed.

## Automation

- An API and an MCP server with scoped tokens for scripts and AI agents.
- A public JSON feed of the projects for other sites.

## Running it

- One Docker container and one volume.
- Encrypted backups of everything. A fresh install's setup can restore them.
- Accounts, a first-run setup wizard, Cloudflare Turnstile for sign-in, and
  light and dark themes.
