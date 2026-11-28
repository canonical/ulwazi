# Tests

These are the tests currently available in Ulwazi. The
{doc}`testing strategy <../testing-strategy>` describes the broader goals;
not every check proposed there is implemented yet.

(test-inventory)=
## Test inventory

Each row is one **exact CLI group**. Entries in the second column account for
its test modules (`test_layout_smoke.py` is split between groups 3 and 6).
Counts are **selected pytest cases**: parameters count separately; many
assertions inside one grouped case do not.

```{list-table}
:widths: 26 74
:header-rows: 1

* - CLI group
  - Test module, selected cases and verified behavior
* - 1\. Build process
  - `test_preview_theme.py` (**1 fast**) — preview invalidation for theme versus content changes; changed SCSS compiles before invalidation.

    `test_pdf_generation.py` (**1 slow**) — the PDF produced by the build prerequisite exists; its contents are not checked.
* - 2\. Smoke
  - `test_smoke.py` (**1 fast**, {doc}`details <smoke>`) — home-page content, header/navigation/footer, skip link, active Home link, and no visible template delimiters.
* - 3\. Assets and structure
  - `test_assets_structure.py` (**8 fast, 1 slow**, {doc}`details <assets-structure>`) — representative built assets and theme controls; the compiled Vanilla Framework CSS is below the 200 KB Read the Docs budget, freshly pruned for the current theme sources and styles no unused Vanilla class; the pruner's removed-classes manifest is present, sorted, skipped by the vocabulary scan, consistent with the unpruned CSS and lists no class the shipped CSS still mentions; five parametrized pruner cases (plain, `:is()`, `:has()`, `:not()` in `@media`, `@layer` order) keep the manifest consistent with the kept selectors; the slow remote-asset probe reports availability **advisorially**, not as a release gate.

    `test_seo_metadata.py` (**1 fast**, {doc}`details <seo-metadata>`) — titles, descriptions, canonical URLs, favicons and Open Graph tags on three sample pages, including overrides.

    `test_layout_smoke.py` (**1 fast**) — every built page's article is inside the docs main column.
* - 4\. Features and regressions
  - `test_config_robustness.py` (**42 fast**) — four Read the Docs branch-selection cases; one grouped case for minimal, default, depth, legacy, maximum and fallback configuration; one footer-defaults case (unset, partial, and explicit `footer` values); one `repo_default_branch` alias case; three feedback issue-body suffix cases (no duplication for a project ending in "documentation" in any letter case, suffix appended otherwise); one root-page `<title>` case (no duplicated docstitle on the root page, suffix kept on subpages); ten parametrized invalid `help_links` cases plus one theme-only loading case for the Get help panel; eleven MyST compatibility-default cases: restored defaults in both extension orders, explicit empty/custom/singleton preservation, override precedence, repeated/incremental build isolation, and the parser-absent and theme-only loading limits; six default-`html_title` cases: the clean computed default (regression baseline, plain, with release, suffix tied to the project name) and explicit conf.py/CLI settings preserved; and three removed-classes cases: a page using a pruned Vanilla class (e.g. `p-card`) warns with the page name while a shipped class (`p-notification--positive`) does not, a clean build ends with the green all-clear summary line, and `ulwazi_warn_removed_classes = False` silences both the warnings and the summary.

    `test_features.py` (**7 fast, 1 slow**, {doc}`details <features>`) — grouped theme markup (TOCs, tabs, headings, admonitions including list-item code/tip adjacency, lists, tables, code, search mapping, Get help panel); six banner project-link cases (unset/empty/configured product website, HTML/directory HTML, custom root and nested/generated pages); and browser journeys (consent, navigation, drawer, tabs, copy, theme, search).

    `test_scss_propagation.py` (**1 fast, 3 slow**) — SCSS fixture markup; computed colour and list-item code-to-tip spacing in both reST and MyST, sidebar indicator spacing, and ordered-list marker size in Chromium.
* - 5\. Extension compatibility
  - `test_extension_compatibility.py` (**1 fast, 1 slow**, {doc}`details <extension-compatibility>`) — grouped Sphinx Stack extension markup/artifact checks; the slow case checks the expected PDF exists. Not every extension has an asserted rendered feature.

    `test_structured_toc.py` (**2 fast, 2 slow**, {doc}`details <structured-toc>`) — RST/MyST domain/slice markup, links and ARIA; Chromium styling and generated LaTeX content; Ulwazi's temporary structured-TOC styling options and its rendered appearance.

    `test_notfound_bundling.py` (**14 fast**) — bundled 404 activation/order, opt-outs and overrides, rendered 404 shell/asset, and sitemap exclusion across parametrized cases.
* - 6\. Responsive layout
  - `test_layout_smoke.py` (**1 slow**) — all built pages at 1440px: no viewport overflow or unclipped spill from the main column.

    `test_responsive.py` (**5 slow**, {doc}`details <responsive-layout>`) — home-page columns and top bar at 1280px; top-bar menu and side drawer at 375px and 768px.
* - 7\. Python and environments
  - `test_notfound_prefix.py` (**9 fast**) — 404 URL prefixes across local, single/versioned/translated Read the Docs URLs, mismatches and slug normalization.

    `test_sitemap_url_scheme.py` (**4 fast**) — sitemap URLs generated by `docs/conf.py` and `docs/default-conf.py` for local builds and single-version, versioned and translated Read the Docs URLs.

    `test_python_versions.py` (**5 slow**, {doc}`details <python-versions>`) — isolated installs and warning-free documentation builds on Python 3.11–3.14, plus one staged fresh-runtime install validating that a normal Ulwazi installation supplies the MyST linkify dependency and renders the restored MyST defaults.
* - 8\. Code quality
  - `test_code_quality.py` (**6 fast, 8 slow**, {doc}`details <code-quality>`) — Python version declarations, prettier pins, Jinja template and theme JavaScript syntax, test bookkeeping, and this inventory against pytest collection; one slow case per `make lint` target, skipped when its tool is missing.
* - 9\. Accessibility
  - `test_accessibility.py` (**1 fast**) — axe **colour-contrast violations only** on the MyST cheat sheet in light and dark Chromium themes.
* - Test infrastructure
  - `test_coverage_metrics.py` (**8 fast**, {doc}`details <infrastructure>`) — V8 line accounting, aggregate coverage summaries, missing-report rejection, PR baseline comparisons and workflow baseline revision isolation.

    `test_test_reporting.py` (**19 fast**, {doc}`details <infrastructure>`) — CLI category/tier assignments, parameter and outcome accounting, unmapped-case visibility, green reserved for passing results, the live time-left estimate, and feature checks matching plain names of parametrized tests.

    `test_adoption_pipeline.py` (**57 fast**) — the adoption dashboard's offline detection and processing layers (`tools/adoption`): configuration rules, privacy filtering of private projects and repositories, repository URL parsing, docs-folder location, Sphinx Stack version detection including the correction for the stale 3.0 version file, Ulwazi detection from the repository and from live-site checksums, projects whose URL redirects to another listed project (counted once as that project, merged into a part of it, or an error when the redirect ends on a missing page; chains, loops and unlisted targets never named), private projects published through the RTD-proxy (counted only after an anonymous visit to a proxy domain confirms them and their repository is public, found through redirects or the `conf.py` site URL, never named in records or logs otherwise, and a private-data folder refused inside the published data), statistics and history, scope rules, manual overrides and the refusal to publish when too many projects fail, well-formed batched GitHub queries, the request cache under concurrent writes, and the one-line progress bar (terminal and log output, completion time, failure, empty and narrow cases).

    `test_adoption_dashboard.py` (**18 fast, 4 slow**) — the adoption dashboard page: statistics before the table, the requested columns, `N/A` and version notations, out-of-scope reasons, the RTD-proxy tag and former names of a proxied project, evidence rows, accessibility markup, escaping, CSV and JSON exports; the slow cases check in Chromium that the table is visible on the first screen at 1366×768 and 1440×900, that mobile has no horizontal scroll, and the filters, sorting, expanders and colour contrast in both themes.
```

**Full selection:** 233 cases across 22 modules (201 fast, 32 slow); each case
belongs to exactly one CLI group. `test_inventory_counts_match_collection`
fails if this table or line drifts from what pytest collects. CLI grouping
is separate from the curated {doc}`feature coverage <coverage>` metric and
does not imply every feature in a module is fully tested. See
{doc}`../testing-strategy` for goals beyond these implemented checks.

## Running the tests

- `make test` runs the fast tests and builds the sample HTML first.
- `make test-slow` runs the slow tests, including browser and PDF checks;
	these need additional dependencies.
- `make test-all` runs both tiers.
- `make test-python-versions` runs the Python version checks in parallel.
- `make test-code-quality` runs the {doc}`code quality checks <code-quality>`,
	including one case per linter. `make lint` still runs the linters on their
	own and is what CI uses.
- `make test-coverage` runs fast tests plus the slow browser feature journey,
	the computed-colour check, and the structured-TOC styling check; see
	{doc}`test coverage <coverage>` for its three metrics and limitations.

(test-addition-checklist)=
## Add a test

1. Add a `test_*` function in the relevant `tests/test_*.py` file, or create a
	new file. Keep parametrized cases independent; do not merge them for output.
2. Choose its **primary reporting category** from {doc}`../testing-strategy`.
	For a new file, map its filename in `TEST_CATEGORIES` in
	`tests/conftest.py` (for example, `"test_new_feature.py": "4. Features and
	regressions"`). Use `"Test infrastructure"` for coverage/reporter tests.
	If a file's slow tests belong to a *different* category, add its filename
	to `SLOW_CATEGORY_OVERRIDES`; otherwise one file mapping covers both tiers.
3. Leave quick tests unmarked (**fast**). Add `@pytest.mark.slow` for PDF,
	browser, network, or otherwise expensive tests. `make test` selects fast;
	`make test-slow` and `make test-all` include slow tests. If a new check
	verifies a theme feature, follow {doc}`coverage` to map its exact pytest
	ID in `tests/features.yaml` (separate from the reporting category).
4. Run `make test` and, for slow tests,
	`uv run pytest -m slow tests/test_new_feature.py`. Run `make test-coverage`
	if you changed a feature mapping. Confirm the expected category and tier
	in the recap; update this page's inventory when adding a suite.

`make test` fails if a test file is missing from `TEST_CATEGORIES`, if a
`tests/features.yaml` check names no test, or if the inventory above no longer
matches the collected cases; see {doc}`code-quality`.

Mapping is optional for execution: a new, unmapped file still runs, and every
selected case appears by full pytest ID and result, including parameter IDs.

### Shared test setup

Pytest loads `tests/conftest.py` automatically. Its `built_site` fixture builds
fresh HTML in a temporary directory for the smoke, asset, and feature tests.
This avoids stale `docs/_build` output and lets coverage observe the theme's
Python hooks. The Make targets still run the regular docs build, which also
supports tests that read its output.

```{toctree}
:hidden:
:maxdepth: 1

Smoke <smoke>
Assets and structure <assets-structure>
SEO and metadata <seo-metadata>
Structured TOC <structured-toc>
Theme features <features>
Responsive layout <responsive-layout>
Python versions <python-versions>
Extension compatibility <extension-compatibility>
Code quality <code-quality>
Test infrastructure <infrastructure>
Test coverage <coverage>
```

(test-output-convention)=
## Test output convention

The default recap shows one line per selected category, with separate results
for the fast and/or slow tiers, plus a line for test infrastructure:

```text
4. Features and regressions: Fast(7/7): PASSED · Slow(4/4): PASSED
2. Smoke: Fast(1/5): FAILED (2 failed, 1 skipped, 1 not run)
```

Each tier shows its passed/selected count, then the verdict. `PASSED` requires
every selected case in that tier to pass. Failures, fixture errors, skips, and
unfinished cases show `FAILED` or `INCOMPLETE` followed by a breakdown; pytest
still prints the exact failing ID and traceback. In a colour terminal, green marks only passing results, red marks
failures, yellow marks skipped or unfinished cases, and category names are
bold, tiers cyan and punctuation dimmed. `NO_COLOR=1` or `--color=no` turns
colour off. Unmapped cases print their IDs in
the recap instead of a category total. The run also shows `Running N selected
tests...` and pytest progress dots (xdist shows worker startup).
Progress advances when a test finishes. For individual `PASSED` lines use
`uv run pytest -vv` (or `PYTEST_ADDOPTS=-vv` with Make).

(test-progress-estimate)=
### Progress and time left

In a terminal, the progress dots are followed by a live status such as
`45% (~12s left)`. Once the run ends, pytest's `[100%]` replaces it.

- **Estimate:** the sum of each remaining test's duration from the previous
  run, stored in `.pytest_cache`. Tests with no recorded time count as this
  run's average.
- **Accuracy:** close once a previous run exists. The first run, a run after
  `.pytest_cache` is deleted, and a run with `-p no:cacheprovider` estimate
  from averages only, which can be badly off. For example, the fast suite's
  first case also builds the docs.
- **Not shown:** when output is piped or redirected, which includes CI logs;
  with `-v`/`-vv`, `-n` (xdist), `--collect-only` or `TERM=dumb`. In a narrow
  terminal, only the percentage is shown.
- **Turn off:** `-p no:ulwazi-live-progress`, or
  `PYTEST_ADDOPTS="-p no:ulwazi-live-progress"` with Make.

Only selected tiers/categories appear. The linters report under category 8
Code quality (slow), one case per `make lint` target; the contrast check
reports under category 9 Accessibility (fast),
and the responsive browser cases under category 6 Responsive layout (slow).
Grouping changes *only the output*, not pytest IDs, fixtures,
parametrization, or the {ref}`Python-version tests <python-version-tests>`.
