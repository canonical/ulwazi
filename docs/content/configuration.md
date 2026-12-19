# Configuration reference

Ulwazi works with a minimal `conf.py`:

```python
extensions = ["ulwazi"]
html_theme = "ulwazi"
```

Everything else on this page is optional. If you don't set a value, Ulwazi
either falls back to a hard-coded default (so your build still works), or
simply doesn't render the feature that value controls. This page lists
every Ulwazi-specific setting so you know what's available and what
happens if you skip it.

```{note}
For a baseline example with explanatory comments, see
[`docs/default-conf.py`](https://github.com/canonical/ulwazi/blob/main/docs/default-conf.py)
in the repository -- this is the easiest way to start using Ulwazi. It enables
optional Sphinx extensions; install their packages in your documentation
environment too.
```

## Fonts

Ulwazi loads the Ubuntu and Ubuntu Mono variable fonts from
`assets.ubuntu.com`. Besides the Latin subset, it loads the Ubuntu
Cyrillic, Greek and Latin Extended subsets; browsers download each
subset only for pages that use its characters.

If the CDN is unavailable or blocked, visitors see locally installed
Ubuntu fonts where available, then other system fonts. Projects don't
need a custom stylesheet to select the Ubuntu fonts.

## Top-level configuration values

These are set directly in `conf.py`.

```{list-table}
:header-rows: 1

*
    - Setting
    - Default if unset
    - Purpose
*
    - `localtoc_max_depth`
    - `3`
    - Limits the local table of contents to H2–H4 on a page with an H1 title. Set to `-1` or `None` to show every heading level.
*
    - `slug`
    - `""`
    - Path segment for the project's hosted documentation, used to prefix links on the bundled 404 page. For example, use `"ulwazi"` for `documentation.ubuntu.com/ulwazi/`.
*
    - `notfound_enabled`
    - `True`
    - Set to `False` to opt out of Ulwazi's automatic `sphinx-notfound-page` activation and 404 defaults. If `notfound.extension` is also explicitly listed, it remains active.
*
    - `ulwazi_structured_toc_styling`
    - `True`
    - Set to `False` to opt out of Ulwazi's temporary styling for [sphinx-structured-toc](https://github.com/canonical/sphinx-structured-toc)'s `domain`/`slice` blocks (see below). Only applies when that extension is loaded.
*
    - `ulwazi_structured_toc_separator_color_light`
    - `""`
    - Overrides the light-theme vertical separator colour drawn between slice items (default: Ubuntu orange). Accepts any valid CSS colour (hex, named, `rgb()`, etc.).
*
    - `ulwazi_structured_toc_separator_color_dark`
    - `""`
    - Same as above, for the dark theme (default: white).
*
    - `ulwazi_warn_removed_classes`
    - `True`
    - Ulwazi ships a pruned Vanilla Framework stylesheet (see below) and warns at build time when a page's content uses a Vanilla Framework class whose styles were pruned away. Set to `False` to silence the warning.
*
    - `highlight_language`
    - `"none"`
    - Sphinx's fallback language for code blocks without an explicit language. Ulwazi defaults it to `"none"` (plain, unhighlighted code) when unset in `conf.py` or on the command line.
```

Ulwazi also supplies a `404.html` template and chooses the 404 URL prefix from
the Read the Docs canonical URL when available. Explicit `notfound_template`
and `notfound_urls_prefix` settings take precedence. List `"ulwazi"` before
`"sphinx_modern_pdf_style"` in `extensions` to enable Canonical PDF branding;
Ulwazi stages the logo in the LaTeX output directory. With
`fail_on_warning = true`, a wrong order fails the build (see
{doc}`troubleshooting`).

For problems commonly hit when migrating from the previous Furo-based
Canonical Sphinx Stack, see {doc}`troubleshooting`.

(sidebar-navigation-depth)=
### Sidebar navigation depth

By default, the sidebar shows the full page hierarchy, with an expand control
for every page that has sub-pages, whatever `:maxdepth:` the toctree
directives set. This matches Furo, the theme used by `canonical-sphinx`.

Sphinx uses a toctree directive's `:maxdepth:` for two things: the list the
directive renders in page content, and the depth of the sidebar tree. Ulwazi
keeps the first and, by default, no longer applies the second.

To change the sidebar depth, set the `globaltoc_maxdepth` theme option in
`html_theme_options`. It follows Sphinx's own `maxdepth` convention:

- `-1` (default): show every level.
- `0`: use each root toctree's own `:maxdepth:`. This is native Sphinx
  behaviour.
- `1` or more: show that many levels, counting the root toctree's entries as
  level 1, whatever the directives' `:maxdepth:` says.

```python
html_theme_options = {
    # Show two levels in the sidebar
    "globaltoc_maxdepth": 2,
}
```

The value can be a number or a string, so the command-line form
`-D html_theme_options.globaltoc_maxdepth=2` also works. An empty string
means `0`, as in Sphinx's `basic` theme. Any other value, such as text or a
number below `-1`, is ignored with a build warning and the sidebar shows every
level.

Only toctrees in the root document (`root_doc`, usually `index`) affect the
sidebar. Sphinx inlines nested toctrees into the sidebar tree and ignores
their `:maxdepth:`. A toctree without `:maxdepth:` counts as `:maxdepth: -1`,
so with `0` it is shown in full.

```{note}
Earlier Ulwazi releases pruned the sidebar to the root toctree's
`:maxdepth:`. To keep that behaviour, set `"globaltoc_maxdepth": 0`.
```

### Default HTML title

When `html_title` is unset, Sphinx's own default is
`"{project} {release} documentation"` with `release` defaulting to an empty
string -- which duplicates the word for projects named like
`project = "Project documentation"` (rendering "Project documentation
 documentation"). Ulwazi instead computes the default from `project` (plus
`release` when set) and appends the `" documentation"` suffix only when the
project name does not already end with it:

```python
# project = "Project documentation", release unset
html_title == "Project documentation"  # not "Project documentation  documentation"
```

Explicit `html_title` settings always win, including Sphinx's `-D`
command-line option (the value is a plain string, so `-D html_title=...`
works here, unlike the set-typed MyST setting above).

### Structured-TOC styling (temporary)

[sphinx-structured-toc](https://github.com/canonical/sphinx-structured-toc)'s
`domain`/`slice` blocks ship with only minimal CSS -- no bulleted-list
removal, indentation, or themed separator colour; see the extension's own
[CSS reference](https://github.com/canonical/sphinx-structured-toc/blob/main/docs/reference.rst).
Until the extension grows equivalent styling of its own, Ulwazi fills that
gap: it removes the bullets and indent from the slice list, draws the
vertical separators between slice items in the brand colour, and keeps
visited links looking the same as unvisited ones, inside these blocks only.
Nothing outside a `domain`/`slice` block is affected.

This styling is on by default and loads only when
`sphinx_structured_toc` is in `extensions`. Set
`ulwazi_structured_toc_styling = False` in `conf.py` to opt out and keep the
extension's own unstyled rendering instead. An invalid value for either
separator-colour option is ignored (with a build warning) and the default
takes over.

```{note}
If Ulwazi is selected only through `html_theme` (without `"ulwazi"` in
`extensions`), these three values can't be set with Sphinx's `-D`
command-line option -- use `conf.py` instead. The same restriction already
applies to `notfound_enabled`; see above.
```

(pruned-vanilla-stylesheet)=
### Pruned Vanilla Framework stylesheet

Ulwazi ships a size-optimized Vanilla Framework stylesheet
(`vanilla-main.css`), pruned to the classes used by the theme itself.
Other Vanilla Framework classes used in raw HTML, such as `p-card`, may
therefore render without their expected styles.

`ulwazi_warn_removed_classes` is a boolean setting in `conf.py`, with a
default of `True`. When enabled, it produces a Sphinx warning for each
HTML page using a class whose styles were removed, plus a build-end
Pass/Fail summary. The warnings fail builds that use `--fail-on-warning`;
the summary is informational and does not fail a build by itself.

The following configuration disables both the warnings and the summary,
for example during a content migration:

```python
ulwazi_warn_removed_classes = False
```

Disabling the check does not restore the missing styles. Such classes
need custom CSS supplied through Sphinx's `html_css_files` setting, or a
theme change by the Ulwazi maintainers to retain them in the pruner's
`KEEP` list.

Conversely, restoring the styles does not silence the check: it compares
page classes with the theme's list of removed classes and does not read
project CSS. After restoring styles through `html_css_files`, disable the
check with the setting above.

The {ref}`removed-classes-build-check` section of the asset and structural
tests documentation explains the scan, its manifest, and the possible
build-output messages.

### MyST syntax defaults

Ulwazi does **not** install or activate
[MyST Markdown](https://myst-parser.readthedocs.io/) for you: add
`"myst_parser"` to `extensions` yourself if you want Markdown sources. But
when MyST *is* registered alongside `"ulwazi"`, Ulwazi restores the syntax
defaults that projects previously got from `canonical-sphinx`:

```python
myst_enable_extensions = {"substitution", "deflist", "linkify"}
```

This applies only when `myst_enable_extensions` is **unset** in `conf.py`
and on the command line. Explicit settings always replace the defaults --
including an explicitly empty collection, which disables all optional syntax:

```python
myst_enable_extensions = []  # no optional syntax at all
```

A custom collection is used as-is; the defaults are *not* merged in, so
selecting one extension does not silently enable the others:

```python
myst_enable_extensions = ["colon_fence"]  # only colon_fence
```

`{{ key }}` [substitutions](https://myst-parser.readthedocs.io/en/latest/syntax/optional.html#substitutions)
still need their values defined in `myst_substitutions` -- Ulwazi only
enables the syntax.

The `linkify` extension needs the `linkify-it-py` package, which
`myst-parser` ships only through its optional `linkify` extra. Ulwazi
depends on `linkify-it-py` directly, so a normal Ulwazi installation
supplies it -- you do not need to install the extra or add anything to your
requirements.

```{note}
These MyST defaults require `"ulwazi"` in `extensions`. If Ulwazi is
selected only through `html_theme`, its configuration hook never runs and
MyST keeps its own empty default.
```

```{note}
Sphinx itself cannot convert a string `-D myst_enable_extensions=...`
command-line override for this set-typed setting: it warns
(`cannot override config setting ... with unsupported type, ignoring`) and
keeps the `conf.py` value -- with or without Ulwazi. Use the `conf.py`
setting, or a typed override via Sphinx's Python API
(`confoverrides={"myst_enable_extensions": [...]}`), which Ulwazi honours.
```

## HTML context

Sphinx makes values in the `html_context` dictionary available to HTML
templates. Define this dictionary in `conf.py`; unlike top-level settings such
as `localtoc_max_depth`, its values are grouped under `html_context`. Ulwazi
uses them for theme elements such as navigation, feedback, and source links.

### Feedback and source links

To enable **Give feedback**, **Edit this page** and **View source**, add
these entries to `html_context` using your GitHub repository URL.

```python
html_context = {
    "github_url": "https://github.com/canonical/sphinx-stack-docs",
    "feedback": True,
}
```

Ulwazi defaults to `main` and `/docs/`. Set `repo_branch` or `repo_folder`
if your branch or folder differs.

Generated pages such as `genindex` and `404` have no source file. By default,
Ulwazi hides their edit and view icons. To display either icon, set its
corresponding `default_edit_url` or `default_view_url`.

### With defaults

Set these inside the `html_context` dictionary in `conf.py`, for example:

```python
html_context = {
    "repo_branch": "main",
    "repo_folder": "/docs/",
}
```

If you don't set them, Ulwazi uses the defaults below.

```{list-table}
:header-rows: 1

*
    - Setting
    - Default if unset
    - Purpose
*
    - `repo_branch`
    - `"main"`
    - Branch containing the doc source, used to build "edit this page" / "view source" links.
*
    - `repo_folder`
    - `"/docs/"`
    - Folder containing the doc source, used to build "edit this page" / "view source" links. Include the leading and trailing slashes when setting a custom folder.
*
    - `default_source_extension`
    - `".rst"`
    - No longer used by Ulwazi's templates. Kept for projects that override `feedback.html`.
*
    - `discourse`
    - `"https://discourse.ubuntu.com"`
    - Base URL for the Discourse link shown in the header's community-links menu (only shown if this is set to a non-empty value).
*
    - `tag_id`
    - `"GTM-N384JMX2"`
    - Google Tag Manager container ID used by the analytics snippet included on HTML pages. Set your own container ID to replace Canonical's default. Ulwazi has no setting to omit the snippet.
*
    - `footer`
    - See sub-keys below.
    - Dictionary controlling what appears in the page footer. Defaults are applied per key: a partially configured `footer` keeps its explicit values, and only the missing keys are filled in.
*
    - `footer.product`
    - `True`
    - Whether to add the product name as the footer's first entry.
*
    - `footer.license`
    - `True`
    - Whether to add the license as the footer's second entry (requires `license.name` to also be set).
*
    - `footer.entries`
    - `['<a href="#tracker-settings" class="js-revoke-cookie-manager muted-link">Manage your tracker settings</a>']`
    - List of raw HTML snippets appended to the footer. Accepts HTML tags.
```

### Without defaults

These have no fallback value. Most are simply optional, and, if unset, the
feature they control doesn't render, and nothing breaks. A few are used without
setting a value, so an incomplete setup can produce a broken link.

```{list-table}
:header-rows: 1

*
    - Setting
    - If unset
    - Purpose
*
    - `feedback`
    - Feedback/edit/view icons don't render.
    - Set to `True` (or leave unset/`False`) to show or hide the feedback button and the "edit this page" / "view source" icons.
*
    - `github_url`
    - If `feedback` is `True` but `github_url` is unset, the feedback button still renders with a broken/incomplete link (`href="/issues/new?..."` with no host).
    - Documentation repository URL, used for the feedback button and to build edit/view links. Required for `feedback` to work correctly.
*
    - `default_edit_url` / `default_view_url`
    - Generated pages (such as `genindex`) and builds without `github_url` don't show the edit/view icons.
    - "Edit this page" / "view source" URLs for pages without a source file, used as-is.
*
    - `mattermost`
    - Link doesn't render.
    - Adds a Mattermost link to the header's community-links menu.
*
    - `matrix`
    - Link doesn't render.
    - Adds a Matrix link to the header's community-links menu.
*
    - `product_page`
    - If unset or empty, the project-name link in the header points to the documentation root configured by Sphinx's `root_doc` (normally `index`).
    - Product website hostname and optional path, without `https://` (e.g. `ubuntu.com/lxd`). When set, the project-name link points to `https://` plus this value instead of the documentation root.
*
    - `add_product_menu`
    - Product menu doesn't render.
    - Set to `True` (or leave unset/`False`) to include or hide Canonical's generated product menu at the top of every page.
*
    - `license`
    - No license shown (even if `footer.license` is `True`).
    - Dict with a `name` (e.g. an SPDX identifier like `"GPL-3.0-only"`) and optional `url`, shown in the footer.
*
    - `logo_link_URL`
    - If unset, the header logo links to an empty href.
    - Destination URL for the logo in the header navigation.
*
    - `logo_img_URL`
    - If unset, the header logo `<img>` has an empty `src`.
    - Image URL for the logo in the header navigation. The theme draws an orange tag behind it.
*
    - `product_tag`
    - The header shows `logo_img_URL` inside the orange tag drawn by the theme.
    - Image of a complete product tag (PNG, SVG, etc.) that already includes the orange background. When set, the header shows this image in place of the drawn tag, and `logo_img_URL` is not used. Accepts a path relative to the source directory (e.g. `_static/tag.png` or `_static/tag.svg`, in a folder listed in `html_static_path`) or an absolute URL.
*
    - `logo_title`
    - If unset, the text label next to the header logo is empty.
    - Text label shown beside the logo in the header navigation.
*
    - `help_links`
    - "Get help" panel doesn't render.
    - Dictionary rendering a "Get help" panel below the Global ToC in the side navigation, listing external help resources; see below.
```

#### Get help links

Set `help_links` in `conf.py` to render a "Get help" panel below the Global ToC
in the side navigation, with links to resources outside your documentation
tree (a forum, an issue tracker, a chat channel):

```python
html_context = {
    "help_links": {
        "title": "Get help",
        "links": [
            {"text": "Ask on the forum", "url": "https://discourse.ubuntu.com"},
            {"text": "Report a doc issue", "url": "https://github.com/example/docs/issues/new"},
        ],
    },
}
```

The panel is **off by default**: leave `help_links` unset (or set it to `False`)
and the side navigation is unchanged. `title` must be a non-empty string and
`links` a non-empty list of `{text, url}` entries; each `url` must be an
absolute `http(s)` URL. An invalid value is ignored as a whole (with a build
warning naming the offending key) rather than rendering a partial panel.

(not-currently-supported)=
### Not currently supported

Ulwazi supplies defaults for these `html_context` values, but no Ulwazi
template reads them yet. Setting them has no visible effect on the theme;
the purposes below describe their intended or legacy use.

```{list-table}
:header-rows: 1

*
    - Setting
    - Default if unset
    - Intended purpose
*
    - `github_issues`
    - `"enabled"`
    - Toggle the GitHub issues integration.
*
    - `sequential_nav`
    - `"none"`
    - Control previous/next page navigation (documented values: `none`, `prev`, `next`, `both`). Not yet supported; see [ulwazi#196](https://github.com/canonical/ulwazi/issues/196).
*
    - `display_contributors`
    - `True`
    - Toggle a contributors list (`True`/`False`). Not yet supported; the planned footer work in [ulwazi#196](https://github.com/canonical/ulwazi/issues/196) is expected to activate it.
*
    - `path`
    - `"/docs"`
    - Reserved/legacy value.
```

## Deprecated aliases

These older setting names (from the previous, Furo-based `canonical-sphinx`
theme) are still honoured for backwards compatibility. If you set an old
name without also setting its replacement, Ulwazi copies the value across
and logs a deprecation warning at build time:

| Deprecated name       | Use instead   |
| --------------------- | ------------- |
| `github_version`      | `repo_branch` |
| `github_folder`       | `repo_folder` |
| `repo_default_branch` | `repo_branch` |

If both the old and new names are set, the new name takes precedence and no
warning is shown.
