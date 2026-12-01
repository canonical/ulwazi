"""Configuration (``config.toml``) and the data contract between the layers."""

from __future__ import annotations

import dataclasses
import json
import tomllib
from dataclasses import dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from tools.adoption import SCHEMA_VERSION

# --- Data contract between the layers ----------------------------------------


class DataError(Exception):
    """Raised when a data file is missing, malformed or has another schema."""


@dataclass
class RtdProject:
    """A public Read the Docs project, as produced by the detection layer."""

    slug: str
    name: str
    docs_url: str
    repo_url: str | None = None
    repo_host: str | None = None
    repo_owner: str | None = None
    repo_name: str | None = None
    default_branch: str | None = None
    readthedocs_yaml_path: str | None = None
    language: str | None = None
    subproject_of: str | None = None
    default_version: str | None = None
    last_build_at: str | None = None
    last_build_commit: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> RtdProject:
        """Build a project from JSON data, ignoring unknown keys."""
        known = {field.name for field in dataclasses.fields(cls)}
        return cls(**{key: value for key, value in data.items() if key in known})


@dataclass
class Evidence:
    """One fact that explains a detection result, shown in the dashboard."""

    label: str
    text: str
    url: str | None = None


def write_json(path: Path, payload: dict[str, Any]) -> None:
    """Write ``payload`` as stable, human-diffable JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=False, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def read_json(path: Path) -> dict[str, Any]:
    """Read a JSON object, raising :class:`DataError` when it is unusable."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise DataError(
            f"{path} does not exist; run the previous layer first"
        ) from error
    except json.JSONDecodeError as error:
        raise DataError(f"{path} is not valid JSON: {error}") from error
    if not isinstance(data, dict):
        raise DataError(f"{path} must contain a JSON object")
    return data  # pyright: ignore[reportUnknownVariableType]


def check_schema(path: Path, data: dict[str, Any]) -> None:
    """Fail loudly if ``data`` was written with an incompatible schema."""
    found = data.get("schema_version")
    if found != SCHEMA_VERSION:
        raise DataError(
            f"{path} has schema_version {found!r}; this tool expects {SCHEMA_VERSION}"
        )


def read_rtd_projects(path: Path) -> tuple[dict[str, Any], list[RtdProject]]:
    """Read the detection layer's output."""
    data = read_json(path)
    check_schema(path, data)
    projects = [RtdProject.from_dict(item) for item in data.get("projects", [])]
    return data, projects


# --- Tracking configuration --------------------------------------------------

DEFAULT_CONFIG = Path(__file__).with_name("config.toml")

MODES = ("auto", "manual")

DEFAULT_PROXY_DOMAINS = ("documentation.ubuntu.com", "ubuntu.com", "canonical.com")


class ConfigError(Exception):
    """Raised for an invalid ``config.toml``."""


@dataclass(frozen=True)
class Rule:
    """Match projects by slug and/or ``owner/repo`` (shell-style, case-insensitive)."""

    slug: str | None = None
    repo: str | None = None
    reason: str = ""

    def matches(self, slug: str, repo: str | None) -> bool:
        """Return True if the project matches the slug or the repository pattern."""
        if self.slug and fnmatchcase(slug.lower(), self.slug.lower()):
            return True
        return bool(self.repo and repo and fnmatchcase(repo.lower(), self.repo.lower()))


@dataclass(frozen=True)
class Override:
    """Manual correction for one project."""

    slug: str
    repo: str | None = None
    docs_path: str | None = None
    sphinx_stack: str | None = None
    ulwazi: str | None = None
    note: str = ""


@dataclass(frozen=True)
class Config:
    """Everything the tool reads from ``config.toml``."""

    rtd_base_url: str = "https://app.readthedocs.com"
    rtd_organization: str = ""
    mode: str = "auto"
    exclude: tuple[Rule, ...] = ()
    include: tuple[Rule, ...] = ()
    overrides: tuple[Override, ...] = ()
    sphinx_stack_repo: str = "canonical/sphinx-stack"
    ulwazi_package: str = "ulwazi"
    max_error_ratio: float = 0.2
    correct_known_version_issues: bool = True
    live_site_checks: bool = True
    include_proxied: bool = True
    proxy_domains: tuple[str, ...] = DEFAULT_PROXY_DOMAINS
    path: Path = field(default=DEFAULT_CONFIG)

    def is_proxy_url(self, url: str | None) -> bool:
        """Return True for an https URL on an RTD-proxy domain (or a subdomain)."""
        if not url or not url.startswith("https://"):
            return False
        host = (urlparse(url).hostname or "").lower()
        return any(
            host == domain or host.endswith(f".{domain}")
            for domain in self.proxy_domains
        )

    def exclusion(self, slug: str, repo: str | None) -> Rule | None:
        """Return the first opt-out rule that matches the project."""
        return next((r for r in self.exclude if r.matches(slug, repo)), None)

    def is_included(self, slug: str, repo: str | None) -> bool:
        """In ``manual`` mode only listed projects are tracked."""
        if self.mode == "auto":
            return True
        return any(rule.matches(slug, repo) for rule in self.include)

    def override_for(self, slug: str) -> Override | None:
        """Return the manual override for a project, if any."""
        return next((o for o in self.overrides if o.slug == slug), None)


def _rules(items: list[dict[str, Any]] | None, section: str) -> tuple[Rule, ...]:
    rules: list[Rule] = []
    for index, item in enumerate(items or [], start=1):
        if not isinstance(item, dict):
            raise ConfigError(f"[[{section}]] entry {index} must be a table")
        slug = item.get("slug")
        repo = item.get("repo")
        if not slug and not repo:
            raise ConfigError(f"[[{section}]] entry {index} needs 'slug' or 'repo'")
        reason = str(item.get("reason", "")).strip()
        if section == "exclude" and not reason:
            raise ConfigError(
                f"[[exclude]] entry {index} ({slug or repo}) needs a 'reason'"
            )
        rules.append(Rule(slug=slug, repo=repo, reason=reason))
    return tuple(rules)


def load_config(path: Path | None = None) -> Config:
    """Load and validate the configuration file."""
    path = path or DEFAULT_CONFIG
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise ConfigError(f"Config file {path} does not exist") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"Config file {path} is not valid TOML: {error}") from error

    rtd = raw.get("rtd", {})
    tracking = raw.get("tracking", {})
    upstream = raw.get("upstream", {})
    safety = raw.get("safety", {})
    detection = raw.get("detection", {})

    mode = tracking.get("mode", "auto")
    if mode not in MODES:
        raise ConfigError(f"tracking.mode must be one of {MODES}, not {mode!r}")
    domains = detection.get("proxy_domains", list(DEFAULT_PROXY_DOMAINS))
    if not isinstance(domains, list) or not all(
        isinstance(d, str) and d.strip() for d in domains
    ):
        raise ConfigError("detection.proxy_domains must be a list of host names")

    overrides: list[Override] = []
    for index, item in enumerate(raw.get("override", []), start=1):
        if "slug" not in item:
            raise ConfigError(f"[[override]] entry {index} needs 'slug'")
        overrides.append(
            Override(
                slug=item["slug"],
                repo=item.get("repo"),
                docs_path=item.get("docs_path"),
                sphinx_stack=item.get("sphinx_stack"),
                ulwazi=item.get("ulwazi"),
                note=str(item.get("note", "")),
            )
        )

    config = Config(
        rtd_base_url=str(rtd.get("base_url", Config.rtd_base_url)).rstrip("/"),
        rtd_organization=str(rtd.get("organization", "")),
        mode=mode,
        exclude=_rules(raw.get("exclude"), "exclude"),
        include=_rules(raw.get("include"), "include"),
        overrides=tuple(overrides),
        sphinx_stack_repo=str(
            upstream.get("sphinx_stack_repo", Config.sphinx_stack_repo)
        ),
        ulwazi_package=str(upstream.get("ulwazi_package", Config.ulwazi_package)),
        max_error_ratio=float(safety.get("max_error_ratio", Config.max_error_ratio)),
        correct_known_version_issues=bool(
            detection.get("correct_known_version_issues", True)
        ),
        live_site_checks=bool(detection.get("live_site_checks", True)),
        include_proxied=bool(detection.get("include_proxied", True)),
        proxy_domains=tuple(d.strip().lower().rstrip(".") for d in domains),
        path=path,
    )
    if config.mode == "manual" and not config.include:
        raise ConfigError("tracking.mode = 'manual' needs at least one [[include]]")
    return config
