---
name: sphinx-stack-upgrade
description: >-
  Updates a documentation project built on Canonical's Sphinx Stack (formerly
  the Sphinx Docs Starter Pack), from any version (pre-extension, 1.x, 2.0) to
  the latest release, including the move from canonical-sphinx (Furo) to the
  Ulwazi theme. Merges the Stack files three-way so project customizations
  survive, fixes content that the release broke, and verifies the result by
  comparing the built site before and after. Use when asked to update, upgrade
  or migrate a Starter Pack or Sphinx Stack project, adopt Ulwazi, or replace
  canonical-sphinx. Not for editing docs content in an already updated project.
license: GPL-3.0
metadata:
  checked-against: "Sphinx Stack 3.0 (+ fixes on main to 3e0c111), Ulwazi 1.0.4, 2026-12-23"
---

# Update to the latest Sphinx Stack

The Sphinx Stack isn't a package: each project carries a copy of its files
(`conf.py`, `Makefile`, `requirements.txt`, `_dev/`, workflows) and changes
them. An update brings those files to the latest release without losing the
project's changes, then fixes what the release broke. Content stays where it
is.

Two scripts in `scripts/` do the mechanical and checkable parts. They need
Python 3.10+ and git; `stack.py check` runs in the docs virtual environment.

- `stack.py detect | plan | apply | check`: the starting version, a three-way
  merge plan for every Stack file, the merge, and a check of the result.
- `compare_builds.py BEFORE AFTER`: what the update changed in the built site.

In the commands below, `$SKILL` is this skill's folder and `$WORK` a scratch
folder outside the repository (for example `/tmp/stack-upgrade`).

## Rules

1. **Don't lose anything.** Every project setting, template, style, redirect,
   page, label and anchor survives, or the user agrees to drop it.
2. **Change only what the update needs.** Don't reword content, rename labels
   or files, reformat or "improve" things. List problems you notice for the
   report instead.
3. **Follow upstream.** The new Stack files are the reference: take their
   content and comments verbatim. Don't add comments or settings of your own.
4. **Prove it.** "It builds" isn't enough: the build must have no warnings and
   `compare_builds.py` must show no unexplained losses. Never report a check
   you didn't run on the final state.
5. **Stop at the two decision points** (Phase 2 and Phase 5) and ask, in one
   message, everything only the user can decide.
6. **Commit nothing and push nothing** unless the user asks. Never edit a
   copy of the repository that the user didn't give you for this.
7. **Run commands from the repository root** (`make -C docs html`), so paths in
   the output are unambiguous.

## Phase 1: discover (change nothing)

1. Clone the upstream Stack once: `stack.py` does it on first use.
   `stack.py detect --upstream $WORK/sphinx-stack` prints:
   - the docs folder and the starting version, with the evidence (file
     matches). The version file can be wrong: the 3.0 release ships one that
     says `2.0`, and the 1.4.0 release one that says `1.3.1`. If the evidence
     contradicts the version, pass `--from VERSION` to `plan` and `apply`.
   - the target: the latest release, plus the fixes made on main after it
     (unless main has new features, which are left out). Read the upstream
     `CHANGELOG.md` between the starting version and the target.
   - the settings of `conf.py` that matter, the templates and static files,
     and the content that the update affects.
2. Read the release notes of every release after the starting one:
   <https://github.com/canonical/sphinx-stack-docs/tree/main/docs/release-notes>.
   The breaking changes table below covers 3.0; check it against the notes for
   any newer release.
3. Build the untouched project and keep the output:

   ```bash
   make -C docs clean html; echo "exit $?"     # count the warnings
   cp -a docs/_build $WORK/before
   for t in spelling woke lint-md; do make -C docs $t > $WORK/before-$t.log 2>&1; echo "$t $?"; done
   ```

   Read the project's `Makefile` and workflows for other required steps
   (generated pages, extra checks) and run them too. If the build fails or
   warns before the update, tell the user: the 3.0 `check-removed-urls`
   workflow builds the base branch strictly, so existing warnings fail every
   pull request until they are fixed on the base branch.

4. Find what the old stack did that nothing in the project says: run the
   project's `conf.py` mentally against the table "What canonical-sphinx
   did" below.

## Phase 2: plan and ask

Run `stack.py plan --upstream $WORK/sphinx-stack`. Each Stack file gets one
action:

| Action  | Meaning                                                                     | Done by       |
| ------- | --------------------------------------------------------------------------- | ------------- |
| REPLACE | Unchanged upstream copy: replaced with the new one                          | `apply`       |
| ADD     | New in the Stack, required (in the docs folder)                             | `apply`       |
| MERGE   | Changed by the project: three-way merge (project, base release, target)     | `apply` + you |
| DELETE  | Removed upstream, never changed by the project                              | `apply`       |
| OFFER   | New upstream workflow: add only if the user wants it                        | `apply --add` |
| PORT    | Removed upstream, but changed by the project: move its changes, then delete | you           |
| KEEP    | Changed by the project, unchanged upstream since its base: keep as is       | nothing       |
| PROJECT | The project's own file in the dev folder: keep (move from `.sphinx/`)       | you           |

Content (pages, images, includes, `.custom_wordlist.txt`, `redirects.txt`) is
never in the plan: it's the project's.

Then send the user **one message** with:

- the starting version (and the evidence if it differs from the version file),
  the target, and the plan summary;
- the content changes that the update needs (from `detect`);
- what the update removes or changes visibly: previous/next buttons, related
  links, contributor lists, the theme's look, and so on (see "Ulwazi");
- the decisions only the user can make, each with a recommendation:
  - the banner logo (`logo_title`, `logo_link_URL`, `logo_img_URL`): the
    product's parent page, or Canonical's defaults;
  - the license (`license.name` and `license.url`): from the repository's
    actual license, never guessed;
  - the analytics container (`tag_id`): the project's own, if its old
    templates or settings had one;
  - which OFFER workflows to add, and settings that have no Ulwazi equivalent;
- actions outside the repository: renamed required checks (3.0: "Documentation
  / Spelling check" and so on) in the branch protection settings, Read the Docs
  settings.

Wait for the answers.

## Phase 3: update the Stack files

1. `stack.py apply --upstream $WORK/sphinx-stack [--add PATH]...`. It refuses
   to overwrite uncommitted changes. It also sets `_dev/version` to the target
   release.
2. Resolve every conflict marker (`<<<<<<<`, `|||||||`, `=======`,
   `>>>>>>>`). The middle part is upstream at the base release, so: keep the
   project's lines where the project changed something, take the target's
   lines where upstream changed something, and combine both where both did. A
   project line that sets a key that the target removed or renamed takes the
   new name (`repo_default_branch` → `repo_branch`).
3. Read each merged file in full, not just the conflicts: a clean merge can
   still keep obsolete settings, or add an upstream placeholder after the
   project's own value (3.0 moved `slug = ""` to the end of `conf.py`: the
   last assignment wins, and the 404 page breaks). `stack.py check` reports
   names assigned twice. In `conf.py` in particular:
   - `extensions`: the target's list, plus the project's own extensions.
     Remove the extensions that the release removed (see the table) unless the
     content still needs them; then their packages go too.
   - Keep `"ulwazi"` first and `"sphinx_modern_pdf_style"` after it: Ulwazi's
     PDF branding defaults only apply in that order (the build warns
     otherwise).
   - `html_context`: see "Ulwazi". Drop keys that no Ulwazi template reads,
     after telling the user.
   - `templates_path`, `html_static_path`: keep the project's; uncomment them
     if the project has `_templates/` or `_static/` (3.0 ships them commented
     out, and canonical-sphinx used to add its own).
4. PORT files: move what they do (see "Templates"), then delete them.
   PROJECT files in `.sphinx/`: move them to `_dev/` with `git mv` and update
   every reference (`git grep -n '\.sphinx/'`).
5. `requirements.txt`: the target's list, plus the project's own packages.
   Every name must exist on PyPI (`pip index versions NAME`): a single unknown
   name makes pip fail for the whole file (3.0 shipped `rst2html`).
6. Workflows: take the upstream ones verbatim, except for the project's real
   customizations (triggers and paths, extra jobs). Keep the project's other
   workflows. Don't delete a workflow without asking. Add OFFER workflows only
   if the user agreed: `check-removed-urls` builds the docs twice on every
   pull request, which matters in repositories that aren't only docs.

## Phase 4: make it build and fix what broke

1. Rebuild from scratch, in a new virtual environment (the Makefile only
   installs requirements when it creates the venv):

   ```bash
   make -C docs clean html; echo "exit $?"
   docs/.venv/bin/python $SKILL/scripts/stack.py check --upstream $WORK/sphinx-stack
   ```

   `check` reads `conf.py` through Sphinx and inspects the installed Ulwazi. It
   reports, among others: removed extensions and packages, the extension
   order, deprecated `html_context` keys, templates that Ulwazi never loads,
   project CSS written for Furo, a missing favicon, missing `exclude_patterns`,
   leftover references to removed files, and the Python versions in use.
   Fix every ERROR; fix or explain every WARN.

2. Fix the build until it has **zero warnings**. Then fix the content that the
   release broke (see the table): `detect` lists each place.
3. Compare the sites:

   ```bash
   python3 $SKILL/scripts/compare_builds.py $WORK/before docs/_build --json $WORK/compare.json
   ```

   Every PROBLEM must be fixed or explained. Typical causes: a template that no
   longer loads (lost links, head tags), a tab set that wasn't converted (lost
   content), a MyST extension that's no longer enabled (`{{ }}` shown as text,
   lost links), a removed redirect, a theme feature that Ulwazi lacks
   (previous/next buttons, the last updated date, related links: explain them
   to the user, don't rebuild them). Review the REVIEW items too.

4. Repeat steps 1 to 3 until `check` has no errors and the comparison has no
   unexplained problems.

## Phase 5: verify, then ask about content

Run everything on the final state:

```bash
make -C docs clean html          # zero warnings
make -C docs spelling woke lint-md linkcheck
make -C docs pdf                 # if the project builds a PDF (.readthedocs.yaml formats)
python3 $SKILL/scripts/compare_builds.py $WORK/before docs/_build
docs/.venv/bin/python $SKILL/scripts/stack.py check --upstream $WORK/sphinx-stack
```

- Compare each check with its Phase 1 result: only new errors matter here.
- If the project builds a PDF, check its pages too:
  `pdftotext docs/_build/*.pdf - | grep -c '??'` (unresolved references).
- Serve the site (`make -C docs run`) and look at the home page and two or
  three other pages, including one with tabs, in light and dark mode. Stop the
  server afterwards.

When only content problems are left (spelling, Markdown style, broken
external links, problems that existed before), **ask the user** whether to fix
them now or leave them to the project. Don't fix them unasked.

## Phase 6: report

Report in this order, briefly:

1. The update: from which version to which (with the upstream commit), and the
   result of every check above (with counts), before and after.
2. What changed for readers: removed features, changed defaults, new looks.
3. Decisions taken, and things left for the user (branch protection, Read the
   Docs, follow-ups).
4. A pull request description: one paragraph, then the files grouped as
   "verbatim from upstream" (reviewers can skip them) and "adapted".

## What canonical-sphinx did

Projects before 3.0 loaded the `canonical_sphinx` extension, which set things
up without saying so in `conf.py`. Without it, these go silently unless the
project sets them:

| canonical-sphinx did                                  | Under Ulwazi                                                                                                                                               |
| ----------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Loaded `myst_parser`                                  | Add `"myst_parser"` to `extensions`                                                                                                                        |
| Added `substitution`, `deflist`, `linkify` to MyST    | Ulwazi sets them only if `myst_enable_extensions` is unset and `"ulwazi"` is in `extensions`. If the project sets it, add the three to the project's list  |
| Supplied a favicon and added its static folder        | Copy the old favicon (`$WORK/before/_static/favicon.png`) to `_static/`, set `html_favicon`, uncomment `html_static_path`                                  |
| Supplied `header.html`, `footer.html` and `page.html` | Ulwazi ignores templates with these names: see "Templates"                                                                                                 |
| Rendered `relatedlinks` and `discourse` page metadata | Ulwazi doesn't render them: `compare_builds.py` reports them as lost related links. Tell the user                                                          |
| Rendered previous/next buttons (`sequential_nav`)     | Not supported yet ([ulwazi#196](https://github.com/canonical/ulwazi/issues/196))                                                                           |
| Showed "Last updated on" in the footer                | Not shown (ulwazi#196); `sphinx-sitemap` keeps the date in the sitemap (`lastmod`)                                                                         |
| Used analytics container `GTM-KNX3CJC`                | Ulwazi's default is `GTM-N384JMX2`. A project with its own container sets `html_context["tag_id"]`                                                         |
| Loaded `notfound.extension`                           | Ulwazi loads it; remove it from `extensions` and the package from `requirements.txt`. Keep `slug` set (404 page links), and drop old `notfound_*` settings |
| Set LaTeX options (`latex_elements`, fonts)           | `sphinx-modern-pdf-style` with `set_modern_pdf_config = True`                                                                                              |
| Provided `disable_feedback_button`                    | `html_context["feedback"]`: one switch for the feedback button, edit and view links, and the theme toggle                                                  |

## Breaking changes by release

From the release notes; `detect` finds the content ones.

| Release | Change                                         | What to do                                                                                                                                        |
| ------- | ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1.0     | `custom_conf.py` merged into `conf.py`         | Start from the new `conf.py` and copy every setting from `custom_conf.py`; there's nothing to merge                                               |
| 1.3     | `canonical-sphinx[full]` split into packages   | Use the target's `requirements.txt`                                                                                                               |
| 1.3     | `sphinx-terminal` 1.0: no `:input:` option     | The command becomes the first line of the body, then a blank line, then the output                                                                |
| 1.5     | `wokeignore` directive removed                 | Use the `vale-ignore` role                                                                                                                        |
| 2.0     | `.sphinx/` renamed `_dev/`                     | Move the project's own files and update every reference                                                                                           |
| 2.0     | `reuse/` folder removed from the template      | The project's own `reuse/` files stay: they're content                                                                                            |
| 3.0     | Theme: Ulwazi replaces canonical-sphinx (Furo) | See "Ulwazi"                                                                                                                                      |
| 3.0     | `none` role removed (`sphinx-roles` 1.0)       | Replace with a comment (`.. text` in reST, `% text` in MyST)                                                                                      |
| 3.0     | `sphinx-tabs` removed                          | Convert `tabs`/`tab`/`group-tab`/`code-tab` to sphinx-design `tab-set`/`tab-item` (`:sync:` for groups); keep the content and the labels          |
| 3.0     | `sphinx-filtered-toctree` removed              | Remove `toc_filter_exclude`; use `toctree`; ask the user about the pages behind the filter prefixes                                               |
| 3.0     | `sphinx-reredirects` removed                   | Move every `redirects = {...}` entry to `redirects.txt` (`old/path/ new/path/`, or a full URL). One redirect per line, comments on their own line |
| 3.0     | `sphinx-contributor-listing` removed           | Remove it; Ulwazi has no contributor list                                                                                                         |
| 3.0     | `sphinx-last-updated-by-git` removed           | Remove it; `sphinx-sitemap` sets `lastmod`                                                                                                        |
| 3.0     | `sphinx-ubuntu-images` removed from defaults   | Keep the package and the extension only if the content uses `ubuntu-images`                                                                       |
| 3.0     | Documentation checks workflow rewritten        | New job names: update the branch protection rules (outside the repository)                                                                        |

## Ulwazi

The theme is a different design (Canonical's Vanilla Framework), not a
restyled Furo. Settings: the
[configuration reference](https://documentation.ubuntu.com/ulwazi/content/configuration/)
and its [troubleshooting page](https://documentation.ubuntu.com/ulwazi/content/troubleshooting/).

- **`html_context`.** Required: `logo_title`, `logo_link_URL`, `logo_img_URL`
  (without them the banner is empty), `license` (`name` and `url`, else no
  license in the footer), `github_url` and `feedback`. Optional: `discourse`,
  `mattermost`, `matrix`, `product_page`, `product_tag`, `tag_id`,
  `help_links`, `footer`, `repo_branch`, `repo_folder`.
  Rename `repo_default_branch` and `github_version` to `repo_branch`, and
  `github_folder` to `repo_folder`: Ulwazi 1.0.3 and later warn about the old
  names, which fails a strict build. `sequential_nav`, `display_contributors`,
  `github_issues` and `discourse_prefix` have no effect: tell the user, then
  remove them.
- **Templates.** Ulwazi's page is `page.html` with sections in
  `sections/` (`header.html`, `footer.html`, `feedback.html`, ...) and
  components in `components/`. A project's `_templates/header.html` or
  `footer.html` isn't loaded at all: no error, no warning. For each old
  template, list what it added, then move each part to, in this order of
  preference: an `html_context` setting (links, analytics, license, footer
  entries); a block override in `_templates/page.html` or `layout.html`
  (`{% extends "!page.html" %}`, then `{% block ... %}{{ super() }}...`);
  a copy of the matching Ulwazi section, taken from the installed version
  (`docs/.venv/lib/python*/site-packages/ulwazi/theme/ulwazi/`) and changed
  as little as possible. Content in a hidden element works anywhere in the
  body. Don't keep Furo markup.
- **Styles and scripts.** Ulwazi marks dark mode with the `is-dark` class
  (`is-light` for light) on `html` and `body`, not `data-theme`. CSS that
  targets Furo (`body[data-theme="dark"]`, `--color-*` variables, Furo's
  classes) silently stops working, and so does dark mode in vendored assets
  that key on `data-theme` (such as Mermaid brand themes): `check` lists these
  files. Vendored or generated files are the user's call (adapt the
  selectors, add a small script that mirrors `is-dark` into `data-theme`, or
  wait for upstream): ask. Ulwazi ships only the Vanilla Framework classes it
  uses: if content uses others in raw HTML, the build warns.
- **Sidebar.** Since Ulwazi 1.0.4 the sidebar shows every level, like Furo
  (`html_theme_options = {"globaltoc_maxdepth": N}` to limit it). Earlier
  releases cut it at the root toctree's `:maxdepth:`.
- **Python.** Ulwazi 1.0.3 and later need Python 3.11.5+. With an older Python
  (the 3.0 documentation checks workflow uses 3.10, and Ubuntu 22.04 ships
  3.10), pip silently installs Ulwazi 1.0.2, which lacks fixes and warnings.
  `check` shows which release each environment gets: tell the user if CI and
  Read the Docs build with different ones.
- **Removed `html_theme_options`.** Furo options (`source_edit_link`,
  `sidebar_hide_name`, ...) do nothing: links come from `github_url`.
