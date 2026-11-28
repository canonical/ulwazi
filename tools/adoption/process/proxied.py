"""Projects published through the RTD-proxy, and addresses that redirect.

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

from urllib.parse import urlparse, urlunparse

from tools.adoption.config import Config
from tools.adoption.process.live_site import LiveResult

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
    path = live.served_path or "/"
    if path == "/":
        return url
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
