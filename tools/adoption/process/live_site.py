"""Inspect a project's published documentation for Ulwazi fingerprints."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from tools.adoption.http import HTTP_NOT_FOUND, FetchError, request
from tools.adoption.process.ulwazi_releases import PRIMARY_ASSET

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


@dataclass
class LiveResult:
    """What the live documentation page shows."""

    checked: bool = False
    ok: bool = False
    status: int | None = None
    error: str | None = None
    final_url: str | None = None
    served_by: str | None = None  # slug of the RTD project that served the page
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
        return not self.served_path or self.served_path == "/"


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


def served_by(html: str, headers: dict[str, str] | None = None) -> str | None:
    """Return the slug of the Read the Docs project that served a page.

    The ``readthedocs-project-slug`` meta tag is preferred; the
    ``X-RTD-Project`` header of the final response is the fallback (a proxy may
    drop it).
    """
    if slug := rtd_meta(html).get("project-slug"):
        return slug
    for name, value in (headers or {}).items():
        if name.lower() == _RTD_PROJECT_HEADER and value.strip():
            return value.strip()
    return None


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
    result.served_by = served_by(html, response.headers)
    result.served_path = meta.get("resolver-filename")
    status = meta.get("http-status", "")
    result.served_status = int(status) if status.isdigit() else None
    if not response.ok:
        result.error = f"HTTP {response.status}"
        return result
    result.ok = True
    result.uses_ulwazi, result.assets = parse_page(html)
    return result
