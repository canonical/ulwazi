#!/usr/bin/env python3
"""Update a documentation project to the latest Sphinx Stack release.

Run inside the project's git repository:

  stack.py detect --upstream DIR   starting version, Stack files, conf.py
                                   facts, content that the update affects
  stack.py plan   --upstream DIR   what the update does to each Stack file
  stack.py apply  --upstream DIR   the mechanical part of the plan
  stack.py check                   after the update: configuration, templates,
                                   styles, requirements, leftover references

DIR is a clone of https://github.com/canonical/sphinx-stack with its tags; it
is cloned there if it doesn't exist. The target is the latest release plus the
fixes made after it on main, unless main has new features (see detect).

Run check with the Python of the docs virtual environment (for example
docs/.venv/bin/python): it reads conf.py through Sphinx and inspects the
installed Ulwazi theme. The other commands need only Python 3.10+ and git.
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import difflib
import importlib
import importlib.metadata
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass, field
from pathlib import Path

UPSTREAM_URL = "https://github.com/canonical/sphinx-stack.git"
# Workflows that the Sphinx Stack ships for the projects that use it.
STACK_WORKFLOWS = frozenset(
    {
        "automatic-doc-checks.yml",
        "check-removed-urls.yml",
        "cla-check.yml",
        "markdown-style-checks.yml",
        "sphinx-python-dependency-build-checks.yml",
    }
)
# Sphinx Stack files in the docs folder. `.sphinx/x` is folded into `_dev/x`:
# the folder was renamed in 2.0.
DOCS_FILES = frozenset(
    {
        ".gitignore",
        ".wokeignore",
        ".wordlist.txt",
        "Makefile",
        "Makefile.sp",
        "_templates/footer.html",
        "_templates/header.html",
        "conf.py",
        "custom_conf.py",
        "init.sh",
        "make.bat",
        "requirements.txt",
    }
)
DOCS_DIRS = ("_dev/", "metrics/")
# Owned by the project once created: added when missing, never merged.
PLACEHOLDERS = frozenset({".custom_wordlist.txt", "redirects.txt"})
# Ported by hand even when unchanged: their settings belong in conf.py.
ALWAYS_PORT = frozenset({"custom_conf.py"})
RTD_NAMES = (".readthedocs.yaml", ".readthedocs.yml")
ACTIONS = ("MERGE", "PORT", "REPLACE", "ADD", "DELETE", "OFFER", "KEEP", "PROJECT")
MAX_CONFLICTS = 127  # git merge-file caps its exit code here; above: an error
PREFER_MARGIN = 0.02  # a merge base this close to the best one is "as good"
SHOWN = 8  # items listed per finding
MIN_PYTHON = (3, 11, 5)  # Ulwazi 1.0.3 and later
EXECUTABLE = 0o755
REGULAR = 0o644

# Content that a Sphinx Stack release changed or removed: (name, regex, fix).
CONTENT_TRIGGERS = (
    (
        "sphinx-tabs directives",
        r"\{(?:tabs|tab|group-tab|code-tab)\}|^\s*\.\. (?:tabs|tab|group-tab|code-tab)::",
        "3.0 removed sphinx-tabs: use sphinx-design tab-set/tab-item",
    ),
    (
        "none role",
        r"\{none\}`|:none:`",
        "3.0 removed it (sphinx-roles 1.0): use a comment",
    ),
    (
        "filtered-toctree",
        r"\{filtered-toctree\}|^\s*\.\. filtered-toctree::",
        "3.0 removed it: use toctree and drop the filter prefixes",
    ),
    (
        "terminal :input: option",
        r"^\s*:input:",
        "sphinx-terminal 1.0: the command is the first line of the body",
    ),
    (
        "ubuntu-images directive",
        r"\{ubuntu-images\}|^\s*\.\. ubuntu-images::",
        "3.0 removed it from the defaults: keep the package if used",
    ),
    (
        "wokeignore directive",
        r"\{wokeignore\}|^\s*\.\. wokeignore::|:wokeignore:`",
        "1.5 removed it: use the vale-ignore role",
    ),
    (
        "page metadata that Ulwazi ignores",
        r"^:?(relatedlinks|discourse|sequential_nav):",
        "canonical-sphinx rendered related links and previous/next buttons; Ulwazi doesn't: tell the user",
    ),
)
CODE_FENCE = re.compile(r"^\s*(```+|~~~+|:::+)")
# Markers of the Furo-based theme in project CSS and JavaScript.
FURO_TOKENS = re.compile(
    r"data-theme|--color-[a-z-]+|furo|sidebar-drawer|toc-drawer|"
    r"content-icon-container|related-pages|bottom-of-page|theme-toggle"
)
# Mentions of removed or renamed things, anywhere in the repository.
LEFTOVERS = (
    r"\.sphinx/|custom_conf\.py|canonical[-_]sphinx|sphinx[-_]tabs|reredirects|"
    r"contributor[-_]listing|filtered[-_]toctree|last[-_]updated[-_]by[-_]git|"
    r"\bfuro\b|GTM-KNX3CJC|documentation-workflows/"
)
REMOVED_EXTENSIONS = {
    "canonical_sphinx": ("ERROR", "replaced by ulwazi"),
    "sphinx_tabs.tabs": ("ERROR", "removed in 3.0; use sphinx-design tab-set"),
    "sphinx_reredirects": (
        "ERROR",
        "removed in 3.0; move the redirects to redirects.txt",
    ),
    "sphinx_contributor_listing": ("WARN", "removed in 3.0; Ulwazi doesn't support it"),
    "sphinx_filtered_toctree": ("WARN", "removed in 3.0"),
    "sphinx_last_updated_by_git": (
        "WARN",
        "removed in 3.0; sphinx-sitemap sets lastmod",
    ),
    "sphinx_ubuntu_images": (
        "WARN",
        "removed from the defaults in 3.0; keep only if used",
    ),
    "notfound.extension": ("INFO", "Ulwazi activates it; upstream no longer lists it"),
}
DEPRECATED_CONTEXT = {
    "repo_default_branch": "repo_branch",
    "github_version": "repo_branch",
    "github_folder": "repo_folder",
}
IGNORED_CONTEXT = {
    "github_issues": "no Ulwazi template reads it",
    "display_contributors": "not supported (ulwazi#196)",
    "sequential_nav": "previous/next buttons aren't supported yet (ulwazi#196)",
    "discourse_prefix": "canonical-sphinx only",
    "feedback_link": "canonical-sphinx only",
    "path": "reserved",
}
BRAND_CONTEXT = ("logo_title", "logo_link_URL", "logo_img_URL")
REMOVED_PACKAGES = {
    "canonical-sphinx": "replaced by ulwazi",
    "rst2html": "not on PyPI; pip fails on the whole file",
    "sphinx-tabs": "removed in 3.0",
    "sphinx-reredirects": "removed in 3.0",
    "sphinx-contributor-listing": "removed in 3.0",
    "sphinx-filtered-toctree": "removed in 3.0",
    "sphinx-last-updated-by-git": "removed in 3.0",
    "sphinx-notfound-page": "a dependency of Ulwazi; upstream no longer lists it",
    "furo": "the old theme",
}


def run(*args: str, cwd: Path | None = None, check: bool = True) -> str:
    """Run a command and return its standard output."""
    result = subprocess.run(args, cwd=cwd, check=check, capture_output=True, text=True)
    return result.stdout


def version_key(tag: str) -> tuple[int, ...]:
    """Sort key for release tags: pre-extension, 1.0.0, ..., 2.0, 3.0."""
    return (0,) if tag == "pre-extension" else tuple(int(p) for p in tag.split("."))


def fold(rel: str) -> str:
    """Map the pre-2.0 dev folder (`.sphinx/`) to its new name (`_dev/`)."""
    return "_dev/" + rel[len(".sphinx/") :] if rel.startswith(".sphinx/") else rel


def classify(path: str, docs_prefix: str) -> tuple[str, str] | None:
    """Return (scope, key) for a Sphinx Stack path upstream, None otherwise."""
    if path.startswith(".github/"):
        name = path.rsplit("/", 1)[-1]
        if path.startswith(".github/workflows/") and name in STACK_WORKFLOWS:
            return ("root", path)
        return None
    if path in RTD_NAMES:
        return ("root", ".readthedocs.yaml")
    if docs_prefix and not path.startswith(docs_prefix):
        return ("root", path) if path == ".wokeignore" else None
    key = fold(path[len(docs_prefix) :])
    if key in DOCS_FILES or key in PLACEHOLDERS or key.startswith(DOCS_DIRS):
        return ("docs", key)
    return None


@dataclass
class Blob:
    """A file at an upstream ref."""

    path: str
    mode: str
    sha: str


class Upstream:
    """A clone of the Sphinx Stack repository."""

    def __init__(self, path: Path) -> None:
        """Open the clone, cloning it first if it doesn't exist."""
        if not (path / ".git").exists():
            print(f"Cloning {UPSTREAM_URL} into {path} ...", file=sys.stderr)
            run("git", "clone", "--quiet", UPSTREAM_URL, str(path))
        self.path = path
        if self.git("rev-parse", "--is-shallow-repository").strip() == "true":
            sys.exit(f"{path} is a shallow clone: clone it again without --depth.")
        names = self.git("tag").split()
        self.tags = sorted(
            (
                t
                for t in names
                if t == "pre-extension" or re.fullmatch(r"\d+(\.\d+)*", t)
            ),
            key=version_key,
        )
        if not self.tags:
            sys.exit(f"{path} has no release tags: is it a clone of {UPSTREAM_URL}?")
        self._files: dict[str, dict[tuple[str, str], Blob]] = {}
        self._history: dict[tuple[str, str], set[str]] | None = None
        self._texts: dict[str, list[str]] = {}

    def git(self, *args: str, check: bool = True) -> str:
        """Run git in the clone."""
        return run("git", *args, cwd=self.path, check=check)

    def lines(self, sha: str) -> list[str]:
        """Return the lines of a blob (cached)."""
        if sha not in self._texts:
            self._texts[sha] = self.git("cat-file", "blob", sha).splitlines()
        return self._texts[sha]

    def text(self, sha: str) -> str:
        """Return the content of a blob."""
        return self.git("cat-file", "blob", sha)

    def stack_files(self, ref: str) -> dict[tuple[str, str], Blob]:
        """Return the Sphinx Stack files at a ref, by (scope, key)."""
        if ref not in self._files:
            entries = {}
            for line in self.git("ls-tree", "-r", ref).splitlines():
                meta, path = line.split("\t", 1)
                mode, _, sha = meta.split()
                entries[path] = Blob(path, mode, sha)
            prefix = "docs/" if "docs/conf.py" in entries else ""
            self._files[ref] = {
                found: blob
                for path, blob in entries.items()
                if (found := classify(path, prefix))
            }
        return self._files[ref]

    def history(self) -> dict[tuple[str, str], set[str]]:
        """Return every blob that each Sphinx Stack file ever had upstream."""
        if self._history is None:
            self._history = {}
            out = self.git(
                "log", "--all", "--raw", "--no-abbrev", "--no-renames", "--format="
            )
            for line in out.splitlines():
                if not line.startswith(":"):
                    continue
                meta, path = line.split("\t", 1)
                sha = meta.split()[3]
                if set(sha) == {"0"}:
                    continue
                # A root path belongs to the docs folder before 1.0 (the Stack
                # was the repository root) and to the repository after: both.
                prefixes = ("docs/",) if path.startswith("docs/") else ("", "docs/")
                for found in {classify(path, p) for p in prefixes} - {None}:
                    self._history.setdefault(found, set()).add(sha)  # type: ignore[arg-type]
        return self._history

    def contains(self, tag: str, ref: str) -> bool:
        """Return whether ref contains the tag's commit."""
        args = ["git", "merge-base", "--is-ancestor", tag, ref]
        return (
            subprocess.run(
                args, cwd=self.path, check=False, capture_output=True
            ).returncode
            == 0
        )

    def release_of(self, ref: str) -> str:
        """Return the newest release that ref contains."""
        reachable = [t for t in self.tags if self.contains(t, ref)]
        return max(reachable, key=version_key) if reachable else self.tags[-1]

    def releases_up_to(self, ref: str) -> list[str]:
        """Return the releases up to ref's release, newest first.

        Compared by version, not ancestry: some tags (pre-extension, 1.3.0) sit
        on side branches that main doesn't contain.
        """
        newest = version_key(self.release_of(ref))
        return [t for t in self.tags if version_key(t) <= newest][::-1]

    def default_branch(self) -> str:
        """Return the remote default branch, such as origin/main."""
        ref = self.git("rev-parse", "--abbrev-ref", "origin/HEAD", check=False).strip()
        return ref or "origin/main"


@dataclass
class Target:
    """The upstream ref to update to."""

    ref: str
    release: str
    label: str
    left_out: list[str] = field(default_factory=list)


def resolve_target(up: Upstream, explicit: str | None) -> Target:
    """Pick the latest release, plus the later fixes on main when safe."""
    if explicit:
        release = up.release_of(explicit)
        return Target(explicit, release, f"{explicit} (release {release})")
    latest, main = up.tags[-1], up.default_branch()
    commits = up.git("log", "--format=%h %s", f"{latest}..{main}").splitlines()
    if not commits:
        return Target(latest, latest, latest)
    features = [
        c for c in commits if re.match(r"^\S+ \w+(\([^)]*\))?!:|^\S+ feat\b", c)
    ]
    if features:
        return Target(latest, latest, latest, features)
    sha = up.git("rev-parse", "--short", main).strip()
    return Target(
        main, latest, f"{latest} + {len(commits)} later fixes ({main} at {sha})"
    )


class Project:
    """The documentation project in the current git repository."""

    def __init__(self, docs: str | None) -> None:
        """Find the repository and its docs folder."""
        self.root = Path(run("git", "rev-parse", "--show-toplevel").strip())
        self.tracked = set(run("git", "ls-files", "-z", cwd=self.root).split("\0")) - {
            ""
        }
        if docs:
            self.docs, self.docs_source = docs.strip("/") or ".", "--docs"
        else:
            self.docs, self.docs_source = self.find_docs()

    def find_docs(self) -> tuple[str, str]:
        """Find the docs folder from the Read the Docs configuration or conf.py."""
        for name in (*RTD_NAMES, *(f"docs/{n}" for n in RTD_NAMES)):
            path = self.root / name
            if path.is_file():
                pattern = r"^\s*configuration:\s*['\"]?([^'\"\s#]+)"
                match = re.search(pattern, path.read_text(), re.MULTILINE)
                if match and match[1] in self.tracked:
                    return str(
                        Path(match[1]).parent
                    ), f"{name}: configuration: {match[1]}"
        confs = sorted(
            p for p in self.tracked if p == "conf.py" or p.endswith("/conf.py")
        )
        with_make = [
            p
            for p in confs
            if str(Path(p).parent / "Makefile").removeprefix("./") in self.tracked
        ]
        if len(with_make) == 1:
            return str(Path(with_make[0]).parent), "the only conf.py next to a Makefile"
        sys.exit(
            "Can't tell the docs folder: pass --docs. conf.py files: "
            + (", ".join(confs) or "none")
        )

    def path(self, scope: str, key: str) -> str:
        """Return the project path of a Sphinx Stack file."""
        return key if scope == "root" or self.docs == "." else f"{self.docs}/{key}"

    def locate(self, scope: str, key: str) -> str | None:
        """Return the tracked project path of a Sphinx Stack file, if any."""
        if scope == "root" and key == ".readthedocs.yaml":
            names = [*RTD_NAMES, *(self.path("docs", n) for n in RTD_NAMES)]
        elif key.startswith(".github/workflows/"):
            names = [key, key.removesuffix(".yml") + ".yaml"]
        elif key.startswith("_dev/"):
            names = [
                self.path(scope, key),
                self.path(scope, ".sphinx/" + key[len("_dev/") :]),
            ]
        else:
            names = [self.path(scope, key)]
        return next((n for n in names if n in self.tracked), None)

    def dev_files(self) -> list[str]:
        """Return the tracked files in the project's dev folders."""
        prefixes = tuple(self.path("docs", d) for d in ("_dev/", ".sphinx/"))
        return sorted(p for p in self.tracked if p.startswith(prefixes))

    def blob(self, path: str) -> str:
        """Return the git blob id of a project file, as it is now."""
        return run("git", "hash-object", "--", path, cwd=self.root).strip()

    def read(self, rel: str) -> str:
        """Return a docs-folder file's text (tracked or new), or an empty string."""
        path = self.root / self.path("docs", rel)
        return path.read_text(errors="replace") if path.is_file() else ""

    def sources(self) -> list[str]:
        """Return the tracked MyST and reST sources of the docs."""
        prefix = "" if self.docs == "." else self.docs + "/"
        skip = (
            prefix + "_dev/",
            prefix + ".sphinx/",
            prefix + "_build/",
            prefix + ".venv",
        )
        return sorted(
            p
            for p in self.tracked
            if p.startswith(prefix)
            and p.endswith((".md", ".rst", ".txt"))
            and not p.startswith(skip)
        )


@dataclass
class Entry:
    """One line of the plan."""

    action: str
    path: str
    detail: str
    source: str = ""
    upstream: str = ""
    base: str = ""


def similarity(up: Upstream, sha: str, lines: list[str]) -> float:
    """Return how similar an upstream blob is to the given lines."""
    return difflib.SequenceMatcher(None, up.lines(sha), lines, autojunk=False).ratio()


def closest(
    up: Upstream, tags: list[str], found: tuple[str, str], text: str, prefer: str = ""
) -> tuple[str, float]:
    """Return the release whose copy of a file is most similar to text.

    A release within PREFER_MARGIN of the best (the starting version) wins.
    """
    lines = text.splitlines()
    ratios = {
        t: similarity(up, b.sha, lines)
        for t in tags
        if (b := up.stack_files(t).get(found))
    }
    if not ratios:
        return "", 0.0
    best = max(ratios, key=lambda t: (ratios[t], version_key(t)))
    if prefer in ratios and ratios[prefer] >= ratios[best] - PREFER_MARGIN:
        best = prefer
    return best, ratios[best]


def plan_existing(
    up: Upstream, project: Project, target: Target, found: tuple[str, str], prefer: str
) -> Entry | None:
    """Classify a Stack file that both the target and the project have."""
    scope, key = found
    source = project.locate(scope, key)
    if source is None or key in PLACEHOLDERS:
        return None
    blob = up.stack_files(target.ref)[found]
    dest = source if key == ".readthedocs.yaml" else project.path(scope, key)
    if key.startswith(".github/workflows/"):
        dest = source
    sha = project.blob(source)
    moved = f" (moved from {source})" if source != dest else ""
    if sha == blob.sha and not moved:
        return None
    if sha == blob.sha or sha in up.history().get(found, set()):
        return Entry(
            "REPLACE", dest, "unchanged upstream copy" + moved, source, blob.path
        )
    base, ratio = closest(
        up,
        up.releases_up_to(target.ref),
        found,
        (project.root / source).read_text(),
        prefer,
    )
    if key == "conf.py" and base == "pre-extension":
        # Before 1.0, conf.py was the Stack's and custom_conf.py the project's.
        detail = (
            "pre-extension conf.py, changed: replaced; port its changes (git show HEAD:"
            + source
            + ")"
        )
        return Entry("REPLACE", dest, detail, source, blob.path)
    base_blob = up.stack_files(base).get(found)
    if base_blob and base_blob.sha == blob.sha and not moved:
        return Entry(
            "KEEP",
            dest,
            f"changed by the project; upstream unchanged since {base}",
            source,
        )
    detail = f"changed by the project; merge base {base} ({ratio:.0%} similar){moved}"
    return Entry("MERGE", dest, detail, source, blob.path, base)


def plan_file(
    up: Upstream, project: Project, target: Target, found: tuple[str, str], prefer: str
) -> Entry | None:
    """Classify one Sphinx Stack file."""
    scope, key = found
    source = project.locate(scope, key)
    wanted = up.stack_files(target.ref)
    if found in wanted:
        if source is not None:
            return plan_existing(up, project, target, found, prefer)
        if scope == "root":
            return Entry(
                "OFFER",
                project.path(scope, key),
                "new upstream file: add it?",
                upstream=wanted[found].path,
            )
        return Entry(
            "ADD",
            project.path(scope, key),
            "missing; added from upstream",
            upstream=wanted[found].path,
        )
    if source is None:
        return None
    if key in ALWAYS_PORT or project.blob(source) not in up.history().get(found, set()):
        return Entry(
            "PORT",
            source,
            "removed upstream; port the project's changes, then delete",
            source,
        )
    return Entry("DELETE", source, "removed upstream; unchanged copy", source)


def note_layout(plan: list[Entry], project: Project) -> None:
    """Point out upstream root files that name docs/ when the docs are elsewhere."""
    if project.docs == "docs":
        return
    for e in plan:
        names_docs = e.path.startswith(".github/") or Path(e.path).name in RTD_NAMES
        if e.action in ("REPLACE", "MERGE", "ADD", "OFFER") and names_docs:
            e.detail += f"; upstream assumes docs/: point it to {project.docs}"


def make_plan(
    up: Upstream, project: Project, target: Target, prefer: str
) -> list[Entry]:
    """Classify every Sphinx Stack file for an update to the target."""
    wanted = up.stack_files(target.ref)
    keys = {k for t in up.releases_up_to(target.ref) for k in up.stack_files(t)} | set(
        wanted
    )
    plan: list[Entry] = []
    planned: set[str] = set()
    # Wanted keys first: when two keys map to one project file (docs at the
    # repository root), the target's key wins.
    for found in sorted(keys, key=lambda f: (f not in wanted, f)):
        where = project.locate(*found) or project.path(*found)
        if where in planned:
            continue
        planned.add(where)
        if entry := plan_file(up, project, target, found, prefer):
            plan.append(entry)
    known = {e.source or e.path for e in plan} | {project.locate(*f) for f in keys}
    for path in project.dev_files():
        if path not in known:
            hint = (
                "; move it to _dev/ and update its references"
                if "/.sphinx/" in f"/{path}"
                else ""
            )
            plan.append(
                Entry(
                    "PROJECT",
                    path,
                    "the project's own file in the dev folder: keep" + hint,
                    path,
                )
            )
    note_layout(plan, project)
    return sorted(plan, key=lambda e: (ACTIONS.index(e.action), e.path))


def print_plan(plan: list[Entry], target: Target) -> None:
    """Print the plan as a table."""
    print(f"Update of the Sphinx Stack files to {target.label}:")
    if not plan:
        print("  nothing to do: every Sphinx Stack file matches the target")
    width = max((len(e.path) for e in plan), default=0)
    for e in plan:
        print(f"  {e.action:<8} {e.path:<{width}}  {e.detail}")
    counts = {a: sum(e.action == a for e in plan) for a in ACTIONS}
    print("Total: " + ", ".join(f"{n} {a}" for a, n in counts.items() if n))


def write_blob(up: Upstream, blob: Blob, dest: Path) -> None:
    """Write an upstream file to the project, with its file mode."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(up.text(blob.sha))
    dest.chmod(EXECUTABLE if blob.mode == "100755" else REGULAR)


def merge(up: Upstream, project: Project, entry: Entry, target: Target) -> int:
    """Three-way merge one file into the project; return the conflict count."""
    found = next(
        k for k, b in up.stack_files(target.ref).items() if b.path == entry.upstream
    )
    base = up.stack_files(entry.base)[found]
    with tempfile.TemporaryDirectory() as tmp:
        base_file, new_file = Path(tmp, "base"), Path(tmp, "new")
        base_file.write_text(up.text(base.sha))
        new_file.write_text(up.text(up.stack_files(target.ref)[found].sha))
        labels = (
            f"project ({entry.source})",
            f"Sphinx Stack {entry.base}",
            f"Sphinx Stack {target.release}",
        )
        args = ["git", "merge-file", "-p", "--diff3"]
        for label in labels:
            args += ["-L", label]
        args += [str(project.root / entry.source), str(base_file), str(new_file)]
        result = subprocess.run(args, check=False, capture_output=True, text=True)
    if not 0 <= result.returncode <= MAX_CONFLICTS:
        sys.exit(f"git merge-file failed for {entry.source}: {result.stderr}")
    dest = project.root / entry.path
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(result.stdout)
    return result.returncode


def apply_entry(up: Upstream, project: Project, target: Target, entry: Entry) -> int:
    """Apply one plan entry; return its conflict count."""
    conflicts = 0
    by_path = {b.path: b for b in up.stack_files(target.ref).values()}
    if entry.action in ("REPLACE", "ADD", "OFFER"):
        write_blob(up, by_path[entry.upstream], project.root / entry.path)
    elif entry.action == "MERGE":
        conflicts = merge(up, project, entry, target)
    elif entry.action == "DELETE":
        (project.root / entry.path).unlink(missing_ok=True)
    if (
        entry.source
        and entry.source != entry.path
        and entry.action in ("REPLACE", "MERGE")
    ):
        (project.root / entry.source).unlink()
    return conflicts


def fix_version_file(project: Project, target: Target) -> None:
    """Make the version file name the target release (3.0 shipped one that says 2.0)."""
    path = project.root / project.path("docs", "_dev/version")
    if path.is_file() and path.read_text().strip() != target.release:
        print(
            f"Version file said {path.read_text().strip()!r}: set to {target.release!r}"
        )
        path.write_text(target.release + "\n")


def apply_plan(
    up: Upstream,
    project: Project,
    target: Target,
    plan: list[Entry],
    args: argparse.Namespace,
) -> int:
    """Apply the mechanical part of the plan; return an exit code."""
    skip, add = set(args.skip or []), set(args.add or [])
    mechanical = ("REPLACE", "ADD", "MERGE", "DELETE", "OFFER")
    todo = [
        e
        for e in plan
        if e.action in mechanical
        and e.path not in skip
        and (e.action != "OFFER" or e.path in add)
    ]
    paths = sorted(
        {
            p
            for e in todo
            for p in (e.path, e.source)
            if p and (project.root / p).exists()
        }
    )
    dirty = (
        run("git", "status", "--porcelain", "--", *paths, cwd=project.root).strip()
        if paths
        else ""
    )
    if dirty and not args.force:
        print("Uncommitted changes in files that the update would overwrite:\n" + dirty)
        print("Commit or stash them first, or pass --force.")
        return 1
    done: dict[str, int] = {}
    conflicts = []
    for entry in todo:
        if count := apply_entry(up, project, target, entry):
            conflicts.append(
                f"  {entry.path}: {count} conflict(s); merge base {entry.base}"
            )
        done[entry.action] = done.get(entry.action, 0) + 1
    fix_version_file(project, target)
    print("Done: " + (", ".join(f"{n} {a}" for a, n in done.items()) or "nothing"))
    if conflicts:
        print("Resolve these conflicts (look for <<<<<<<, |||||||, =======, >>>>>>>):")
        print("\n".join(conflicts))
    left = [
        e
        for e in plan
        if e.action in ("PORT", "PROJECT")
        or (e.action == "OFFER" and e.path not in add)
    ]
    if left:
        print("Left for you:")
        for e in left:
            print(f"  {e.action:<8} {e.path}  {e.detail}")
    return 0


# --- detect ---


def literal(node: ast.AST) -> object:
    """Return a literal value, or a short description for anything else."""
    try:
        return ast.literal_eval(node)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return f"<{type(node).__name__}>"


def conf_facts(text: str) -> dict[str, object]:
    """Return the top-level settings of conf.py, without running it."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        return {"<parse error>": str(error)}
    facts: dict[str, object] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        ):
            name, value = node.targets[0].id, node.value
            if isinstance(value, ast.Dict):
                facts[name] = {
                    literal(k): literal(v)
                    for k, v in zip(value.keys, value.values, strict=True)
                    if k
                }
            else:
                facts[name] = literal(value)
        elif isinstance(node, ast.FunctionDef) and node.name == "setup":
            facts["setup()"] = "defined: conf.py registers its own Sphinx hooks"
        elif isinstance(node, ast.Import | ast.ImportFrom):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            facts.setdefault("imports", [])
            facts["imports"].extend(names)  # type: ignore[union-attr]
    return facts


def strip_code(lines: list[str]) -> list[tuple[int, str]]:
    """Return numbered lines outside fenced code blocks (MyST)."""
    out, fence = [], ""
    for number, line in enumerate(lines, 1):
        match = CODE_FENCE.match(line)
        if fence:
            if (
                match
                and match[1][0] == fence[0]
                and len(match[1]) >= len(fence)
                and not line.strip()[len(match[1]) :].strip()
            ):
                fence = ""
            continue
        if (
            match
            and match[1].startswith(("```", "~~~"))
            and not re.search(r"\{[a-z-]+\}", line)
        ):
            fence = match[1]
            continue
        out.append((number, line))
    return out


def scan_content(project: Project) -> list[tuple[str, str, list[str]]]:
    """Return (trigger, fix, locations) for content that the update affects."""
    patterns = [(name, re.compile(rx), fix) for name, rx, fix in CONTENT_TRIGGERS]
    hits: dict[str, list[str]] = {}
    for path in project.sources():
        text = (project.root / path).read_text(errors="replace")
        for number, line in strip_code(text.splitlines()):
            for name, pattern, _ in patterns:
                if pattern.search(line) and (
                    name != "terminal :input: option" or "terminal" in text
                ):
                    hits.setdefault(name, []).append(f"{path}:{number}")
    return [(name, fix, hits[name]) for name, _, fix in patterns if name in hits]


def myst_usage(project: Project) -> dict[str, int]:
    """Count MyST syntax that canonical-sphinx enabled by default."""
    counts = {"substitution": 0, "deflist": 0, "linkify": 0}
    for path in project.sources():
        if not path.endswith(".md"):
            continue
        lines = [
            line
            for _, line in strip_code(
                (project.root / path).read_text(errors="replace").splitlines()
            )
        ]
        for i, line in enumerate(lines):
            counts["substitution"] += len(re.findall(r"\{\{[^{}]+\}\}", line))
            if line.startswith((": ", ":   ")) and i and lines[i - 1].strip():
                counts["deflist"] += 1
            counts["linkify"] += len(
                re.findall(r"(?<![(<\[`\"'=])\bhttps?://[^\s)>\]`]+", line)
            )
    return counts


@dataclass
class State:
    """What detect finds."""

    docs: str
    docs_source: str
    declared: str
    version_file: str
    theme: str
    starting: str
    why: str
    evidence: list[str]


def find_starting(up: Upstream, project: Project) -> State:
    """Work out the Sphinx Stack version that the project started from."""
    declared, version_file = "", ""
    for rel in ("_dev/version", ".sphinx/version"):
        if project.path("docs", rel) in project.tracked:
            declared, version_file = (
                project.read(rel).strip(),
                project.path("docs", rel),
            )
            break
    conf, reqs = project.read("conf.py"), project.read("requirements.txt")
    ulwazi = bool(
        re.search(r"[\"']ulwazi[\"']", conf) or re.search(r"(?im)^\s*ulwazi\b", reqs)
    )
    bundle = "canonical_sphinx" in conf or bool(
        re.search(r"(?im)^\s*canonical-sphinx", reqs)
    )
    custom_conf = project.path("docs", "custom_conf.py") in project.tracked
    theme = (
        "ulwazi"
        if ulwazi
        else "canonical_sphinx (Furo)"
        if bundle
        else "neither ulwazi nor canonical_sphinx"
    )
    matches: dict[str, int] = {}
    evidence = []
    for found in sorted({k for t in up.tags for k in up.stack_files(t)}):
        source = project.locate(*found)
        if source is None or found[1] in PLACEHOLDERS:
            continue
        sha = project.blob(source)
        same = [
            t for t in up.tags if (b := up.stack_files(t).get(found)) and b.sha == sha
        ]
        for tag in same:
            matches[tag] = matches.get(tag, 0) + 1
        if same:
            evidence.append(f"{source}: identical to {', '.join(same)}")
        else:
            tag, ratio = closest(
                up, up.tags[::-1], found, (project.root / source).read_text()
            )
            evidence.append(f"{source}: changed; most similar to {tag} ({ratio:.0%})")
    starting, why = declared, f"{version_file} says {declared}" if declared else ""
    if declared == "2.0" and ulwazi:
        starting, why = (
            "3.0",
            "the 3.0 release ships a version file that says 2.0, and the project uses Ulwazi",
        )
    elif declared == "1.3.1" and matches.get("1.4.0", 0) > matches.get("1.3.1", 0):
        starting, why = (
            "1.4.0",
            "the 1.4.0 release ships a version file that says 1.3.1",
        )
    elif not declared and custom_conf:
        starting, why = "pre-extension", "custom_conf.py and no version file"
    elif not declared and matches:
        starting = max(matches, key=lambda t: (matches[t], version_key(t)))
        why = f"no version file; the files match {starting} best"
    return State(
        project.docs,
        project.docs_source,
        declared,
        version_file,
        theme,
        starting,
        why,
        evidence,
    )


def print_conf_facts(project: Project) -> None:
    """Print the conf.py settings that the update depends on."""
    facts = conf_facts(project.read("conf.py"))
    keys = (
        "project",
        "html_title",
        "html_theme",
        "extensions",
        "templates_path",
        "html_static_path",
        "html_favicon",
        "html_css_files",
        "html_js_files",
        "html_theme_options",
        "slug",
        "myst_enable_extensions",
        "redirects",
        "rediraffe_redirects",
        "rediraffe_dir_only",
        "toc_filter_exclude",
        "notfound_urls_prefix",
        "notfound_template",
        "exclude_patterns",
        "imports",
        "setup()",
    )
    print("conf.py (read, not run):")
    for key in keys:
        if key in facts:
            print(f"  {key} = {facts[key]!r}")
    context = facts.get("html_context")
    if isinstance(context, dict):
        print(f"  html_context keys: {', '.join(str(k) for k in context)}")
    myst = facts.get("myst_enable_extensions")
    if "myst_parser" in str(facts.get("extensions")) or project.sources():
        usage = myst_usage(project)
        print(
            f"  MyST syntax in use (outside code): {', '.join(f'{k} {v}' for k, v in usage.items())}"
        )
        if isinstance(myst, list | set | tuple):
            missing = sorted(
                {"substitution", "deflist", "linkify"} - {str(m) for m in myst}
            )
            used = [m for m in missing if usage[m]]
            if used:
                print(
                    f"  ! myst_enable_extensions is set without {', '.join(used)}: canonical-sphinx added them,"
                )
                print(
                    "    Ulwazi doesn't (an explicit setting replaces its defaults). Add them."
                )


def detect(up: Upstream, project: Project) -> int:
    """Print what the update starts from and what it affects."""
    state = find_starting(up, project)
    print(f"Docs folder:      {state.docs}  ({state.docs_source})")
    print(
        f"Version file:     {state.version_file + ' says ' + state.declared if state.version_file else 'none'}"
    )
    print(f"Theme:            {state.theme}")
    print(f"Starting version: {state.starting or 'unknown'}  ({state.why})")
    target = resolve_target(up, None)
    print(f"Target:           {target.label}")
    if target.left_out:
        print("  Not included (new features on main after the release):")
        print("\n".join("    " + c for c in target.left_out))
    later = up.git(
        "log", "--format=%h %s", f"{up.tags[-1]}..{up.default_branch()}"
    ).splitlines()
    if later:
        print(f"  Upstream commits after {up.tags[-1]}:")
        print("\n".join("    " + c for c in later))
    print("Sphinx Stack files (an identical upstream copy, else the most similar):")
    print("\n".join("  " + line for line in state.evidence))
    print_conf_facts(project)
    templates = sorted(
        p for p in project.tracked if p.startswith(project.path("docs", "_templates/"))
    )
    static = sorted(
        p for p in project.tracked if p.startswith(project.path("docs", "_static/"))
    )
    print(f"Templates: {', '.join(templates) or 'none'}")
    print(f"Static files: {', '.join(static) or 'none'}")
    triggers = scan_content(project)
    print(
        "Content that the update affects:"
        if triggers
        else "Content that the update affects: none found"
    )
    for name, fix, places in triggers:
        more = f" ... (+{len(places) - SHOWN})" if len(places) > SHOWN else ""
        print(f"  {name} ({len(places)}): {fix}\n    {', '.join(places[:SHOWN])}{more}")
    return 0 if state.starting else 2


# --- check ---


@dataclass
class Findings:
    """Check results by level."""

    items: list[tuple[str, str]] = field(default_factory=list)

    def add(self, level: str, message: str) -> None:
        """Record a finding."""
        self.items.append((level, message))


def load_conf(conf_dir: Path) -> dict[str, object]:
    """Run conf.py the way Sphinx does and return its settings."""
    from sphinx.config import eval_config_file  # noqa: PLC0415
    from sphinx.util.tags import Tags  # noqa: PLC0415

    cwd = Path.cwd()
    os.chdir(conf_dir)
    try:
        return dict(eval_config_file(str(conf_dir / "conf.py"), Tags()))
    finally:
        os.chdir(cwd)


def package_dir(module: str) -> Path | None:
    """Return the folder of an installed package, if any."""
    spec = importlib.util.find_spec(module)
    return Path(spec.origin).parent if spec and spec.origin else None


def check_extensions(conf: dict[str, object], project: Project, out: Findings) -> None:
    """Check the extensions list and the theme."""
    extensions = [str(e) for e in conf.get("extensions", []) or []]  # type: ignore[union-attr]
    if conf.get("html_theme") != "ulwazi":
        out.add(
            "ERROR", f"html_theme is {conf.get('html_theme')!r}: set it to 'ulwazi'"
        )
    if "ulwazi" not in extensions:
        out.add(
            "ERROR",
            "'ulwazi' isn't in extensions: its conf.py defaults (MyST syntax, 404 page, PDF branding) don't apply",
        )
    if (
        "sphinx_modern_pdf_style" in extensions
        and "ulwazi" in extensions
        and extensions.index("sphinx_modern_pdf_style") < extensions.index("ulwazi")
    ):
        out.add(
            "ERROR",
            "list 'ulwazi' before 'sphinx_modern_pdf_style': otherwise the PDF loses its branding (and the build warns)",
        )
    if (
        any(p.endswith(".md") for p in project.sources())
        and "myst_parser" not in extensions
    ):
        out.add(
            "ERROR",
            "Markdown sources exist but 'myst_parser' isn't in extensions (canonical-sphinx used to load it)",
        )
    for name, (level, why) in REMOVED_EXTENSIONS.items():
        if name in extensions:
            out.add(level, f"extension {name}: {why}")
    for name in extensions:
        try:
            with contextlib.redirect_stdout(io.StringIO()):  # some print on import
                importlib.import_module(name)
        except ImportError as error:
            out.add(
                "ERROR",
                f"extension {name} can't be imported ({error}): add its package to requirements.txt",
            )


def check_context(conf: dict[str, object], out: Findings) -> None:
    """Check html_context against what Ulwazi reads."""
    context = conf.get("html_context")
    if not isinstance(context, dict):
        out.add("ERROR", "html_context isn't a dictionary")
        return
    for old, new in DEPRECATED_CONTEXT.items():
        if old in context and new not in context:
            out.add(
                "ERROR",
                f"html_context[{old!r}] is deprecated: rename it to {new!r} (Ulwazi 1.0.3+ warns, which fails the build)",
            )
    for key, why in IGNORED_CONTEXT.items():
        if key in context:
            out.add("INFO", f"html_context[{key!r}] has no effect in Ulwazi: {why}")
    missing = [k for k in BRAND_CONTEXT if not context.get(k)]
    if missing:
        out.add(
            "WARN",
            f"html_context lacks {', '.join(missing)}: the banner logo renders empty",
        )
    license_info = context.get("license")
    if not (isinstance(license_info, dict) and license_info.get("name")):
        out.add(
            "WARN",
            "html_context['license']['name'] is unset: the footer shows no license",
        )
    if context.get("feedback") and not context.get("github_url"):
        out.add(
            "ERROR",
            "html_context['feedback'] is on without 'github_url': the feedback link is broken",
        )
    if "feedback" not in context:
        out.add(
            "INFO",
            "html_context['feedback'] is unset: no feedback button, edit or view links, or theme toggle",
        )
    out.add(
        "INFO",
        f"analytics: Google Tag Manager container {context.get('tag_id') or 'GTM-N384JMX2 (Ulwazi default)'}",
    )


def static_dirs(conf: dict[str, object], conf_dir: Path) -> list[Path]:
    """Return the project's static folders."""
    return [conf_dir / str(p) for p in conf.get("html_static_path", []) or []]  # type: ignore[union-attr]


def check_paths(conf: dict[str, object], conf_dir: Path, out: Findings) -> None:
    """Check the static folders and files that conf.py refers to."""
    folders = static_dirs(conf, conf_dir)
    for path in folders:
        if not path.is_dir():
            out.add(
                "ERROR",
                f"html_static_path entry {path.relative_to(conf_dir)} doesn't exist",
            )
    for key in ("html_css_files", "html_js_files"):
        for item in conf.get(key, []) or []:  # type: ignore[union-attr]
            name = str(item[0] if isinstance(item, tuple | list) else item)
            if not re.match(r"^[a-z]+://", name) and not any(
                (d / name).is_file() for d in folders
            ):
                out.add(
                    "ERROR", f"{key} entry {name} isn't in any html_static_path folder"
                )
    favicon = conf.get("html_favicon")
    if not favicon:
        out.add(
            "WARN",
            "html_favicon is unset: canonical-sphinx supplied a favicon, Ulwazi doesn't. Copy the old one (before/_static/favicon.png) to _static/ and set it",
        )
    elif (
        not re.match(r"^[a-z]+://", str(favicon))
        and not (conf_dir / str(favicon)).is_file()
    ):
        out.add("ERROR", f"html_favicon {favicon} doesn't exist")


def check_settings(conf: dict[str, object], conf_dir: Path, out: Findings) -> None:
    """Check redirects, excluded folders and the 404 page settings."""
    if conf.get("redirects"):
        out.add(
            "ERROR",
            "conf.py sets redirects (sphinx-reredirects): move them to redirects.txt",
        )
    redirects = conf.get("rediraffe_redirects")
    if isinstance(redirects, str) and not (conf_dir / redirects).is_file():
        out.add("ERROR", f"rediraffe_redirects file {redirects} doesn't exist")
    patterns = [str(p) for p in conf.get("exclude_patterns", []) or []]  # type: ignore[union-attr]
    for wanted in ("_dev", ".venv*"):
        if wanted not in patterns and not (wanted == ".venv*" and ".venv" in patterns):
            out.add(
                "WARN",
                f"exclude_patterns lacks {wanted!r} (3.0 default): Sphinx may read files there",
            )
    for key in ("notfound_urls_prefix", "notfound_template"):
        if key in conf:
            out.add(
                "WARN",
                f"{key} is set: it overrides what Ulwazi computes for the 404 page; remove it unless deliberate",
            )
    if not conf.get("slug"):
        out.add(
            "WARN",
            "slug is empty: links on the 404 page break on proxied sites (canonical.com/..., documentation.ubuntu.com/...)",
        )
    if conf.get("toc_filter_exclude"):
        out.add(
            "ERROR",
            "toc_filter_exclude is set: sphinx-filtered-toctree was removed in 3.0",
        )


def theme_chain() -> list[Path]:
    """Return the template folders of Ulwazi and the themes it inherits from."""
    folders = []
    for module, sub in (
        ("ulwazi", "theme/ulwazi"),
        ("sphinx_basic_ng", "theme/basic-ng"),
        ("sphinx", "themes/basic"),
    ):
        base = package_dir(module)
        if base and (base / sub).is_dir():
            folders.append(base / sub)
    return folders


TEMPLATE_REF = re.compile(
    r"\{%-?\s*(?:include|extends|import|from)\s+[\"']!?([^\"']+)[\"']"
)


def theme_templates(
    chain: list[Path], conf: dict[str, object]
) -> tuple[set[str], set[str]]:
    """Return the theme's template names, and the names that templates load."""
    names, refs = set(), set()
    for folder in chain:
        for path in folder.rglob("*.html"):
            names.add(path.relative_to(folder).as_posix())
            refs.update(TEMPLATE_REF.findall(path.read_text(errors="replace")))
    sidebars = conf.get("html_sidebars") or {}
    if isinstance(sidebars, dict):
        refs.update(
            str(s)
            for v in sidebars.values()
            for s in (v if isinstance(v, list) else [v])
        )
    return names, refs


def project_templates(conf: dict[str, object], conf_dir: Path) -> dict[str, Path]:
    """Return the project's template files, by template name."""
    found = {}
    for folder in [conf_dir / str(p) for p in conf.get("templates_path", []) or []]:  # type: ignore[union-attr]
        for path in sorted(folder.rglob("*")) if folder.is_dir() else []:
            if path.is_file():
                found[path.relative_to(folder).as_posix()] = path
    return found


def check_templates(conf: dict[str, object], conf_dir: Path, out: Findings) -> None:
    """Find template overrides that Ulwazi never loads, or that target Furo."""
    chain = theme_chain()
    if not chain:
        out.add(
            "ERROR",
            "Ulwazi isn't installed in this Python: run check with the docs venv's Python",
        )
        return
    theme_names, refs = theme_templates(chain, conf)
    templates = project_templates(conf, conf_dir)
    for path in templates.values():
        refs.update(TEMPLATE_REF.findall(path.read_text(errors="replace")))
    for name, path in sorted(templates.items()):
        text = path.read_text(errors="replace")
        rel = path.relative_to(conf_dir)
        if "furo" in text.lower():
            out.add("ERROR", f"template {rel} refers to Furo: rewrite it for Ulwazi")
        elif name in theme_names and re.search(
            rf"extends\s+[\"']!{re.escape(name)}[\"']", text
        ):
            out.add("INFO", f"template {rel} extends Ulwazi's {name}")
        elif name in theme_names:
            out.add(
                "WARN",
                f"template {rel} replaces Ulwazi's {name}: make sure it starts from Ulwazi's version (or extends '!{name}')",
            )
        elif name not in refs:
            out.add(
                "ERROR",
                f"template {rel} is never loaded by Ulwazi: port what it does (html_context, a block override, or sections/*.html), then delete it",
            )


def check_styles(conf: dict[str, object], conf_dir: Path, out: Findings) -> None:
    """Find project CSS and JavaScript written for the Furo theme."""
    for folder in static_dirs(conf, conf_dir):
        for path in sorted(folder.rglob("*")) if folder.is_dir() else []:
            if path.suffix in (".css", ".js") and path.is_file():
                tokens = sorted(
                    set(FURO_TOKENS.findall(path.read_text(errors="replace")))
                )
                if tokens:
                    shown = ", ".join(tokens[:SHOWN]) + (
                        " ..." if len(tokens) > SHOWN else ""
                    )
                    out.add(
                        "WARN",
                        f"{path.relative_to(conf_dir)} targets the Furo theme ({shown}): Ulwazi uses Vanilla classes and the is-dark/is-light classes",
                    )


def check_requirements(project: Project, out: Findings) -> None:
    """Check requirements.txt for removed and broken packages."""
    text = project.read("requirements.txt")
    names = {
        re.split(r"[\s\[<>=~!;]", line.strip(), maxsplit=1)[0].lower()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    if "ulwazi" not in names:
        out.add("ERROR", "requirements.txt lacks ulwazi")
    for name, why in REMOVED_PACKAGES.items():
        if name in names:
            level = (
                "ERROR" if name in ("canonical-sphinx", "rst2html", "furo") else "WARN"
            )
            out.add(level, f"requirements.txt lists {name}: {why}")


def check_layout(project: Project, out: Findings) -> None:
    """Check that Read the Docs and the workflows point at the docs folder.

    Upstream files assume `docs/`; a project with its docs elsewhere (the
    repository root before 1.0) must adapt them after a REPLACE.
    """
    for name in RTD_NAMES:
        if not (project.root / name).is_file():
            continue
        text = (project.root / name).read_text()
        for key in ("configuration", "requirements"):
            for value in re.findall(
                rf"^\s*-?\s*{key}:\s*['\"]?([^'\"\s#]+)", text, re.MULTILINE
            ):
                if not (project.root / value).is_file():
                    out.add(
                        "ERROR",
                        f"{name}: {key}: {value} doesn't exist (docs folder: {project.docs})",
                    )
    for path in sorted(
        p for p in project.tracked if p.startswith(".github/workflows/")
    ):
        text = (project.root / path).read_text(errors="replace")
        if "make " not in text:
            continue
        for value in re.findall(
            r"(?:DOCS_DIR|working-directory):\s*['\"]?([^'\"\s#$]+)", text
        ):
            if not (project.root / value).is_dir():
                out.add(
                    "ERROR",
                    f"{path}: {value} isn't a folder (docs folder: {project.docs})",
                )


def check_python(project: Project, out: Findings) -> None:
    """Compare the Python versions of this venv, Read the Docs and CI."""
    try:
        ulwazi = importlib.metadata.version("ulwazi")
    except importlib.metadata.PackageNotFoundError:
        ulwazi = "not installed"
    here = ".".join(map(str, sys.version_info[:3]))
    out.add("INFO", f"this venv: Python {here}, Ulwazi {ulwazi}")
    if sys.version_info[:3] < MIN_PYTHON:
        out.add(
            "WARN",
            f"Python {here} gets Ulwazi 1.0.2 at most (1.0.3+ needs 3.11.5): build with the Python that Read the Docs uses",
        )
    for name in RTD_NAMES:
        if name in project.tracked:
            match = re.search(
                r"python:\s*[\"']?([\d.]+)", (project.root / name).read_text()
            )
            if match:
                out.add("INFO", f"Read the Docs builds with Python {match[1]}")
    for path in sorted(
        p for p in project.tracked if p.startswith(".github/workflows/")
    ):
        match = re.search(
            r"PYTHON_VERSION:\s*[\"']?([\d.]+)",
            (project.root / path).read_text(errors="replace"),
        )
        if match and tuple(int(x) for x in match[1].split(".")) < MIN_PYTHON[:2]:
            out.add(
                "INFO",
                f"{path} uses Python {match[1]}: its builds get Ulwazi 1.0.2, not the release Read the Docs uses",
            )


def check_duplicates(project: Project, out: Findings) -> None:
    """Find conf.py names assigned more than once at the top level.

    A clean three-way merge can add an upstream placeholder (3.0 moved
    `slug = ""` to the end of the file) after the project's own value: the
    last assignment wins, silently.
    """
    try:
        tree = ast.parse(project.read("conf.py"))
    except SyntaxError as error:
        out.add("ERROR", f"conf.py doesn't parse: {error}")
        return
    lines: dict[str, list[int]] = {}
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign)
            else []
        )
        for target in targets:
            if isinstance(target, ast.Name):
                lines.setdefault(target.id, []).append(node.lineno)
    for name, where in sorted(lines.items()):
        if len(where) > 1:
            out.add(
                "ERROR",
                f"conf.py assigns {name} on lines {', '.join(map(str, where))}: the last one wins; keep one",
            )


def check_leftovers(project: Project, out: Findings, upstream_lines: set[str]) -> None:
    """Find mentions of removed or renamed things anywhere in the repository.

    Lines that the target's Stack files contain verbatim (upstream comments
    such as "previously auto-loaded by canonical-sphinx") are skipped.
    """
    result = subprocess.run(
        ["git", "grep", "-n", "-I", "-E", LEFTOVERS],
        cwd=project.root,
        check=False,
        capture_output=True,
        text=True,
    )
    hits = [
        line
        for line in result.stdout.splitlines()
        if not line.split(":", 1)[0].endswith(("CHANGELOG.md", ".lock"))
        and line.split(":", 2)[-1].strip() not in upstream_lines
    ]
    if hits:
        shown = "\n    ".join(hits[: SHOWN * 3])
        more = f"\n    ... (+{len(hits) - SHOWN * 3})" if len(hits) > SHOWN * 3 else ""
        out.add(
            "WARN",
            f"mentions of removed or renamed things ({len(hits)}): fix the ones that aren't history\n    {shown}{more}",
        )


def target_lines(up: Upstream | None, target: Target | None) -> set[str]:
    """Return the stripped lines of the target's Stack files."""
    if up is None or target is None:
        return set()
    return {
        line.strip()
        for blob in up.stack_files(target.ref).values()
        for line in up.lines(blob.sha)
        if line.strip()
    }


def check(
    project: Project, up: Upstream | None = None, target: Target | None = None
) -> int:
    """Check the updated configuration; return 1 if there are errors."""
    conf_dir = project.root / project.docs
    if not (conf_dir / "conf.py").is_file():
        sys.exit(
            f"No conf.py in {project.docs}: pass --docs FOLDER (and fix .readthedocs.yaml if it points there)"
        )
    try:
        conf = load_conf(conf_dir)
    except ImportError:
        sys.exit(
            "Sphinx isn't installed in this Python: run check with the docs venv's Python (docs/.venv/bin/python)"
        )
    out = Findings()
    check_duplicates(project, out)
    check_extensions(conf, project, out)
    check_context(conf, out)
    check_paths(conf, conf_dir, out)
    check_settings(conf, conf_dir, out)
    check_templates(conf, conf_dir, out)
    check_styles(conf, conf_dir, out)
    check_requirements(project, out)
    check_layout(project, out)
    check_python(project, out)
    check_leftovers(project, out, target_lines(up, target))
    usage = myst_usage(project)
    myst = conf.get("myst_enable_extensions")
    if isinstance(myst, list | set | tuple):
        for name in ("substitution", "deflist", "linkify"):
            if usage[name] and name not in {str(m) for m in myst}:
                out.add(
                    "ERROR",
                    f"myst_enable_extensions lacks {name!r}, but the content uses it ({usage[name]}x): canonical-sphinx added it, Ulwazi doesn't",
                )
    for level in ("ERROR", "WARN", "INFO"):
        for lvl, message in out.items:
            if lvl == level:
                print(f"{level:<5} {message}")
    errors = sum(lvl == "ERROR" for lvl, _ in out.items)
    warnings = sum(lvl == "WARN" for lvl, _ in out.items)
    print(f"\n{errors} error(s), {warnings} warning(s)")
    return 1 if errors else 0


def main() -> int:
    """Parse the command line and run a command."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("command", choices=("detect", "plan", "apply", "check"))
    parser.add_argument(
        "--upstream",
        type=Path,
        help="clone of canonical/sphinx-stack (cloned if missing)",
    )
    parser.add_argument("--docs", help="docs folder, relative to the repository root")
    parser.add_argument(
        "--target", help="upstream ref to update to (default: see detect)"
    )
    parser.add_argument(
        "--from",
        dest="starting",
        help="plan, apply: starting version, if detect got it wrong",
    )
    parser.add_argument("--json", type=Path, help="plan: also write the plan as JSON")
    parser.add_argument(
        "--skip", action="append", help="apply: leave this path alone (repeatable)"
    )
    parser.add_argument(
        "--add", action="append", help="apply: also add this OFFER path (repeatable)"
    )
    parser.add_argument(
        "--force", action="store_true", help="apply: overwrite uncommitted changes"
    )
    args = parser.parse_args()
    project = Project(args.docs)
    if args.command == "check":
        if not args.upstream:
            return check(project)
        up = Upstream(args.upstream.resolve())
        return check(project, up, resolve_target(up, args.target))
    if not args.upstream:
        parser.error(f"{args.command} needs --upstream")
    up = Upstream(args.upstream.resolve())
    if args.command == "detect":
        return detect(up, project)
    target = resolve_target(up, args.target)
    starting = args.starting or find_starting(up, project).starting
    plan = make_plan(up, project, target, starting)
    if args.command == "plan":
        print_plan(plan, target)
        if args.json:
            args.json.write_text(json.dumps([asdict(e) for e in plan], indent=2) + "\n")
        return 0
    return apply_plan(up, project, target, plan, args)


if __name__ == "__main__":
    sys.exit(main())
