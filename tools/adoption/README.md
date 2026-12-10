# Ulwazi adoption dashboard

Tracks how many Canonical documentation projects use the Sphinx Stack and the
Ulwazi theme, and shows the result as a static dashboard: statistics on top, one
table row per public Read the Docs (RTD) project below.

The tool lives in the Ulwazi repository but is not part of the `ulwazi`
package. Keep it outside `ulwazi/`: the CSS pruner reads every file there.

## Quick start

```bash
# Look at the dashboard with the committed sample (no tokens needed): a
# subset of real data with public projects only, see "Sample data" below:
make adoption-sample
make adoption-serve        # http://127.0.0.1:8001

# Real data:
export RTD_TOKEN=...       # Read the Docs API token (profile settings)
gh auth login              # or export GITHUB_TOKEN=...
make adoption-scan         # gather the data (detect + process)
make adoption-build        # regenerate the dashboard page
make adoption              # both, one after the other
make adoption-serve
```

## Make targets

All the automation is in `tools/adoption/Makefile` (try `make -C tools/adoption`
for its help). The top-level `Makefile` has aliases with an `adoption-` prefix:

| Top level         | In `tools/adoption/` | What it does                                                                |
| ----------------- | -------------------- | --------------------------------------------------------------------------- |
| `adoption-scan`   | `scan`               | `detect`, then `process`: list the public RTD projects and inspect each one |
| `adoption-build`  | `build`              | `render`: regenerate the page from the collected data                       |
| `adoption`        | `all`                | `scan`, then `build`                                                        |
| `adoption-serve`  | `serve`              | serve the generated page locally (`python -m http.server`)                  |
| `adoption-sample` | `sample`             | build the page from the committed sample, leaving the real data untouched   |
| `adoption-test`   | `test`               | run the dashboard's tests (see [Develop](#develop))                         |
|                   | `sample-refresh`     | replace the sample with a public subset of the collected data               |
|                   | `vanilla-base`       | regenerate the vendored Vanilla styles (needs npm; see [Styles](#styles))   |

Everything except `vanilla-base` needs only Python and `uv`: the stylesheets
are plain CSS, copied as they are.

Options are make variables, passed on the command line, for example
`make adoption-scan ONLY="juju-docs maas" NO_LIVE=1`. Relative paths are
relative to the repository root. Variables from the environment are ignored on
purpose. An empty value, `0`, `false` and `no` switch a `NO_*` option off.

| Variable                                       | Used by | Meaning                                                      |
| ---------------------------------------------- | ------- | ------------------------------------------------------------ |
| `DATA_DIR`, `CACHE_DIR`, `BUILD_DIR`, `CONFIG` | all     | Folders and configuration file (defaults: see the CLI below) |
| `PRIVATE_DIR`                                  | `scan`  | Local-only proxy candidates (default `.private/`)            |
| `RTD_FILE`                                     | `scan`  | Import projects from a CSV/JSON export instead of the API    |
| `NO_BUILDS`                                    | `scan`  | Skip RTD build dates, including for RTD-proxy projects       |
| `ONLY`, `LIMIT`                                | `scan`  | A partial run (see below)                                    |
| `NO_LIVE`                                      | `scan`  | Skip the live-site checks                                    |
| `INPUT`                                        | `build` | Render another `adoption.json`                               |
| `PORT`                                         | `serve` | Port (default 8001)                                          |

A partial run (`ONLY` or `LIMIT`) writes `adoption.partial.json` and leaves
`adoption.json` and the history alone; `make adoption-build INPUT=...` renders it.
`LIMIT` also shortens `rtd-projects.json`, so run a full `adoption-scan` before
the next real `adoption-build`.

### Why a scan takes minutes

- **Reading the Read the Docs projects** is the slow part. The API allows 60
  requests a minute, so the tool waits about a second between requests. The
  `canonical` organization lists about 400 projects, most of them private.
  Every private project needs one request (the privacy of its default
  version), and every listed project one more (its last successful build).
  On 29 Nov 2026 that was 329 + 163 = 492 requests, 8 m 36 s. These answers
  are never cached, so every scan reads them again and always sees the
  current privacy and builds. `NO_BUILDS=1` skips build dates in both stages.
- **Inspecting repositories** reads a few files from each one (about 250
  repositories, under a minute). Files that exist at a commit are cached by
  commit, so only changed repositories cost much on later runs; missing files
  (404) are asked for again every time.
- **Checking live sites** downloads each project's published home page (four
  at a time), then the proxy addresses of the private candidates whose
  repository is public, then guessed addresses for the candidates still
  unconfirmed. On 10 Dec 2026 that was about 70 proxy addresses (75 s) and
  190 guesses (3 m 15 s). These pages are never cached. `NO_LIVE=1` skips
  all of them.

Each phase logs how many items it has and how long it took; reading the RTD
projects logs a line every 50 projects.

## The command line

The make targets call `uv run --only-group adoption python -m tools.adoption`:

| Command   | Layer         | Reads                       | Writes                                  |
| --------- | ------------- | --------------------------- | --------------------------------------- |
| `detect`  | 1. Detection  | RTD API, or `--file` export | `data/rtd-projects.json`, `.private/`   |
| `process` | 2. Processing | `rtd-projects.json`, GitHub | `data/adoption.json`, `history.jsonl`   |
| `render`  | 3. Front end  | `adoption.json`, history    | `_build/index.html`, CSS, JS, CSV, JSON |
| `sample`  | sample data   | `data/adoption.json`        | the given folder (see Sample data)      |

Useful options: `--file export.csv` (import instead of calling the API),
`--no-builds` (skip RTD build date requests in `detect` or `process`),
`--only SLUG ...` and `--limit N` (partial runs write `adoption.partial.json`
and leave the history alone), `--no-live` (skip live-site checks), `-v`.

### Code layout

| Module          | What it holds                                                                     |
| --------------- | --------------------------------------------------------------------------------- |
| `cli.py`        | the commands above                                                                |
| `config.py`     | `config.toml` and the data contract between the layers                            |
| `net.py`        | HTTP client, file cache, GitHub client                                            |
| `detect.py`     | layer 1: RTD API or export, public projects and proxy candidates                  |
| `repository.py` | docs folder, requirements, `conf.py`, Sphinx Stack version and the 3.0 correction |
| `ulwazi.py`     | Ulwazi release fingerprints, the live-site check, the Ulwazi result               |
| `pipeline.py`   | layer 2: scope, RTD-proxy, redirects, `adoption.json`                             |
| `stats.py`      | statistics, history and the sample                                                |
| `render.py`     | layer 3: the view model and the site; page assets are in `site/`                  |

Each merged module is split into sections (`# --- ... ---` comments).

## What the dashboard shows

For every RTD project: the project and its docs link, the GitHub repository
(with the docs folder), the Sphinx Stack version, the Ulwazi version (`N/A`
when the project does not use Ulwazi) and the last successful build. A row
expander lists the evidence behind each detection, with links to the files at
the inspected commit.

Out-of-scope projects stay in the table (dimmed, with the reason) but are not
counted in the percentage.

### Redirected and proxied projects

Much of Canonical's documentation is served on corporate domains
(`ubuntu.com/docs/...`, `canonical.com/...`, `documentation.ubuntu.com`)
through a reverse proxy, the _RTD-proxy_. The RTD project behind it is
private, so its own `readthedocs-hosted.com` address asks for a login and is
not indexed, but its documentation and its repository are public. An older
public project often redirects its address to it, and retired projects
redirect to their successors (the Starter Pack to the Sphinx Stack,
`Charmed X - DEPRECATED` to `Charmed X`).

Read the Docs adds `readthedocs-*` meta tags to every page it serves, also
behind the proxy (which drops the `X-RTD-*` headers): the project that served
the page, the path of the page in it and its status. The live-site check
follows the redirects and reads them.

- **A private project published through the RTD-proxy** gets a row of its own,
  marked _RTD-proxy_, linked to its public address, only when all of these
  hold:
  - an anonymous visit to an address on one of the `proxy_domains` (see
    [Configuration](#configuration)) returns the page with status 200;
  - the page's `readthedocs-project-slug` is that project;
  - its GitHub repository is public;
  - it is not opted out (or, in manual mode, it is included).

  The addresses tried come from the redirects of the listed public projects
  (the home page of the project they land on) and, on full runs, from
  `ogp_site_url` or `html_baseurl` in the project's `conf.py`, up to the first
  part that depends on the build:
  `f"https://canonical.com/multipass/docs/{version_slug}/"` gives
  `https://canonical.com/multipass/docs/`. A folder built with
  `sphinx-multiproject` gives the address in the `conf.py` of each of its
  projects. Full runs then try a second round for the candidates still
  unconfirmed: their Sphinx Stack `slug`, then their RTD name without the
  organization prefix, as a path on each proxy domain (at most
  `MAX_GUESSES` addresses each). A page confirms the project that served it,
  whichever candidate the address came from. Its last build date needs
  `RTD_TOKEN` in `process` too.

- **A project whose address serves the home page of another listed project**
  (public or confirmed proxied) has no row of its own: it is counted once, as
  the project that is really published, which shows it as _formerly ..._ (and
  is found by its old name in the search). Chains (A to B to C) count as the
  last project; loops are ignored. A project that redirects to a project in
  the list keeps the date it started to use Ulwazi.
- **A project whose address serves a part of another listed project**
  (`ubuntu-boards` lands on `/boards/` of the hardware documentation) keeps a
  row, _Merged into ..._, out of scope; the other project is counted once.
- **A redirect that ends on a missing page** is an _Error_, with the final
  address in the details when it is public.

When a live page identifies an unlisted serving project, the original row
stays in the table and uses repository evidence for Ulwazi adoption. The
destination project's identity is omitted from the evidence.
All of this needs the live-site check (`NO_LIVE=1` turns it off).

The statistics show the change against the run about a week earlier. A
decrease is shown as `0 this week`.

## How the versions are determined

The tool reads the projects' files and never runs them: `conf.py` is parsed
with Python's `ast` module. Python's warnings about a project's own code (for
example `SyntaxWarning: "\." is an invalid escape sequence` in a regular
expression that is not a raw string) are silenced, since they are not the
tool's to report. A `conf.py` that does not parse at all falls back to a
search for `html_theme` and `"ulwazi"`.

### Sphinx Stack

1. The docs folder is found from the `docs_path` override,
   `sphinx.configuration` in `.readthedocs.yaml`, common folder names, and
   finally the repository's file list.
2. The version is read from `<docs>/_dev/version` (Sphinx Stack 2.0 and later)
   or `<docs>/.sphinx/version` (1.x). A project with `custom_conf.py` or
   `.sphinx/` files but no version file is reported as `< 1.0`. A project with
   no docs folder, version file or Starter Pack files is marked _Not Sphinx
   Stack_.
3. **Known issue, Sphinx Stack 3.0:** the 3.0 release still ships a version file
   that says `2.0`. A project that declares `2.0` is reported as `3.0`
   (marked _corrected_) only when it has the changes the 3.0 release itself
   made: Ulwazi replaces `canonical-sphinx` (in `requirements.txt` or in the
   `conf.py` extensions) **and** at least one of `sphinx-roles` 1.x,
   `sphinx-terminal` 1.1+, `sphinx-llm` 1.1+ or `sphinx-modern-pdf-style`.
   Files that reached `main` between 2.0 and 3.0 are not evidence:
   `_dev/check_removed_urls.py`, the new Makefile and the new
   `_dev/update_sp.py` (which copies itself from `main`) are common in 2.0
   projects. Each sign is checked against upstream on every run: it must hold
   at the `3.0` tag and not at the last upstream commit before the release
   changes, otherwise it is ignored with a warning. The rule applies only while
   the upstream `3.0` tag really ships `2.0`, so it turns itself off once
   upstream fixes the file. The rule lives in `repository.py`; remove its
   entry from `KNOWN_ISSUES`, or set `correct_known_version_issues = false`,
   to retire it.

### Ulwazi

- **Live site (preferred).** Sphinx adds `?v=<crc32>` to the local stylesheets
  and scripts it links. The tool downloads every released `ulwazi` wheel from
  PyPI, computes the same checksums, and matches them with the links of the
  project's published documentation. One match shows the exact version (`1.0.3`),
  several matches a range (`1.0.1–1.0.2`), no match `dev` (an unreleased build).
- **Repository fallback.** If the live site cannot be checked, `html_theme` in
  `conf.py` decides, and the version shown is the newest release allowed by the
  `ulwazi` requirement (`≈ 1.0.3`).
- **Pending deploy.** The repository sets the Ulwazi theme but the live site does
  not serve it yet: shown as `N/A` with a chip, not counted as adopted.

## Scope and privacy

- Only RTD projects with public documentation are listed: the project is
  public, or (on Read the Docs Business) the project is private but its
  default version is public, as with Ulwazi's own documentation, or it is
  private and confirmed on the RTD-proxy (see above). Other private projects
  (and anything whose privacy level is unknown) never reach the published
  data.
- Repository links, branch names and commits require a confirmed public
  GitHub repository. The tool drops tracked projects whose GitHub repository
  is private or unavailable. Out-of-scope rows with an unverified repository
  show the public docs and scope reason, with repository details omitted.
- Private projects built from a GitHub repository are proxy candidates.
  `detect` keeps them in `tools/adoption/.private/rtd-private.json`
  (git-ignored, readable only by you; `--private-dir` moves it). This folder
  is never published, never cached and must not be inside the data or cache
  folders: the tool refuses that. Logs give counts only.
- A project is _in scope_ when the Sphinx Stack or Ulwazi was detected and it
  is not archived, opted out, merged into another project or hosted somewhere
  other than GitHub (v1 supports GitHub only). In-scope projects without the
  Sphinx Stack keep the _Not Sphinx Stack_ label. The headline percentage is
  Ulwazi projects divided by in-scope projects.
- Translations count with their parent project.

## Configuration

Edit `tools/adoption/config.toml` through a pull request, so every change has
an author and a date. See the comments in the file for all options:

- `tracking.mode = "auto"` tracks every public project except the `[[exclude]]`
  entries (opt-out). `mode = "manual"` tracks only the `[[include]]` entries
  (opt-in); everything else is listed as _Not tracked_.
- Every `[[exclude]]` needs a `reason`. Patterns are shell-style and case
  insensitive and match the RTD slug or `owner/repo`.
- `[[override]]` corrects one project: another `repo`, a `docs_path`, a pinned
  `sphinx_stack` or `ulwazi` version. Overrides show up as _Manual_ in the
  evidence.
- `[detection]`: `include_proxied` (default `true`) counts projects published
  through the RTD-proxy; `proxy_domains` lists the domains whose addresses may
  be fetched to confirm them (subdomains included).

## Data, caching and the daily run

- `tools/adoption/data/` (git-ignored) holds the local inputs and outputs.
  CI commits `adoption.json` and `history.jsonl` to the orphan `adoption-data`
  branch. The intermediate `rtd-projects.json` can contain unverified
  repository details and stays in the runner's working directory.
- `tools/adoption/.cache/` (git-ignored) caches raw public repository files by
  commit and Ulwazi wheel fingerprints by checksum. Each run fetches the RTD
  project list, authenticated project details, version privacy and build
  dates, plus repository metadata, upstream Sphinx Stack tags and live
  sites. The tool stores successful responses and verifies Ulwazi wheels
  against the checksums from PyPI. It fetches any unreadable entry again.
  CI shares only the `raw` and `ulwazi-assets` directories through the
  repository's `adoption-public-cache-*` Actions caches.
- `tools/adoption/.private/` (git-ignored) holds the proxy candidates. In CI
  it stays in the job's checkout: it is not committed, cached or uploaded.
- `.github/workflows/adoption.yaml` runs the tests (job `test`), then
  `make adoption` (job `build`) daily, on manual dispatch, and when the tool
  changes on `main`. Pull requests that touch the tool run the tests only.
  The build needs the `RTD_TOKEN` secret (and skips collection until it is set).
  It keeps the previous snapshot and
  history if a full scan produces no public records or the fraction of failed
  projects exceeds `safety.max_error_ratio`. A still-tracked project whose
  repository was visible in the previous snapshot but cannot be verified in
  the current scan counts as a failure. The tool exits with code 2 and CI
  uploads `adoption.rejected.json` for inspection.

## Publish

The workflow publishes the dashboard on the GitHub Pages of the repository
(<https://canonical.github.io/ulwazi/>). A repository admin sets it up once:

1. Merge the branch to `main`: scheduled and manual runs use the default branch.
2. Add the secret `RTD_TOKEN` (_Settings → Secrets and variables → Actions_): a
   Read the Docs Business API token that can see the `canonical` organization.
   Prefer a bot or service account.
3. Set _Settings → Pages → Source_ to _GitHub Actions_.
4. Add the repository variable `ADOPTION_PAGES` with the value `true`. Without it
   the workflow still collects and stores the data but does not deploy.
5. Run _Actions → Adoption dashboard → Run workflow_ with _publish_ ticked. From
   then on it runs daily at 03:30 UTC.

The page is public, like the repository: it lists only projects whose
documentation is public. If the organization has branch rules, they must let the
workflow push to the `adoption-data` branch.

## Develop

```bash
make adoption-test   # or: make -C tools/adoption test
make lint
```

The tests live in `tools/adoption/tests/`, apart from the theme's: `make test`
does not run them, and the `test` job of `adoption.yaml` runs them when the
tool changes. They are deliberately few. `test_pipeline.py` covers what would
be costly or invisible if it broke: privacy, the Sphinx Stack 3.0 correction,
redirects and the RTD-proxy, scope rules and the refusal to publish.
`test_dashboard.py` renders the sample, and one slow smoke test opens it in
Chromium (`-m 'not slow'` skips it). When a Sphinx Stack release changes what
the detection relies on, update `KNOWN_ISSUES` in `repository.py` and its tests.

### Sample data

`tools/adoption/sample/` is the only adoption data in the repository. It is a
subset of a real run, made by `stats.py`: one public project of every kind
(scope, Sphinx Stack series, Ulwazi state, corrected, redirected).
Projects published through the RTD-proxy, and links to projects outside the
sample, are left out, and the statistics are recomputed for the subset. To
refresh it after a full scan:

```bash
make adoption-scan
make -C tools/adoption sample-refresh
```

Review the diff before committing it. The tests read their expectations from
the sample, so a refresh does not break them.

### Styles

The page (`site/index.html.j2`, `site/dashboard.js`) loads two plain
stylesheets from `site/`, with no build step:

- `dashboard.css`: the dashboard's own styles. Edit it directly.
- `vanilla-base.css`: Vanilla Framework's base styles (reset, typography,
  forms, buttons and the light/dark `--vf-color-*` variables) with the Ulwazi
  theme settings, compressed. It is vendored and generated: never edit it;
  regenerate it only after a Vanilla upgrade, with
  `make -C tools/adoption vanilla-base` (needs npm). Prettier, pre-commit and
  codespell skip it.

`site/favicon.png` is a copy of the Ulwazi docs favicon
(`docs/_static/favicon.png`).

The theme's own `vanilla-main.css` is not reused: it is pruned to the classes
the theme uses, and its documentation layout (a grid body, 14 px text) breaks
the dashboard.
