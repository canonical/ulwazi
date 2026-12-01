"""Network access: a polite HTTP client, a file cache and the GitHub client."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from http.client import HTTPMessage
from pathlib import Path
from typing import IO, Any
from urllib.parse import quote, urlparse

from tools.adoption import USER_AGENT

LOG = logging.getLogger("adoption")

# --- HTTP --------------------------------------------------------------------

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

MAX_BODY_BYTES = 8 * 1024 * 1024

HTTP_OK = 200

HTTP_NOT_FOUND = 404


class FetchError(Exception):
    """Raised when a request cannot be completed (network failure, retries used)."""


@dataclass
class Response:
    """The outcome of a request. HTTP error statuses are values, not exceptions."""

    status: int
    body: bytes
    url: str
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        """True for a 2xx status."""
        return 200 <= self.status < 300  # noqa: PLR2004

    def text(self) -> str:
        """Decode the body as UTF-8."""
        return self.body.decode("utf-8", errors="replace")

    def json(self) -> Any:  # noqa: ANN401
        """Decode the body as JSON."""
        return json.loads(self.body)


class RateLimiter:
    """Enforce a minimum interval between requests, across threads."""

    def __init__(self, min_interval: float = 0.0) -> None:
        self._min_interval = min_interval
        self._lock = threading.Lock()
        self._next_allowed = 0.0

    def wait(self) -> None:
        """Block until the next request may be sent."""
        if self._min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            delay = self._next_allowed - now
            self._next_allowed = max(now, self._next_allowed) + self._min_interval
        if delay > 0:
            time.sleep(delay)


def _origin(url: str) -> tuple[str, str, int | None]:
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else None)
    return scheme, (parsed.hostname or "").lower(), port


def same_origin(first: str, second: str) -> bool:
    """Return True when two URLs share scheme, host and port."""
    return _origin(first) == _origin(second)


class _RedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: IO[bytes],
        code: int,
        msg: str,
        headers: HTTPMessage,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not newurl.startswith("https://"):
            raise FetchError("Refusing to follow non-HTTPS redirect")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if redirected is not None and not same_origin(newurl, req.full_url):
            for name in [
                key
                for key, _ in redirected.header_items()
                if key.lower() == "authorization"
            ]:
                redirected.remove_header(name)
        return redirected


_OPENER = urllib.request.build_opener(_RedirectHandler)


def request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    max_bytes: int = MAX_BODY_BYTES,
    limiter: RateLimiter | None = None,
) -> Response:
    """Send a request and return the response, retrying transient failures.

    HTTP statuses such as 403 or 404 are returned for the caller to interpret.
    Only network-level failures (after retries) raise :class:`FetchError`.
    """
    if not url.startswith("https://"):
        raise FetchError(f"Refusing to fetch non-HTTPS URL: {url}")
    all_headers = {"User-Agent": USER_AGENT, "Accept": "*/*", **(headers or {})}
    last_error = "unknown error"
    for attempt in range(retries + 1):
        if limiter is not None:
            limiter.wait()
        req = urllib.request.Request(  # noqa: S310
            url, data=data, headers=all_headers, method=method
        )
        retry_after = 0.0
        try:
            with _OPENER.open(req, timeout=timeout) as raw:
                body = raw.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise FetchError(f"{url} is larger than {max_bytes} bytes")
                return Response(
                    raw.status, body, raw.geturl(), dict(raw.headers.items())
                )
        except urllib.error.HTTPError as error:
            body = error.read(max_bytes)
            # After redirects, the error belongs to the last URL requested.
            final = error.geturl() or url
            response = Response(error.code, body, final, dict(error.headers.items()))
            if error.code not in RETRY_STATUSES:
                return response
            last_error = f"HTTP {error.code}"
            try:
                retry_after = float(error.headers.get("Retry-After", "0"))
            except ValueError:
                retry_after = 0.0
            if attempt == retries:
                return response
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as error:
            last_error = str(getattr(error, "reason", error))
            if attempt == retries:
                raise FetchError(f"{url}: {last_error}") from error
        delay = max(retry_after, 2.0**attempt)
        LOG.debug("Retrying %s in %.0fs (%s)", url, delay, last_error)
        time.sleep(min(delay, 60.0))
    raise FetchError(f"{url}: {last_error}")  # pragma: no cover


# --- File cache --------------------------------------------------------------


class Cache:
    """Store bytes under ``<dir>/<namespace>/<sha256(key)>``.

    Entries never expire, so a key must change whenever its content does (a
    commit id, a checksum, a modification time). Only successful answers are
    stored: a failure or a 404 may be temporary, and a cached one would be
    wrong for good. Writes are atomic so parallel workers and interrupted runs
    are safe.
    """

    def __init__(self, directory: Path | None) -> None:
        self.directory = directory

    def _path(self, namespace: str, key: str) -> Path | None:
        if self.directory is None:
            return None
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
        return self.directory / namespace / digest[:2] / digest

    def get(self, namespace: str, key: str) -> bytes | None:
        """Return the cached bytes, or ``None`` if there are none."""
        path = self._path(namespace, key)
        if path is None or not path.is_file():
            return None
        return path.read_bytes()

    def put(self, namespace: str, key: str, data: bytes) -> None:
        """Store ``data``."""
        path = self._path(namespace, key)
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        # Unique per write: worker threads may store the same key concurrently.
        temporary = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(data)
        temporary.replace(path)

    def get_json(self, namespace: str, key: str) -> dict[str, Any] | None:
        """Return a cached JSON object; an unreadable entry counts as absent."""
        data = self.get(namespace, key)
        if data is None:
            return None
        try:
            value = json.loads(data)
        except ValueError:  # includes undecodable bytes and truncated JSON
            LOG.warning("Ignoring the unreadable cache entry %s/%s", namespace, key)
            return None
        return value if isinstance(value, dict) else None  # pyright: ignore[reportUnknownVariableType]

    def put_json(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        """Store a JSON object."""
        self.put(namespace, key, json.dumps(value).encode("utf-8"))


# --- GitHub ------------------------------------------------------------------

API = "https://api.github.com"

RAW = "https://raw.githubusercontent.com"

GRAPHQL_BATCH = 40

_FULL_OID = re.compile(r"^[0-9a-f]{40}$")

_SAFE_NAME = re.compile(r"^[\w.-]+$")


def is_safe_repo(owner: str | None, name: str | None) -> bool:
    """Return True when ``owner/name`` can be queried (GraphQL rejects others)."""
    return bool(owner and name and _SAFE_NAME.match(owner) and _SAFE_NAME.match(name))


# Errors GitHub reports for repositories we may not see; treated as "not public".
_HIDDEN_ERROR_TYPES = frozenset({"NOT_FOUND", "FORBIDDEN"})


class GitHubError(Exception):
    """Raised when GitHub cannot answer a request we depend on."""


@dataclass(frozen=True)
class RepoInfo:
    """Metadata of a repository that is visible without special permissions."""

    owner: str
    name: str
    url: str
    archived: bool
    private: bool
    default_branch: str | None
    head_oid: str | None
    head_date: str | None


def find_token() -> str | None:
    """Return a GitHub token from the environment or the ``gh`` CLI."""
    for variable in ("GITHUB_TOKEN", "GH_TOKEN"):
        if token := os.environ.get(variable):
            return token
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None if result.returncode == 0 else None


class GitHub:
    """GitHub GraphQL/REST client plus a cache of raw file contents."""

    def __init__(self, token: str | None, cache: Cache) -> None:
        self._token = token
        self._cache = cache
        self._raw_limiter = RateLimiter(0.02)
        self.api_calls = 0

    # -- authenticated API -------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _rest(self, path: str) -> Any:  # noqa: ANN401
        self.api_calls += 1
        response = request(f"{API}{path}", headers=self._headers())
        if response.status == HTTP_NOT_FOUND:
            return None
        if not response.ok:
            raise GitHubError(f"GitHub API returned HTTP {response.status} for {path}")
        return response.json()

    def _graphql(self, query: str) -> dict[str, Any]:
        if not self._token:
            raise GitHubError(
                "A GitHub token is required (set GITHUB_TOKEN or run 'gh auth login')"
            )
        self.api_calls += 1
        response = request(
            f"{API}/graphql",
            method="POST",
            headers={**self._headers(), "Content-Type": "application/json"},
            data=json.dumps({"query": query}).encode("utf-8"),
            timeout=60,
        )
        if not response.ok:
            raise GitHubError(f"GitHub GraphQL returned HTTP {response.status}")
        payload = response.json()
        errors = [
            error
            for error in payload.get("errors") or []
            if not (error.get("type") in _HIDDEN_ERROR_TYPES and error.get("path"))
        ]
        if errors:
            kind = errors[0].get("type") or "unknown"
            raise GitHubError(f"GitHub GraphQL error ({kind})")
        return payload.get("data") or {}

    @staticmethod
    def _alias(index: int, owner: str, name: str) -> str:
        if not (_SAFE_NAME.match(owner) and _SAFE_NAME.match(name)):
            raise GitHubError(f"Unsupported repository name: {owner}/{name}")
        return f"r{index}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)})"

    def repo_infos(
        self, repos: Sequence[tuple[str, str]]
    ) -> dict[tuple[str, str], RepoInfo | None]:
        """Look up repositories in batches. ``None`` means not visible (or private)."""
        result: dict[tuple[str, str], RepoInfo | None] = {}
        unique = list(dict.fromkeys(repos))
        for start in range(0, len(unique), GRAPHQL_BATCH):
            batch = unique[start : start + GRAPHQL_BATCH]
            fields = (
                "isArchived isPrivate url nameWithOwner "
                "defaultBranchRef { name target { ... on Commit { oid committedDate } } }"
            )
            body = " ".join(
                f"{self._alias(i, owner, name)} {{ {fields} }}"
                for i, (owner, name) in enumerate(batch)
            )
            data = self._graphql(f"query {{ {body} }}")
            for i, key in enumerate(batch):
                node = data.get(f"r{i}")
                if not node or node.get("isPrivate") is not False:
                    result[key] = None
                    continue
                branch = node.get("defaultBranchRef") or {}
                target = branch.get("target") or {}
                full = str(node.get("nameWithOwner") or "/".join(key))
                owner, _, name = full.partition("/")
                result[key] = RepoInfo(
                    owner=owner,
                    name=name,
                    url=str(node.get("url") or f"https://github.com/{full}"),
                    archived=bool(node.get("isArchived")),
                    private=False,
                    default_branch=branch.get("name"),
                    head_oid=target.get("oid"),
                    head_date=target.get("committedDate"),
                )
        return result

    def docs_commit_dates(
        self, items: Sequence[tuple[str, str, str, str]]
    ) -> dict[tuple[str, str, str, str], str | None]:
        """Return the date of the last commit that touched ``path`` at ``oid``.

        ``items`` are ``(owner, name, oid, path)``; ``path`` ``"."`` means the
        whole repository.
        """
        result: dict[tuple[str, str, str, str], str | None] = {}
        unique = list(dict.fromkeys(items))
        for start in range(0, len(unique), GRAPHQL_BATCH):
            batch = unique[start : start + GRAPHQL_BATCH]
            parts: list[str] = []
            for i, (owner, name, oid, path) in enumerate(batch):
                if not _FULL_OID.match(oid):
                    raise GitHubError(f"Not a commit id: {oid}")
                history_args = "first: 1" + (
                    "" if path == "." else f", path: {json.dumps(path)}"
                )
                parts.append(
                    f'{self._alias(i, owner, name)} {{ object(oid: "{oid}") '
                    f"{{ ... on Commit {{ history({history_args}) "
                    "{ nodes { committedDate } } } } }"
                )
            data = self._graphql("query { " + " ".join(parts) + " }")
            for i, key in enumerate(batch):
                node = ((data.get(f"r{i}") or {}).get("object") or {}).get("history")
                nodes = (node or {}).get("nodes") or []
                result[key] = nodes[0]["committedDate"] if nodes else None
        return result

    def releases(self, repo: str) -> list[dict[str, Any]]:
        """List published releases of ``owner/name``."""
        data = self._rest(f"/repos/{repo}/releases?per_page=100")
        if not isinstance(data, list):
            raise GitHubError(f"Cannot list releases of {repo}")
        return [item for item in data if isinstance(item, dict)]  # pyright: ignore[reportUnknownVariableType]

    def tree(self, owner: str, name: str, oid: str) -> list[str]:
        """List every file path at ``oid`` (may be truncated for huge repositories)."""
        data = self._rest(f"/repos/{owner}/{name}/git/trees/{oid}?recursive=1")
        if not isinstance(data, dict):
            return []
        return [
            str(entry["path"])
            for entry in data.get("tree", [])  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
            if entry.get("type") == "blob"  # pyright: ignore[reportUnknownMemberType]
        ]

    # -- raw files ---------------------------------------------------------

    def raw(self, owner: str, name: str, ref: str, path: str) -> bytes | None:
        """Read a file at ``ref``; only a commit id is cached (a tag can move)."""
        cacheable = bool(_FULL_OID.match(ref))
        key = f"{owner}/{name}@{ref}:{path}"
        if cacheable and (hit := self._cache.get("raw", key)) is not None:
            return hit
        url = f"{RAW}/{owner}/{name}/{quote(ref, safe='')}/{quote(path)}"
        try:
            response = request(url, limiter=self._raw_limiter, timeout=30)
        except FetchError as error:
            raise GitHubError(str(error)) from error
        if response.status == HTTP_NOT_FOUND:
            return None
        if not response.ok:
            raise GitHubError(f"HTTP {response.status} reading {owner}/{name}:{path}")
        if cacheable:
            self._cache.put("raw", key, response.body)
        return response.body


@dataclass
class RepoFiles:
    """Read files from one repository at one commit."""

    github: GitHub
    owner: str
    name: str
    ref: str
    _tree: list[str] | None = field(default=None, repr=False)

    def read_bytes(self, path: str) -> bytes | None:
        """Return a file's bytes, or ``None`` if it does not exist."""
        return self.github.raw(self.owner, self.name, self.ref, path.removeprefix("./"))

    def read(self, path: str) -> str | None:
        """Return a file's text, or ``None`` if it does not exist."""
        data = self.read_bytes(path)
        return None if data is None else data.decode("utf-8", errors="replace")

    def exists(self, path: str) -> bool:
        """Return True if the file exists."""
        return self.read_bytes(path) is not None

    def tree(self) -> list[str]:
        """List all file paths (one API request, cached on the object)."""
        if self._tree is None:
            self._tree = self.github.tree(self.owner, self.name, self.ref)
        return self._tree

    def url(self, path: str, *, kind: str = "blob") -> str:
        """Return the github.com URL of a path at this commit."""
        base = f"https://github.com/{self.owner}/{self.name}"
        if path in (".", ""):
            return f"{base}/tree/{self.ref}"
        return f"{base}/{kind}/{self.ref}/{quote(path)}"


def join(directory: str, relative: str) -> str:
    """Join a docs directory (``"."`` for the root) and a relative path."""
    return relative if directory in (".", "") else f"{directory.rstrip('/')}/{relative}"
