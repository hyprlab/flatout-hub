# Changelog

All notable changes to Flatout Hub are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## Unreleased

## [1.8.2] — 2026-12-29

### Changed
- The interface kit shared by the Hyprlab apps is updated. Nothing in Flatout Hub looks or works differently

## [1.8.1] — 2026-12-29

### Changed
- Sign out asks first, just above your name in the sidebar

## [1.8.0] — 2026-12-28

### Added
- A project can show the version and releases of one branch of its repository: choose it under Projects > Edit > Version and releases from. Without a choice the newest release of any branch is still shown

## [1.7.2] — 2026-12-23

### Fixed
- Flatout Hub and another app at the same address on a different port no longer sign each other out. Everyone signs in once more after this update

## [1.7.1] — 2026-12-18

### Fixed
- A switch inside a form field is drawn like any other switch, without a text field's border, padding and focus ring

## [1.7.0] — 2026-12-17

### Changed
- The admin's look now comes from the Hyprlab UI kit, shared with the other Hyprlab apps: field labels in sentence case, 38px fields with 14px text, the kit's segmented controls and dropdown arrows, and a sign-in page without a card around it. The public site is unchanged

## [1.6.3] — 2026-12-15

### Changed

- The admin's account row is now a card at the foot of the sidebar, with the
  light and dark switch beside Settings and Sign out (it was in the top bar).
- Buttons in the admin have a new, flatter look, and the light theme's accent
  is a lighter slate.

### Fixed

- The bar beside the chosen section in Settings is drawn as wide as the one in
  the sidebar.

## [1.6.2] — 2026-12-14

### Security

- The Hub no longer fetches from this server, the local network or other
  private addresses, including through redirects, embed and bookmark cards,
  a Ghost import or a project's site. Set `ALLOW_PRIVATE_FETCHES=1` to follow
  a project on your own network.
- A GitHub account name containing `..` can no longer make the Hub read other
  GitHub endpoints, such as the private repository list, with its token.

## [1.6.1] — 2026-12-11

### Changed

- A new Flatout Hub icon in the admin, the sign-in and setup pages, the
  browser tab, the home screen icon and the status page's "Powered by" line

## [1.6.0] — 2026-12-11

### Added

- A project's page can show up to six more screenshots in a grid under the
  main one, opening in the picture viewer, which steps through them all. They
  come from the project's README, the large pictures after its first
  screenshot, or are chosen and uploaded by hand under More screenshots in
  the project's panel, where they are dragged into order. Content > Project
  pages can turn the grid off.

### Changed

- A project page's About section is on the page's own background, white in
  light mode, instead of a grey band.

## [1.5.0] — 2026-12-11

### Added

- A project's Look settings have a switch for a different color in dark
  mode; off, the project uses one color in both modes.

### Changed

- A project's tagline now comes only from its GitHub repository's
  description, and its headline only from its Flatout site. A site's page
  description is no longer read. In the project panel they are labeled
  GitHub tagline and Flatout site headline.
- The project panel's colors sit one under the other, and the icon and
  screenshot previews are larger.

### Fixed

- A long block of text, such as a project's README on its page, fades in as
  soon as its top comes into view instead of after a long scroll over empty
  space.

## [1.4.0] — 2026-12-11

### Added

- Signed in, every page of the site shows an Edit button in the bottom right
  corner that opens the place in the admin where that page is edited: the
  project, post, page, tag or author itself, or the part of Content for the
  homepage, the blog page and the page-not-found page.

### Changed

- A project is edited in a panel that slides in beside the list instead of a
  window over it, with the project being edited outlined in the list. It stays
  open after Save; another project's Edit moves it to that project. The panel
  shows the project's icon and name at the top, then its fields in one column
  under four headings: On this site, Sources, What it shows and Look.
- A repository whose homepage is an address on the Hub itself, such as its
  page here, no longer gives the project a site of its own or a Visit site
  button. A site set by hand is kept.

### Fixed

- Project tiles point to the right when they open the project's page on this
  site, and show the leaving-the-site arrow only when they go to its own site.
- A repository renamed on GitHub is no longer listed a second time under its
  new name, and a project's page leaves the other listing out of More
  projects.

## [1.3.0] — 2026-12-11

### Added

- Admins can check GitHub for a newer release in Settings > About. The Hub
  never checks by itself.

### Changed

- Settings > About is a single plain column: the version, the license, a link
  to hyprlab.co, and links to the release notes, the source and the issues on
  GitHub in place of the changelog and the list of technologies.

## [1.2.0] — 2026-12-10

### Added

- Links to other sites in the header's menu and the projects menus have an
  icon, on phones and on wide screens, so it is clear they leave the site.

### Fixed

- A project whose tagline is left empty shows its headline in the projects
  menus, here and on Flatout sites, instead of only its name.

## [1.1.3] — 2026-12-10

### Fixed

- On phones, every project on the homepage has the same size of name, text and
  buttons. They used to depend on how many projects share its row on a wide
  screen.

## [1.1.2] — 2026-12-10

### Fixed

- On phones, project pages no longer scroll sideways. Long links and commands
  in release notes and READMEs break onto the next line, and a wide table
  scrolls by itself.

## [1.1.1] — 2026-12-10

### Changed

- On phones, only the top edge of the first project shows under the headline
  when the homepage opens, and the hero's fade stays out of sight until the
  page scrolls.
- On phones, the floating icons stay close to the headline and the buttons,
  however tall the screen is.
- On phones, the space between projects matches the space at the screen's
  sides.

### Fixed

- On phones under 360 pixels wide, the header's icon and name shrink together
  to fit, instead of running into the search button.

## [1.1.0] — 2026-12-10

### Added

- Content > Header sets the space between the icon and the name.

### Fixed

- On phones, the first project shows under the homepage's headline as the page opens. The hero's fade could fill the bottom of the screen with nothing in it.
- On phones, the floating icons sit above and below the headline instead of all above it.
- The menu button stays on the screen on the narrowest phones.

## [1.0.1] — 2026-12-10

### Fixed

- A Flatout site that answers on two domains is recognized by either when it says it changed, and the public list of projects gives both, so its own More projects menu leaves it out.
- The Projects menus scroll inside on a screen too short for the whole list, instead of running off it.
- A showcase card no longer repeats a project's headline as its tagline when only the full stop differs.

## [1.0.0] — 2026-12-10

### Added

- A blog, written in Ghost's own editor: posts and pages with every card, Markdown shortcuts, snippets, tags, authors, a feature image, autosaved drafts, scheduling, history, code injection, and search and social settings. On the site, posts keep Ghost's addresses, with the blog, tag and author archives, RSS, and a look after Ghost's Source theme.
- Pictures in a post open over the page and zoom to full size, with arrows through a gallery.
- A search of the site, from the header or with `/` or Ctrl+K: apps with their icons, and posts with their picture and date.
- A header that stays at the top of every page and trims as it scrolls.
- A page for the whole blog at `/blog`, laid out like a Ghost home: every recent post, then posts by topic, with a Blog link in the header. Content > Blog page chooses the topics.
- Import from Ghost, from the site with an Admin API key or from an export file: authors, tags, posts and pages, with their pictures, audio, video and files copied into Media. Running it again updates what it brought over.
- Media takes video, audio and, for a post's file card, any file.
- A homepage for every app a developer makes: each project on a large surface in its own color, with its icon, name, headline, buttons, version and stars, and the rest in a compact grid.
- The site's icon can show beside its name in the header, at a size you choose.
- A cookie notice: a banner with Accept and Decline and a link to the privacy policy, across the bottom or in a corner, with a Cookie settings link in the footer to change the answer.
- A text section can show a photo above its title, such as a portrait in an about section.
- Design > Code boxes: colors for README code blocks in light and dark (background, text, border, and comments, strings, numbers, keys and keywords). Blocks are colored by the language the README names, and each has a Copy button in its corner.
- Bluesky and Reddit icons for buttons and header links.
- The menu on phones and tablets drops down the way the Projects menu opens, its rows lined up with the site's name.
- A GitHub button on each showcase card, and a switch to stop the cards tilting toward the pointer.
- A showcase card whose project links to its own site says Visit site on its main button, instead of Learn more beside a second Visit site.
- A page for each project at `/<name>`, in the project's colors, with its name and its GitHub description (or the tagline you set) at the top, then its screenshot, facts, features, description or README, recent releases and the other projects.
- Projects kept up to date by themselves from their GitHub repository and their own site. A Flatout site gives its project its name, headline, icon, colors, screenshot, features and releases, once it runs a Flatout version with the Hub link (2.26.0 and older don't have it); any other site gives its title, description and icon.
- New repositories listed by themselves: those with a chosen topic (`flatout-hub` by default), or every public repository that isn't a fork.
- Syncing on a schedule (every 30 minutes by default), at once when GitHub or a Flatout site sends a webhook, and on demand with Sync now. With a token, the Hub adds its webhook to each repository itself.
- A project whose README doesn't open with its icon finds one among its repository's files: a Linux app icon, an icon or logo file, an apple-touch-icon or a favicon. An opaque square icon gets rounded corners.
- Sync now, and each project's sync button, show a spinner while the sync runs, including one the schedule or a webhook started.
- Any value a project shows can be edited, cleared or handed back to its sources. A value that follows them is marked Synced, and a bar with Discard and Save appears with the first change.
- A chooser for a project's icon and screenshots: what its sources offer, the pictures in its repository with the likeliest first, a filter, and an upload.
- A project's buttons can go to its page here, its own site, its repository or another address.
- A Projects menu in the header and a More projects menu in the footer, both filled from the projects.
- The projects' icons floating around the homepage's headline. They can move with the pointer or stay put.
- A hero that fades into the page without a screenshot lifts the next section up through the fade, into the first screen. How far is a setting.
- Showcase layouts in rows of one wide surface or two, three or four across: a dozen presets, such as one wide then three across or a mosaic of one, three and two, or your own rows such as `1 3 2`. Also where a last row's projects go, how many to show, the surfaces' height and spacing, alternating sides and screenshots on pairs.
- The page can grow with a wide screen, up to a width you set, and the header, the showcase and the project grid can each be extra wide (30% wider than the page) or run edge to edge. The project grid can have five or six columns.
- A Blog section that shows the newest posts of an RSS or Atom feed, such as a Ghost blog's.
- The projects as JSON at `/api/v1/public/projects`, for other sites; a Flatout site uses it for its own More projects menu.
- API endpoints and MCP tools to add, change, order, sync and remove projects, and to change the GitHub settings.

### Removed

- Everything Flatout does as a package repository: Flatpak, RPM, DEB, AppImage, macOS and Windows releases, signing keys, install dialogs and guides, install numbers and the documentation pages.

## [0.0.0] — 2026-12-08

Flatout Hub starts as a fork of [Flatout](https://github.com/hyprlab/flatout) 2.23.0.
