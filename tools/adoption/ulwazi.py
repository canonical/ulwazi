"""The Ulwazi version: release fingerprints, the live site and the decision.

Sphinx appends ``?v=<crc32>`` to the local stylesheets and scripts it links,
where the checksum covers the file content without carriage returns. Computing
the same checksums for every published wheel gives each release a fingerprint
that can be compared with the links of a live documentation page. When the
live site cannot tell, the repository's ``conf.py`` and requirements decide.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import logging
import re
import zipfile
import zlib
from dataclasses import dataclass, field

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from tools.adoption.config import Evidence
from tools.adoption.net import HTTP_NOT_FOUND, Cache, FetchError, request
from tools.adoption.repository import RepoUlwazi

LOG = logging.getLogger("adoption")

# --- Release fingerprints ----------------------------------------------------

PYPI = "https://pypi.org/pypi"

STATIC_PREFIX = "ulwazi/theme/ulwazi/static/"

PRIMARY_ASSET = "css/vanilla-main.css"

ASSET_SUFFIXES = (".css", ".js")

CARRIAGE_RETURN = b"\r"


def asset_checksum(content: bytes) -> str:
    """Return Sphinx's asset checksum (``zlib.crc32`` without carriage returns)."""
    checksum = zlib.crc32(content.translate(None, CARRIAGE_RETURN))
    return f"{checksum:08x}"


@dataclass(frozen=True)
class Release:
    """A published Ulwazi release and the checksums of its static assets."""

    version: str
    uploaded: dt.datetime
    assets: dict[str, str] = field(hash=False)


def _fingerprint_wheel(wheel: bytes) -> dict[str, str]:
    assets: dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(wheel)) as archive:
        for name in archive.namelist():
            if name.startswith(STATIC_PREFIX) and name.endswith(ASSET_SUFFIXES):
                assets[name.removeprefix(STATIC_PREFIX)] = asset_checksum(
                    archive.read(name)
                )
    return assets


class Catalogue:
    """The fingerprints of all non-yanked Ulwazi releases."""

    def __init__(self, releases: list[Release]) -> None:
        self.releases = sorted(releases, key=lambda r: Version(r.version))
        self.owned_paths = {path for r in self.releases for path in r.assets}

    @classmethod
    def load(cls, cache: Cache, package: str = "ulwazi") -> Catalogue:
        """Build the catalogue from PyPI, downloading only unseen wheels."""
        response = request(f"{PYPI}/{package}/json", timeout=30)
        if not response.ok:
            raise FetchError(f"PyPI returned HTTP {response.status} for {package}")
        data = response.json()
        releases: list[Release] = []
        for version, files in data.get("releases", {}).items():
            try:
                Version(version)
            except InvalidVersion:
                continue
            wheels = [
                f
                for f in files
                if f.get("packagetype") == "bdist_wheel" and not f.get("yanked")
            ]
            if not wheels:
                continue
            wheel = wheels[0]
            sha256 = wheel["digests"]["sha256"]
            assets = cache.get_json("ulwazi-assets", sha256)
            if assets is None:
                LOG.info("Fingerprinting Ulwazi %s", version)
                download = request(wheel["url"], timeout=120)
                if not download.ok:
                    raise FetchError(f"Cannot download Ulwazi {version}")
                if hashlib.sha256(download.body).hexdigest() != sha256:
                    raise FetchError(f"Ulwazi {version} does not match its PyPI sha256")
                assets = _fingerprint_wheel(download.body)
                cache.put_json("ulwazi-assets", sha256, assets)
            uploaded = dt.datetime.fromisoformat(
                wheel["upload_time_iso_8601"].replace("Z", "+00:00")
            )
            releases.append(Release(version, uploaded, assets))
        return cls(releases)

    def match(self, observed: dict[str, str]) -> list[Release] | None:
        """Return the releases that fit the checksums seen on a live page.

        ``None`` means the page lacks the primary stylesheet, so nothing can be
        said. An empty list means no published release matches (a development
        build). The primary stylesheet decides; other assets only narrow the
        result, because a project may override one of them.
        """
        primary = observed.get(PRIMARY_ASSET)
        if primary is None:
            return None
        candidates = [
            r for r in self.releases if r.assets.get(PRIMARY_ASSET) == primary
        ]
        narrowed = [
            r
            for r in candidates
            if all(
                r.assets[path] == checksum
                for path, checksum in observed.items()
                if path in r.assets
            )
        ]
        return narrowed or candidates

    @property
    def latest_version(self) -> str | None:
        """Return the newest non-prerelease version, or newest overall if none."""
        stable = [r for r in self.releases if not Version(r.version).is_prerelease]
        pool = stable or self.releases
        return pool[-1].version if pool else None

    def newest_matching(
        self, specifier: str, built_before: dt.datetime | None = None
    ) -> Release | None:
        """Return the newest release satisfying ``specifier``.

        Releases uploaded after ``built_before`` are skipped when an older match
        exists, because the build cannot have installed a newer release.
        """
        try:
            spec = SpecifierSet(specifier)
        except InvalidSpecifier:
            return None
        matching = [r for r in self.releases if spec.contains(r.version)]
        if built_before is not None:
            earlier = [r for r in matching if r.uploaded <= built_before]
            matching = earlier or matching
        return matching[-1] if matching else None


def describe_range(releases: list[Release]) -> tuple[str, str]:
    """Return ``(label, precision)`` for one or several matching releases."""
    if len(releases) == 1:
        return releases[0].version, "exact"
    return f"{releases[0].version}\u2013{releases[-1].version}", "range"


# --- Live site ---------------------------------------------------------------

MAX_PAGE_BYTES = 2 * 1024 * 1024

_ASSET_LINK = re.compile(
    r"""(?:href|src)\s*=\s*["'][^"']*?_static/(?P<path>[^"'?#]+)\?v=(?P<crc>[0-9a-f]{8})["']"""
)

_THEME_SCRIPT_MARKER = "ulwazi-theme"

# Read the Docs adds these tags to every page it serves, also behind the
# RTD-proxy (documentation.ubuntu.com, ubuntu.com, ...), which drops the
# X-RTD-* headers. They name the project whose build readers see, the path of
# the page inside that project and the status Read the Docs gave it.
_RTD_META = re.compile(
    r"""<meta\s+(?=[^>]*\bname\s*=\s*["']readthedocs-(?P<name>[\w-]+)["'])"""
    r"""[^>]*\bcontent\s*=\s*["'](?P<value>[^"']*)["']""",
    re.IGNORECASE,
)

_RTD_PROJECT_HEADER = "x-rtd-project"

_RTD_VERSION_HEADER = "x-rtd-version"


@dataclass
class LiveResult:
    """What the live documentation page shows."""

    checked: bool = False
    ok: bool = False
    status: int | None = None
    error: str | None = None
    final_url: str | None = None
    served_by: str | None = None  # slug of the RTD project that served the page
    served_version: str | None = None  # version slug of that project ("latest", "4")
    served_path: str | None = None  # the page's path inside that project ("/")
    served_status: int | None = None  # the status Read the Docs gave the page
    uses_ulwazi: bool = False
    assets: dict[str, str] = field(default_factory=dict)

    @property
    def not_found(self) -> bool:
        """True when the page (after redirects) does not exist."""
        return HTTP_NOT_FOUND in (self.status, self.served_status)

    @property
    def at_root(self) -> bool:
        """True when the page is the home page of the project that served it."""
        return not self.served_path or self.served_path in ("/", "/index.html")


def parse_page(html: str) -> tuple[bool, dict[str, str]]:
    """Return ``(uses_ulwazi, {asset path: checksum})`` found in a page's HTML."""
    assets = {m["path"]: m["crc"] for m in _ASSET_LINK.finditer(html)}
    uses = PRIMARY_ASSET in assets or _THEME_SCRIPT_MARKER in html
    return uses, assets


def rtd_meta(html: str) -> dict[str, str]:
    """Return the ``readthedocs-*`` meta tags of a page (first of each name)."""
    found: dict[str, str] = {}
    for match in _RTD_META.finditer(html):
        found.setdefault(match["name"].lower(), match["value"].strip())
    return found


def _header(headers: dict[str, str] | None, target: str) -> str | None:
    for name, value in (headers or {}).items():
        if name.lower() == target and value.strip():
            return value.strip()
    return None


def served_by(html: str, headers: dict[str, str] | None = None) -> str | None:
    """Return the slug of the Read the Docs project that served a page.

    The ``readthedocs-project-slug`` meta tag is preferred; the
    ``X-RTD-Project`` header of the final response is the fallback (a proxy may
    drop it).
    """
    return rtd_meta(html).get("project-slug") or _header(headers, _RTD_PROJECT_HEADER)


def served_version(html: str, headers: dict[str, str] | None = None) -> str | None:
    """Return the Read the Docs version slug that served a page, if known."""
    return rtd_meta(html).get("version-slug") or _header(headers, _RTD_VERSION_HEADER)


def check_live(url: str) -> LiveResult:
    """Fetch ``url`` and look for the Ulwazi stylesheet and theme script."""
    result = LiveResult(checked=True)
    try:
        response = request(url, timeout=20, retries=1, max_bytes=MAX_PAGE_BYTES)
    except FetchError as error:
        result.error = str(error)
        return result
    result.status = response.status
    result.final_url = response.url
    html = response.text()
    meta = rtd_meta(html)
    result.served_by = meta.get("project-slug") or _header(
        response.headers, _RTD_PROJECT_HEADER
    )
    result.served_version = meta.get("version-slug") or _header(
        response.headers, _RTD_VERSION_HEADER
    )
    result.served_path = meta.get("resolver-filename")
    status = meta.get("http-status", "")
    result.served_status = int(status) if status.isdigit() else None
    if not response.ok:
        result.error = f"HTTP {response.status}"
        return result
    result.ok = True
    result.uses_ulwazi, result.assets = parse_page(html)
    return result


# --- The Ulwazi result -------------------------------------------------------

STATE_LIVE = "live"  # the published site serves Ulwazi

STATE_REPO = "repo"  # the repository uses Ulwazi; the live site could not be checked

STATE_PENDING = "pending"  # the repository uses Ulwazi but the live site does not yet

STATE_NONE = "none"


@dataclass
class UlwaziResult:
    """The Ulwazi finding for one project."""

    uses: bool = False
    state: str = STATE_NONE
    version: str | None = None  # shown as N/A when None
    precision: str | None = None  # exact, range, estimated, dev, manual
    repo_theme: str | None = None
    requirement: str | None = None
    requirement_file: str | None = None
    live_checked: bool = False
    live_ok: bool = False
    live_error: str | None = None
    since: str | None = None
    evidence: list[Evidence] = field(default_factory=list)


def resolve_ulwazi(
    repo: RepoUlwazi | None,
    live: LiveResult | None,
    catalogue: Catalogue | None,
    *,
    built_at: dt.datetime | None = None,
    pinned: str | None = None,
) -> UlwaziResult:
    """Decide whether and which Ulwazi version a project uses.

    The live site is the source of truth: it shows what readers get. When it
    cannot be checked, the repository's theme setting decides and the version
    is the newest release allowed by the requirement (an estimate).
    """
    result = UlwaziResult()
    if repo is not None:
        result.repo_theme = repo.theme
        result.evidence.extend(repo.evidence)
        if repo.requirement is not None:
            result.requirement = repo.requirement.display
            result.requirement_file = repo.requirement_file
    repo_uses = bool(repo and repo.uses_theme)
    if live is not None and live.checked:
        result.live_checked = True
        result.live_ok = live.ok
        result.live_error = live.error

    if pinned:
        result.uses, result.state = True, STATE_LIVE
        result.version, result.precision = pinned, "manual"
        result.evidence.append(
            Evidence("Manual override", f"Version pinned to {pinned}")
        )
        return result

    if live is not None and live.ok:
        if live.uses_ulwazi:
            result.uses, result.state = True, STATE_LIVE
            _version_from_live(result, live, catalogue)
        elif repo_uses:
            result.state = STATE_PENDING
            result.evidence.append(
                Evidence(
                    "Not deployed yet",
                    "The repository sets html_theme to ulwazi, but the published "
                    "documentation does not serve it yet",
                )
            )
        return result

    if live is not None and live.error:
        result.evidence.append(
            Evidence("Live site", f"Could not be checked: {live.error}")
        )
    if repo_uses:
        result.uses, result.state = True, STATE_REPO
        _version_from_requirement(result, repo, catalogue, built_at)
    return result


def _version_from_live(
    result: UlwaziResult, live: LiveResult, catalogue: Catalogue | None
) -> None:
    primary = live.assets.get(PRIMARY_ASSET)
    if catalogue is None or primary is None:
        result.evidence.append(
            Evidence("Live site", "Serves Ulwazi; the version could not be determined")
        )
        return
    matches = catalogue.match(live.assets)
    if matches is None:
        return
    if not matches:
        result.version, result.precision = "dev", "dev"
        result.evidence.append(
            Evidence(
                "Live site",
                f"Stylesheet checksum {primary} matches no published release "
                "(an unreleased build)",
            )
        )
        return
    result.version, result.precision = describe_range(matches)
    result.evidence.append(
        Evidence(
            "Live site",
            f"Stylesheet checksum {primary} matches Ulwazi {result.version}",
        )
    )


def _version_from_requirement(
    result: UlwaziResult,
    repo: RepoUlwazi | None,
    catalogue: Catalogue | None,
    built_at: dt.datetime | None,
) -> None:
    requirement = repo.requirement if repo else None
    if requirement is None:
        result.evidence.append(
            Evidence("Version", "No ulwazi requirement found; the version is unknown")
        )
        return
    if requirement.vcs:
        result.version, result.precision = "dev", "dev"
        return
    release = (
        catalogue.newest_matching(requirement.specifier, built_at)
        if catalogue
        else None
    )
    if release is not None:
        result.version, result.precision = release.version, "estimated"
        result.evidence.append(
            Evidence(
                "Estimated version",
                f"Newest release allowed by '{requirement.display}'"
                + (" before the last build" if built_at else ""),
            )
        )
