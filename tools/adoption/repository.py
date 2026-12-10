"""What a repository says: docs folder, requirements, Ulwazi and Sphinx Stack.

The Sphinx Stack records its version in ``docs/_dev/version``. The ``3.0``
release shipped that file still saying ``2.0``, so every project that updated
to 3.0 reports 2.0. The *known upstream problems* section recognises such
projects from changes that only the 3.0 release made and reports 3.0 instead.

**Choosing signs.** A sign must come from the release itself, not just from a
commit made after the previous tag: between 2.0 and 3.0, ``main`` gained
``_dev/check_removed_urls.py``, a new ``_dev/update_sp.py`` and the new
Makefile months before 3.0, and ``update_sp.py`` copies itself from ``main``.
Projects that synced from ``main`` (or just ran the updater) have those files
but are still on 2.0. Every sign is therefore checked against upstream before
use: it must hold at the release tag and must *not* hold at ``baseline``, the
last upstream commit before the release changes. Signs that fail this check are
ignored, with a warning.

**Retiring a correction:** delete its entry from :data:`KNOWN_ISSUES`. It also
switches itself off as soon as the upstream tag no longer ships the stale file.
"""

from __future__ import annotations

import ast
import hashlib
import logging
import posixpath
import re
import tomllib
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urlparse

from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from tools.adoption.config import Evidence
from tools.adoption.net import GitHub, RepoFiles, join

# --- Docs folder -------------------------------------------------------------

VERSION_FILES = ("_dev/version", ".sphinx/version")

RTD_CONFIG_FILES = (".readthedocs.yaml", ".readthedocs.yml")

FALLBACK_DIRECTORIES = ("docs", "doc", "documentation", ".")

_CONFIGURATION = re.compile(r"^\s+configuration\s*:\s*(?P<value>.+?)\s*$")

_REQUIREMENTS = re.compile(r"^\s*-?\s*requirements\s*:\s*(?P<value>.+?)\s*$")

_TOP_LEVEL_KEY = re.compile(r"^(?P<key>[A-Za-z_]\w*)\s*:")


@dataclass(frozen=True)
class DocsLocation:
    """Where the documentation lives and how that was found."""

    path: str  # "." for the repository root
    how: str
    version_file: str | None = None  # repository-relative path of the version file


def _clean(value: str) -> str:
    return re.sub(r"\s+#.*$", "", value).strip().strip("'\"")


def sphinx_configuration(rtd_yaml: str) -> str | None:
    """Return ``sphinx.configuration`` from a ``.readthedocs.yaml`` text."""
    in_sphinx = False
    for line in rtd_yaml.splitlines():
        if top := _TOP_LEVEL_KEY.match(line):
            in_sphinx = top["key"] == "sphinx"
            continue
        if in_sphinx and (match := _CONFIGURATION.match(line)):
            value = _clean(match["value"])
            return value or None
    return None


def python_requirements(rtd_yaml: str) -> list[str]:
    """Return the requirements files listed in a ``.readthedocs.yaml`` text."""
    found = []
    for line in rtd_yaml.splitlines():
        if match := _REQUIREMENTS.match(line):
            value = _clean(match["value"])
            if value:
                found.append(value)
    return found


def read_rtd_yaml(files: RepoFiles, configured_path: str | None) -> str | None:
    """Read the project's Read the Docs configuration file."""
    candidates = [configured_path] if configured_path else []
    candidates.extend(RTD_CONFIG_FILES)
    for path in candidates:
        if path and (text := files.read(path)) is not None:
            return text
    return None


def _version_file(files: RepoFiles, directory: str) -> str | None:
    for version_file in VERSION_FILES:
        path = join(directory, version_file)
        if files.exists(path):
            return path
    return None


def locate_docs(
    files: RepoFiles, *, rtd_yaml: str | None, override: str | None = None
) -> DocsLocation | None:
    """Find the docs folder, giving explicit locations precedence.

    Order: manual override, ``sphinx.configuration`` of ``.readthedocs.yaml``,
    common folder names, and finally a scan of the repository's file list. In
    common folders, look for a Sphinx Stack version file before ``conf.py``.
    """
    configured: dict[str, str] = {}
    if override:
        configured[override.strip("/") or "."] = "configured override"
    if rtd_yaml and (configuration := sphinx_configuration(rtd_yaml)):
        directory = posixpath.dirname(configuration.removeprefix("./")) or "."
        configured.setdefault(
            directory, "sphinx.configuration in the Read the Docs file"
        )

    for directory, how in configured.items():
        version_file = _version_file(files, directory)
        if version_file is not None or files.exists(join(directory, "conf.py")):
            return DocsLocation(directory, how, version_file)

    common = [
        directory for directory in FALLBACK_DIRECTORIES if directory not in configured
    ]
    for directory in common:
        if version_file := _version_file(files, directory):
            return DocsLocation(directory, "common location", version_file)
    for directory in common:
        if files.exists(join(directory, "conf.py")):
            return DocsLocation(directory, "common location")
    return _from_tree(files)


def _from_tree(files: RepoFiles) -> DocsLocation | None:
    paths = files.tree()
    for suffix in VERSION_FILES:
        matches = sorted(
            (p for p in paths if p == suffix or p.endswith(f"/{suffix}")),
            key=lambda p: (p.count("/"), p),
        )
        if matches:
            directory = matches[0][: -len(suffix)].rstrip("/") or "."
            return DocsLocation(directory, "file list scan", matches[0])
    conf_files = sorted(
        (p for p in paths if p == "conf.py" or p.endswith("/conf.py")),
        key=lambda p: (p.count("/"), p),
    )
    if conf_files:
        directory = posixpath.dirname(conf_files[0]) or "."
        return DocsLocation(directory, "file list scan")
    return None


# --- Requirements ------------------------------------------------------------

_EGG = re.compile(r"[#&]egg=([A-Za-z0-9_.-]+)")

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*")


@dataclass(frozen=True)
class Req:
    """A declared dependency."""

    name: str
    specifier: str
    vcs: bool = False

    def accepts(self, version: str) -> bool:
        """Return True if ``version`` satisfies the specifier."""
        if self.vcs:
            return True
        try:
            return SpecifierSet(self.specifier).contains(version, prereleases=True)
        except InvalidSpecifier:
            return False

    @property
    def display(self) -> str:
        """A short, human-readable form such as ``~=1.0`` or ``git``."""
        return "git" if self.vcs else (self.specifier or "any version")


def normalize_name(name: str) -> str:
    """Normalise a distribution name (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _vcs_req(text: str) -> Req | None:
    if egg := _EGG.search(text):
        return Req(normalize_name(egg[1]), "", vcs=True)
    if text.startswith("git+"):
        path = urlparse(text.split("#", 1)[0]).path.split("@", 1)[0].rstrip("/")
        name = posixpath.basename(path).removesuffix(".git")
        if _NAME.fullmatch(name):
            return Req(normalize_name(name), "", vcs=True)
    return None


def _parse_line(line: str) -> Req | None:
    text = line.strip()
    if not text or text.startswith(("#", "-r", "--", "-c")):
        return None
    if text.startswith("-e"):
        text = text[2:].strip()
    if "://" in text and "@" not in text.split("://", 1)[0]:
        return _vcs_req(text)
    text = re.sub(r"\s+#.*$", "", text)
    try:
        requirement = Requirement(text)
    except InvalidRequirement:
        match = None if "://" in text else _NAME.match(text)
        return Req(normalize_name(match[0]), "") if match else None
    return Req(
        normalize_name(requirement.name),
        str(requirement.specifier),
        vcs=bool(requirement.url),
    )


def parse_requirements_txt(text: str) -> dict[str, Req]:
    """Parse the lines of a requirements file, ignoring options and comments."""
    found: dict[str, Req] = {}
    for line in text.splitlines():
        if (req := _parse_line(line)) is not None:
            found.setdefault(req.name, req)
    return found


def parse_pyproject(text: str) -> dict[str, Req]:
    """Collect dependencies from ``[project]`` and ``[dependency-groups]``."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    lines: list[str] = []
    project = data.get("project", {})
    lines.extend(project.get("dependencies", []))
    for group in project.get("optional-dependencies", {}).values():
        lines.extend(group)
    for group in data.get("dependency-groups", {}).values():
        lines.extend(item for item in group if isinstance(item, str))
    found: dict[str, Req] = {}
    for line in lines:
        if (req := _parse_line(line)) is not None:
            found.setdefault(req.name, req)
    return found


# --- Ulwazi in the repository (conf.py, requirements) ------------------------

PACKAGE = "ulwazi"

DYNAMIC_THEME = "<dynamic>"

_THEME_FALLBACK = re.compile(
    r"""^\s*html_theme\s*=\s*['"]([\w.-]+)['"]""", re.MULTILINE
)

_SITE_URL_NAMES = ("ogp_site_url", "html_baseurl")

MULTIPROJECT = "multiproject"  # sphinx-multiproject: several docs sets, one folder

MAX_SUBPROJECTS = 20  # sphinx-multiproject projects whose conf.py is read

_PATH = re.compile(r"[\w.-]+(/[\w.-]+)*")


@dataclass
class ConfFacts:
    """What ``conf.py`` sets, as far as it can be read without running it."""

    theme: str | None = None
    extensions: set[str] = field(default_factory=set)
    site_url: str | None = None  # where the docs say they are published
    slug: str | None = None  # Sphinx Stack ``slug``: the path on the RTD-proxy
    subprojects: list[str] = field(default_factory=list)  # multiproject folders


@dataclass
class RepoUlwazi:
    """What the repository says about Ulwazi."""

    theme: str | None = None
    extension_enabled: bool = False
    site_url: str | None = None
    # Where the other docs sets of a sphinx-multiproject folder are published.
    subproject_urls: list[str] = field(default_factory=list)
    slugs: list[str] = field(default_factory=list)  # ``slug`` values, main first
    requirement: Req | None = None
    requirement_file: str | None = None
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def uses_theme(self) -> bool:
        """True if ``html_theme`` is Ulwazi."""
        return self.theme == PACKAGE


def _strings(node: ast.expr) -> list[str]:
    if isinstance(node, ast.List | ast.Tuple | ast.Set):
        return [
            item.value
            for item in node.elts
            if isinstance(item, ast.Constant) and isinstance(item.value, str)
        ]
    return []


def _text(node: ast.expr, known: dict[str, str]) -> tuple[str | None, bool]:
    """Return the text of a string expression and whether it is complete.

    Strings, names of strings assigned earlier in the file and f-strings made
    of those are read in full. An f-string stops at its first part that
    depends on the build (``{version}``, ``{os.environ.get(...)}``): the text
    before it is returned, marked incomplete.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Name):
        return known.get(node.id), node.id in known
    if not isinstance(node, ast.JoinedStr):
        return None, False
    text = ""
    for part in node.values:
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            text += part.value
        elif (
            isinstance(part, ast.FormattedValue)
            and part.conversion == -1
            and part.format_spec is None
            and isinstance(part.value, ast.Name)
            and part.value.id in known
        ):
            text += known[part.value.id]
        else:
            return text, False
    return text, True


def _safe_path(text: str | None) -> str | None:
    """Return a relative path without ``..``, or ``None``."""
    path = (text or "").strip("/")
    if _PATH.fullmatch(path) and ".." not in path.split("/"):
        return path
    return None


def _multiproject_folders(node: ast.expr) -> list[str]:
    """Return the folders of ``multiproject_projects`` that have a ``conf.py``.

    Each key names a project; its folder is the key unless ``path`` says
    otherwise, and ``use_config_file = False`` means it has no ``conf.py``.
    """
    if not isinstance(node, ast.Dict):
        return []
    folders = []
    for key, value in zip(node.keys, node.values, strict=True):
        if not (isinstance(key, ast.Constant) and isinstance(key.value, str)):
            continue
        folder: str | None = key.value
        if isinstance(value, ast.Dict):
            for option, setting in zip(value.keys, value.values, strict=True):
                if not isinstance(option, ast.Constant) or not isinstance(
                    setting, ast.Constant
                ):
                    continue
                if option.value == "path" and isinstance(setting.value, str):
                    folder = setting.value
                elif option.value == "use_config_file" and setting.value is False:
                    folder = None
        if folder := _safe_path(folder):
            folders.append(folder)
    return folders


def _site_url(node: ast.expr, known: dict[str, str]) -> str | None:
    """Return the https URL a ``conf.py`` setting gives, as far as it is known.

    Only the part that does not depend on the build is kept:
    ``f"https://canonical.com/multipass/docs/{version_slug}/"`` gives
    ``https://canonical.com/multipass/docs/``, and
    ``html_baseurl = f"{ogp_site_url}/{release}/"`` gives ``ogp_site_url``.
    A bare domain left from such a cut says nothing about the project.
    """
    text, complete = _text(node, known)
    if not text or not text.startswith("https://") or "{" in text:
        return None
    if complete:
        return text
    text = text[: text.rfind("/") + 1]
    path_start = text.find("/", len("https://"))
    if path_start == -1 or path_start == len(text) - 1:
        return None
    return text


def parse_conf(source: str) -> ConfFacts:  # noqa: PLR0912
    """Read ``html_theme``, ``extensions`` and the site URL from ``conf.py``.

    The site URL is ``ogp_site_url`` or, failing that, ``html_baseurl``, as
    far as it can be read without running the file: strings assigned earlier
    at the top level are filled in, the parts that depend on the build are
    cut off (see ``_site_url``). The Sphinx Stack ``slug`` and, with
    sphinx-multiproject, the folders of the other projects are read too.
    """
    facts = ConfFacts()
    try:
        # Python warns about the project's own code (an invalid escape like
        # "\." in a plain string, for example): not ours to report.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(source)
    except SyntaxError:
        if match := _THEME_FALLBACK.search(source):
            facts.theme = match[1]
        facts.extensions = (
            {PACKAGE} if re.search(r"""['"]ulwazi['"]""", source) else set()
        )
        return facts
    urls: dict[str, str] = {}
    strings: dict[str, str] = {}  # top-level names bound to a known string
    subprojects: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            text, complete = _text(node.value, strings)
            url = _site_url(node.value, strings)
            for target in node.targets:
                if not isinstance(target, ast.Name):
                    continue
                if text is not None and complete:
                    strings[target.id] = text
                else:
                    strings.pop(target.id, None)
                if target.id in _SITE_URL_NAMES:
                    if url:
                        urls[target.id] = url
                elif target.id == "html_theme":
                    value = node.value
                    facts.theme = (
                        value.value
                        if isinstance(value, ast.Constant)
                        and isinstance(value.value, str)
                        else DYNAMIC_THEME
                    )
                elif target.id == "extensions":
                    facts.extensions = set(_strings(node.value))
                elif target.id == "multiproject_projects":
                    subprojects = _multiproject_folders(node.value)
        elif (
            isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == "extensions"
        ):
            facts.extensions |= set(_strings(node.value))
        elif (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Attribute)
            and isinstance(node.value.func.value, ast.Name)
            and node.value.func.value.id == "extensions"
        ):
            for argument in node.value.args:
                facts.extensions |= set(_strings(argument))
                if isinstance(argument, ast.Constant) and isinstance(
                    argument.value, str
                ):
                    facts.extensions.add(argument.value)
    facts.site_url = next((urls[n] for n in _SITE_URL_NAMES if n in urls), None)
    facts.slug = _safe_path(strings.get("slug"))
    if MULTIPROJECT in facts.extensions:
        facts.subprojects = subprojects
    return facts


def _requirement_files(docs: str, rtd_yaml: str | None) -> list[str]:
    paths = list(python_requirements(rtd_yaml)) if rtd_yaml else []
    paths += [
        join(docs, "requirements.txt"),
        join(docs, ".sphinx/requirements.txt"),
        join(docs, "pyproject.toml"),
        "pyproject.toml",
    ]
    return list(dict.fromkeys(paths))


def _read_subprojects(
    files: RepoFiles, docs: str, folders: list[str], result: RepoUlwazi
) -> None:
    """Collect the site URLs and slugs of the sphinx-multiproject projects.

    One folder builds several RTD projects, each with its own ``conf.py``.
    Which project builds which folder is set on Read the Docs, not in the
    repository: the RTD-proxy check matches them by the project that
    serves each address.
    """
    for folder in folders[:MAX_SUBPROJECTS]:
        source = files.read(join(docs, f"{folder}/conf.py"))
        if source is None:
            continue
        facts = parse_conf(source)
        if facts.site_url and facts.site_url not in result.subproject_urls:
            result.subproject_urls.append(facts.site_url)
        if facts.slug and facts.slug not in result.slugs:
            result.slugs.append(facts.slug)


def analyse_repo(
    files: RepoFiles, docs: DocsLocation | None, rtd_yaml: str | None
) -> RepoUlwazi:
    """Inspect ``conf.py`` and the requirements for Ulwazi."""
    result = RepoUlwazi()
    if docs is None:
        return result
    for name in ("conf.py", "custom_conf.py"):
        path = join(docs.path, name)
        source = files.read(path)
        if source is None:
            continue
        facts = parse_conf(source)
        if facts.theme is None and name == "custom_conf.py":
            result.site_url = result.site_url or facts.site_url
            continue
        result.theme = facts.theme
        result.site_url = facts.site_url or result.site_url
        result.slugs = [facts.slug] if facts.slug else []
        _read_subprojects(files, docs.path, facts.subprojects, result)
        result.extension_enabled = PACKAGE in facts.extensions
        if facts.theme:
            result.evidence.append(
                Evidence(
                    "Theme",
                    f"{path} sets html_theme = {facts.theme!r}",
                    files.url(path),
                )
            )
        break
    for path in _requirement_files(docs.path, rtd_yaml):
        text = files.read(path)
        if text is None:
            continue
        found = (
            parse_pyproject(text)
            if path.endswith(".toml")
            else parse_requirements_txt(text)
        )
        if requirement := found.get(PACKAGE):
            result.requirement = requirement
            result.requirement_file = path
            result.evidence.append(
                Evidence(
                    "Requirement",
                    f"{path} requires ulwazi ({requirement.display})",
                    files.url(path),
                )
            )
            break
    return result


LOG = logging.getLogger("adoption")


# --- Upstream Sphinx Stack ---------------------------------------------------


def git_blob_sha(data: bytes) -> str:
    """Return the Git object id of file content (``git hash-object``)."""
    return hashlib.sha1(  # noqa: S324 - Git object ids are SHA-1 by definition
        b"blob %d\x00" % len(data) + data
    ).hexdigest()


def sort_versions(versions: list[str]) -> list[str]:
    """Sort dotted version strings, oldest first; unparsable ones are dropped."""
    parsed: list[tuple[Version, str]] = []
    for text in versions:
        try:
            parsed.append((Version(text), text))
        except InvalidVersion:
            continue
    return [text for _, text in sorted(parsed)]


class Upstream:
    """Reads release tags and tagged files of the Sphinx Stack repository."""

    def __init__(self, github: GitHub, repo: str) -> None:
        self.github = github
        self.repo = repo
        self.owner, _, self.name = repo.partition("/")
        self._versions: list[str] | None = None
        # Per-run results derived from upstream files (see the module docstring).
        self.memo: dict[object, object] = {}

    def versions(self) -> list[str]:
        """Return published (non-draft, non-prerelease) release tags, oldest first."""
        if self._versions is None:
            tags = [
                str(release["tag_name"])
                for release in self.github.releases(self.repo)
                if not release.get("draft") and not release.get("prerelease")
            ]
            self._versions = sort_versions(tags)
            LOG.info("Sphinx Stack releases: %s", ", ".join(self._versions))
        return self._versions

    def latest(self) -> str | None:
        """Return the newest release tag."""
        versions = self.versions()
        return versions[-1] if versions else None

    def file_at_tag(self, tag: str, path: str) -> bytes | None:
        """Read a file as it was at release ``tag``."""
        return self.github.raw(self.owner, self.name, tag, path)

    def text_at_tag(self, tag: str, path: str) -> str | None:
        """Read a text file as it was at release ``tag``."""
        data = self.file_at_tag(tag, path)
        return None if data is None else data.decode("utf-8", errors="replace")


# --- Known upstream problems (see the module docstring) ----------------------

VERSION_FILE = "docs/_dev/version"

UPSTREAM_DOCS = "docs"


@dataclass
class Probe:
    """Everything a correction may look at."""

    files: RepoFiles
    docs: str
    upstream: Upstream
    _requirements: dict[str, Req] | None = field(default=None, repr=False)
    _conf: ConfFacts | None = field(default=None, repr=False)

    def requirements(self) -> dict[str, Req]:
        """Return ``<docs>/requirements.txt`` as a mapping (empty if missing)."""
        if self._requirements is None:
            text = self.files.read(join(self.docs, "requirements.txt")) or ""
            self._requirements = parse_requirements_txt(text)
        return self._requirements

    def conf(self) -> ConfFacts:
        """Return what ``<docs>/conf.py`` sets (empty if missing)."""
        if self._conf is None:
            self._conf = parse_conf(self.files.read(join(self.docs, "conf.py")) or "")
        return self._conf


@dataclass(frozen=True)
class Sign:
    """One observable change made by a release."""

    text: str  # shown in the evidence
    check: Callable[[Probe], bool]


@dataclass(frozen=True)
class Correction:
    """A version that replaces the declared one, with the reasons."""

    version: str
    declared: str
    evidence: list[Evidence]


@dataclass(frozen=True)
class VersionIssue:
    """A release whose version file is known to be wrong.

    A project is corrected when at least one ``required`` sign and at least
    ``min_supporting`` ``supporting`` signs hold.
    """

    declared: str  # what the stale file says
    actual: str  # the release that really ships it
    tag: str  # upstream tag to self-check against
    baseline: str  # last upstream commit (full id) before the release changes
    required: tuple[Sign, ...]
    supporting: tuple[Sign, ...]
    min_supporting: int = 1


def _accepts_only_newer(name: str, accepts: str, rejects: str) -> Sign:
    def check(probe: Probe) -> bool:
        req = probe.requirements().get(normalize_name(name))
        return bool(
            req and not req.vcs and req.accepts(accepts) and not req.accepts(rejects)
        )

    return Sign(f"requirements.txt needs {name} >= {accepts}", check)


def _ulwazi_requirement(probe: Probe) -> bool:
    requirements = probe.requirements()
    return "ulwazi" in requirements and "canonical-sphinx" not in requirements


def _ulwazi_extension(probe: Probe) -> bool:
    extensions = probe.conf().extensions
    return "ulwazi" in extensions and "canonical_sphinx" not in extensions


def _modern_pdf_style(probe: Probe) -> bool:
    return (
        "sphinx-modern-pdf-style" in probe.requirements()
        or "sphinx_modern_pdf_style" in probe.conf().extensions
    )


# Sphinx Stack 3.0: everything below was introduced on 2026-10-16 by #634,
# #646 and #650 ("incorporate Ulwazi 1.0"), right before the tag.
KNOWN_ISSUES: tuple[VersionIssue, ...] = (
    VersionIssue(
        declared="2.0",
        actual="3.0",
        tag="3.0",
        baseline="cfc887196ebfd8aed0a0ed69515e524a133a4308",  # #643, 2026-10-05
        required=(
            Sign(
                "requirements.txt lists ulwazi instead of canonical-sphinx",
                _ulwazi_requirement,
            ),
            Sign(
                "conf.py loads the ulwazi extension instead of canonical_sphinx",
                _ulwazi_extension,
            ),
        ),
        supporting=(
            _accepts_only_newer("sphinx-roles", "1.0", "0.1"),
            _accepts_only_newer("sphinx-terminal", "1.1", "1.0"),
            _accepts_only_newer("sphinx-llm", "1.1", "0.4"),
            Sign("uses sphinx-modern-pdf-style (added in 3.0)", _modern_pdf_style),
        ),
    ),
)


def _upstream_probe(upstream: Upstream, ref: str) -> Probe:
    files = RepoFiles(upstream.github, upstream.owner, upstream.name, ref)
    return Probe(files=files, docs=UPSTREAM_DOCS, upstream=upstream)


def verified_signs(
    issue: VersionIssue, upstream: Upstream
) -> tuple[list[Sign], list[Sign]]:
    """Return the required and supporting signs that really mark the release.

    A sign qualifies only if it holds at the release tag and not at the
    baseline commit. The result is computed once per upstream object.
    """
    key = (issue.tag, issue.baseline)
    if key not in upstream.memo:
        at_tag = _upstream_probe(upstream, issue.tag)
        before = _upstream_probe(upstream, issue.baseline)
        groups: list[list[Sign]] = []
        for signs in (issue.required, issue.supporting):
            kept = []
            for sign in signs:
                if sign.check(at_tag) and not sign.check(before):
                    kept.append(sign)
                else:
                    LOG.warning(
                        "Ignoring Sphinx Stack %s sign %r: it does not separate "
                        "the %s tag from upstream commit %s",
                        issue.actual,
                        sign.text,
                        issue.tag,
                        issue.baseline[:7],
                    )
            groups.append(kept)
        upstream.memo[key] = (groups[0], groups[1])
    return upstream.memo[key]  # type: ignore[return-value]


def correct_version(
    declared: str, probe: Probe, issues: tuple[VersionIssue, ...] = KNOWN_ISSUES
) -> Correction | None:
    """Return the real version when ``declared`` matches a known upstream problem."""
    for issue in issues:
        if declared != issue.declared:
            continue
        shipped = probe.upstream.file_at_tag(issue.tag, VERSION_FILE)
        if (
            shipped is None
            or shipped.decode("utf-8", "replace").strip() != issue.declared
        ):
            continue  # upstream fixed the tag: nothing to correct
        required, supporting = verified_signs(issue, probe.upstream)
        found_required = [sign.text for sign in required if sign.check(probe)]
        found_supporting = [sign.text for sign in supporting if sign.check(probe)]
        if not found_required or len(found_supporting) < issue.min_supporting:
            continue
        return Correction(
            issue.actual,
            declared,
            [
                Evidence(
                    "Version corrected",
                    f"Version file says {declared}, but this is a known upstream "
                    f"problem: Sphinx Stack {issue.tag} still ships "
                    f"'{declared}'. Detected {issue.actual} from: "
                    + "; ".join(found_required + found_supporting),
                )
            ],
        )
    return None


# --- Sphinx Stack version ----------------------------------------------------

LEGACY_LABEL = "< 1.0"

LEGACY_MARKERS = (
    "custom_conf.py",
    ".sphinx/requirements.txt",
    ".sphinx/get_vale_conf.py",
    ".sphinx/spellingcheck.yaml",
)

_VERSION = re.compile(r"^\d+(?:\.\d+)*$")


@dataclass
class StackResult:
    """The Sphinx Stack finding for one project."""

    detected: bool = False
    kind: str = "none"  # "released", "legacy" or "none"
    version: str | None = None  # the version to show
    declared: str | None = None  # what the version file says
    corrected: bool = False
    is_latest: bool = False
    version_file: str | None = None
    version_file_url: str | None = None
    evidence: list[Evidence] = field(default_factory=list)


def detect_stack(
    files: RepoFiles,
    docs: DocsLocation | None,
    upstream: Upstream,
    *,
    latest: str | None,
    correct: bool = True,
) -> StackResult:
    """Detect the Sphinx Stack version.

    The version file is authoritative. A known upstream problem is corrected
    only with supporting evidence (see :data:`KNOWN_ISSUES`).
    """
    result = StackResult()
    if docs is None:
        result.evidence.append(
            Evidence("Documentation folder", "Not found in the repository")
        )
        return result
    result.evidence.append(
        Evidence(
            "Documentation folder",
            f"{docs.path} (found by: {docs.how})",
            files.url(docs.path, kind="tree"),
        )
    )

    if docs.version_file:
        text = (files.read(docs.version_file) or "").strip()
        result.version_file = docs.version_file
        result.version_file_url = files.url(docs.version_file)
        if _VERSION.match(text):
            result.detected = True
            result.kind = "released"
            result.declared = result.version = text
            result.evidence.append(
                Evidence(
                    "Version file",
                    f"{docs.version_file} says {text}",
                    result.version_file_url,
                )
            )
            if correct:
                probe = Probe(files=files, docs=docs.path, upstream=upstream)
                if correction := correct_version(text, probe):
                    result.version = correction.version
                    result.corrected = True
                    result.evidence.extend(correction.evidence)
            result.is_latest = result.version == latest
            return result
        result.evidence.append(
            Evidence(
                "Version file",
                f"{docs.version_file} has unexpected content and was ignored",
                result.version_file_url,
            )
        )

    for marker in LEGACY_MARKERS:
        if files.exists(join(docs.path, marker)):
            result.detected = True
            result.kind = "legacy"
            result.version = LEGACY_LABEL
            result.evidence.append(
                Evidence(
                    "Legacy Starter Pack",
                    f"No version file, but {marker} exists (Starter Pack before 1.0)",
                    files.url(join(docs.path, marker)),
                )
            )
            return result
    result.evidence.append(
        Evidence("Sphinx Stack", "No version file or Starter Pack files found")
    )
    return result
