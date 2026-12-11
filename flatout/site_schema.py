"""The shape of the public site, as data.

Everything an owner can change about their Hub lives in one JSON document: its
name, the theme, the header and footer, how project pages look, the extra
pages, and an ordered list of homepage sections. The projects themselves are
rows of their own (models.Project), kept up to date by sync.py. This module declares that
document once. The same declaration:

* fills in a new install's placeholder content (``default_document``),
* checks and cleans every change, from the editor or the API (``validate``),
* drives the editor's forms and the API's JSON Schema (``schema_json``).

Text fields may use placeholders such as ``{app_name}``; they are filled in
when the page renders (``site.placeholders``).
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field as dc_field
from typing import Any

from .icons import ICONS

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")

# Page slugs live at the site root (/privacy), so they can't shadow a route.
# Project slugs share the root with pages (/hylki), under the same rule.
RESERVED_SLUGS = {
    "admin", "api", "login", "logout", "register", "setup", "healthz", "media",
    "static", "mcp", "preview", "download", "account", "settings", "search",
    "robots.txt", "sitemap.xml", "favicon.ico", "items", "docs", "projects", "feed",
    "hooks", "blog", "rss",
}


class Invalid(Exception):
    """Collects every problem in a document, each with the path to it."""

    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(f"{e['path']}: {e['message']}" for e in errors))
        self.errors = errors


# ———————————————————————————— Fields ————————————————————————————

@dataclass
class F:
    """One field. ``type`` is one of: text, textarea, markdown, url, image,
    color, bool, select, int, icon, list, group."""
    type: str
    label: str
    default: Any = None
    help: str = ""
    max: int | None = None          # characters for text; items for list; value for int
    min: int | None = None          # value for int
    choices: list | None = None     # select: [(value, label), ...]
    item: "F | None" = None         # list: the item's field (usually a group)
    fields: dict | None = None      # group: name -> F
    item_label: str = ""            # list: what one item is called in the editor
    title_field: str = ""           # list of groups: the field that names an item
    folds: list | None = None       # group: [{key, label, fields}], drawn as folds in the editor
    switch: str = ""                # group: a field; the editor shows the others only while it is switch_on
    switch_on: Any = True           # group: the switch's value that shows the others
    regex: str = ""                 # text: the whole value must match it (when not empty)
    regex_help: str = ""            # text: what the value should look like, for the error

    def to_json(self) -> dict:
        out: dict[str, Any] = {"type": self.type, "label": self.label}
        if self.help:
            out["help"] = self.help
        if self.max is not None:
            out["max"] = self.max
        if self.min is not None:
            out["min"] = self.min
        if self.regex:
            out["pattern"] = self.regex
        if self.choices is not None:
            out["choices"] = [{"value": v, "label": lbl} for v, lbl in self.choices]
        if self.type == "list":
            out["item"] = self.item.to_json()
            out["item_label"] = self.item_label or "item"
            if self.title_field:
                out["title_field"] = self.title_field
        if self.type == "group":
            out["fields"] = {k: f.to_json() for k, f in self.fields.items()}
            if self.folds:
                out["folds"] = self.folds
            if self.switch:
                out["switch"] = self.switch
                out["switch_on"] = self.switch_on
        if self.type not in ("list", "group") or (self.type == "list" and self.default):
            out["default"] = self.default
        return out

    def default_value(self):
        if self.type == "group":
            return {k: f.default_value() for k, f in self.fields.items()}
        if self.type == "list":
            return copy.deepcopy(self.default) if self.default is not None else []
        return copy.deepcopy(self.default)


# The showcase's layouts: each is rows of 1 to 4 surfaces, and what happens
# when the rows run out (start again, or repeat the last). site.showcase_rows
# lays the projects out; "custom" takes the section's own rows.
SHOWCASE_PRESETS = {
    "mixed": ("1 2", "last"), "wide-threes": ("1 3", "last"), "wide": ("1", "last"), "pairs": ("2", "last"),
    "threes": ("3", "last"), "fours": ("4", "last"), "alternate-2": ("1 2", "all"), "alternate-3": ("1 3", "all"),
    "mosaic": ("1 3 2", "all"), "pairs-threes": ("2 3", "all"), "cascade": ("1 2 3", "last"),
    "wide-pairs-threes": ("1 2 3", "all"),
}
SHOWCASE_LAYOUTS = [
    ("mixed", "One wide, then two side by side"),
    ("wide-threes", "One wide, then three across"),
    ("wide", "Every one wide"),
    ("pairs", "Two side by side"),
    ("threes", "Three across"),
    ("fours", "Four across"),
    ("alternate-2", "One wide and two side by side, taking turns"),
    ("alternate-3", "One wide and three across, taking turns"),
    ("mosaic", "One wide, three across, two side by side, again and again"),
    ("pairs-threes", "Two side by side and three across, taking turns"),
    ("cascade", "One wide, two side by side, then three across"),
    ("wide-pairs-threes", "One wide, two, three, again and again"),
    ("custom", "My own rows"),
]


def text(label, default="", max=200, help="", regex="", regex_help=""):
    return F("text", label, default, help, max=max, regex=regex, regex_help=regex_help)


def textarea(label, default="", max=2000, help=""):
    return F("textarea", label, default, help, max=max)


def markdown(label, default="", max=20000, help="Markdown: **bold**, *italic*, [links](https://…), lists, `code`. Basic HTML tags work too."):
    return F("markdown", label, default, help, max=max)


def url(label, default="", help=""):
    return F("url", label, default, help, max=2000)


def image(label, default="", help=""):
    return F("image", label, default, help, max=2000)


def color(label, default):
    return F("color", label, default)


def boolean(label, default=False, help=""):
    return F("bool", label, default, help)


def select(label, choices, default, help=""):
    return F("select", label, default, help, choices=choices)


def integer(label, default, min, max, help=""):
    return F("int", label, default, help, min=min, max=max)


def icon(label="Icon", default="", help="A built-in icon, or the URL of an uploaded image."):
    return F("icon", label, default, help, max=2000)


def group(label, fields, help="", folds=None):
    """``folds`` gathers fields the editor shows behind a fold of their own:
    [(key, label), ...], each taking the fields named ``<key>_…``. A fold's
    ``title_field`` is its ``<key>_title``, when there is one, so the fold
    reads as the site names it. Fields in no fold come first."""
    out = F("group", label, help=help, fields=fields)
    if folds:
        out.folds = [{"key": k, "label": lbl,
                      "fields": [n for n in fields if n.startswith(k + "_")],
                      **({"title_field": k + "_title"} if k + "_title" in fields else {})}
                     for k, lbl in folds]
    return out


def items(label, item, default=None, max=50, item_label="item", title_field="", help=""):
    return F("list", label, default or [], help, max=max, item=item,
             item_label=item_label, title_field=title_field)


# ———————————————————————————— Shared pieces ————————————————————————————

# How wide the header and the showcase or project grid run. "wide" is
# .container--wide (30% past the content width), "full" .container--full.
WIDTH_CHOICES = [("page", "Same as the page"), ("wide", "Extra wide: 30% wider than the page"),
                 ("full", "Edge to edge: the whole screen")]
SECTION_WIDTH = select("Width", WIDTH_CHOICES, "page",
                       help="Edge to edge keeps a small margin at the sides of the screen.")


BUTTON_STYLES = [
    ("primary", "Primary"), ("ghost", "Outline"), ("dark", "Dark"),
    ("discord", "Discord blurple"), ("coffee", "Buy me a coffee yellow"),
]

PALETTE = [
    ("purple", "Purple"), ("blue", "Blue"), ("green", "Green"),
    ("yellow", "Yellow"), ("teal", "Teal"), ("pink", "Pink"),
]


# Around each screenshot of a gallery: the theme's panel color, the card
# color, a wash of the accent or a palette color, or nothing.
FRAMES = [("tint", "Panel color"), ("surface", "Card color"), ("accent", "Accent")] + PALETTE + [("none", "No frame")]


def button_item():
    return group("Button", {
        "label": text("Label", max=60),
        "url": url("Link", help="Leave empty to hide the button. #section-id jumps to a section."),
        "icon": icon(),
        "style": select("Style", BUTTON_STYLES, "ghost"),
    })


def buttons(label="Buttons", default=None, max=6):
    return items(label, button_item(), default, max=max, item_label="button", title_field="label")


def link_item():
    return group("Link", {
        "label": text("Label", max=60),
        "url": url("Link"),
    })


# The menus that open into a panel of every project, each with its icon,
# name and a line about it: one in the header, one in the footer. The
# projects come from the Projects page, so the menus keep themselves current.
PROJECT_LAYOUTS = [("stacked", "Icon above the name"), ("beside", "Icon beside the name")]


def projects_menu(label: str, default_label: str, shown: bool, layout: str) -> F:
    return group(label, {
        "show": boolean("Show the menu", shown, help="Shown once a project is visible."),
        "label": text("Button label", default_label, max=40),
        "layout": select("Layout", PROJECT_LAYOUTS, layout,
                         help="Beside puts each name and description to the right of its icon, in up to two "
                              "columns; above centers them under it, in up to three. Phones list them one to a "
                              "row with the words beside the icon either way."),
    })


PAGE_KINDS = [("text", "Text")]


# ———————————————————————————— Section types ————————————————————————————

BADGE_SHADOWS = [("none", "None"), ("soft", "Soft"), ("strong", "Strong")]


def badge_look() -> F:
    """A section's badge icon, styled on its own instead of by the theme's
    Badge icons colors: box, icon and border colors for each mode, and the
    box's opacity, shading, shadow, rounding and size."""
    out = group("Badge look", {
        "own": boolean("Give this badge its own look", False,
                       help="Off, it uses the Badge icons colors under Design. Turned on, it starts from them."),
        "box": color("Badge box color in light mode", "#004eff"),
        "box_dark": color("Badge box color in dark mode", "#7d97ff"),
        "box_opacity": integer("Badge box opacity (%)", 100, 0, 100,
                               help="0 shows the page through the box, 100 is the solid color."),
        "gradient": boolean("Badge box gradient", True,
                            help="Shades the box from lighter at the top to its color at the foot."),
        "icon": color("Badge icon color in light mode", "#ffffff"),
        "icon_dark": color("Badge icon color in dark mode", "#0d0b1f"),
        "border": color("Badge border color in light mode", "#ffffff"),
        "border_dark": color("Badge border color in dark mode", "#ffffff"),
        "border_opacity": integer("Badge border opacity (%)", 0, 0, 100, help="0 hides the border."),
        "border_width": integer("Badge border width (px)", 1, 0, 8),
        "shadow": select("Badge shadow", BADGE_SHADOWS, "soft"),
        "radius": integer("Badge corner rounding (px)", 6, 0, 80),
        "size": integer("Badge box size (px)", 76, 40, 160, help="The icon is drawn at a little over half of it."),
    })
    out.switch = "own"
    return out


@dataclass
class SectionType:
    label: str
    description: str
    fields: dict
    defaults: dict = dc_field(default_factory=dict)


SECTION_TYPES: dict[str, SectionType] = {
    "hero": SectionType(
        "Hero", "The first screen: the icon, the headline and buttons.",
        {
            "announcement": group("Announcement pill", {
                "text": text("Text", max=160, help="Leave empty to hide the pill. **Bold** works."),
                "link_label": text("Link label", max=60),
                "link_url": url("Link"),
            }),
            "show_icon": boolean("Show the Hub's icon", True),
            "orbit": boolean("Float the projects' icons around the headline", False,
                             help="Up to ten, drifting gently and following the pointer a little. Still for "
                                  "visitors who ask for less motion."),
            "orbit_pointer": select("The floating icons and the pointer", [
                ("follow", "Move with the pointer"),
                ("ignore", "Stay put: they only drift")], "follow",
                help="Either way, an icon sharpens under the pointer and opens its project when clicked."),
            "title": text("Headline", max=160, help="*Words between asterisks* are set apart."),
            "subtitle": markdown("Subheading", max=600),
            "buttons": buttons("Buttons"),
            "badges": items("Badges", group("Badge", {
                "text": text("Text", max=60),
                "color": select("Dot color", PALETTE, "green"),
            }), max=6, item_label="badge", title_field="text"),
            "screenshot": image("Screenshot", help="Shown under the headline, framed by the hero."),
            "screenshot_dark": image("Screenshot in dark mode", help="Optional. Used when the visitor is in dark mode."),
            "screenshot_alt": text("Screenshot description", max=300, help="Read aloud by screen readers."),
            "tilt": boolean("Tilt the screenshot as the page scrolls",
                            help="It leans back as it comes into view, stands upright as it rises, and tips "
                                 "forward as it leaves. Still for visitors who ask for less motion."),
            "fade": boolean("Fade into the page",
                            help="The hero's color blends into the page below it, behind the screenshot "
                                 "if there is one, instead of ending at a straight edge."),
            "fade_length": integer("Fade length (px)", 470, 80, 1200,
                                   help="How far the blend runs on a wide screen. Phones use about half."),
            "lift": integer("Lift the next section into the fade (%)", 100, 0, 100,
                            help="Without a screenshot, the section below rises into the first screen and up "
                                 "through the blend by this share of its length, as a screenshot would. 0 keeps "
                                 "it below the hero. On phones only its top edge shows until the page scrolls."),
            "background": select("Background", [("flat", "The hero color"),
                                                ("gradient", "A gradient from the hero color into the accent"),
                                                ("glow", "The hero color with soft light behind the text")], "flat",
                                 help="The colors are the theme's hero and accent colors, under Design."),
            "layout": select("Layout", [("stacked", "Centered, the screenshot under the text"),
                                        ("side", "The text on the left, the screenshot beside it")], "stacked",
                             help="Beside the text needs a screenshot; phones always stack."),
        },
    ),
    "features": SectionType(
        "Feature cards", "A grid of short cards, each with an icon.",
        {
            "eyebrow": text("Eyebrow", max=60, help="A small label above the title."),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=None),
            "columns": select("Columns on wide screens", [("2", "Two"), ("3", "Three"), ("4", "Four")], "4"),
            "cards": items("Cards", group("Card", {
                "icon": icon(),
                "color": select("Icon color", PALETTE, "purple"),
                "title": text("Title", max=120),
                "body": markdown("Text", max=1200),
                "link_label": text("Link label", max=60,
                                   help="A link at the foot of the card. The links of cards side by side line up."),
                "link_url": url("Link"),
            }), max=24, item_label="card", title_field="title"),
            "tinted": boolean("Tinted background"),
        },
    ),
    "gallery": SectionType(
        "Screenshots", "Framed screenshots with captions. A click opens them full size.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=600),
            "layout": select("Layout", [("grid", "Equal columns"),
                                        ("row", "One row, the pictures all the same height")], "grid",
                             help="One row suits two or three uploaded pictures of different shapes."),
            "joined": boolean("Join the section above",
                              help="No gap of its own: the screenshots sit right under the section before."),
            "frame": select("Frame", FRAMES, "tint",
                            help="The panel around each screenshot. The colors are the theme's, so they follow dark mode."),
            "items": items("Screenshots", group("Screenshot", {
                "image": image("Image"),
                "image_dark": image("Image in dark mode", help="Optional."),
                "alt": text("Description", max=300, help="Read aloud by screen readers."),
                "title": text("Caption title", max=120),
                "caption": markdown("Caption", max=600),
                "share": integer("Width share", 0, 0, 10000,
                                 help="In the one-row layout: its width against the others' (1000 and 1325 make "
                                      "the second 1.325 times as wide). 0 sizes it by its picture's shape."),
            }), max=12, item_label="screenshot", title_field="title"),
            "tinted": boolean("Tinted background"),
        },
    ),
    "band": SectionType(
        "Highlight band", "A full-width colored band with a checklist and a big number.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=600),
            "items": items("Checklist", group("Point", {
                "title": text("Title", max=120),
                "body": markdown("Text", max=600),
            }), max=8, item_label="point", title_field="title"),
            "stat_value": text("Big number", max=12, help="Leave empty to hide the card."),
            "stat_label": text("Label under it", max=120),
            "tinted": boolean("Tinted background", help="The tint of the other sections and dark text, instead of the band color."),
        },
    ),
    "text": SectionType(
        "Text", "A title and free text, for an about section, a story or a manifesto.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=600),
            "body": markdown("Text", help="Markdown: **bold**, *italic*, [links](https://…), lists, `code`. "
                                          "{: .center} or {: .left} on the line after a paragraph or list "
                                          "aligns it on its own; {#name} after a heading makes it #name."),
            "icon": icon("Badge icon", help="Optional, shown above the title."),
            "badge": badge_look(),
            "photo": image("Photo", help="Optional: a portrait or a picture above the title, such as yours in an "
                                         "about section. Square works best."),
            "photo_alt": text("Photo description", max=200,
                              help="Read aloud by screen readers. Leave it empty when the title already says it."),
            "photo_shape": select("Photo shape", [("circle", "Circle"), ("rounded", "Rounded square"),
                                                  ("square", "Square")], "circle"),
            "photo_size": integer("Photo size (px)", 160, 64, 360),
            "align": select("Alignment", [("center", "Centered"), ("left", "Left")], "center"),
            "tinted": boolean("Tinted background"),
            "width": integer("Text width (px)", 712, 400, 1100, help="How wide the title and text may run."),
            "buttons": buttons(),
            "buttons_at": select("Buttons go", [("end", "After the text"), ("lead", "Under the introduction")],
                                 "end"),
            "reveal": select("Fade in as it scrolls into view",
                             [("blocks", "The title, the introduction and the text, one after another"),
                              ("headings", "The same, with each heading and what follows it on its own"),
                              ("none", "No: shown as it is")], "blocks"),
        },
    ),
    "faq": SectionType(
        "Questions", "Questions and answers that open on a click.",
        {
            "title": text("Title", "Questions", max=160),
            "lead": markdown("Introduction", max=600),
            "items": items("Questions", group("Question", {
                "question": text("Question", max=200),
                "answer": markdown("Answer", max=4000),
            }), max=40, item_label="question", title_field="question"),
            "tinted": boolean("Tinted background"),
        },
    ),
    "people": SectionType(
        "People", "Credits: contributors, translators, sponsors.",
        {
            "title": text("Title", "Thanks", max=160),
            "lead": markdown("Introduction", max=600),
            "people": items("People", group("Person", {
                "name": text("Name", max=80),
                "url": url("Link"),
                "note": markdown("What they did", max=400),
            }), max=100, item_label="person", title_field="name"),
            "after": markdown("Text after the list", max=2000),
            "tinted": boolean("Tinted background", True),
        },
    ),
    "cta": SectionType(
        "Call to action", "A centered closing block with buttons.",
        {
            "show_icon": boolean("Show the Hub's icon", False),
            "icon": icon("Badge icon", help="Shown when the Hub's icon is off."),
            "badge": badge_look(),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=600),
            "buttons": buttons(),
            "note": markdown("Small print", max=2000),
            "tinted": boolean("Tinted background"),
        },
    ),
    "showcase": SectionType(
        "Project showcase", "Each project on a big surface of its own color: its icon, name, headline and "
                            "buttons. The projects come from the Projects page.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", max=160),
            "lead": markdown("Introduction", max=600),
            "which": select("Projects", [("featured", "Featured projects"), ("all", "Every visible project")],
                            "featured", help="Feature a project on the Projects page to give it a surface."),
            "layout": select("Layout", SHOWCASE_LAYOUTS, "mixed",
                             help="Rows of one wide surface, or two, three or four side by side."),
            "width": SECTION_WIDTH,
            "rows": text("My own rows", "1 3 2", max=60, regex=r"[1-4](?:[\s,\-]+[1-4]){0,19}",
                         regex_help="numbers from 1 to 4 with spaces between, such as 1 3 2",
                         help="With the layout My own rows: how many projects share each row, top to bottom. "
                              "1 3 2 is one wide, then three across, then two side by side."),
            "repeat": select("When the rows run out", [("all", "Start again from the first row"),
                                                       ("last", "Keep repeating the last row")], "all",
                             help="For My own rows."),
            "leftover": select("A last row that isn't full", [
                ("stretch", "Its projects share the whole row"),
                ("center", "Centered, each the size the row has room for"),
                ("start", "At the start, each the size the row has room for")], "stretch"),
            "limit": integer("Show at most", 0, 0, 60, help="0 shows every one."),
            "size": select("Surface height", [("compact", "Compact"), ("regular", "Regular"), ("tall", "Tall")],
                           "regular"),
            "gap": select("Space between surfaces", [("tight", "Tight"), ("regular", "Regular"), ("roomy", "Roomy")],
                          "regular", help="On phones it matches the space at the screen's sides."),
            "alternate": boolean("Alternate sides", help="Every other wide surface puts its picture on the left."),
            "learn_label": text("Learn more button", "Learn more", max=40,
                                help="Opens the project's page here. A project that links to its own site or "
                                     "GitHub instead says Visit site or GitHub, as the buttons below are named."),
            "site_label": text("Site button", "Visit site", max=40,
                               help="Shown beside Learn more when the project has a site. A project that links "
                                    "to its site has this as its only button. Empty hides it beside Learn more."),
            "github_label": text("GitHub button", "GitHub", max=40,
                                 help="To the project's repository, when it has one. Cards three or four across "
                                      "show only its icon. Empty hides it."),
            "tilt": boolean("Tilt the cards toward the pointer", True,
                            help="Off, the cards stay flat; the light still follows the pointer and screenshots "
                                 "still lean."),
            "show_screenshot": boolean("Show screenshots", True,
                                       help="On wide surfaces, when the project has a screenshot."),
            "pair_screenshots": boolean("Screenshots on two side by side too",
                                        help="Otherwise those show the project's icon, large."),
            "show_meta": boolean("Show the version and stars", True),
            "tinted": boolean("Tinted background"),
        },
    ),
    "projects": SectionType(
        "Project grid", "A compact grid of every visible project: icon, name and a line about it.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", "Everything we make", max=160),
            "lead": markdown("Introduction", max=600),
            "which": select("Projects", [("all", "Every visible project"),
                                         ("others", "Only those not featured")], "all"),
            "columns": select("Columns on wide screens", [("2", "Two"), ("3", "Three"), ("4", "Four"),
                                                          ("5", "Five"), ("6", "Six")], "3"),
            "width": SECTION_WIDTH,
            "show_meta": boolean("Show the language and stars", True),
            "tinted": boolean("Tinted background"),
        },
    ),
    "blog": SectionType(
        "Blog", "The newest posts from a blog's feed (RSS or Atom), such as a Ghost blog's /rss/.",
        {
            "eyebrow": text("Eyebrow", max=60),
            "title": text("Title", "From the blog", max=160),
            "lead": markdown("Introduction", max=600),
            "feed_url": url("Feed address", help="Such as https://blog.example.org/rss/. Checked with every sync."),
            "count": integer("How many posts", 3, 1, 12),
            "show_images": boolean("Show the posts' images", True),
            "button_label": text("Button to the blog", "Read the blog", max=60, help="Empty hides it."),
            "button_url": url("Blog address", help="Empty uses the feed's own link."),
            "tinted": boolean("Tinted background"),
        },
    ),
}

SECTION_COMMON = {
    "id": text("Section id", max=48, help="Also the anchor: /#features jumps here."),
    "type": text("Type", max=20),
    "enabled": boolean("Shown", True),
}


# ———————————————————————————— The theme ————————————————————————————

# A custom shadow's measures, at rest and under the pointer: the field
# suffix, its label and the range it takes (lengths in px).
SHADOW_PARTS = [("x", "X offset (px)", -40, 40), ("y", "Y offset (px)", -40, 40),
                ("blur", "blur (px)", 0, 100), ("spread", "spread (px)", -40, 40)]


def shadow_fields(key: str, label: str, d: dict) -> dict:
    """A custom shadow for ``key``: offsets, blur, spread, color and opacity,
    then the same under the pointer, each label naming what it sets."""
    out = {}
    for state, words in (("", "shadow"), ("_hover", "hover shadow")):
        for part, what, lo, hi in SHADOW_PARTS:
            name = f"{key}{state}_{part}"
            out[name] = integer(f"{label} {words} {what}", d[name], lo, hi)
        out[f"{key}{state}_color"] = color(f"{label} {words} color", d[f"{key}{state}_color"])
        out[f"{key}{state}_opacity"] = integer(f"{label} {words} opacity (%)", d[f"{key}{state}_opacity"], 0, 100)
    return out


def shadow_defaults(key: str, ink: str, rest: int, hover: int) -> dict:
    """A custom shadow's starting measures: soft below the button, and
    larger and deeper under the pointer."""
    return {f"{key}_x": 0, f"{key}_y": 3, f"{key}_blur": 10, f"{key}_spread": 0, f"{key}_color": ink,
            f"{key}_opacity": rest, f"{key}_hover_x": 0, f"{key}_hover_y": 10, f"{key}_hover_blur": 30,
            f"{key}_hover_spread": 0, f"{key}_hover_color": ink, f"{key}_hover_opacity": hover}


def mode_colors(d: dict, label: str) -> F:
    return group(label, {
        "accent": color("Accent: links, focus, highlights", d["accent"]),
        "accent_text": color("Text on the accent", d["accent_text"]),
        "button": color("Primary button", d["button"]),
        "button_text": color("Text on the primary button", d["button_text"]),
        "highlight": color("Checkmarks and the big number", d["highlight"]),
        "highlight_text": color("Text on the highlight", d["highlight_text"]),
        "hero": color("Hero and header background", d["hero"]),
        "hero_text": color("Text on the hero", d["hero_text"]),
        "band": color("Highlight band background", d["band"]),
        "band_text": color("Text on the band", d["band_text"]),
        "background": color("Page background", d["background"]),
        "background_alt": color("Panels", d["background_alt"]),
        "hover": color("Hover", d["hover"]),
        "chosen": color("Chosen option", d["chosen"]),
        "section_alt": color("Tinted sections and footer", d["section_alt"]),
        "surface": color("Cards and dialogs", d["surface"]),
        "text": color("Text", d["text"]),
        "text_muted": color("Secondary text", d["text_muted"]),
        "border": color("Borders", d["border"]),
        "card_hover": color("Card hover border", d["card_hover"]),
        # Code boxes: a README's code blocks, and their light coloring by
        # language (```yaml): comments, strings, numbers, keys, keywords.
        "code": color("Code box background", d["code"]),
        "code_text": color("Code box text", d["code_text"]),
        "code_border": color("Code box border", d["code_border"]),
        "code_comment": color("Comments", d["code_comment"]),
        "code_string": color("Strings", d["code_string"]),
        "code_number": color("Numbers", d["code_number"]),
        "code_property": color("Keys and properties", d["code_property"]),
        "code_keyword": color("Keywords", d["code_keyword"]),
        "secondary": color("Secondary button background", d["secondary"]),
        "secondary_opacity": integer("Secondary button background opacity (%)", d["secondary_opacity"], 0, 100,
                                     help="0 shows what is behind the button, 100 is the solid color."),
        "secondary_text": color("Secondary button text", d["secondary_text"]),
        "secondary_border": color("Secondary button border", d["secondary_border"]),
        "secondary_border_opacity": integer("Secondary button border opacity (%)", d["secondary_border_opacity"], 0, 100),
        "secondary_shadow": select("Secondary button shadow", SHADOWS, d["secondary_shadow"]),
        **shadow_fields("secondary_shadow", "Secondary button", d),
        # The badge icon above a text or call-to-action section's title.
        "badge": color("Badge icon box", d["badge"]),
        "badge_gradient": boolean("Badge icon box gradient", d["badge_gradient"],
                                  help="Shades the box from lighter at the top to its color at the foot."),
        "badge_text": color("Badge icon", d["badge_text"]),
        # The hero's buttons follow the hero unless the owner gives them
        # colors of their own; the pill always has its own.
        "hero_buttons_own": boolean("Give the hero's buttons their own colors", d["hero_buttons_own"],
                                    help="Off, the primary button is the same as everywhere else and secondary "
                                         "buttons are a wash of the hero's text color. Turned on, they start "
                                         "from that look. The header's button follows them while the "
                                         "header sits on the hero."),
        "hero_primary": color("Hero primary button", d["hero_primary"]),
        "hero_primary_text": color("Hero primary button text", d["hero_primary_text"]),
        "hero_button": color("Hero secondary button background", d["hero_button"]),
        "hero_button_opacity": integer("Hero secondary button background opacity (%)", d["hero_button_opacity"], 0, 100,
                                       help="0 shows the hero through the button, 100 is the solid color."),
        "hero_button_text": color("Hero secondary button text", d["hero_button_text"]),
        "hero_button_border": color("Hero secondary button border", d["hero_button_border"]),
        "hero_button_border_opacity": integer("Hero secondary button border opacity (%)", d["hero_button_border_opacity"], 0, 100),
        "hero_button_shadow": select("Hero secondary button shadow", SHADOWS, d["hero_button_shadow"]),
        **shadow_fields("hero_button_shadow", "Hero secondary button", d),
        "hero_pill": color("Hero announcement pill", d["hero_pill"]),
        "hero_pill_text": color("Hero announcement pill text", d["hero_pill_text"]),
        "hero_pill_border": color("Hero announcement pill border", d["hero_pill_border"]),
        "hero_pill_border_opacity": integer("Hero announcement pill border opacity (%)",
                                            d["hero_pill_border_opacity"], 0, 100,
                                            help="0 hides the border, 100 is the solid color."),
        "hero_pill_border_width": integer("Hero announcement pill border width (px)", d["hero_pill_border_width"], 0, 8),
        "hero_pill_opacity": integer("Hero announcement pill opacity (%)", d["hero_pill_opacity"], 0, 100),
    })


SHADOWS = [("none", "None"), ("soft", "Soft"), ("strong", "Strong"), ("custom", "Custom")]
# What buttons and the pill showed before they had settings (2.14.0):
# secondary buttons in the surface color with the borders' color; on the
# hero, the hero's text color washed over the hero.
BUTTON_LOOK = {"secondary_opacity": 100, "secondary_border_opacity": 100, "secondary_shadow": "soft",
               "hero_buttons_own": False, "hero_button_opacity": 12, "hero_button_border_opacity": 42,
               "hero_button_shadow": "soft", "hero_pill_opacity": 16,
               "hero_pill_border_opacity": 0, "hero_pill_border_width": 1}


LIGHT = {
    "accent": "#004eff", "accent_text": "#ffffff", "button": "#fec11e", "button_text": "#3a2b00",
    "highlight": "#f6b40a", "highlight_text": "#3a2b00", "hero": "#005bff", "hero_text": "#ffffff",
    "band": "#005bff", "band_text": "#ffffff", "background": "#ffffff", "background_alt": "#eef3ff",
    "hover": "#eef3ff", "chosen": "#dee8ff", "section_alt": "#f2f4f6", "surface": "#ffffff", "text": "#241a34", "text_muted": "#5b5170",
    "border": "#e2e9fb", "card_hover": "#b0c7fc", "code": "#241a34", "code_text": "#f4eefc",
    "code_border": "#3d334c", "code_comment": "#968fa2", "code_string": "#69cfa4", "code_number": "#f5c553",
    "code_property": "#6ea4eb", "code_keyword": "#e98dc4",
    "secondary": "#ffffff", "secondary_text": "#241a34", "secondary_border": "#e2e9fb",
    "hero_primary": "#fec11e", "hero_primary_text": "#3a2b00", "hero_button": "#ffffff", "hero_button_text": "#ffffff",
    "hero_button_border": "#ffffff", "hero_pill": "#ffffff", "hero_pill_text": "#ffffff",
    "hero_pill_border": "#ffffff", **BUTTON_LOOK,
    "badge": "#004eff", "badge_gradient": True, "badge_text": "#ffffff",
    **shadow_defaults("secondary_shadow", "#241a34", 8, 12), **shadow_defaults("hero_button_shadow", "#241a34", 8, 12),
}
DARK = {
    "accent": "#7d97ff", "accent_text": "#0d0b1f", "button": "#fec11e", "button_text": "#3a2b00",
    "highlight": "#f6b40a", "highlight_text": "#3a2b00", "hero": "#16309c", "hero_text": "#ffffff",
    "band": "#1b2b8f", "band_text": "#ffffff", "background": "#0d0b1f", "background_alt": "#15123a",
    "hover": "#15123a", "chosen": "#242559", "section_alt": "#0f0d2a", "surface": "#171440", "text": "#ece8ff", "text_muted": "#b1a9d8",
    "border": "#2b2660", "card_hover": "#3d3f83", "code": "#07061a", "code_text": "#e8e2ff",
    "code_border": "#222035", "code_comment": "#837f98", "code_string": "#66cca5", "code_number": "#f2c254",
    "code_property": "#6ba0ec", "code_keyword": "#e68ac4",
    "secondary": "#171440", "secondary_text": "#ece8ff", "secondary_border": "#2b2660",
    "hero_primary": "#fec11e", "hero_primary_text": "#3a2b00", "hero_button": "#ffffff", "hero_button_text": "#ffffff",
    "hero_button_border": "#ffffff", "hero_pill": "#ffffff", "hero_pill_text": "#ffffff",
    "hero_pill_border": "#ffffff", **BUTTON_LOOK,
    "badge": "#7d97ff", "badge_gradient": True, "badge_text": "#0d0b1f",
    **shadow_defaults("secondary_shadow", "#000000", 30, 45), **shadow_defaults("hero_button_shadow", "#000000", 30, 45),
}

FONT_CHOICES = [
    ("cantarell", "Cantarell (GNOME)"), ("inter", "Inter"), ("system", "The visitor's system font"),
    ("serif", "A serif system font"), ("mono", "A monospace system font"),
]

THEME = group("Design", {
    "mode": select("Color mode", [("system", "Follow the visitor's system"), ("light", "Always light"), ("dark", "Always dark")], "system"),
    "show_toggle": boolean("Show the light/dark switch in the header", True),
    "light": mode_colors(LIGHT, "Light colors"),
    "dark": mode_colors(DARK, "Dark colors"),
    "palette": group("Icon palette", {
        "purple": color("Purple", "#004eff"), "blue": color("Blue", "#3584e4"),
        "green": color("Green", "#2ec27e"), "yellow": color("Yellow", "#f6b40a"),
        "teal": color("Teal", "#00b0b5"), "pink": color("Pink", "#e56db1"),
    }, help="The colors feature-card icons and badges choose from."),
    "font_body": F("font", "Body font", "cantarell", "A built-in font, or an uploaded font file.", max=2000, choices=FONT_CHOICES),
    "font_heading": F("font", "Heading font", "cantarell", "A built-in font, or an uploaded font file.", max=2000, choices=FONT_CHOICES),
    "font_size": integer("Base text size (px)", 16, 13, 22, help="Everything on the page scales with it."),
    "heading_weight": select("Heading weight", [("600", "Semibold"), ("700", "Bold"), ("800", "Extra bold"), ("900", "Black")], "800"),
    "radius": integer("Corner rounding (px)", 18, 0, 32),
    "width": integer("Content width (px)", 1120, 880, 2400),
    "wide_screens": select("On wide screens", [("fixed", "Keep the content width"),
                                               ("grow", "Grow with the screen, up to the widest width")], "fixed",
                           help="Growing, the content takes nine tenths of a wide screen."),
    "max_width": integer("Widest content width (px)", 1600, 1000, 3200,
                         help="How far the content grows on wide screens, when it grows."),
    "custom_css": textarea("Custom CSS", "", max=20000,
                           help="Added after the theme's colors, for touches the settings don't reach: "
                                "a hand-picked shade, a font stack. The page's own variables, such as "
                                "--accent and --c-blue, can be used and changed."),
})


# ———————————————————————————— The document ————————————————————————————

# The blog's own page, /blog: the newest posts, then topics (tags), as a
# Ghost home has them. A document from before it existed has no such part;
# blog_public and the layout read it with these defaults.
BLOG_PAGE = group("Blog page", {
    "nav_label": text("Header link", "Blog", max=40,
                      help="The link to /blog in the header, once a post is published. Leave it empty to hide it."),
    "title": text("Title", "Latest", max=80, help="Above the newest posts."),
    "count": integer("Posts on the page", 25, 1, 100, help="The newest ones. Older posts follow on further pages."),
    "topics": items("Topics", group("Topic", {
        "tag": text("Tag", max=191, help="Its name or its address, such as Linux or linux."),
        "look": select("Shown as", [("grid", "Pictures: one large, the rest two across"),
                                    ("list", "A short list of titles")], "grid"),
    }), [], max=20, item_label="topic", title_field="tag",
        help="Posts by tag, under the newest ones. With none here, the three most used tags are shown with "
             "pictures and the next four as lists."),
})


# How a project's page here is laid out. The content is the project's own,
# from its Flatout site and its GitHub repository.
PROJECT_PAGE = group("Project pages", {
    "site_label": text("Site button", "Visit site", max=40, help="To the project's homepage."),
    "source_label": text("Source button", "View on GitHub", max=40),
    "show_screenshot": boolean("Show the screenshot", True),
    "show_gallery": boolean("Show more screenshots", True,
                            help="Up to six, in a grid under the main one: from the README, or chosen by hand."),
    "show_facts": boolean("Show the facts strip", True,
                          help="The version, the release date, the language, the license and the stars."),
    "features_title": text("Features title", "Features", max=80),
    "about_title": text("About title", "About {project_name}", max=120,
                        help="Above the project's description or its README."),
    "show_readme": boolean("Show the README", True,
                           help="The README from GitHub, when the project has no description of its own."),
    "releases_title": text("Releases title", "Recent releases", max=80),
    "releases_count": integer("How many releases", 3, 0, 10, help="0 hides them."),
    "more_title": text("Other projects title", "More projects", max=80, help="Empty hides the list."),
})


# A banner asking visitors about cookies. Their answer stays in their
# browser (localStorage "site-consent"), with a fingerprint of the message so
# a changed message asks again; scripts that need consent read
# <html data-consent> or listen for the "site:consent" event.
COOKIE_NOTICE = group("Cookie notice", {
    "show": boolean("Show a cookie notice", False,
                    help="A banner on every page until a visitor answers it. Their answer is kept in their own "
                         "browser, and they are asked again if the message changes."),
    "message": markdown("Message", "This site keeps a few small things in your browser to work and to remember "
                                   "your choices.", max=600,
                        help="**Bold** and [links](https://…) work."),
    "policy_label": text("Policy link", "Privacy policy", max=60, help="Leave it empty to hide the link."),
    "policy_url": url("Policy address", "/privacy", help="Such as /privacy, a page of this site."),
    "accept_label": text("Accept button", "Accept", max=40),
    "decline_label": text("Decline button", "Decline", max=40,
                          help="Leave it empty for a notice with the one button."),
    "position": select("Where it shows", [("bar", "Across the bottom"), ("left", "Bottom left corner"),
                                          ("right", "Bottom right corner")], "bar"),
    "settings_label": text("Footer link", "Cookie settings", max=40,
                           help="Lets a visitor change their answer later. Leave it empty to hide it."),
})


DOCUMENT = group("Site", {
    "app": group("Name and links", {
        "name": text("Name", "Your Studio", max=80, help="The studio's or developer's name."),
        "tagline": text("Tagline", "Apps made with care.", max=160,
                        help="Used in the footer and as the page description."),
        "source_url": url("Source code", help="Used by {source_url}."),
        "issues_url": url("Bug reports", help="Used by {issues_url}."),
        "license": text("License", "", max=80, help="Shown in the footer, such as GPL-3.0-or-later."),
    }),
    "images": group("Images", {
        "icon": image("Icon", help="The studio's own mark. Square, at least 256 px. SVG or PNG."),
        "favicon": image("Browser tab icon", help="Defaults to the icon."),
        "wordmark": image("Wordmark", help="Replaces the app name in the header and footer."),
        "wordmark_dark": image("Wordmark in dark mode", help="Optional."),
        "social": image("Social preview", help="1200 x 630, shown when a link to the site is shared."),
    }),
    "seo": group("Search and sharing", {
        "title": text("Page title", "{app_name}: {app_tagline}", max=160),
        "description": textarea("Description", "{app_tagline}", max=300),
    }),
    "nav": group("Header", {
        "links": items("Links", link_item(), [], max=8, item_label="link", title_field="label"),
        "icon_links": items("Icon links", group("Icon link", {
            "icon": icon(),
            "label": text("Label", max=60, help="Read aloud by screen readers."),
            "url": url("Link"),
        }), [], max=6, item_label="icon link", title_field="label"),
        "projects": projects_menu("Projects menu", "Projects", True, "beside"),
        "show_icon": boolean("Show the icon beside the name",
                             help="The icon set under Images, before the name or the wordmark."),
        "icon_size": integer("Icon size (px)", 40, 16, 72,
                             help="The same on every screen; it shrinks with the name as the header trims on "
                                  "scrolling."),
        "icon_gap": integer("Space between the icon and the name (px)", 12, 0, 40,
                            help="An icon with empty space around it, inside its picture, needs less."),
        "width": select("Width", WIDTH_CHOICES, "page",
                        help="How far apart the name and the menu sit. Edge to edge keeps a small margin at the "
                             "sides of the screen."),
        "cta_label": text("Button label", "", max=60, help="Leave empty to hide it."),
        "cta_url": url("Button link"),
    }),
    "footer": group("Footer", {
        "wordmark": image("Wordmark", help="Optional, the footer's own: shown here even when the header keeps "
                                           "the name as text. Empty uses the site's wordmark, if any."),
        "wordmark_dark": image("Wordmark in dark mode", help="Optional."),
        "tagline": text("Tagline", "{app_tagline}", max=200),
        "links": items("Links", link_item(), [], max=12, item_label="link", title_field="label"),
        "show_admin_link": boolean("Link to the admin sign-in", False),
        "made_by": group("Made by", {
            "label": text("Label", "Built by", max=40),
            "name": text("Name", "", max=80, help="Leave the name and logos empty to hide the line."),
            "url": url("Link"),
            "logo": image("Logo"),
            "logo_dark": image("Logo in dark mode"),
        }),
        "buttons": buttons("Buttons", [], max=6),
        "projects": projects_menu("Projects menu", "More projects", True, "stacked"),
        "legal": text("Small print", "© {year} {app_name}", max=300,
                       help="**Bold** and [links](https://…) work."),
    }),
    "project_page": PROJECT_PAGE,
    "blog_page": BLOG_PAGE,
    "cookies": COOKIE_NOTICE,
    "not_found": group("Page not found", {
        "title": text("Title", "Page not found", max=120),
        "message": markdown("Message", "We couldn't find that page. It may have been moved or never existed.", max=600),
        "button": text("Button label", "Back to home", max=60),
    }),
    "sections": items("Sections", group("Section", {}), max=60, item_label="section"),
    "pages": items("Pages", group("Page", {
        "slug": text("Address", max=48, help="The page lives at /<address>, such as /privacy."),
        "title": text("Title", max=160),
        "kind": select("Shows", PAGE_KINDS, "text"),
        "body": markdown("Text", max=100000,
                         help="Markdown: **bold**, *italic*, [links](https://…), lists, `code`. {: .note} on the line "
                              "after a paragraph sets it in small print; {#name} after a heading makes it #name."),
        "published": boolean("Published", True),
        "in_footer": boolean("Linked in the footer", True),
        "in_nav": boolean("Linked in the header", False),
    }), max=40, item_label="page", title_field="title"),
    "theme": THEME,
})


# ———————————————————————————— Placeholder content ————————————————————————————

def _section(sid: str, stype: str, enabled: bool = True, **values) -> dict:
    out = {"id": sid, "type": stype, "enabled": enabled}
    fields = SECTION_TYPES[stype].fields
    for name, f in fields.items():
        out[name] = copy.deepcopy(values[name]) if name in values else f.default_value()
    unknown = set(values) - set(fields)
    assert not unknown, f"{stype}: {unknown}"
    return out


def default_document() -> dict:
    """A new install's site: a hero that introduces the studio, the projects
    on big surfaces, the rest of them in a grid, and a closing word."""
    doc = DOCUMENT.default_value()
    doc["sections"] = [
        _section("top", "hero",
                 title="We make *apps* people enjoy using",
                 subtitle="Every project we build, in one place. Each one keeps itself up to date from its "
                          "repository and its own site.",
                 buttons=[{"label": "See the projects", "url": "#projects", "icon": "", "style": "primary"},
                          {"label": "GitHub", "url": "{source_url}", "icon": "github", "style": "ghost"}],
                 show_icon=False, orbit=True, background="glow"),
        _section("projects", "showcase", eyebrow="Projects", title="What we're building",
                 lead="Each project has a page of its own here, and its own site."),
        _section("everything", "projects", which="others"),
        _section("features", "features", eyebrow="How we work", title="What every project shares",
                 columns="3",
                 cards=[dict(card, link_label="", link_url="") for card in [
                     {"icon": "code", "color": "purple", "title": "Open source",
                      "body": "Say how the projects are licensed and where their code lives."},
                     {"icon": "shield", "color": "green", "title": "Private by design",
                      "body": "Say what the apps do, and don't do, with their users' data."},
                     {"icon": "refresh", "color": "blue", "title": "Always up to date",
                      "body": "Say how updates reach the people who use them."},
                 ]]),
        _section("blog", "blog", enabled=False),
        _section("about", "text", enabled=False, title="About {app_name}",
                 body="Say who you are and what you build."),
        _section("contact", "cta", enabled=False, title="Get in touch",
                 buttons=[{"label": "Email", "url": "mailto:hello@example.org", "icon": "", "style": "primary"}]),
    ]
    doc["pages"] = [
        {"slug": "privacy", "title": "Privacy Policy", "kind": "text", "published": False, "in_footer": True, "in_nav": False,
         "body": "Say what this site collects, and what it doesn't."},
    ]
    return doc


def new_section(stype: str, existing_ids: set[str]) -> dict:
    """An empty section of a type, with an id not yet used on the page."""
    base = stype if stype != "cta" else "call-to-action"
    sid, n = base, 2
    while sid in existing_ids:
        sid, n = f"{base}-{n}", n + 1
    return _section(sid, stype)


# ———————————————————————————— Validation ————————————————————————————

URL_RE = re.compile(r"^(https?://[^\s<>\"]+|mailto:[^\s<>\"]+|/[^\s<>\"]*|#[A-Za-z0-9_-]*|\{[a-z_]+\}[^\s<>\"]*)$")


def _check(value, f: F, path: str, errors: list, media_ok) -> Any:
    def err(message):
        errors.append({"path": path, "message": message})
        return f.default_value()

    if f.type == "group":
        if not isinstance(value, dict):
            return err("expected an object")
        out = {}
        for name, sub in f.fields.items():
            out[name] = _check(value[name], sub, f"{path}.{name}", errors, media_ok) if name in value else sub.default_value()
        for extra in set(value) - set(f.fields):
            errors.append({"path": f"{path}.{extra}", "message": "not a field here"})
        return out
    if f.type == "list":
        if not isinstance(value, list):
            return err("expected a list")
        if f.max is not None and len(value) > f.max:
            return err(f"at most {f.max} {f.item_label}s")
        return [_check(v, f.item, f"{path}[{i}]", errors, media_ok) for i, v in enumerate(value)]
    if f.type == "bool":
        if not isinstance(value, bool):
            return err("expected true or false")
        return value
    if f.type == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            if isinstance(value, str) and value.strip().lstrip("-").isdigit():
                value = int(value)
            else:
                return err("expected a whole number")
        if not f.min <= value <= f.max:
            return err(f"must be between {f.min} and {f.max}")
        return value
    if not isinstance(value, str):
        return err("expected text")
    value = value.replace("\r\n", "\n")
    if f.type in ("text", "url", "image", "color", "icon", "select", "font"):
        value = value.strip()
    if f.max is not None and len(value) > f.max:
        return err(f"at most {f.max} characters")
    if f.type == "text" and "\n" in value:
        return err("one line only")
    if f.type == "text" and f.regex and value and not re.fullmatch(f.regex, value):
        return err(f.regex_help or "not in the expected form")
    if f.type == "color" and not HEX_RE.match(value):
        return err("a color like #1a2b3c")
    if f.type == "select" and value not in [c[0] for c in f.choices]:
        return err("one of: " + ", ".join(c[0] for c in f.choices))
    if f.type == "url" and value and not URL_RE.match(value):
        return err("a link starting with https://, mailto:, / or #")
    if f.type in ("image", "icon", "font") and value:
        if f.type == "icon" and value in ICONS:
            return value
        if f.type == "font" and value in [c[0] for c in f.choices]:
            return value
        if value.startswith("/media/"):
            if not media_ok(value, f.type):
                return err("no uploaded file has this address")
            return value
        if f.type == "image" and URL_RE.match(value) and value.startswith(("https://", "http://", "/static/")):
            return value
        what = {"icon": "an icon name or an uploaded image", "font": "a built-in font or an uploaded font",
                "image": "an uploaded image (/media/…) or an https:// address"}[f.type]
        return err(f"expected {what}")
    return value


def _check_section(value, path: str, errors: list, media_ok) -> dict | None:
    if not isinstance(value, dict):
        errors.append({"path": path, "message": "expected an object"})
        return None
    stype = value.get("type")
    if stype not in SECTION_TYPES:
        errors.append({"path": f"{path}.type", "message": "one of: " + ", ".join(SECTION_TYPES)})
        return None
    sid = value.get("id")
    if not isinstance(sid, str) or not SLUG_RE.match(sid):
        errors.append({"path": f"{path}.id", "message": "lower-case letters, digits and dashes"})
        return None
    enabled = value.get("enabled", True)
    if not isinstance(enabled, bool):
        errors.append({"path": f"{path}.enabled", "message": "expected true or false"})
        enabled = True
    fields = SECTION_TYPES[stype].fields
    out = {"id": sid, "type": stype, "enabled": enabled}
    for name, f in fields.items():
        out[name] = _check(value[name], f, f"{path}.{name}", errors, media_ok) if name in value else f.default_value()
    for extra in set(value) - set(fields) - {"id", "type", "enabled"}:
        errors.append({"path": f"{path}.{extra}", "message": f"not a field of a {stype} section"})
    return out


def validate(doc: Any, media_ok=lambda url, kind: True) -> dict:
    """A cleaned copy of ``doc``, or ``Invalid`` listing every problem.

    Missing fields take their defaults, so a client may send only what it
    knows about. ``media_ok(url, kind)`` says whether an uploaded file exists.
    """
    errors: list[dict] = []
    if not isinstance(doc, dict):
        raise Invalid([{"path": "$", "message": "expected an object"}])
    body = {k: v for k, v in doc.items() if k not in ("sections", "pages")}
    out = _check(body, DOCUMENT, "$", errors, media_ok)
    out.pop("sections", None)
    out.pop("pages", None)
    # The two lists the generic walk can't describe: sections differ by type,
    # and both need ids that are unique.
    sections = doc.get("sections", default_document()["sections"])
    if not isinstance(sections, list):
        errors.append({"path": "$.sections", "message": "expected a list"})
        sections = []
    if len(sections) > DOCUMENT.fields["sections"].max:
        errors.append({"path": "$.sections", "message": "too many sections"})
        sections = []
    out["sections"], seen = [], set()
    for i, s in enumerate(sections):
        clean = _check_section(s, f"$.sections[{i}]", errors, media_ok)
        if clean is None:
            continue
        if clean["id"] in seen:
            errors.append({"path": f"$.sections[{i}].id", "message": f"\"{clean['id']}\" is used twice"})
        seen.add(clean["id"])
        out["sections"].append(clean)
    pages = _check(doc.get("pages", default_document()["pages"]), DOCUMENT.fields["pages"], "$.pages", errors, media_ok)
    slugs = set()
    for i, page in enumerate(pages):
        slug = page["slug"]
        if not SLUG_RE.match(slug):
            errors.append({"path": f"$.pages[{i}].slug", "message": "lower-case letters, digits and dashes"})
        elif slug in RESERVED_SLUGS:
            errors.append({"path": f"$.pages[{i}].slug", "message": f"/{slug} is used by the Hub itself"})
        elif slug in slugs:
            errors.append({"path": f"$.pages[{i}].slug", "message": f"/{slug} is used twice"})
        slugs.add(slug)
    out["pages"] = pages
    if errors:
        raise Invalid(errors)
    return out


# ———————————————————————————— For the editor and the API ————————————————————————————

def schema_json() -> dict:
    """The whole declaration as JSON: what the editor builds its forms from,
    and what an API client reads to learn the document's shape."""
    from .icons import ICONS as _icons
    return {
        "document": DOCUMENT.to_json(),
        "section_common": {k: f.to_json() for k, f in SECTION_COMMON.items()},
        "section_types": {
            k: {"label": t.label, "description": t.description,
                "fields": {n: f.to_json() for n, f in t.fields.items()}}
            for k, t in SECTION_TYPES.items()
        },
        "icons": {k: {"label": v["label"], "kind": v["kind"], "svg": v["svg"]} for k, v in _icons.items()},
        "placeholders": PLACEHOLDER_HELP,
        "reserved_slugs": sorted(RESERVED_SLUGS),
    }


PLACEHOLDER_HELP = {
    "{app_name}": "The Hub's name",
    "{app_tagline}": "The tagline",
    "{project_count}": "How many projects are shown",
    "{site_url}": "This site's address",
    "{site_host}": "This site's host name",
    "{source_url}": "The source code link",
    "{issues_url}": "The contact or issues link",
    "{project_name}": "On a project page: the project's name",
    "{year}": "The current year",
}
