# Design system

Flatout Hub has two looks, as Flatout does. The **admin** uses the Hyprlab design described on
this page: Hyprfeed's "electric editorial", Inter everywhere, true neutral
greys and one accent color spent sparingly, from the Hyprlab UI kit (see
[The UI kit](#the-ui-kit)). The **public
site** belongs to whoever runs it: `static/site/site.css` draws it from
tokens the owner sets in Design (see [The public site](#the-public-site)).

## Principles

- **The accent is scarce.** It marks new items and the active
  state (the current nav row, chip, focused field). Used anywhere else it
  stops meaning anything.
- **Surfaces carry the hierarchy**, not borders and shadows: `--bg` for the
  page, `--panel` for the sidebar and quiet containers, `--surface` for cards
  and dialogs, `--field` for inputs. Every surface, line and text color is a
  true grey (equal red, green and blue), so the accent is the only color.
- **Motion explains where something went.** Dialogs rise into place and a
  toast confirms what happened. Every animation is off under
  `prefers-reduced-motion`.
- **Nothing shifts.** List rows keep their grid cells when a marker hides; the
  settings window keeps its size between sections; the scrollbar gutter is
  reserved so opening a dialog doesn't move the page.
- **Self-contained.** Inter is embedded, icons are inline SVG, and nothing is
  loaded from a CDN. Turnstile, when enabled, is the only third-party request.

## The UI kit

The admin's look is the Hyprlab UI kit, shared by every Hyprlab app: the
tokens and both themes, the type, the controls, the shell and sidebar, the
dialogs and toasts, the settings window, and the sign-in, setup and error
pages. It lives in `static/ui/` and `templates/ui/`, copied from Hyprapp
(hyprlab/hyprapp) by `tools/ui-kit.py sync` there, and is never edited here:
`tests/test_ui_kit.py` fails when a copy no longer matches `kit.json`. Its
reference, with every token and component, is Hyprapp's `docs/DESIGN.md`,
"The UI kit".

`base.html` links the kit's stylesheets first and `static/css/app.css` after
them. Every kit rule is in the `kit` cascade layer, so a rule in `app.css`
always wins; `app.css` holds only what is the Hub's own (below). The Hub
still uses its own scripts (`app.js`) and markup for the shell, so the kit's
scripts and templates are unused here for now.

Every color is the kit's, the accent included: slate in the light theme and
yellow in the dark. The Hub's identity is its icon: `static/img/icon.png`
(256px), `apple-touch-icon.png` (180px) and `favicon.ico` (16, 32 and 48px),
all cut from one square picture.

## Interface rules

- **Everyone can use it.** Every control has a name a screen reader can read
  (visible text, or `aria-label` on an icon button), and every field a label;
  a placeholder is not one. Anything tapped on a phone gets at least 24 px.
- **Errors are shown; success mostly isn't.** A failed action always says what
  went wrong, in a sentence, as an inline form error or an error toast. A
  success toast is for actions whose result is not already visible (a saved
  preference, a deleted record with Undo), not for every click.
- **Undo instead of "Are you sure?"** for anything recoverable. A confirmation
  dialog is kept for what can't be undone: deleting an account.
- **Optimistic, then honest.** A toggle updates at once and rolls back with an
  error toast if the server refuses.
- **Every screen has a URL.** The editor keeps the open part in the hash
  (`/admin/site#section/features`), so a reload or a link comes back to it.
- **A reload keeps your place.** Refreshing brings back the dialog that was
  open, as it was: the settings section and its scroll. Every `<dialog>` gets this by default (one with nothing to
  remember simply reopens); `data-restore="off"` opts one out, and a dialog
  with state adds a save/restore pair to `dialogMemory` in `app.js`. Only a
  reload restores; arriving at the page any other way starts clean.
- **Keyboard first.** Every control is reachable by keyboard, the editor's
  lists have move buttons beside drag and drop, and focus is always visible
  (`:focus-visible` draws the accent outline).
- **Phones get the same app.** Under 900px the sidebar becomes a drawer; under
  700px settings goes full screen as a list of sections, each opening with a
  Back button (Escape goes back too). Under 1000px the editor stacks its form
  above the preview.
- **American spelling** in everything the interface says.

## The admin's own components

| Class | What it is |
| --- | --- |
| `.side-panel`, `.side-panel__head`, `.side-panel__body` | A panel beside the page for editing one thing in it: slides in from the right and narrows the page, so the row being edited (`.is-editing`) stays in view; over the page below 900 px. Put it in the shell's `panel` block. |
| `.sheet` | A dialog that rises from the bottom and leaves through the top |
| `.status-chip`, `.navitem .unpublished`, `.nav-site-off` | The site's state in the sidebar, the pencil on Content while edits wait to be published, and the editors folded away while the site is off |
| `.prose` | Long-form text, at 16.5px and 1.72 |
| `.page-body`, `.panel`, `.panel-title`, `.tiles`, `.tile` | A page's column of panels, and the stat tiles on the Overview, Releases and Installs |
| `.banner--warn` | Something blocking the page's main action, such as a missing signing key |
| `input.switch` | A checkbox drawn as a switch, for showing and hiding |
| `.editor`, `.editor-panel`, `.editor-preview` | The site editor: the form beside the live preview |
| `.ed-row`, `.ed-section`, `.ed-form`, `.ed-field`, `.ed-group`, `.ed-item` | The editor's list of parts and the forms built from the schema |
| `.media-grid`, `.media-card`, `.dropzone` | The media library, the media picker and the bundle upload |
| `.release-row`, `.status--*` | A release in the history, and its state |
| `.chart`, `.chart-tip`, `.data-table` | The installs chart, its tooltip and its table view |

The installs chart is one series, so it has no legend; its color is the
reference categorical blue (`#2a78d6` light, `#3987e5` dark), checked against
both admin surfaces. Columns are at most 24 px wide with a 4 px rounded top, a
2 px gap and hairline grid lines; only the peak and the latest day carry a
label, every column has a tooltip on hover and focus, and the table view
holds every value.

## The public site

`site.css` uses only these tokens, which the page head sets from the theme,
once for light and once for dark:

| Token | Design field |
| --- | --- |
| `--accent`, `--accent-ink` | Links, focus, highlights, and the text on them |
| `--button`, `--button-ink` | The primary button |
| `--highlight`, `--highlight-ink` | Checkmarks and the big number |
| `--hero-bg`, `--hero-ink` | The hero and the header over it |
| `--band-bg`, `--band-ink` | The highlight band |
| `--bg`, `--bg-tint`, `--tint-strong`, `--surface` | Page, panels, tinted sections, cards |
| `--hover` | A hovered row, ghost button or Copy button |
| `--card-hover-line` | The border of a card or screenshot frame under the pointer |
| `--ink`, `--ink-soft`, `--line` | Text, secondary text, borders |
| `--code-bg`, `--code-fg` | Command boxes |
| `--c-purple` … `--c-pink`, each with `-ink` | The icon palette, and the glyph color that reads on each |
| `--font-body`, `--font-heading`, `--font-size`, `--heading-weight`, `--radius`, `--maxw` | Type and shape |

Everything else (hover shades, gradients, washes) is derived from these with
`color-mix()`, so a new color scheme never needs a stylesheet change. A new
section type gets its markup in `templates/site/sections/` and its styles in
`hub.css`, using the same tokens.

### The projects' own colors

A project's surface, card and page wear the project's colors, not the
theme's. The `project_vars` macro sets them on the element:

| Variable | What it is |
| --- | --- |
| `--p`, `--p-ink` | The project's color in light mode, and white or near-black, whichever reads on it |
| `--pd`, `--pd-ink` | The same in dark mode |

`surfaces.css` draws the showcase from them: each surface is the color with
a lighter light from its top-left corner and a deeper shade at its foot, and
its buttons are the ink on the color (solid) or a wash of it (clear). On a
project's page the hero and the header take `--hero-bg` from the project, and
the primary button takes the project's own button color when its Flatout site
has one.

### Motion

`hub.js` writes CSS variables and nothing else, once per frame at most:
`--mx`, `--my` put a light under the pointer on a surface, `--rx`, `--ry`
tilt it by at most a few degrees, `--py` runs from 1 to -1 as a surface
crosses the screen and moves its art against the scroll, and `--ox`, `--oy`
lean the hero's floating icons away from the pointer. Surfaces rise and
settle a touch larger as they are revealed. None of it runs on touch screens
or for visitors who ask for less motion.
