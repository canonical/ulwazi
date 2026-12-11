"""Layer 2: from detected RTD projects to ``adoption.json``.

Canonical serves much of its documentation on corporate domains
(``ubuntu.com/docs/...``, ``canonical.com/...``) through a reverse proxy, the
*RTD-proxy*. The Read the Docs project behind it is private, so that its own
``readthedocs-hosted.com`` address asks for a login and is not indexed, but the
documentation and its repository are public. An older public project often
redirects its address to the proxied one.

Read the Docs marks every page it serves with ``readthedocs-*`` meta tags,
also behind the proxy, so an anonymous visit tells which project served a page,
at which path and with which status. A private project is counted only when
such a visit confirms it; until then it is never named in any output.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlparse, urlunparse

from tools.adoption import SCHEMA_VERSION
from tools.adoption.config import (
    Config,
    DataError,
    Evidence,
    Override,
    RtdProject,
    read_json,
    read_rtd_projects,
    write_json,
)
from tools.adoption.detect import RtdClient, RtdError, parse_timestamp
from tools.adoption.net import (
    Cache,
    FetchError,
    GitHub,
    GitHubError,
    RepoFiles,
    RepoInfo,
    is_safe_repo,
)
from tools.adoption.repository import (
    DocsLocation,
    RepoUlwazi,
    StackResult,
    Upstream,
    analyse_repo,
    detect_stack,
    locate_docs,
    read_rtd_yaml,
)
from tools.adoption.stats import (
    HISTORY_FILE,
    deltas,
    in_scope,
    summarize,
    update_history,
)
from tools.adoption.ulwazi import (
    PRIMARY_ASSET,
    Catalogue,
    LiveResult,
    UlwaziResult,
    check_live,
    resolve_ulwazi,
)

# --- RTD-proxy and redirect helpers (see the module docstring) ---------------

HTTP_OK = 200


def _host(url: str | None) -> str:
    return (urlparse(url).hostname or "").lower() if url else ""


def without_query(url: str) -> str:
    """Drop the query and fragment of a URL."""
    return urlunparse(urlparse(url)._replace(query="", fragment=""))


def root_url(live: LiveResult | None) -> str | None:
    """Return the home page of the project that served a page, from its URL.

    ``https://ubuntu.com/hardware/docs/boards/`` served at path ``/boards/``
    gives ``https://ubuntu.com/hardware/docs/``.
    """
    if live is None or not live.final_url:
        return None
    url = without_query(live.final_url)
    if live.at_root:
        return url[: -len("index.html")] if url.endswith("/index.html") else url
    path = live.served_path or "/"
    if not path.startswith("/") or not url.endswith(path):
        return None
    return url[: -len(path)] + "/"


def confirms(live: LiveResult | None, slug: str, config: Config) -> bool:
    """Return True when an anonymous visit shows ``slug`` on the RTD-proxy.

    The page must load, say it was served by ``slug`` with status 200 and
    end up on one of the proxy domains, not on a login page.
    """
    return bool(
        live is not None
        and live.ok
        and live.served_by == slug
        and live.served_status in (None, HTTP_OK)
        and config.is_proxy_url(live.final_url)
    )


def redirected_away(live: LiveResult | None, slug: str, docs_url: str) -> bool:
    """Return True when ``docs_url`` ends up on another project or site."""
    if live is None or not live.final_url:
        return False
    if live.served_by and live.served_by != slug:
        return True
    return _host(live.final_url) != _host(docs_url)


def broken_redirect_note(live: LiveResult, config: Config, listed: set[str]) -> str:
    """Explain a redirect that ends on a missing page, naming only public URLs."""
    status = live.status if live.status and live.status >= 400 else 404  # noqa: PLR2004
    final = without_query(live.final_url or "")
    public = config.is_proxy_url(final) or (live.served_by in listed)
    where = final if public and final else "another site"
    return f"The documentation URL redirects to {where}, which returns HTTP {status}"


LOG = logging.getLogger("adoption")

# --- Pipeline ----------------------------------------------------------------

ADOPTION_FILE = "adoption.json"

REJECTED_FILE = "adoption.rejected.json"

WORKERS = 8

LIVE_WORKERS = 4

ERROR_NOTE_LENGTH = 200

GITHUB = "github.com"

ACCESS_PUBLIC = "public"

ACCESS_PROXIED = "proxied"  # a private RTD project, public through the RTD-proxy

MAX_PROXY_URLS = 2  # addresses tried per proxy candidate

MAX_GUESSES = 6  # guessed addresses tried per candidate still unconfirmed

NOT_TRACKED = ("opted_out", "not_included")

T = TypeVar("T")

R = TypeVar("R")


class PublishRefusedError(Exception):
    """Raised when too many projects failed to produce trustworthy data."""


@dataclass
class Inspection:
    """What was learned from a repository."""

    docs: DocsLocation | None = None
    stack: StackResult = field(default_factory=StackResult)
    repo_ulwazi: RepoUlwazi | None = None
    files: RepoFiles | None = None


@dataclass
class Entry:
    """A project moving through the pipeline."""

    project: RtdProject
    owner: str | None
    name: str | None
    override: Override | None = None
    reason: str | None = None  # why the project is out of scope
    info: RepoInfo | None = None
    inspection: Inspection = field(default_factory=Inspection)
    live: LiveResult | None = None
    docs_commit_at: str | None = None
    error: str | None = None
    manual: list[str] = field(default_factory=list)
    # A private RTD project that may be published through the RTD-proxy. It is
    # never logged or written until an anonymous visit confirms it.
    private: bool = False
    access: str = ACCESS_PUBLIC
    # Older projects whose address now serves this project's home page.
    formerly: list[Entry] = field(default_factory=list)
    folded_into: Entry | None = None  # counted as that project; no row of its own
    merged_into: Entry | None = None  # its address serves a part of that project


def _parallel(
    function: Callable[[T], R], items: list[T], workers: int, label: str
) -> list[R]:
    """Run ``function`` on every item in threads; log how long it took."""
    if not items:
        return []
    LOG.info("%s: %d items", label, len(items))
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=workers) as executor:
        results = list(executor.map(function, items))
    LOG.info("%s: done in %.0fs", label, time.monotonic() - started)
    return results


def prepare_entries(projects: list[RtdProject], config: Config) -> list[Entry]:
    """Apply opt-out/opt-in rules and overrides before any network access."""
    entries = []
    for project in projects:
        override = config.override_for(project.slug)
        owner, name, host = project.repo_owner, project.repo_name, project.repo_host
        manual: list[str] = []
        if override and override.repo:
            host = GITHUB
            owner, _, name = override.repo.partition("/")
            manual.append("repository")
        full = f"{owner}/{name}" if owner and name else None
        if host != GITHUB or not is_safe_repo(owner, name):
            owner = name = None
        entry = Entry(project, owner, name, override=override, manual=manual)
        if config.exclusion(project.slug, full):
            entry.reason = "opted_out"
        elif not config.is_included(project.slug, full):
            entry.reason = "not_included"
        elif not (owner and name):
            entry.reason = "unsupported_host"
        entries.append(entry)
    return entries


def _inspect(entry: Entry, services: Services) -> None:
    info = entry.info
    assert info is not None  # noqa: S101 - only called for visible repositories
    if not info.head_oid:
        entry.error = "The repository has no commits on its default branch"
        return
    try:
        files = RepoFiles(services.github, info.owner, info.name, info.head_oid)
        rtd_yaml = read_rtd_yaml(files, entry.project.readthedocs_yaml_path)
        override = entry.override
        docs = locate_docs(
            files, rtd_yaml=rtd_yaml, override=override.docs_path if override else None
        )
        if override and override.docs_path:
            entry.manual.append("docs path")
        stack = detect_stack(
            files,
            docs,
            services.upstream,
            latest=services.latest_stack,
            correct=services.config.correct_known_version_issues,
        )
        entry.inspection = Inspection(
            docs, stack, analyse_repo(files, docs, rtd_yaml), files
        )
    except (GitHubError, FetchError) as error:
        entry.error = str(error)[:ERROR_NOTE_LENGTH]
        if not entry.private:
            LOG.warning("%s: %s", entry.project.slug, entry.error)


@dataclass
class Services:
    """Shared clients for one pipeline run."""

    config: Config
    github: GitHub
    upstream: Upstream
    catalogue: Catalogue | None
    latest_stack: str | None
    rtd: RtdClient | None = None  # build dates of confirmed proxied projects


@dataclass(frozen=True)
class ProcessedProjects:
    """Public records and the count of previously visible projects now missing."""

    records: list[dict[str, Any]]
    visibility_losses: int


def _proxy_urls(
    private: list[Entry], public: list[Entry], config: Config, *, discover: bool
) -> dict[str, list[tuple[str, LiveResult | None]]]:
    """Addresses that may show each private project, with a page already fetched.

    An older public project that redirects to the private one gives the home
    page of the private one (its page, or the page minus the path it was served
    at). With ``discover``, the ``conf.py`` of the private project's repository
    gives its published address too (``ogp_site_url`` or ``html_baseurl``).
    Only addresses on the proxy domains are kept.
    """
    wanted = {entry.project.slug for entry in private}
    urls: dict[str, list[tuple[str, LiveResult | None]]] = {}
    for entry in public:
        live = entry.live
        if live is None or not live.ok or live.served_by not in wanted:
            continue
        root = root_url(live)
        if root and config.is_proxy_url(root):
            urls.setdefault(live.served_by, []).append(
                (root, live if live.at_root else None)
            )
    if discover:
        for entry in private:
            repo = entry.inspection.repo_ulwazi
            site = repo.site_url if repo else None
            if site and config.is_proxy_url(site):
                urls.setdefault(entry.project.slug, []).append((site, None))
    return urls


def _subproject_urls(private: list[Entry], config: Config) -> list[str]:
    """Addresses of the sphinx-multiproject projects in the candidates' repositories.

    One folder builds several RTD projects; the page served at each address
    tells which of them it belongs to.
    """
    return [
        url
        for entry in private
        if (repo := entry.inspection.repo_ulwazi)
        for url in repo.subproject_urls
        if config.is_proxy_url(url)
    ]


def _guesses(entry: Entry, config: Config) -> list[str]:
    """Addresses a project may have on the proxy domains, by convention.

    The Sphinx Stack ``slug`` is the path of the documentation on the
    RTD-proxy (``conf.py`` may give no address at all, only
    ``READTHEDOCS_CANONICAL_URL``), and many projects are published under
    their RTD name without the organization prefix
    (``canonical-starflow`` at ``documentation.ubuntu.com/starflow/``).
    """
    repo = entry.inspection.repo_ulwazi
    prefix = f"{config.rtd_organization}-" if config.rtd_organization else ""
    paths = [*(repo.slugs if repo else []), entry.project.slug.removeprefix(prefix)]
    urls = [
        f"https://{domain}/{path}/"
        for path in dict.fromkeys(paths)
        for domain in config.proxy_domains
    ]
    return urls[:MAX_GUESSES]


def promote_proxied(
    private: list[Entry], public: list[Entry], config: Config, *, discover: bool
) -> list[Entry]:
    """Return the private projects that an anonymous visit shows on the RTD-proxy.

    Addresses come from redirects and ``conf.py`` first. With ``discover``,
    the candidates still unconfirmed get a second round of addresses guessed
    from their ``slug`` and name. A page confirms the candidate that served
    it, whichever candidate the address came from. The others are left out
    without a trace: nothing about them is logged.
    """
    by_slug = {entry.project.slug: entry for entry in private}
    urls = _proxy_urls(private, public, config, discover=discover)
    confirmed: dict[str, LiveResult] = {}
    fetched: set[str] = set()

    def fetch(addresses: list[str], label: str) -> None:
        distinct = [url for url in dict.fromkeys(addresses) if url not in fetched]
        fetched.update(distinct)
        for result in _parallel(check_live, distinct, LIVE_WORKERS, label):
            slug = result.served_by
            if (
                slug in by_slug
                and slug not in confirmed
                and confirms(result, slug, config)
            ):
                confirmed[slug] = result

    to_fetch: list[str] = []
    for slug, options in urls.items():
        reused = next((r for _, r in options if confirms(r, slug, config)), None)
        if reused is not None:
            confirmed[slug] = reused
            continue
        distinct = list(dict.fromkeys(url for url, _ in options))
        to_fetch.extend(distinct[:MAX_PROXY_URLS])
    if discover:
        to_fetch.extend(_subproject_urls(private, config))
    fetch(to_fetch, "Confirming RTD-proxy sites")
    if discover:
        fetch(
            [
                url
                for entry in private
                if entry.project.slug not in confirmed
                for url in _guesses(entry, config)
            ],
            "Guessing RTD-proxy addresses",
        )

    promoted = []
    for slug, result in confirmed.items():
        entry = by_slug[slug]
        entry.private = False
        entry.access = ACCESS_PROXIED
        entry.live = result
        entry.project = dataclasses.replace(
            entry.project, docs_url=without_query(result.final_url or "")
        )
        promoted.append(entry)
    LOG.info(
        "%d private projects are public through the RTD-proxy and included "
        "(%d others stay out)",
        len(promoted),
        len(private) - len(promoted),
    )
    return promoted


def _build_versions(entry: Entry) -> tuple[str | None, ...]:
    """Return the version slugs whose build date should be queried in ``process``."""
    project, live = entry.project, entry.live
    if project.last_build_at is not None or entry.folded_into is not None:
        return ()
    live_version = (
        live.served_version
        if live and live.ok and live.served_by == project.slug
        else None
    )
    if entry.access == ACCESS_PROXIED:
        candidates = tuple(
            dict.fromkeys(
                v for v in (live_version, project.default_version) if v is not None
            )
        )
        return candidates or (None,)
    if live_version and live_version != project.default_version:
        return (live_version,)
    return ()


def _fetch_builds(entries: list[Entry], rtd: RtdClient | None) -> None:
    """Read missing build dates for proxied or version-redirected projects."""
    if rtd is None:
        return
    for entry in entries:
        project = entry.project
        for version in _build_versions(entry):
            try:
                build = rtd.last_successful_build(project.slug, version)
            except (RtdError, FetchError):
                LOG.debug("A build date of a project is unavailable")
                break
            if build:
                entry.project = dataclasses.replace(
                    project, last_build_at=build[0], last_build_commit=build[1]
                )
                break


def resolve_redirects(entries: list[Entry], config: Config) -> tuple[int, int, int]:
    """Handle projects whose documentation address leads elsewhere.

    The live check records which RTD project served the page readers end up
    on, and at which path. When that is another listed project:

    - at its home page, the project is *folded* into it: counted once, as the
      project that is really published, which lists it as "formerly";
    - at another page, the project is *merged* into it: it keeps a row, out of
      scope, and the other project is counted once.

    A redirect that ends on a missing page is an error. A serving project that
    is not listed (private and unconfirmed, or outside the organization) is
    never named. Returns the numbers folded, merged and broken.
    """
    listed = {e.project.slug: e for e in entries if e.reason != "dropped"}

    def server(entry: Entry) -> Entry | None:
        live = entry.live
        slug = live.served_by if live and live.ok else None
        target = listed.get(slug) if slug else None
        if target is entry or (target is not None and target.reason in NOT_TRACKED):
            return None
        return target

    folded = merged = broken = 0
    for entry in listed.values():
        if entry.reason in NOT_TRACKED or entry.access == ACCESS_PROXIED:
            continue
        live = entry.live
        slug = entry.project.slug
        if (
            live is not None
            and live.not_found
            and redirected_away(live, slug, entry.project.docs_url)
        ):
            entry.error = broken_redirect_note(live, config, set(listed))
            broken += 1
            continue
        target, seen = server(entry), {slug}
        at_root = bool(live and live.at_root)
        # Follow a chain (A -> B -> C) to the project that is really published.
        while target is not None and (onward := server(target)) is not None:
            seen.add(target.project.slug)
            if onward.project.slug in seen:
                target = None  # a loop: trust neither side
                break
            at_root = at_root and bool(target.live and target.live.at_root)
            target = onward
        if target is None or live is None:
            continue
        if at_root:
            entry.folded_into = target
            target.formerly.append(entry)
            folded += 1
        else:
            entry.merged_into = target
            merged += 1
    return folded, merged, broken


def _apply_pins(entry: Entry, stack: StackResult) -> None:
    override = entry.override
    if override and override.sphinx_stack:
        stack.detected, stack.kind = True, "released"
        stack.version = override.sphinx_stack
        stack.corrected = False
        entry.manual.append("Sphinx Stack version")
        stack.evidence.append(
            Evidence("Manual override", f"Version pinned to {override.sphinx_stack}")
        )


def _record(
    entry: Entry, services: Services, previous: dict[str, Any], today: dt.date
) -> dict[str, Any]:
    project, info = entry.project, entry.info
    stack = entry.inspection.stack
    _apply_pins(entry, stack)
    stack.is_latest = bool(stack.version and stack.version == services.latest_stack)
    reason = entry.reason
    note = None
    target = entry.merged_into
    if target is not None:
        reason = "merged"
    elif entry.error:
        reason, note = "error", entry.error
    elif reason is None and info is not None and info.archived:
        reason = "archived"

    built_at = parse_timestamp(project.last_build_at)
    live = entry.live
    if live and live.ok and live.served_by and live.served_by != project.slug:
        live = LiveResult(
            checked=True, error="The documentation URL serves another project"
        )
    pinned = entry.override.ulwazi if entry.override else None
    if pinned:
        entry.manual.append("Ulwazi version")
    if target is not None:
        # The live page belongs to the other project: it says nothing about
        # this one, which publishes nothing of its own.
        ulwazi = UlwaziResult(live_checked=True, live_ok=True)
    else:
        ulwazi = resolve_ulwazi(
            entry.inspection.repo_ulwazi,
            live,
            services.catalogue,
            built_at=built_at,
            pinned=pinned,
        )
    if reason is None and not stack.detected and not ulwazi.uses:
        reason = "not_sphinx_stack"
    if ulwazi.uses:
        ulwazi.since = _since(entry, previous, today)

    docs = entry.inspection.docs
    files = entry.inspection.files
    build_repo_visible = (
        info is not None
        and project.repo_host == GITHUB
        and entry.owner == project.repo_owner
        and entry.name == project.repo_name
    )
    return {
        "slug": project.slug,
        "name": project.name,
        "docs_url": project.docs_url,
        "repo": {
            "url": info.url if info else None,
            "label": _label(entry),
            "host": GITHUB if info else None,
            "default_branch": info.default_branch if info else None,
            "docs_path": docs.path if docs else None,
            "docs_url": files.url(docs.path, kind="tree") if docs and files else None,
            "archived": bool(info and info.archived),
        },
        "access": entry.access,
        "formerly": [
            _reference(item)
            for item in sorted(entry.formerly, key=lambda e: e.project.name.lower())
        ],
        "scope": {
            "reason": reason,
            "note": note,
            "merged_into": _reference(target) if target is not None else None,
        },
        "sphinx_stack": {
            **_without(dataclasses.asdict(stack), "evidence"),
        },
        "ulwazi": {
            **_without(dataclasses.asdict(ulwazi), "evidence"),
            "primary_checksum": live.assets.get(PRIMARY_ASSET) if live else None,
        },
        "activity": {
            "last_build_at": project.last_build_at,
            "last_build_commit": project.last_build_commit
            if build_repo_visible
            else None,
            "docs_last_commit_at": entry.docs_commit_at,
            "head_commit": info.head_oid if info else None,
            "head_commit_at": info.head_date if info else None,
        },
        "manual": sorted(set(entry.manual)),
        "evidence": [
            dataclasses.asdict(item)
            for item in [*stack.evidence, *_redirect_evidence(entry), *ulwazi.evidence]
        ],
    }


def _reference(entry: Entry) -> dict[str, str]:
    project = entry.project
    return {"slug": project.slug, "name": project.name, "docs_url": project.docs_url}


def _since(entry: Entry, previous: dict[str, Any], today: dt.date) -> str | None:
    """When the project started to use Ulwazi, as far as the history tells.

    A project seen for the first time (a newly confirmed proxied one) keeps
    the date of a project folded into it: the switch of address is not an
    adoption.
    """
    before = previous.get(entry.project.slug, {}).get("ulwazi", {})
    if before:
        return before.get("since") or (
            today.isoformat() if not before.get("uses") else None
        )
    return next(
        (
            since
            for item in entry.formerly
            if (
                since := previous.get(item.project.slug, {})
                .get("ulwazi", {})
                .get("since")
            )
        ),
        None,
    )


def _same_repo(one: Entry, other: Entry) -> bool:
    return bool(
        one.info
        and other.info
        and (one.info.owner.lower(), one.info.name.lower())
        == (other.info.owner.lower(), other.info.name.lower())
    )


def _redirect_evidence(entry: Entry) -> list[Evidence]:
    evidence = []
    if entry.access == ACCESS_PROXIED:
        evidence.append(
            Evidence(
                "RTD-proxy",
                "The Read the Docs project is private, but its documentation is "
                f"public at {entry.project.docs_url}, and the page names this project",
                entry.project.docs_url,
            )
        )
    for item in sorted(entry.formerly, key=lambda e: e.project.name.lower()):
        origin = (
            "built from the same repository"
            if _same_repo(entry, item)
            else f"built from {_label(item) or 'another repository'}"
        )
        evidence.append(
            Evidence(
                "Formerly",
                f"{item.project.name} ({item.project.slug}) redirects here and is "
                f"counted as this project ({origin})",
                item.project.docs_url,
            )
        )
    target = entry.merged_into
    if target is not None:
        path = entry.live.served_path if entry.live and not entry.live.at_root else None
        evidence.append(
            Evidence(
                "Merged",
                f"The documentation URL now serves {path or 'a page'} of "
                f"{target.project.name} ({target.project.slug}), which is counted "
                "instead",
                entry.live.final_url if entry.live else target.project.docs_url,
            )
        )
    return evidence


def _label(entry: Entry) -> str | None:
    info = entry.info
    return f"{info.owner}/{info.name}" if info else None


def _without(data: dict[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in data.items() if key not in keys}


def _private_entries(
    candidates: list[RtdProject], public: list[Entry], config: Config
) -> list[Entry]:
    """Proxy candidates that may be inspected: tracked, on GitHub, not listed."""
    listed = {entry.project.slug for entry in public}
    entries = []
    for entry in prepare_entries(candidates, config):
        if entry.reason is not None or entry.project.slug in listed:
            continue
        entry.private = True
        entries.append(entry)
    return entries


def _docs_commit_dates(entries: list[Entry], github: GitHub) -> None:
    located = [
        (e.info.owner, e.info.name, e.info.head_oid, e.inspection.docs.path)
        for e in entries
        if e.info and e.info.head_oid and e.inspection.docs
    ]
    if not located:
        return
    dates = github.docs_commit_dates(located)
    for entry in entries:
        if entry.info and entry.info.head_oid and entry.inspection.docs:
            key = (
                entry.info.owner,
                entry.info.name,
                entry.info.head_oid,
                entry.inspection.docs.path,
            )
            entry.docs_commit_at = dates.get(key)


def process_projects(
    projects: list[RtdProject],
    services: Services,
    *,
    previous: dict[str, Any],
    today: dt.date,
    live: bool = True,
    candidates: list[RtdProject] | None = None,
    discover: bool = True,
) -> ProcessedProjects:
    """Run the detections and count visibility losses among known projects.

    ``candidates`` are private RTD projects that may be public through the
    RTD-proxy. Only those an anonymous visit confirms get a record. With
    ``discover`` (full runs), the ``conf.py`` of each candidate's repository is
    a source of addresses too; otherwise only redirects of the listed projects
    are followed.
    """
    config = services.config
    entries = prepare_entries(projects, config)
    checks = live and config.live_site_checks
    private = (
        _private_entries(candidates or [], entries, config)
        if checks and config.include_proxied
        else []
    )

    all_entries = [*entries, *private]
    infos = services.github.repo_infos(
        [(e.owner, e.name) for e in all_entries if e.owner and e.name]
    )
    for entry in all_entries:
        if not (entry.owner and entry.name):
            continue
        info = infos.get((entry.owner, entry.name))
        if info is None or info.private:
            if entry.reason is None:
                entry.reason = "dropped"
        else:
            entry.info = info
            if entry.reason is None and info.archived:
                entry.reason = "archived"
    dropped_entries = [e for e in all_entries if e.reason == "dropped"]
    LOG.info("%d project repositories are private or unavailable", len(dropped_entries))
    # A proxy candidate needs a public repository; the others are forgotten.
    private = [e for e in private if e.info is not None]

    inspect_list = [e for e in all_entries if e.info and e.reason is None]
    _parallel(
        lambda e: _inspect(e, services),
        inspect_list,
        WORKERS,
        "Inspecting repositories",
    )

    if checks:
        checkable = [e for e in entries if e.reason not in (*NOT_TRACKED, "dropped")]
        results = _parallel(
            lambda e: check_live(e.project.docs_url),
            checkable,
            LIVE_WORKERS,
            "Checking live sites",
        )
        for entry, result in zip(checkable, results, strict=True):
            entry.live = result
        if private:
            promoted = promote_proxied(private, entries, config, discover=discover)
            entries.extend(promoted)
        folded, merged, broken = resolve_redirects(entries, config)
        _fetch_builds(entries, services.rtd)
        LOG.info(
            "Redirects: %d projects counted as the project they redirect to, "
            "%d merged into a part of another project, %d broken",
            folded,
            merged,
            broken,
        )
    _docs_commit_dates(
        [e for e in entries if e.reason is None and e.folded_into is None],
        services.github,
    )

    records = [
        _record(entry, services, previous, today)
        for entry in entries
        if entry.reason != "dropped" and entry.folded_into is None
    ]
    visibility_losses = sum(
        record.get("repo", {}).get("host") == GITHUB
        and record.get("scope", {}).get("reason") not in NOT_TRACKED
        for entry in dropped_entries
        if (record := previous.get(entry.project.slug))
    )
    return ProcessedProjects(records, visibility_losses)


def _check_publication(
    processed: ProcessedProjects,
    payload: dict[str, Any],
    data_dir: Path,
    max_error_ratio: float,
    *,
    partial: bool,
) -> None:
    """Keep the previous snapshot and history if the new results are unreliable."""
    losses = processed.visibility_losses
    if losses:
        LOG.warning(
            "Could not verify repositories of %d previously visible projects", losses
        )
    failures = payload["summary"]["errors"] + losses
    attempted = losses + sum(
        r["scope"]["reason"] not in (*NOT_TRACKED, "unsupported_host")
        for r in processed.records
    )
    ratio = failures / attempted if attempted else 0.0
    if not partial and not processed.records:
        refusal = "No public project records remained after processing"
    elif ratio > max_error_ratio:
        refusal = f"{failures} of {attempted} projects failed ({ratio:.0%} > {max_error_ratio:.0%})"
    else:
        return
    rejected = data_dir / REJECTED_FILE
    write_json(rejected, payload)
    raise PublishRefusedError(f"{refusal}. Previous data was kept. See {rejected}")


def run(  # noqa: PLR0913
    *,
    config: Config,
    data_dir: Path,
    cache_dir: Path | None,
    github_token: str | None,
    only: list[str] | None = None,
    limit: int | None = None,
    live: bool = True,
    today: dt.date | None = None,
    private_file: Path | None = None,
    rtd: RtdClient | None = None,
) -> dict[str, Any]:
    """Process ``rtd-projects.json`` and write ``adoption.json`` and the history.

    ``private_file`` lists the private projects that may be public through
    the RTD-proxy (written by ``detect``; local only). ``rtd`` reads the build
    dates of the confirmed ones.
    """
    today = today or dt.datetime.now(dt.UTC).date()
    _, projects = read_rtd_projects(data_dir / "rtd-projects.json")
    if only:
        projects = [p for p in projects if p.slug in set(only)]
    if limit:
        projects = projects[:limit]
    if not projects:
        raise DataError("No projects to process")
    candidates: list[RtdProject] = []
    if private_file is not None and private_file.is_file():
        _, candidates = read_rtd_projects(private_file)
    elif config.include_proxied:
        LOG.info(
            "No list of private projects (run 'detect' with RTD_TOKEN): "
            "projects published through the RTD-proxy are not included"
        )

    cache = Cache(cache_dir)
    github = GitHub(github_token, cache)
    upstream = Upstream(github, config.sphinx_stack_repo)
    catalogue: Catalogue | None = None
    try:
        catalogue = Catalogue.load(cache, config.ulwazi_package)
    except (FetchError, KeyError, ValueError) as error:
        LOG.warning("Ulwazi release fingerprints unavailable: %s", error)
    services = Services(config, github, upstream, catalogue, upstream.latest(), rtd)

    previous_path = data_dir / ADOPTION_FILE
    previous: dict[str, Any] = {}
    if previous_path.is_file():
        previous = {p["slug"]: p for p in read_json(previous_path).get("projects", [])}

    partial = bool(only or limit)
    processed = process_projects(
        projects,
        services,
        previous=previous,
        today=today,
        live=live,
        candidates=candidates,
        discover=not partial,
    )
    records = processed.records
    latest_ulwazi = catalogue.latest_version if catalogue else None
    summary = summarize(
        records,
        latest_stack=services.latest_stack,
        latest_ulwazi=latest_ulwazi,
        today=today,
    )

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "tracking_mode": config.mode,
        "summary": summary,
        "projects": sorted(records, key=lambda r: r["name"].lower()),
    }
    _check_publication(
        processed, payload, data_dir, config.max_error_ratio, partial=partial
    )
    if partial:
        out = data_dir / "adoption.partial.json"
        write_json(out, payload)
        LOG.info("Partial run (--only/--limit): wrote %s, history untouched", out)
        return payload
    history = update_history(data_dir / HISTORY_FILE, summary)
    summary["deltas"] = deltas(summary, history, today=today)
    write_json(previous_path, payload)
    LOG.info(
        "Wrote %s: %d projects, %d in scope, %.1f%% on Ulwazi (%d GitHub API calls)",
        previous_path,
        summary["total"],
        summary["in_scope"],
        summary["ulwazi_percent"],
        github.api_calls,
    )
    return payload


__all__ = ["PublishRefusedError", "in_scope", "run"]
