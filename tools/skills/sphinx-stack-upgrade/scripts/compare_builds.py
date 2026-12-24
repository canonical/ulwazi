#!/usr/bin/env python3
"""Compare two Sphinx HTML builds of the same docs: before and after an update.

    compare_builds.py BEFORE AFTER [--json FILE] [--limit N]

BEFORE and AFTER are build output folders (html or dirhtml builder), such as a
copy of docs/_build made before the update and docs/_build after it. Only what
Sphinx and its extensions write is compared, so the two builds can use
different themes (the Furo-based canonical-sphinx before, Ulwazi after).

PROBLEMS (exit code 1):
- pages or redirects that are gone; labels (objects.inv) and anchors that are gone
- pages whose main content lost words, links, code blocks, tables, images,
  definition lists, admonitions, tab panels or headings
- markup shown as text (MyST or reST syntax that didn't render), docutils errors
- page-specific external links outside the main content that are gone
  (related links)
- favicon, canonical link, description, Open Graph tags or edit links gone
- stylesheets and scripts no longer loaded (other than the old theme's)
- site files gone (sitemap, llms.txt, objects.inv, Markdown pages, ...)
- pages no longer in the home page's sidebar

REVIEW (exit code 0): new pages, pages turned into redirects, the analytics
container, the old theme's files, previous/next links, sitemap and 404 page
prefixes.

Needs only Python 3.10+.
"""

from __future__ import annotations

import argparse
import json
import posixpath
import re
import sys
import zlib
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

VOID = frozenset(
    [
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    ]
)
NO_TEXT = frozenset({"script", "style", "template"})
CODE = frozenset({"pre", "code", "kbd", "samp", "script", "style", "template"})
COUNTED = ("pre", "table", "img", "dl", "admonition", "tabpanel", "heading", "link")
HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
# Ids that Sphinx, docutils and tab extensions generate and renumber freely.
VOLATILE_ID = re.compile(
    r"^(id\d+|tab-.*|panel-.*|sd-tab-.*|tabs-.*|index-\d+|footnote-.*)$"
)
# Files of the old theme (canonical-sphinx, Furo) and of extensions that
# Sphinx Stack 3.0 dropped: expected to go.
OLD_THEME_ASSETS = frozenset(
    {
        "furo.css",
        "furo-extensions.css",
        "furo.js",
        "custom.css",
        "header.css",
        "furo_colors.css",
        "github_issue_links.css",
        "github_issue_links.js",
        "header-nav.js",
        "contributors.css",
        "contributors.js",
        "tabs.css",
        "tabs.js",
        "pygments.css",
        "footer.css",
        "footer.js",
    }
)
SITE_FILES = (
    "sitemap.xml",
    "llms.txt",
    "llms-full.txt",
    "objects.inv",
    "robots.txt",
    "searchindex.js",
    "_rediraffe_redirected.json",
    "search/index.html",
    "search.html",
    "genindex/index.html",
    "genindex.html",
)
PAGE_CONTROL = re.compile(r"/(edit|blob|tree|raw|commits)/|/issues/new\b")
MARKUP = {
    "MyST substitution": re.compile(r"\{\{[^{}\n]{1,80}\}\}"),
    "MyST role": re.compile(r"\{[a-z][a-z0-9:+-]*\}`"),
    "reST role": re.compile(r"(?<![\w`]):[a-z][a-z0-9+-]*(?::[a-z0-9+-]+)?:`"),
    "fence": re.compile(r"(?m)^\s*(:::+|```+|~~~+)\s*\{?[a-z]"),
    "MyST target": re.compile(r"(?m)^\s*\([\w.-]+\)=\s*$"),
    "reST directive": re.compile(r"(?m)^\s*\.\. [a-z][\w-]*::"),
}
# Theme features outside the main content, as (name, test on an element).
NAV_CLASS = re.compile(
    r"^(next|prev|previous)(-page|-link)?$|(^|[-_])(next|prev|previous)([-_]|$)"
)
LAST_UPDATED = re.compile(r"\blast (updated|modified)\b", re.IGNORECASE)
TITLE_SEPARATOR = re.compile(r"\s+[-\u2013\u2014|:]\s+")
WORD_SLACK = 50  # a page may lose 1/50 of its words (and at least 10)
MIN_WORD_SLACK = 10
SHOWN = 8
INVENTORY_HEADER_LINES = 4


class Node:
    """An element of a parsed HTML page."""

    __slots__ = ("attrs", "children", "tag")

    def __init__(self, tag: str, attrs: dict[str, str]) -> None:
        """Create an element."""
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node | str] = []

    def classes(self) -> list[str]:
        """Return the element's classes."""
        return self.attrs.get("class", "").split()

    def iter(self) -> list[Node]:
        """Return the element and all its descendants, in document order."""
        out: list[Node] = []
        stack: list[Node] = [self]
        while stack:
            node = stack.pop()
            out.append(node)
            stack.extend(c for c in reversed(node.children) if isinstance(c, Node))
        return out


class Parser(HTMLParser):
    """Build a tree of Nodes, tolerating unclosed elements."""

    def __init__(self) -> None:
        """Create a parser."""
        super().__init__(convert_charrefs=True)
        self.root = Node("#document", {})
        self.stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Open an element."""
        node = Node(tag, {k: v or "" for k, v in attrs})
        self.stack[-1].children.append(node)
        if tag not in VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Add an empty element."""
        self.stack[-1].children.append(Node(tag, {k: v or "" for k, v in attrs}))

    def handle_endtag(self, tag: str) -> None:
        """Close an element, and any unclosed ones inside it."""
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        """Add text."""
        self.stack[-1].children.append(data)


def parse(path: Path) -> Node:
    """Parse an HTML file."""
    parser = Parser()
    parser.feed(path.read_text(encoding="utf-8", errors="replace"))
    parser.close()
    return parser.root


def page_id(rel: str) -> str:
    """Return the page name for an output path: `a/b/index.html` -> `a/b`."""
    if rel == "index.html":
        return ""
    return rel.removesuffix("/index.html").removesuffix(".html")


def resolve(page_rel: str, href: str) -> str | None:
    """Return a link target: `page:NAME`, `file:PATH`, `/site/path` or a URL."""
    href = href.strip()
    if not href or href.startswith(("#", "javascript:", "mailto:", "data:")):
        return None
    if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.IGNORECASE):
        return href.split("#", 1)[0]
    path = href.split("#", 1)[0].split("?", 1)[0]
    if not path:
        return None
    if path.startswith("/"):
        return path
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(page_rel), path))
    if joined.startswith(".."):
        return None
    if path.endswith("/") or "." not in posixpath.basename(joined):
        joined += "/index.html"
    return "page:" + page_id(joined) if joined.endswith(".html") else "file:" + joined


def text_of(node: Node, skip: frozenset[str], drop: set[int]) -> list[str]:
    """Return the text pieces of a subtree, leaving out some elements."""
    out: list[str] = []
    stack: list[Node | str] = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, str):
            out.append(item)
        elif item.tag not in skip and id(item) not in drop:
            stack.extend(reversed(item.children))
    return out


@dataclass
class Head:
    """Head tags and assets of a page."""

    title: str = ""
    favicon: str = ""
    favicon_file: str = ""
    canonical: str = ""
    description: str = ""
    og: set[str] = field(default_factory=set)
    css: set[str] = field(default_factory=set)
    js: set[str] = field(default_factory=set)
    gtm: set[str] = field(default_factory=set)


@dataclass
class Page:
    """What a page contains, as far as the comparison needs."""

    redirect: str | None = None
    counts: Counter[str] = field(default_factory=Counter)
    words: int = 0
    ids: set[str] = field(default_factory=set)
    markup: Counter[str] = field(default_factory=Counter)
    outside_links: set[str] = field(default_factory=set)
    all_links: set[str] = field(default_factory=set)
    edit_link: bool = False
    features: set[str] = field(default_factory=set)
    head: Head = field(default_factory=Head)
    sidebar: set[str] | None = None


def main_content(root: Node) -> Node:
    """Return the element that holds the page body."""
    nodes = root.iter()
    tests = (
        lambda n: n.attrs.get("role") == "main",
        lambda n: n.tag == "main",
        lambda n: n.tag == "div" and "body" in n.classes(),
    )
    for test in tests:
        for node in nodes:
            if test(node):
                return node
    return root


def sidebar_of(root: Node) -> Node | None:
    """Return the global navigation (Furo, Ulwazi, or a generic nav)."""
    for node in root.iter():
        names = node.classes()
        if "sidebar-tree" in names or any(
            c.startswith("p-side-navigation") for c in names
        ):
            return node
    for node in root.iter():
        if node.tag == "nav" and "content" in node.attrs.get("aria-label", "").lower():
            return node
    return None


def count_content(main: Node, page: Page, headerlinks: set[int]) -> None:
    """Count the structure of the main content."""
    for node in main.iter():
        names = node.classes()
        if node.tag in ("pre", "table", "img", "dl"):
            page.counts[node.tag] += 1
        if node.tag in HEADINGS:
            page.counts["heading"] += 1
        if "admonition" in names or any(
            c.startswith("p-notification--") for c in names
        ):
            page.counts["admonition"] += 1
        if node.attrs.get("role") == "tabpanel" or "sd-tab-content" in names:
            page.counts["tabpanel"] += 1
        if node.tag == "a" and node.attrs.get("href") and id(node) not in headerlinks:
            page.counts["link"] += 1
        # The main element's own id belongs to the theme (Furo: furo-main-content).
        if (
            node is not main
            and node.attrs.get("id")
            and not VOLATILE_ID.match(node.attrs["id"])
        ):
            page.ids.add(node.attrs["id"])
        if any(c in ("system-message", "problematic") for c in names):
            page.markup["docutils error"] += 1
    page.words = len(re.findall(r"\w+", " ".join(text_of(main, NO_TEXT, headerlinks))))
    for piece in text_of(main, CODE, headerlinks):
        for name, pattern in MARKUP.items():
            page.markup[name] += len(pattern.findall(piece))
    page.markup = +page.markup  # drop zero counts


def collect_features(root: Node, page: Page, inside: set[int]) -> None:
    """Record theme features outside the main content: prev/next, last updated."""
    for node in root.iter():
        if id(node) in inside or node.tag in NO_TEXT:
            continue
        if node.tag == "a" and (
            node.attrs.get("rel", "").lower() in ("next", "prev")
            or any(NAV_CLASS.search(c) for c in node.classes())
        ):
            page.features.add("previous/next links")
        if any(isinstance(c, str) and LAST_UPDATED.search(c) for c in node.children):
            page.features.add("last updated date")


def collect_links(root: Node, rel: str, page: Page, inside: set[int]) -> None:
    """Collect the page's links, inside and outside the main content."""
    for node in root.iter():
        href = node.attrs.get("href", "") if node.tag == "a" else ""
        if not href:
            continue
        if PAGE_CONTROL.search(href):
            page.edit_link = page.edit_link or "/edit/" in href
            continue
        target = resolve(rel, href)
        if target and target != f"page:{page_id(rel)}":
            page.all_links.add(target)
            if id(node) not in inside:
                page.outside_links.add(target)


def summarize(path: Path, rel: str) -> Page:
    """Read one output page."""
    root = parse(path)
    page = Page()
    for node in root.iter():
        if node.tag == "meta" and node.attrs.get("http-equiv", "").lower() == "refresh":
            url = node.attrs.get("content", "").partition("url=")[2]
            page.redirect = resolve(rel, url) or url
            return page
    main = main_content(root)
    headerlinks = {id(n) for n in main.iter() if "headerlink" in n.classes()}
    count_content(main, page, headerlinks)
    inside = {id(n) for n in main.iter()}
    collect_links(root, rel, page, inside)
    collect_features(root, page, inside)
    page.head = head_of(root, rel)
    if page_id(rel) == "":
        nav = sidebar_of(root)
        if nav is not None:
            page.sidebar = {
                target
                for n in nav.iter()
                if n.tag == "a"
                and (target := resolve(rel, n.attrs.get("href", "")))
                and target.startswith("page:")
            }
    return page


def asset_name(href: str) -> str:
    """Return a stylesheet or script name without its folder and query."""
    if re.match(r"^[a-z]+://", href):
        return href.split("?", maxsplit=1)[0]
    return posixpath.basename(href.split("?", maxsplit=1)[0])


def head_of(root: Node, rel: str) -> Head:
    """Return the head tags that the comparison checks."""
    head = Head()
    for node in root.iter():
        attrs, rels = node.attrs, node.attrs.get("rel", "").lower().split()
        if (
            node.tag == "title" and not head.title
        ):  # the first one: later ones are SVG icons
            head.title = " ".join(
                "".join(c for c in node.children if isinstance(c, str)).split()
            )
        elif node.tag == "link" and "icon" in rels:
            head.favicon = attrs.get("href", "")
        elif node.tag == "link" and "canonical" in rels:
            head.canonical = attrs.get("href", "")
        elif node.tag == "link" and "stylesheet" in rels:
            head.css.add(asset_name(attrs.get("href", "")))
        elif node.tag == "script" and attrs.get("src"):
            head.js.add(asset_name(attrs["src"]))
        elif node.tag == "meta" and attrs.get("name", "").lower() == "description":
            head.description = attrs.get("content", "")
        elif node.tag == "meta" and attrs.get("property", "").startswith("og:"):
            head.og.add(attrs["property"])
        for piece in [
            *node.attrs.values(),
            *(c for c in node.children if isinstance(c, str)),
        ]:
            head.gtm.update(re.findall(r"GTM-[A-Z0-9]+", piece))
    # A site-absolute favicon link (the 404 page) depends on the hosting prefix.
    if (
        head.favicon
        and not re.match(r"^[a-z]+:", head.favicon)
        and not head.favicon.startswith("/")
    ):
        head.favicon_file = posixpath.normpath(
            posixpath.join(posixpath.dirname(rel), head.favicon.split("?")[0])
        )
    return head


@dataclass
class Build:
    """One build output folder."""

    root: Path
    pages: dict[str, Page]
    labels: dict[tuple[str, str], str]
    sitemap: set[str]
    files: set[str]
    md_files: int
    notfound_links: list[str]

    def real(self) -> dict[str, Page]:
        """Return the pages that aren't redirects."""
        return {k: v for k, v in self.pages.items() if v.redirect is None}


def read_inventory(path: Path) -> dict[tuple[str, str], str]:
    """Return {(domain:role, name): uri} from objects.inv."""
    if not path.is_file():
        return {}
    rest = path.read_bytes()
    for _ in range(INVENTORY_HEADER_LINES):
        _, _, rest = rest.partition(b"\n")
    entries = {}
    pattern = re.compile(r"(.+?)\s+(\S+)\s+(-?\d+)\s+?(\S*)\s+(.*)")
    for line in zlib.decompress(rest).decode("utf-8", "replace").splitlines():
        match = pattern.match(line.rstrip())
        if match:
            name, kind, _, uri, _ = match.groups()
            entries[(kind, name)] = uri[:-1] + name if uri.endswith("$") else uri
    return entries


def read_build(root: Path) -> Build:
    """Read a build output folder."""
    pages = {}
    for path in sorted(root.rglob("*.html")):
        rel = path.relative_to(root).as_posix()
        if not (rel.startswith("_") and "/" in rel):
            pages[page_id(rel)] = summarize(path, rel)
    sitemap: set[str] = set()
    if (root / "sitemap.xml").is_file():
        sitemap = set(
            re.findall(r"<loc>([^<]+)</loc>", (root / "sitemap.xml").read_text())
        )
    files = {f for f in SITE_FILES if (root / f).is_file()}
    notfound = next(
        (root / p for p in ("404/index.html", "404.html") if (root / p).is_file()), None
    )
    links: list[str] = []
    if notfound is not None:
        files.add("404 page")
        links = [
            n.attrs["href"]
            for n in parse(notfound).iter()
            if n.tag == "a" and n.attrs.get("href", "").strip("#")
        ]
    md_files = sum(
        1
        for p in root.rglob("*.md")
        if not p.relative_to(root).as_posix().startswith("_")
    )
    return Build(
        root,
        pages,
        read_inventory(root / "objects.inv"),
        sitemap,
        files,
        md_files,
        links,
    )


@dataclass
class Report:
    """Findings, grouped."""

    problems: dict[str, list[str]] = field(default_factory=dict)
    review: dict[str, list[str]] = field(default_factory=dict)
    ok: list[str] = field(default_factory=list)

    def problem(self, title: str, items: list[str]) -> None:
        """Record a check's problems, or that it passed."""
        if items:
            self.problems[title] = items
        else:
            self.ok.append(title)

    def note(self, title: str, items: list[str]) -> None:
        """Record something to review."""
        if items:
            self.review[title] = items


def few(items: list[str] | set[str]) -> str:
    """Return the first items, comma-separated."""
    items = sorted(items)
    return ", ".join(items[:SHOWN]) + (
        f" ... (+{len(items) - SHOWN})" if len(items) > SHOWN else ""
    )


def name_of(page: str) -> str:
    """Return a printable page name."""
    return page or "(home)"


def compare_pages(before: Build, after: Build, report: Report) -> None:
    """Compare the page lists, redirects and labels."""
    real_b, real_a = before.real(), after.real()
    report.problem(
        "Pages gone, without a redirect",
        [name_of(k) for k in sorted(real_b) if k not in after.pages],
    )
    report.note(
        "Pages turned into redirects",
        [
            f"{k} -> {after.pages[k].redirect}"
            for k in sorted(real_b)
            if k not in real_a and k in after.pages
        ],
    )
    report.problem(
        "Redirects gone",
        [
            f"{k} (was -> {v.redirect})"
            for k, v in sorted(before.pages.items())
            if v.redirect and k not in after.pages
        ],
    )
    report.note(
        "New pages", [name_of(k) for k in sorted(real_a) if k not in before.pages]
    )
    report.problem(
        "Labels gone from objects.inv",
        [
            f"{kind} {name} (was {uri})"
            for (kind, name), uri in sorted(before.labels.items())
            if (kind, name) not in after.labels
        ],
    )


def chrome(pages: dict[str, Page]) -> set[str]:
    """Return the link targets outside the main content found on most pages."""
    counter: Counter[str] = Counter()
    for page in pages.values():
        counter.update(page.outside_links)
    return {t for t, n in counter.items() if n >= max(2, len(pages) // 3)}


def content_drops(b: Page, a: Page) -> list[str]:
    """Return what a page's main content lost."""
    drops = [
        f"{k} {b.counts[k]}->{a.counts[k]}"
        for k in COUNTED
        if a.counts[k] < b.counts[k]
    ]
    if a.words < b.words - max(MIN_WORD_SLACK, b.words // WORD_SLACK):
        drops.insert(0, f"words {b.words}->{a.words}")
    return drops


def compare_content(before: Build, after: Build, report: Report) -> None:
    """Compare each page that both builds have."""
    real_b, real_a = before.real(), after.real()
    common = sorted(set(real_b) & set(real_a))
    anchors, content, markup, related = [], [], [], []
    chrome_b = chrome(real_b)
    for name in common:
        b, a = real_b[name], real_a[name]
        if gone := b.ids - a.ids:
            anchors.append(f"{name_of(name)}: {few(gone)}")
        if drops := content_drops(b, a):
            content.append(f"{name_of(name)}: {', '.join(drops)}")
        if new := [
            f"{k} x{n - b.markup[k]}" for k, n in a.markup.items() if n > b.markup[k]
        ]:
            markup.append(f"{name_of(name)}: {', '.join(new)}")
        specific = b.outside_links - chrome_b - a.outside_links
        if external := {
            t for t in specific if not t.startswith(("page:", "/", "file:"))
        }:
            related.append(f"{name_of(name)}: {few(external)}")
    report.problem("Anchors (element ids) gone", anchors)
    report.problem("Main content shrank", content)
    report.problem("Markup shown as text, or docutils errors", markup)
    report.problem(
        "Page-specific external links outside the main content gone (related links)",
        related,
    )
    # Links in the header, footer or sidebar of most pages (a custom template's
    # links, for example) that no page has any more.
    linked_after = set().union(*(p.all_links for p in real_a.values()))
    report.problem(
        "Site-wide links gone (header, footer, sidebar)",
        sorted(t.removeprefix("page:") for t in chrome_b - linked_after),
    )
    features = []
    for feature in sorted(set().union(*(p.features for p in real_b.values()))):
        nb = sum(feature in p.features for p in real_b.values())
        na = sum(feature in p.features for p in real_a.values())
        if na < nb:
            features.append(f"{feature}: on {nb} pages before, {na} after")
    report.problem("Theme features outside the main content gone", features)
    retitled = [
        n
        for n in common
        if norm_title(real_b[n].head.title) != norm_title(real_a[n].head.title)
    ]
    if retitled:
        b, a = real_b[retitled[0]].head.title, real_a[retitled[0]].head.title
        report.note(
            "Page titles changed", [f"{len(retitled)} pages, e.g. {b!r} -> {a!r}"]
        )


def norm_title(title: str) -> str:
    """Return a title with the theme's separator normalized."""
    return TITLE_SEPARATOR.sub(" - ", title)


def lost_on(
    common: list[str], real_b: dict[str, Page], real_a: dict[str, Page], attr: str
) -> list[str]:
    """Return the pages that lost a head value."""
    pages = [
        name_of(n)
        for n in common
        if getattr(real_b[n].head, attr) and not getattr(real_a[n].head, attr)
    ]
    return [f"{len(pages)} pages, e.g. {few(pages)}"] if pages else []


def compare_head(before: Build, after: Build, report: Report) -> None:
    """Compare head tags, assets, analytics and edit links."""
    real_b, real_a = before.real(), after.real()
    common = sorted(set(real_b) & set(real_a))
    for attr, title in (
        ("favicon", "Favicon link gone"),
        ("canonical", "Canonical link gone"),
        ("description", "Description gone"),
    ):
        report.problem(title, lost_on(common, real_b, real_a, attr))
    missing = {
        p.head.favicon_file
        for p in real_a.values()
        if p.head.favicon_file and not (after.root / p.head.favicon_file).is_file()
    }
    report.problem("Favicon file missing from the build", sorted(missing))
    changed = [
        n
        for n in common
        if real_b[n].head.canonical
        and real_a[n].head.canonical
        and real_b[n].head.canonical != real_a[n].head.canonical
    ]
    if changed:
        b, a = real_b[changed[0]].head.canonical, real_a[changed[0]].head.canonical
        report.problem(
            "Canonical link changed", [f"{len(changed)} pages, e.g. {b} -> {a}"]
        )
    report.problem(
        "Open Graph tags gone",
        sorted({t for n in common for t in real_b[n].head.og - real_a[n].head.og}),
    )
    for attr, title in (("css", "Stylesheets"), ("js", "Scripts")):
        gone = set().union(
            *(getattr(p.head, attr) for p in real_b.values())
        ) - set().union(*(getattr(p.head, attr) for p in real_a.values()))
        report.problem(f"{title} no longer loaded", sorted(gone - OLD_THEME_ASSETS))
        report.note(
            f"{title} of the old theme no longer loaded",
            sorted(gone & OLD_THEME_ASSETS),
        )
    gtm_b = set().union(*(p.head.gtm for p in real_b.values()))
    gtm_a = set().union(*(p.head.gtm for p in real_a.values()))
    if gtm_b != gtm_a:
        report.note(
            "Analytics (Google Tag Manager) container changed",
            [f"{few(gtm_b) or 'none'} -> {few(gtm_a) or 'none'}"],
        )
    edit_b, edit_a = (
        sum(p.edit_link for p in real_b.values()),
        sum(p.edit_link for p in real_a.values()),
    )
    if edit_a < edit_b:
        report.problem(
            "Edit links gone", [f"pages with an edit link: {edit_b} -> {edit_a}"]
        )


def common_prefix(urls: set[str]) -> str:
    """Return the longest common prefix of URLs, up to a slash."""
    prefix = posixpath.commonprefix(sorted(urls)) if urls else ""
    return prefix[: prefix.rfind("/") + 1]


def compare_site(before: Build, after: Build, report: Report) -> None:
    """Compare site files, the sitemap, the sidebar and the 404 page."""
    lost = sorted(before.files - after.files)
    if after.md_files < before.md_files:
        lost.append(f"Markdown pages (*.md): {before.md_files} -> {after.md_files}")
    report.problem("Site files gone", lost)
    if before.sitemap:
        pb, pa = common_prefix(before.sitemap), common_prefix(after.sitemap)
        kept = {u[len(pa) :] for u in after.sitemap}
        gone = sorted(u[len(pb) :] for u in before.sitemap if u[len(pb) :] not in kept)
        report.problem(
            f"Sitemap URLs gone ({len(before.sitemap)} -> {len(after.sitemap)})", gone
        )
        if pb != pa and after.sitemap:
            report.note("Sitemap base URL changed", [f"{pb} -> {pa}"])
    home_b, home_a = before.pages.get(""), after.pages.get("")
    if home_b and home_a and home_b.sidebar is not None:
        if home_a.sidebar is None:
            report.problem(
                "Sidebar not found on the home page", ["no navigation element"]
            )
        else:
            gone = sorted(t[len("page:") :] for t in home_b.sidebar - home_a.sidebar)
            report.problem(
                f"Pages no longer in the home page's sidebar ({len(home_b.sidebar)} -> {len(home_a.sidebar)})",
                gone,
            )
    absolute_b = {x for x in before.notfound_links if x.startswith("/")}
    absolute_a = {x for x in after.notfound_links if x.startswith("/")}
    if common_prefix(absolute_b) != common_prefix(absolute_a):
        title = "404 page link prefix changed (Ulwazi applies slug only on Read the Docs: local builds use /)"
        report.note(
            title,
            [
                f"{common_prefix(absolute_b) or '(relative)'} -> {common_prefix(absolute_a) or '(relative)'}"
            ],
        )


def print_report(report: Report, before: Build, after: Build, limit: int) -> None:
    """Print the report."""
    print(
        f"Pages: {len(before.real())} before, {len(after.real())} after. Labels: {len(before.labels)} before, {len(after.labels)} after."
    )
    for title, group in (("PROBLEMS", report.problems), ("REVIEW", report.review)):
        if group:
            print(f"\n{title}")
            for name, items in group.items():
                print(f"  {name} ({len(items)}):")
                for item in items[:limit]:
                    print(f"    {item}")
                if len(items) > limit:
                    print(f"    ... and {len(items) - limit} more (see --json)")
    print("\nOK: " + "; ".join(report.ok))


def main() -> int:
    """Parse the command line, compare the builds and print the report."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--json", type=Path, help="also write the report as JSON")
    parser.add_argument(
        "--limit", type=int, default=15, help="items shown per finding (default 15)"
    )
    args = parser.parse_args()
    for path in (args.before, args.after):
        if not (path / "index.html").is_file():
            sys.exit(f"{path} has no index.html: is it a Sphinx HTML build folder?")
    before, after = read_build(args.before), read_build(args.after)
    report = Report()
    compare_pages(before, after, report)
    compare_content(before, after, report)
    compare_head(before, after, report)
    compare_site(before, after, report)
    print_report(report, before, after, args.limit)
    if args.json:
        args.json.write_text(
            json.dumps(
                {"problems": report.problems, "review": report.review, "ok": report.ok},
                indent=2,
            )
            + "\n"
        )
    return 1 if report.problems else 0


if __name__ == "__main__":
    sys.exit(main())
