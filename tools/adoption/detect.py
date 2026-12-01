"""Layer 1: list the public Read the Docs projects and their repositories."""

from __future__ import annotations

import csv
import datetime as dt
import json
import logging
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urljoin, urlparse

from tools.adoption import SCHEMA_VERSION
from tools.adoption.config import DataError, RtdProject, write_json
from tools.adoption.net import FetchError, RateLimiter, request, same_origin

# --- Normalizing Read the Docs records ---------------------------------------

_SCP_LIKE = re.compile(r"^(?:[\w.-]+@)?(?P<host>[\w.-]+):(?P<path>[^/].*)$")


def pick(record: dict[str, Any], *names: str) -> Any:  # noqa: ANN401
    """Return the first non-empty value among ``names`` (dotted names are nested)."""
    for name in names:
        value: Any = record
        for part in name.split("."):
            value = value.get(part) if isinstance(value, dict) else None  # pyright: ignore[reportUnknownMemberType]
        if value not in (None, ""):
            return value
    return None


def parse_repo_url(url: str | None) -> tuple[str, str | None, str | None] | None:
    """Split a repository URL into ``(host, owner, name)``.

    Understands https, ``git://``, ``ssh://`` and scp-like (``git@host:o/r``)
    URLs. ``owner`` and ``name`` are ``None`` unless the path has two segments.
    """
    if not url:
        return None
    text = url.strip()
    host: str
    path: str
    if "://" in text:
        parsed = urlparse(text)
        host, path = (parsed.hostname or ""), parsed.path
    else:
        match = _SCP_LIKE.match(text)
        if not match:
            return None
        host, path = match["host"], match["path"]
    host = host.lower().removeprefix("www.")
    if not host:
        return None
    segments = [
        part for part in path.removesuffix("/").removesuffix(".git").split("/") if part
    ]
    if len(segments) == 2:  # noqa: PLR2004
        return host, segments[0], segments[1]
    return host, None, None


def project_from_record(record: dict[str, Any], *, base_url: str) -> RtdProject | None:
    """Build a project from an API item or a flat (CSV/JSON export) record."""
    slug = pick(record, "slug", "project_slug", "project")
    if not slug:
        return None
    slug = str(slug).strip()
    repo_raw = pick(
        record,
        "repository.url",
        "repository_url",
        "repo_url",
        "repository",
        "repo",
    )
    parsed = parse_repo_url(str(repo_raw)) if repo_raw else None
    repo_url = repo_host = repo_owner = repo_name = None
    if parsed:
        repo_host, repo_owner, repo_name = parsed
        repo_url = (
            f"https://{repo_host}/{repo_owner}/{repo_name}"
            if repo_owner and repo_name
            else f"https://{repo_host}/"
        )
    docs_url = pick(
        record,
        "urls.documentation",
        "docs_url",
        "documentation_url",
        "documentation",
        "url",
    )
    if not docs_url:
        docs_url = (
            f"https://{slug}.readthedocs.io/"
            if "readthedocs.org" in base_url
            else f"https://{slug}.readthedocs-hosted.com/"
        )
    language = pick(record, "language.code", "language")
    return RtdProject(
        slug=slug,
        name=str(pick(record, "name", "project_name") or slug).strip(),
        docs_url=str(docs_url).replace("http://", "https://", 1),
        repo_url=repo_url,
        repo_host=repo_host,
        repo_owner=repo_owner,
        repo_name=repo_name,
        default_branch=pick(record, "default_branch"),
        readthedocs_yaml_path=pick(record, "readthedocs_yaml_path"),
        language=str(language) if language else None,
        subproject_of=_slug_of(pick(record, "subproject_of")),
        default_version=_text(pick(record, "default_version")),
    )


def _text(value: Any) -> str | None:  # noqa: ANN401
    return str(value) if value not in (None, "") else None


def _slug_of(value: Any) -> str | None:  # noqa: ANN401
    """Older API versions embed the parent project; newer ones give the slug."""
    if isinstance(value, dict):
        value = value.get("slug")  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
    return str(value) if value else None  # pyright: ignore[reportUnknownArgumentType]


def is_translation(record: dict[str, Any]) -> bool:
    """Return True for translations, which are folded into their parent project."""
    return pick(record, "translation_of") is not None


def is_public(record: dict[str, Any], *, base_url: str, assume_public: bool) -> bool:
    """Decide whether a project is public on Read the Docs.

    ``privacy_level`` exists only on Read the Docs Business. A record without it
    counts as public on Read the Docs Community (everything there is public) or
    when the caller explicitly vouches for the data; otherwise it is dropped.
    """
    level = pick(record, "privacy_level")
    if level is not None:
        return str(level).lower() == "public"
    return assume_public or "readthedocs.org" in base_url


LOG = logging.getLogger("adoption")

# --- Read the Docs API -------------------------------------------------------

# Read the Docs allows 60 authenticated requests per minute.
MIN_INTERVAL = 1.05

PAGE_SIZE = 100

BUILD_PAGE_SIZE = 100

MAX_BUILD_PAGES = 10

LOG_EVERY = 50  # projects between two progress lines

_COMMIT_SHA = re.compile(r"^[0-9a-f]{40}$", re.IGNORECASE)


def _matching_build(
    results: list[dict[str, Any]], version: str | None
) -> tuple[str, str | None] | None:
    """Return ``(finished, commit)`` of the first successful build for ``version``."""
    for build in results:
        if not build.get("success") or not build.get("finished"):
            continue
        if version and _slug_of(build.get("version")) != version:
            continue
        return str(build["finished"]), _text(build.get("commit"))
    return None


class RtdError(Exception):
    """Raised when the Read the Docs API cannot be used."""


class RtdClient:
    """Minimal API v3 client with rate limiting."""

    def __init__(self, base_url: str, token: str) -> None:
        self.base_url = base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Token {token}",
            "Accept": "application/json",
        }
        self._limiter = RateLimiter(MIN_INTERVAL)

    def _get(self, url: str) -> dict[str, Any]:
        if not same_origin(url, self.base_url):
            raise RtdError(f"Refusing Read the Docs URL outside {self.base_url}")
        try:
            response = request(url, headers=self._headers, limiter=self._limiter)
        except FetchError as error:
            raise RtdError(
                f"Read the Docs request failed for {self.base_url}"
            ) from error
        if response.status in (401, 403):
            raise RtdError(
                f"Read the Docs refused the token (HTTP {response.status}) for {self.base_url}"
            )
        if not response.ok:
            raise RtdError(
                f"Read the Docs returned HTTP {response.status} for {self.base_url}"
            )
        try:
            data = response.json()
        except ValueError as error:
            raise RtdError(f"Invalid JSON response from {self.base_url}") from error
        if not isinstance(data, dict):
            raise RtdError(f"Unexpected response from {self.base_url}")
        return data  # pyright: ignore[reportUnknownVariableType]

    def list_projects(self, organization: str) -> Iterator[dict[str, Any]]:
        """Yield every project item, following pagination."""
        path = (
            f"/api/v3/organizations/{quote(organization, safe='')}/projects/"
            if organization
            else "/api/v3/projects/"
        )
        url: str | None = f"{self.base_url}{path}?{urlencode({'limit': PAGE_SIZE})}"
        while url:
            page = self._get(url)
            yield from page.get("results", [])
            next_url = page.get("next")
            url = urljoin(self.base_url + "/", next_url) if next_url else None

    def detail(self, slug: str) -> dict[str, Any]:
        """Fetch project details, which can include private metadata."""
        return self._get(f"{self.base_url}/api/v3/projects/{quote(slug, safe='')}/")

    def _version_detail(self, slug: str, version: str) -> dict[str, Any]:
        encoded_slug = quote(slug, safe="")
        encoded_version = quote(version, safe="")
        return self._get(
            f"{self.base_url}/api/v3/projects/{encoded_slug}/versions/{encoded_version}/"
        )

    def _build_for_commit(
        self, encoded_slug: str, version: str, commit: str
    ) -> tuple[str, str | None] | None:
        query = urlencode(
            {"limit": BUILD_PAGE_SIZE, "running": "false", "commit": commit.lower()}
        )
        page = self._get(
            f"{self.base_url}/api/v3/projects/{encoded_slug}/builds/?{query}"
        )
        return _matching_build(page.get("results") or [], version)

    def last_successful_build(
        self, slug: str, version: str | None
    ) -> tuple[str, str | None] | None:
        """Return ``(finished, commit)`` of the newest successful build, if any.

        The project builds endpoint mixes all versions and pull-request previews,
        so active repositories can push ``version`` past the first page. When
        page 1 misses and more pages exist, inspect the version resource first
        (stopping early if ``built`` is false, or querying its commit directly
        when ``identifier`` is a commit SHA) before paginating further.
        """
        encoded = quote(slug, safe="")
        query = urlencode({"limit": BUILD_PAGE_SIZE, "running": "false"})
        first_url = f"{self.base_url}/api/v3/projects/{encoded}/builds/?{query}"
        page = self._get(first_url)
        if found := _matching_build(page.get("results") or [], version):
            return found
        next_url = page.get("next")
        if not next_url:
            return None
        if version:
            try:
                detail = self._version_detail(slug, version)
            except RtdError:
                detail = {}
            if detail.get("built") is False:
                return None
            identifier = _text(detail.get("identifier"))
            if identifier and _COMMIT_SHA.fullmatch(identifier):
                try:
                    if found := self._build_for_commit(encoded, version, identifier):
                        return found
                except RtdError:
                    pass
        seen = {first_url}
        for _ in range(MAX_BUILD_PAGES - 1):
            if not next_url:
                break
            resolved = urljoin(self.base_url + "/", str(next_url))
            if resolved in seen:
                break
            seen.add(resolved)
            page = self._get(resolved)
            if found := _matching_build(page.get("results") or [], version):
                return found
            next_url = page.get("next")
        return None

    def version_privacy(self, slug: str, version: str) -> str | None:
        """Return the ``privacy_level`` of one version (Business only)."""
        level = self._version_detail(slug, version).get("privacy_level")
        return None if level is None else str(level)


def docs_are_public(client: RtdClient, item: dict[str, Any]) -> bool:
    """Return True when a private project serves its default version publicly.

    On Read the Docs Business the project's ``privacy_level`` and each
    version's ``privacy_level`` are separate settings. A project can be private
    in the dashboard while its documentation is public (Ulwazi's own docs are
    set up like this). Any doubt, including an API error, counts as private.
    """
    if str(pick(item, "privacy_level") or "").lower() != "private":
        return False
    slug, version = pick(item, "slug"), pick(item, "default_version")
    if not slug or not version:
        return False
    try:
        level = client.version_privacy(str(slug), str(version))
    except RtdError as error:
        LOG.debug("Version privacy unknown, treating the project as private: %s", error)
        return False
    return str(level or "").lower() == "public"


def _load_detail(client: RtdClient, item: dict[str, Any]) -> dict[str, Any] | None:
    if "privacy_level" in item or "readthedocs_yaml_path" in item:
        return item
    slug = pick(item, "slug")
    if not slug:
        return None
    try:
        return {**item, **client.detail(str(slug))}
    except RtdError as error:
        LOG.debug("Project detail unavailable, skipping: %s", error)
        return None


def _load_build(
    client: RtdClient, slug: str, version: str | None
) -> tuple[str, str | None] | None:
    try:
        return client.last_successful_build(slug, version)
    except RtdError as error:
        LOG.debug("Build date of %s unavailable: %s", slug, error)
        return None


def detect_from_api(
    client: RtdClient,
    organization: str,
    *,
    include_builds: bool = True,
    assume_public: bool = False,
    limit: int | None = None,
    private_candidates: list[RtdProject] | None = None,
) -> list[RtdProject]:
    """List public projects. Private projects are dropped and never named.

    When ``private_candidates`` is a list, private projects built from a GitHub
    repository are added to it: their documentation may still be public
    through the RTD-proxy (see :mod:`tools.adoption.pipeline`). The caller must keep
    that list out of every published file.
    """
    projects: dict[str, RtdProject] = {}
    private = translations = public_docs = 0
    everything = list(client.list_projects(organization))
    # Every request waits for the rate limit (about one a second), and each
    # project needs one or two of them, so this phase is the slow one.
    LOG.info("Reading %d Read the Docs projects", len(everything))
    for position, listed in enumerate(everything, start=1):
        if position % LOG_EVERY == 0:
            LOG.info("Read %d of %d projects", position, len(everything))
        if is_translation(listed):
            translations += 1
            continue
        item = _load_detail(client, listed)
        if item is None:
            private += 1
            continue
        if not is_public(item, base_url=client.base_url, assume_public=assume_public):
            if not docs_are_public(client, item):
                private += 1
                if private_candidates is not None:
                    candidate = project_from_record(item, base_url=client.base_url)
                    if candidate and candidate.repo_host == "github.com":
                        private_candidates.append(candidate)
                continue
            public_docs += 1
        project = project_from_record(item, base_url=client.base_url)
        if project is None:
            continue
        if include_builds and (
            build := _load_build(client, project.slug, pick(item, "default_version"))
        ):
            project.last_build_at, project.last_build_commit = build
        projects[project.slug] = project
        if limit and len(projects) >= limit:
            break
    LOG.info(
        "Detected %d public projects (%d private projects with public docs "
        "included, %d translations folded, %d non-public skipped)",
        len(projects),
        public_docs,
        translations,
        private,
    )
    return list(projects.values())


def parse_timestamp(value: str | None) -> dt.datetime | None:
    """Parse an ISO-8601 timestamp (``Z`` or an offset) into an aware datetime."""
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=dt.UTC)


# --- Import from an exported file --------------------------------------------


def _records(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".json":
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("results") or data.get("projects") or []  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        if not isinstance(data, list):
            raise DataError(f"{path}: expected a JSON list of projects")
        return [item for item in data if isinstance(item, dict)]  # pyright: ignore[reportUnknownVariableType]
    return [
        {
            key.strip().lower().replace(" ", "_"): value
            for key, value in row.items()
            if key
        }
        for row in csv.DictReader(text.splitlines())
    ]


def detect_from_file(
    path: Path,
    *,
    base_url: str,
    assume_public: bool = False,
    limit: int | None = None,
) -> list[RtdProject]:
    """Read projects from ``path``; only public, non-translation rows are kept.

    A row without a ``privacy_level`` is dropped unless ``assume_public`` is set,
    so an export that does not say which projects are private cannot leak them.
    """
    projects: dict[str, RtdProject] = {}
    skipped = 0
    for record in _records(path):
        if is_translation(record) or not is_public(
            record, base_url=base_url, assume_public=assume_public
        ):
            skipped += 1
            continue
        project = project_from_record(record, base_url=base_url)
        if project is None:
            skipped += 1
            continue
        projects[project.slug] = project
        if limit and len(projects) >= limit:
            break
    LOG.info("Imported %d public projects (%d rows skipped)", len(projects), skipped)
    return list(projects.values())


# --- Output ------------------------------------------------------------------

RTD_PROJECTS_FILE = "rtd-projects.json"

# Private projects that may be published through the RTD-proxy. This file is
# local only: it is written outside the data folder (which is published) and
# outside the cache (which CI shares between workflows).
PRIVATE_CANDIDATES_FILE = "rtd-private.json"


def write_rtd_projects(path: Path, projects: list[RtdProject], *, source: str) -> None:
    """Write the local RTD inventory before repository visibility checks."""
    _write(path, projects, source=source)


def write_private_candidates(path: Path, projects: list[RtdProject]) -> None:
    """Write the private proxy candidates (local file, never published)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    _write(path, projects, source="api")
    path.chmod(0o600)


def _write(path: Path, projects: list[RtdProject], *, source: str) -> None:
    write_json(
        path,
        {
            "schema_version": SCHEMA_VERSION,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "source": source,
            "projects": [
                dict(vars(project))
                for project in sorted(projects, key=lambda item: item.slug)
            ],
        },
    )
