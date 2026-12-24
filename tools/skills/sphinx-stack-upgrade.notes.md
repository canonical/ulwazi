# Notes for the AI-resources-for-docs PR (not part of the skill)

Working notes for the pull request that replaces `docs/skills/sphinx-stack-3-upgrade/`
(Raimundo Henriques, 2026-12-04..08) and supersedes the "Upgrade the Starter Pack"
prompt. Facts checked on 2026-12-23 against sphinx-stack `3.0` and `main` at
`3e0c111`, Ulwazi 1.0.0–1.0.4.

## What changed, and why

### Scope and approach

- **Any starting version, latest target.** The old skill covered only
  `canonical_sphinx` projects (1.0–2.0) and only 3.0. This one detects the
  starting version (pre-extension to 3.0) and targets the latest release plus
  the fixes on main after it. Name: `sphinx-stack-upgrade` (no version).
- **Three-way merge instead of reading diffs.** Both the official guide and the
  old skill compare the project's file with the new upstream file (two-way), so
  the agent has to guess which lines are customizations. `stack.py` finds the
  upstream release closest to each project file and runs `git merge-file` with
  it as the base: upstream-only changes apply automatically, project-only
  changes stay, and only real conflicts are left. Unchanged copies are found by
  git blob id against the whole upstream history.
- **Content stays in place.** No bootstrap: content, `.custom_wordlist.txt`,
  `redirects.txt` are never touched by the plan (bootstrapping loses
  customizations that nothing lists).
- **One pull request** by default (the old skill: three stacked PRs). The user
  can still ask for more.
- **Model-agnostic and shorter.** One `SKILL.md` (~300 lines vs. 45 KB) plus two
  standard-library Python scripts that do the mechanical and checkable parts,
  so smaller models don't have to improvise them.
- **Verification by build comparison.** `compare_builds.py` compares the site
  before and after (pages, redirects, labels, anchors, content counts per page,
  markup shown as text, head tags, assets, sidebar, sitemap, site files). It
  makes "everything still works" checkable, including theme-independent losses
  that build fine.

### Facts the old resources got wrong or missed

- **The 3.0 version file says `2.0`** (fixed on main by #658). The old prompt's
  final check "`update_sp.py` reports no pending updates" can never pass on
  3.0. `stack.py` corrects the version and sets `_dev/version` to the target.
  Same for 1.4.0, which ships a file that says `1.3.1`.
- **`rst2html` in 3.0's `requirements.txt` doesn't exist on PyPI** (fixed on main
  by #655). Confirms Raimundo's note; the target "3.0 + later fixes" avoids it.
- **Ulwazi 1.0.3+ needs Python 3.11.5+.** The 3.0 `automatic-doc-checks.yml`
  pins Python 3.10, so CI silently installs Ulwazi 1.0.2 while Read the Docs
  (3.11; 3.13 on main) installs 1.0.4: CI tests a different theme release than
  the one published. `stack.py check` reports the versions.
- **`repo_default_branch` (2.0 default `conf.py` key) makes Ulwazi 1.0.3+ warn**
  ("deprecated, use repo_branch"), which fails `fail_on_warning` builds. Ulwazi
  1.0.2 silently ignores it. Neither old resource mentions it.
- **Sidebar depth:** the old skill's `:maxdepth:` workaround is obsolete since
  Ulwazi 1.0.4 (PR #221, `globaltoc_maxdepth`, unlimited by default).
- **canonical-sphinx did things `conf.py` doesn't show:** loaded `myst_parser`,
  added `substitution`/`deflist`/`linkify` to _any_ `myst_enable_extensions`
  (Ulwazi only fills an _unset_ one), set `html_favicon` and added its static
  folder, loaded `notfound.extension`, set LaTeX options. The skill has a table
  of these.
- **Related links are lost:** canonical-sphinx rendered `relatedlinks` and
  `discourse` page metadata in the right sidebar; Ulwazi doesn't render them.
- **Analytics:** canonical-sphinx's default container was `GTM-KNX3CJC`;
  Ulwazi's is `GTM-N384JMX2`.
- **Upstream docs errors** (to report separately): the Ulwazi how-to's PDF step
  puts `sphinx_modern_pdf_style` before `ulwazi` (the build warns); the update
  index page classifies every 3.0 project (no `canonical_sphinx`) as "legacy".
- **Tags off main:** `pre-extension` and `1.3.0` aren't ancestors of main;
  the merge base is chosen by version, not ancestry.
- **A clean merge can silently break `slug`.** 3.0 moved `slug = ""` from a
  comment block to the end of `conf.py`; a project that set `slug` earlier in
  the file gets both, and the empty one wins. On kafka-operator this would have
  turned the 404 page prefix on Read the Docs from `/data/kafka/docs/4/` into
  `/4/` (checked by running Ulwazi's prefix code with the RTD environment).
  `stack.py check` reports names assigned twice.
- **Ulwazi drops Furo features without a warning:** previous/next buttons,
  "Last updated on", `relatedlinks` page metadata. `compare_builds.py` reports
  each, with page counts.
- **Dark mode keyed on Furo's `data-theme` stops working** in vendored assets
  (kafka-operator's Mermaid brand theme): Ulwazi sets `is-dark` on `html` and
  `body`. Seen in the browser: light diagram nodes on the dark page.
- **Ulwazi bug found (to report):** the search page `<title>` is empty
  ("— Project documentation"): `search.html` overrides `htmltitle`, but
  Ulwazi's `layout.html` uses `head_title`. Ulwazi's own docs show it too.

### Kept from the old skill (still valid)

- Ignored legacy templates, the favicon regression, Furo CSS variables, the
  cookie-banner assets, `rediraffe_dir_only`, external redirects in
  `redirects.txt` and no inline comments in it, pre-existing warnings failing
  `check-removed-urls` on every PR, renamed required checks, PyPI-check every
  requirement, stale venvs, PDF `??` checks, "don't rename labels", "change only
  what the update needs".
- From the old prompt: format-agnostic grep (MyST and reST), the `terminal
:input:` migration, the reredirects-to-rediraffe conversion, "list every
  customization before changing anything", ask before removing settings.

### Dropped

- `fetch-depth: 0` for `sphinx_last_updated_by_git` (extension removed in 3.0),
  `canonical_sphinx` 0.6 loading workarounds, mandatory `ruff`/`black`, the
  single squashed commit, Vale rule-ID workarounds and a project-specific word
  list (they age fast and are project-specific), the snap-docs specifics.
- `linkcheck_ignore` advice "don't add https://github.com": the 3.0 `conf.py`
  itself lists it; the skill follows upstream.

## Test runs

### kafka-operator (canonical/kafka-operator main f9cf27c, Sphinx Stack 2.0, Furo)

Heavily customized: own `conf.py` hooks (`setup()`), generated reference pages,
Mermaid brand kit, mdformat targets, agent directive in custom header and footer
templates, version-qualified `html_baseurl`, 11 workflows.

- `detect`: starting version 2.0 (correct), docs folder from
  `.readthedocs.yaml`; no content triggers (tabs already sphinx-design);
  `relatedlinks` on 2 pages (added to the scan after this run).
- `plan`/`apply`: 7 MERGE, 2 REPLACE, 1 ADD, 4 DELETE, 1 KEEP, 2 PORT (old
  templates), 7 PROJECT, 3 OFFER. 20 conflicts, all real decisions (12 in
  `conf.py`); `.readthedocs.yaml` and `markdown-style-checks.yml` merged
  cleanly, keeping the project's jobs and the upstream fixes.
- Templates ported: agent directive → `_templates/page.html` block override;
  "Report an issue" and "contributor's guide" → `html_context["footer"]`
  entries; the `discourse_prefix` workaround removed.
- Result: `make html` 0 warnings (Python 3.12 and 3.13, Ulwazi 1.0.4);
  spelling, woke, lint-md 0 errors before and after; linkcheck passes; PDF
  builds (195 pages, no `??`). `compare_builds.py`: no lost pages, redirects,
  labels, anchors, content or head tags; reports the lost Furo features
  (related links on 2 pages, previous/next on 57, last updated on 55) for the
  user.

Problems found in the skill and fixed (each retested):

1. Merge base candidates used ancestry: `1.3.0` and `pre-extension` were never
   considered. Now by version.
2. Files identical in 2.0 and 3.0 got merge base 3.0 (similarity tie-break to
   the newest). Now the starting version wins within 2 %; a file that upstream
   didn't change since its base is KEEP.
3. The duplicate `slug` (see above) went unnoticed: new duplicate-assignment
   check.
4. `compare_builds.py` reported 61 lost anchors: Furo's own
   `furo-main-content` id on the main element. Ignored now.
5. `compare_builds.py` didn't see lost previous/next buttons, "Last updated"
   dates or site-wide links; the favicon check failed on the 404 page's
   site-absolute link. New feature and site-wide link checks; site-absolute
   links skipped.
6. `check` flagged upstream's own comments ("previously auto-loaded by
   canonical-sphinx") as leftovers, and printed extensions' import noise. Lines
   verbatim in the target Stack files are skipped now; imports silenced.
7. Optional workflows were added without asking in the first run; reverted, and
   SKILL.md now says to add OFFER workflows only on the user's answer.

### Untouched upstream releases (detect, plan, apply on a copy of each tag)

pre-extension, 1.0.0, 1.3.0, 1.4.0, 1.6, 2.0, 3.0: every starting version
detected correctly, including 1.4.0 (version file says 1.3.1) and 3.0 (says
2.0). Fixed along the way:

8. `.wokeignore` (a root file before 1.0, `docs/` after) wasn't recognized as an
   unchanged copy: the history now indexes root paths for both layouts.
9. Root-layout projects (pre-extension) got two plan entries for one file, and
   `apply` crashed deleting it twice. Deduplicated.
10. With docs at the repository root, upstream's `.readthedocs.yaml` and
    workflows point at `docs/`: `plan` notes it and `check` reports the broken
    paths. Docs-folder detection no longer trusts a `.readthedocs.yaml` that
    points at a missing `conf.py`; `check` reads files added by `apply`.

Not covered by these runs: a real pre-1.0 or 1.x project with content
(`custom_conf.py` porting, `sphinx-tabs` and `:input:` conversions), MyST
projects that set `myst_enable_extensions`, and a smaller model.
