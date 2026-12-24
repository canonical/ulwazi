# Theme feature and regression tests

`tests/test_features.py` checks Ulwazi's page-processing results and a short
browser journey. The fixtures include **both** the MyST and RST syntax cheat
sheets, the code-heading page, and the two admonition example pages.

## Fast: generated markup

One grouped fast case, `test_features_fast`, checks document heading classes
and inline code, plain-text global navigation titles, Vanilla body-list and
local-TOC markup,
the configured TOC depth, that a page without subheadings keeps the feedback
bar but has no "On this page" header, TOC list or Back to top link,
notification type mappings, and the configured Get help panel below the
Global ToC. It also checks that
named admonition targets survive, each converted tab set has reciprocal
button/panel references and one initially selected panel, and a highlighted
code block and copy script are wired in. The same case also checks the
inline-code example and the first rendered header and data row of each grid,
list, and CSV table in both cheat sheets, the "Block content in cells"
fixtures, the compiled-CSS rule for a cell's last paragraph, the "Blockquotes"
fixtures (an attributed quote, two paragraphs, and quotes ending with a list
or a code block) with the compiled-CSS rules for a quote's last paragraph and
last block, the "Paragraphs in list items" fixtures (bulleted, numbered and
nested items with several paragraphs, and a note and a quote inside an item)
with the compiled-CSS rules that space their paragraphs, items, and a list or
quote nested after an item's text, and that each version directive
(`versionadded`, `versionchanged`, `deprecated`, `versionremoved`) keeps its
label there and has a coloured bar rule in the compiled CSS.

Six additional fast cases, `test_banner_project_link`, build a tiny temporary
site with both `html` and `dirhtml`. They verify that the banner's project-name
link points to the configured product website, or to a custom `root_doc` when
`product_page` is unset or empty. Each case checks the link text and destination
on the root, a nested page, `genindex`, and the bundled 404 page. Resolving links
under a hosting subpath checks that the fallback remains site-relative.

One fast case, `test_module_index_collapse`, builds a tiny site with two
top-level Python modules and one submodule, so Sphinx collapses the module
index groups. It checks that the module index has a group toggler and sets
`DOCUMENTATION_OPTIONS.COLLAPSE_INDEX` after `documentation_options.js` loads.

Two fast cases, `test_search_breadcrumb_map`, build another tiny site with both
`html` and `dirhtml` and compare the search page's whole breadcrumb map with the expected one. Pages
under every caption group of the root toctree get their toctree parents, a
section that holds a toctree is not a parent, and a page outside the toctree
gets one parent per folder: linked to the folder's index page when there is
one, plain text otherwise. Every page URL in the map must be a built page.

This verifies Ulwazi's conversions and navigation template, not Sphinx's parsing
and highlighting algorithms or the details of `sphinx-design` and other extensions.

## Slow: user interactions

One grouped `slow` Playwright case, `test_features_slow`, opens the **fresh**
site through a local HTTP server. In a new browser context it checks that the
cookie-consent notification appears on first visit, closes after **Accept
all** and saves the consent cookie, stays closed on another page in the same
browser context, and reopens from the footer's **Manage your tracker
settings** link. It then expands and collapses the global navigation and, at
768px, opens the side-navigation drawer. The drawer check covers initial focus,
keyboard focus wrapping through the Get help links, closing with **Escape** or
the close button, returning focus to the opener, reduced motion, and resetting
after a desktop resize. The journey also selects tabs by click and arrow key,
checks that dark mode persists between
pages, clicks a code-block copy button and verifies the clipboard text, and
submits a search and follows a result with the correct breadcrumb. The site is
served below a path, as on Read the Docs, and every breadcrumb link on that
result must stay under it and return HTTP 200. Another search finds
{doc}`../search-breadcrumbs`, a page outside every toctree in a folder without
an index page, and checks that its breadcrumb shows that folder as plain text
rather than a link.
Chromium is installed on demand; the case needs browser dependencies, so it
is not run by the fast PR workflow.

The consent dialog is provided by the external Canonical cookie bundle; the
sample docs configure that bundle and Ulwazi renders the footer link. This
check covers their integration, not the bundle's full preference-management
workflow. It requires the bundle to load in the browser and may fail during a
remote outage; the separate {doc}`slow asset availability check
<assets-structure>` reports CDN failures as advisory warnings instead.

Search and browser checks assert the theme's wiring, not Sphinx ranking,
cross-tab-set synchronization, pixel colours or cross-browser layout. The
separate SEO, styling, PDF, structured-TOC and extension-compatibility suites
retain their own scopes.

## Running and reporting

`make test` runs the fast cases; `make test-slow` runs the slow case along with
the other slow tests. To select only these cases without Make's older
`docs/_build` prerequisite, run
`uv run --group docs pytest -m 'not slow' tests/test_features.py` or
`uv run --group docs pytest -m slow tests/test_features.py`.

This module contributes **ten fast results and one slow result**. By default,
the terminal shows a single category line with separate tier statuses shared with
other feature tests. Run with
`-vv` to see the individual passing cases:

```text
PASSED tests/test_features.py::test_features_fast
PASSED tests/test_features.py::test_features_slow
```

On failure, the test name identifies the category and tier; the assertion
heading and page or browser-journey labels identify the failed checks. For
example, the fast case can report:

```text
Features [fast] checks failed:
- [content/test7_admonitionsMD] admonitions: note-reference target/link lost
- [content/myst-cheat-sheet] local TOC: missing Back to top link
```

The project-wide pytest `-rfE` setting reports failures and errors only;
these tests do not change output from other suites. A shared Sphinx build
failure instead appears as a fixture setup error with captured build warnings,
not as a failed feature check.