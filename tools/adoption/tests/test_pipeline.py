"""Offline tests of the detection and processing layers.

They cover what would be costly or invisible if it broke: privacy, the
Sphinx Stack 3.0 correction, the headline numbers (redirects, scope) and the
safety stop. Nothing here touches the network: GitHub is an in-memory fake.
"""

# Tests dereference results that would fail the test anyway if they were None.
# pyright: reportOptionalMemberAccess=false, reportOptionalIterable=false

import dataclasses
import datetime as dt
import hashlib
import io
import json
import zipfile
import zlib
from pathlib import Path
from typing import Any

import pytest

from tools.adoption import cli, net, pipeline, ulwazi
from tools.adoption.config import (
    ConfigError,
    DataError,
    RtdProject,
    load_config,
    write_json,
)
from tools.adoption.detect import RtdClient, RtdError, detect_from_api, detect_from_file
from tools.adoption.net import Cache, FetchError, GitHub, RepoFiles, RepoInfo, Response
from tools.adoption.pipeline import confirms
from tools.adoption.repository import (
    KNOWN_ISSUES,
    RepoUlwazi,
    Req,
    Upstream,
    analyse_repo,
    detect_stack,
    locate_docs,
    parse_conf,
    parse_requirements_txt,
)
from tools.adoption.stats import deltas, summarize, update_history
from tools.adoption.ulwazi import (
    STATIC_PREFIX,
    Catalogue,
    LiveResult,
    Release,
    asset_checksum,
    parse_page,
    resolve_ulwazi,
    served_by,
    served_version,
)

TODAY = dt.date(2026, 11, 27)
OID = "a" * 40
PRIVATE_NAME = "secret-private-project"


class FakeGitHub(GitHub):
    """GitHub backed by dictionaries: ``{(owner, name, ref): {path: content}}``."""

    def __init__(self, repos: dict[tuple[str, str, str], dict[str, str]]) -> None:
        super().__init__(None, Cache(None))
        self.repos = repos
        self.visible: dict[tuple[str, str], RepoInfo | None] = {}

    def raw(self, owner: str, name: str, ref: str, path: str) -> bytes | None:
        content = self.repos.get((owner, name, ref), {}).get(path)
        return None if content is None else content.encode()

    def tree(self, owner: str, name: str, oid: str) -> list[str]:
        return sorted(self.repos.get((owner, name, oid), {}))

    def repo_infos(self, repos):
        return {key: self.visible.get(key) for key in repos}

    def docs_commit_dates(self, items):
        dates: dict[tuple[str, str, str, str], str | None] = {}
        for item in items:
            dates[item] = "2026-11-20T10:00:00+00:00"
        return dates

    def releases(self, repo: str) -> list[dict[str, Any]]:
        return [{"tag_name": tag} for tag in ("1.0", "2.0", "3.0")]


# Trimmed copies of the real upstream files. ``main`` already had the new
# update script, check_removed_urls.py and Makefile before the 3.0 changes.
REQUIREMENTS_2_0 = (
    "canonical-sphinx~=0.6\nsphinx-roles~=0.1\nsphinx-terminal~=1.0\nsphinx-llm~=0.4\n"
)
REQUIREMENTS_3_0 = (
    "ulwazi~=1.0\nsphinx-roles~=1.0\nsphinx-terminal~=1.1\nsphinx-llm~=1.1\n"
    "sphinx-modern-pdf-style~=0.1\n"
)
CONF_2_0 = 'extensions = ["canonical_sphinx", "notfound.extension"]\n'
CONF_3_0 = 'html_theme = "ulwazi"\nextensions = ["ulwazi", "sphinx_modern_pdf_style"]\n'
MAIN_BEFORE_3_0 = {
    "docs/_dev/version": "2.0\n",
    "docs/_dev/update_sp.py": "# update script 3.0\n",
    "docs/_dev/check_removed_urls.py": "# removed urls\n",
    "docs/Makefile": "CHECK_PATH ?= $(filter-out $(DOCS_VENVDIR) $(DEV_DIR),*)\n",
    "docs/requirements.txt": REQUIREMENTS_2_0,
    "docs/conf.py": CONF_2_0,
}
UPSTREAM_FILES = {
    ("canonical", "sphinx-stack", "2.0"): {
        "docs/_dev/version": "2.0\n",
        "docs/_dev/update_sp.py": "# update script 2.0\n",
        "docs/requirements.txt": REQUIREMENTS_2_0,
        "docs/conf.py": CONF_2_0,
    },
    ("canonical", "sphinx-stack", KNOWN_ISSUES[0].baseline): MAIN_BEFORE_3_0,
    ("canonical", "sphinx-stack", "3.0"): {
        **MAIN_BEFORE_3_0,
        "docs/requirements.txt": REQUIREMENTS_3_0,
        "docs/conf.py": CONF_3_0,
    },
}


def make_files(
    project_files: dict[str, str],
    *,
    upstream: dict[tuple[str, str, str], dict[str, str]] | None = None,
) -> tuple[RepoFiles, Upstream]:
    repos = {("canonical", "docs-repo", OID): project_files}
    repos.update(UPSTREAM_FILES if upstream is None else upstream)
    github = FakeGitHub(repos)
    return RepoFiles(github, "canonical", "docs-repo", OID), Upstream(
        github, "canonical/sphinx-stack"
    )


def stack_of(project_files: dict[str, str], **kwargs: Any) -> Any:
    correct = kwargs.pop("correct", True)
    files, upstream = make_files(project_files, **kwargs)
    docs = locate_docs(files, rtd_yaml=None)
    return detect_stack(files, docs, upstream, latest="3.0", correct=correct)


def write_config(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "config.toml"
    path.write_text(body, encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Configuration and privacy
# ---------------------------------------------------------------------------


def test_config(tmp_path):
    shipped = load_config()
    assert (shipped.mode, shipped.include_proxied) == ("auto", True)
    assert shipped.is_proxy_url("https://documentation.ubuntu.com/x/")
    assert not shipped.is_proxy_url("https://ubuntu.com.evil.example/")

    out = load_config(
        write_config(
            tmp_path,
            '[[exclude]]\nslug = "internal-*"\nreason = "internal"\n'
            '[[exclude]]\nrepo = "Canonical/Old-*"\nreason = "archived"\n',
        )
    )
    assert out.exclusion("internal-notes", None).reason == "internal"
    assert out.exclusion("x", "canonical/old-project").reason == "archived"
    assert out.exclusion("juju", "canonical/juju") is None

    with pytest.raises(ConfigError, match="reason"):
        load_config(write_config(tmp_path, '[[exclude]]\nslug = "internal-*"\n'))
    with pytest.raises(ConfigError, match="include"):
        load_config(write_config(tmp_path, '[tracking]\nmode = "manual"\n'))


def test_detection_keeps_only_public_projects(tmp_path):
    business = "https://app.readthedocs.com"

    # A private Business project whose default version is public (like
    # canonical-ulwazi) is listed; a private version, an API error or a
    # missing default version keeps it out.
    class FakeRtd(RtdClient):
        def __init__(self) -> None:
            super().__init__(business, "token")

        def list_projects(self, organization):
            yield {"slug": "public-one", "privacy_level": "public"}
            for slug in ("open-docs", PRIVATE_NAME, "broken", "no-version"):
                yield {
                    "slug": slug,
                    "privacy_level": "private",
                    "default_version": None if slug == "no-version" else "main",
                    "readthedocs_yaml_path": None,
                    "repository": {"url": f"git@github.com:canonical/{slug}.git"},
                }

        def version_privacy(self, slug, version):
            if slug == "broken":
                raise RtdError("HTTP 500")
            return "public" if slug == "open-docs" else "private"

    candidates: list[RtdProject] = []
    kept = detect_from_api(
        FakeRtd(), "canonical", include_builds=False, private_candidates=candidates
    )
    assert [p.slug for p in kept] == ["public-one", "open-docs"]
    assert PRIVATE_NAME not in json.dumps([vars(p) for p in kept])
    # Private projects go to a separate, local-only list of proxy candidates.
    assert [p.slug for p in candidates] == [PRIVATE_NAME, "broken", "no-version"]

    # A file export: private projects and translations are dropped.
    export = tmp_path / "projects.json"
    export.write_text(
        json.dumps(
            [
                {"slug": "public-one", "privacy_level": "public"},
                {"slug": PRIVATE_NAME, "privacy_level": "private"},
                {
                    "slug": "public-one-de",
                    "privacy_level": "public",
                    "translation_of": "public-one",
                },
                {"slug": "no-privacy-column"},
            ]
        ),
        encoding="utf-8",
    )
    assert [p.slug for p in detect_from_file(export, base_url=business)] == [
        "public-one"
    ]


def test_private_folder_must_stay_out_of_published_data(tmp_path):
    data = tmp_path / "data"
    arguments = ["--data-dir", str(data), "--private-dir", str(data / "private")]
    assert cli.main([*arguments, "process"]) == cli.EXIT_FAILURE


def test_last_successful_build_paginates_and_uses_version_detail(monkeypatch):
    base = "https://app.readthedocs.com"
    client = RtdClient(base, "token")
    calls: list[str] = []
    pages: dict[str, dict[str, Any]] = {
        f"{base}/api/v3/projects/kafka/builds/?limit=100&running=false": {
            "results": [
                {"version": "412", "success": True, "finished": "2026-11-30T00:00:00Z"},
                {"version": "3", "success": True, "finished": "2026-11-29T00:00:00Z"},
                {"version": None, "success": True, "finished": "2026-11-28T00:00:00Z"},
                {"version": "4", "success": False, "finished": "2026-11-27T00:00:00Z"},
            ],
            "next": "/api/v3/projects/kafka/builds/?limit=100&offset=100&running=false",
        },
        f"{base}/api/v3/projects/kafka/versions/4/": {
            "built": True,
            "identifier": "4",
        },
        f"{base}/api/v3/projects/kafka/builds/?limit=100&offset=100&running=false": {
            "results": [
                {
                    "version": {"slug": "4"},
                    "success": True,
                    "finished": "2026-11-23T05:52:42Z",
                    "commit": OID,
                }
            ],
            "next": None,
        },
        f"{base}/api/v3/projects/unbuilt/builds/?limit=100&running=false": {
            "results": [
                {"version": "99", "success": True, "finished": "2026-11-30T00:00:00Z"}
            ],
            "next": "/api/v3/projects/unbuilt/builds/?limit=100&offset=100&running=false",
        },
        f"{base}/api/v3/projects/unbuilt/versions/latest/": {"built": False},
        f"{base}/api/v3/projects/tagged/builds/?limit=100&running=false": {
            "results": [],
            "next": "/api/v3/projects/tagged/builds/?limit=100&offset=100&running=false",
        },
        f"{base}/api/v3/projects/tagged/versions/stable/": {
            "built": True,
            "identifier": OID.upper(),
        },
        f"{base}/api/v3/projects/tagged/builds/?limit=100&running=false&commit={OID}": {
            "results": [
                {
                    "version": "stable",
                    "success": True,
                    "finished": "2026-09-01T12:00:00Z",
                    "commit": OID,
                }
            ],
            "next": None,
        },
        f"{base}/api/v3/projects/loop/builds/?limit=100&running=false": {
            "results": [],
            "next": "/api/v3/projects/loop/builds/?limit=100&running=false",
        },
    }

    def fake_get(url: str) -> dict[str, Any]:
        calls.append(url)
        if url not in pages:
            raise RtdError("HTTP 404")
        return pages[url]

    monkeypatch.setattr(client, "_get", fake_get)
    assert client.last_successful_build("kafka", "4") == (
        "2026-11-23T05:52:42Z",
        OID,
    )
    calls.clear()
    assert client.last_successful_build("unbuilt", "latest") is None
    assert len(calls) == 2
    calls.clear()
    assert client.last_successful_build("tagged", "stable") == (
        "2026-09-01T12:00:00Z",
        OID,
    )
    assert len(calls) == 3
    assert client.last_successful_build("loop", None) is None


# ---------------------------------------------------------------------------
# Docs location and Sphinx Stack version
# ---------------------------------------------------------------------------


def test_locate_docs():
    files, _ = make_files({"docs/_dev/version": "2.0", "docs/conf.py": ""})
    found = locate_docs(files, rtd_yaml=None)
    assert (found.path, found.version_file) == ("docs", "docs/_dev/version")
    files, _ = make_files({"product/site/conf.py": ""})
    assert locate_docs(files, rtd_yaml=None).path == "product/site"
    files, _ = make_files({"docs/conf.py": "", "elsewhere/_dev/version": "2.0"})
    assert locate_docs(files, rtd_yaml=None, override="elsewhere").path == "elsewhere"
    # Regression: leading dots of .sphinx/ were stripped.
    files, _ = make_files({"docs/.sphinx/version": "1.6", "docs/conf.py": ""})
    assert locate_docs(files, rtd_yaml=None).version_file == "docs/.sphinx/version"
    files, _ = make_files({"README.md": ""})
    assert locate_docs(files, rtd_yaml=None) is None


def test_locate_docs_prefers_explicit_locations():
    files, _ = make_files(
        {
            "docs/_dev/version": "3.0",
            "docs/conf.py": "",
            "product/site/conf.py": "",
            "manual/conf.py": "",
        }
    )
    rtd_yaml = "sphinx:\n  configuration: product/site/conf.py\n"

    overridden = locate_docs(files, rtd_yaml=rtd_yaml, override="manual")
    assert (overridden.path, overridden.version_file) == ("manual", None)
    different_stack = "sphinx:\n  configuration: docs/conf.py\n"
    assert (
        locate_docs(files, rtd_yaml=different_stack, override="manual").path == "manual"
    )
    configured = locate_docs(files, rtd_yaml=rtd_yaml)
    assert (configured.path, configured.version_file) == ("product/site", None)
    assert (
        locate_docs(files, rtd_yaml=rtd_yaml, override="missing").path == "product/site"
    )
    assert locate_docs(files, rtd_yaml=None, override="missing").path == "docs"


def test_version_file_legacy_and_missing_stack():
    result = stack_of({"docs/_dev/version": "2.0\n", "docs/conf.py": ""})
    assert (result.version, result.corrected, result.kind) == ("2.0", False, "released")
    result = stack_of({"docs/.sphinx/version": "1.6\n", "docs/conf.py": ""})
    assert (result.version, result.is_latest) == ("1.6", False)
    assert stack_of({"docs/_dev/version": "3.0\n"}).is_latest
    result = stack_of({"docs/custom_conf.py": "", "docs/conf.py": ""})
    assert (result.kind, result.version) == ("legacy", "< 1.0")
    assert not stack_of({"docs/conf.py": ""}).detected
    assert not stack_of({"docs/_dev/version": "garbage\n", "docs/conf.py": ""}).detected


def test_3_0_correction_applies():
    result = stack_of(
        {
            "docs/_dev/version": "2.0\n",
            "docs/requirements.txt": "ulwazi~=1.0\nsphinx-roles~=1.0\n",
        }
    )
    assert (result.version, result.declared, result.corrected) == ("3.0", "2.0", True)
    text = next(e.text for e in result.evidence if e.label == "Version corrected")
    assert "ulwazi instead of canonical-sphinx" in text
    # The full 3.0 template, and signs from conf.py.
    assert stack_of(UPSTREAM_FILES[("canonical", "sphinx-stack", "3.0")]).corrected
    conf_only = {
        "docs/_dev/version": "2.0\n",
        "docs/conf.py": CONF_3_0,
        "docs/requirements.txt": "ulwazi\n",
    }
    assert stack_of(conf_only).version == "3.0"


def test_3_0_correction_does_not_apply(caplog):
    # Regression: 2.0 projects with files that reached main before the 3.0
    # release (canonical/opensearch-operator and others) were reported as 3.0.
    assert stack_of(MAIN_BEFORE_3_0).version == "2.0"
    # Ulwazi alone, or dependency bumps alone, are not enough.
    bumps = "canonical-sphinx~=0.6\nsphinx-roles~=1.0\nsphinx-llm~=1.1\n"
    for requirements in ("ulwazi\n", bumps):
        files = {"docs/_dev/version": "2.0\n", "docs/requirements.txt": requirements}
        assert stack_of(files).version == "2.0"
    release_files = {
        "docs/_dev/version": "2.0\n",
        "docs/requirements.txt": REQUIREMENTS_3_0,
    }
    # Switched off in the configuration, and never applied to other versions.
    assert stack_of(release_files, correct=False).version == "2.0"
    assert stack_of({**release_files, "docs/_dev/version": "1.6\n"}).version == "1.6"

    # A sign that already held on main before the release is ignored.
    upstream = dict(UPSTREAM_FILES)
    upstream["canonical", "sphinx-stack", KNOWN_ISSUES[0].baseline] = {
        **MAIN_BEFORE_3_0,
        "docs/requirements.txt": "ulwazi~=1.0\nsphinx-roles~=0.1\n",
    }
    with caplog.at_level("WARNING", logger="adoption"):
        assert stack_of(release_files, upstream=upstream).version == "2.0"
    assert "does not separate" in caplog.text

    # The rule switches itself off once upstream fixes the version file.
    fixed = {
        **UPSTREAM_FILES,
        ("canonical", "sphinx-stack", "3.0"): {
            **UPSTREAM_FILES["canonical", "sphinx-stack", "3.0"],
            "docs/_dev/version": "3.0\n",
        },
    }
    assert stack_of(release_files, upstream=fixed).version == "2.0"


# ---------------------------------------------------------------------------
# Ulwazi version
# ---------------------------------------------------------------------------


def release(version: str, css: str, *, uploaded: str = "2026-01-01") -> Release:
    return Release(
        version,
        dt.datetime.fromisoformat(uploaded).replace(tzinfo=dt.UTC),
        {"css/vanilla-main.css": css, "js/search.js": f"s{css[:7]}"},
    )


CATALOGUE = Catalogue(
    [
        release("1.0.0", "00000001", uploaded="2026-10-12"),
        release("1.0.1", "00000002", uploaded="2026-10-16"),
        release("1.0.2", "00000002", uploaded="2026-10-17"),
        release("1.0.3", "00000003", uploaded="2026-11-20"),
    ]
)


def test_asset_checksums_and_releases():
    # Sphinx's ?v= stamp: CRC32 of the file without carriage returns.
    content = b"body {\r\n  color: red;\r\n}\n"
    stripped = content.replace(b"\r", b"")
    assert asset_checksum(content) == f"{zlib.crc32(stripped):08x}"
    exact = CATALOGUE.match({"css/vanilla-main.css": "00000003"})
    assert [r.version for r in exact] == ["1.0.3"]
    several = CATALOGUE.match({"css/vanilla-main.css": "00000002"})
    assert [r.version for r in several] == ["1.0.1", "1.0.2"]
    assert CATALOGUE.match({"css/vanilla-main.css": "deadbeef"}) == []
    built = dt.datetime(2026, 10, 20, tzinfo=dt.UTC)
    assert CATALOGUE.newest_matching("~=1.0", built).version == "1.0.2"
    with_beta = Catalogue([*CATALOGUE.releases, release("1.1.0b1", "00000004")])
    assert with_beta.latest_version == "1.0.3"


def test_vcs_and_root_pyproject_requirements():
    reqs = parse_requirements_txt(
        "git+https://github.com/canonical/ulwazi.git@main\n"
        "https://github.com/canonical/other/archive/refs/heads/main.zip\n"
    )
    assert reqs == {"ulwazi": Req("ulwazi", "", vcs=True)}

    files, _ = make_files(
        {
            "docs/conf.py": 'html_theme = "ulwazi"\n',
            "pyproject.toml": '[dependency-groups]\ndocs = ["ulwazi>=1.0.3"]\n',
        }
    )
    docs = locate_docs(files, rtd_yaml=None)
    analysed = analyse_repo(files, docs, rtd_yaml=None)
    assert (analysed.requirement, analysed.requirement_file) == (
        Req("ulwazi", ">=1.0.3"),
        "pyproject.toml",
    )


def test_cache_never_keeps_a_bad_answer(tmp_path, monkeypatch):
    cache = Cache(tmp_path)
    # An unreadable or wrongly shaped entry is a miss, not a crash.
    cache.put("ns", "truncated", b'{"a": ')
    cache.put("ns", "binary", b"\xff\xfe")
    cache.put("ns", "list", b"[1]")
    assert [cache.get_json("ns", key) for key in ("truncated", "binary", "list")] == [
        None,
        None,
        None,
    ]
    cache.put_json("ns", "good", {"a": 1})
    assert cache.get_json("ns", "good") == {"a": 1}

    # A 404 is never remembered (it may be temporary), and neither is a tag
    # (it can move); a file at a commit is.
    answers = [Response(404, b"", ""), Response(200, b"text", "")]
    monkeypatch.setattr(net, "request", lambda *args, **kwargs: answers.pop(0))
    github = GitHub(None, cache)
    assert github.raw("o", "r", OID, "f") is None
    assert github.raw("o", "r", OID, "f") == b"text"
    monkeypatch.setattr(net, "request", lambda *args, **kwargs: pytest.fail("cached"))
    assert github.raw("o", "r", OID, "f") == b"text"
    answers = [Response(200, b"v1", ""), Response(200, b"v2", "")]
    monkeypatch.setattr(net, "request", lambda *args, **kwargs: answers.pop(0))
    assert github.raw("o", "r", "3.0", "f") == b"v1"
    assert github.raw("o", "r", "3.0", "f") == b"v2"


def test_wheel_is_checked_against_pypi(tmp_path, monkeypatch):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{STATIC_PREFIX}css/vanilla-main.css", "body {}")
    wheel = buffer.getvalue()
    digest = hashlib.sha256(wheel).hexdigest()
    index = {
        "releases": {
            "1.0.0": [
                {
                    "packagetype": "bdist_wheel",
                    "url": "https://files.example/ulwazi.whl",
                    "digests": {"sha256": digest},
                    "upload_time_iso_8601": "2026-10-12T00:00:00Z",
                }
            ]
        }
    }
    served = {"body": wheel}

    def fake_request(url: str, **kwargs: Any) -> Response:
        body = json.dumps(index).encode() if url.endswith("/json") else served["body"]
        return Response(200, body, url)

    monkeypatch.setattr(ulwazi, "request", fake_request)
    cache = Cache(tmp_path)

    served["body"] = wheel + b"tampered"
    with pytest.raises(FetchError, match="sha256"):
        Catalogue.load(cache, "ulwazi")
    assert cache.get("ulwazi-assets", digest) is None

    served["body"] = wheel
    catalogue = Catalogue.load(cache, "ulwazi")
    assert catalogue.releases[0].assets == {
        "css/vanilla-main.css": asset_checksum(b"body {}")
    }
    assert cache.get_json("ulwazi-assets", digest) is not None


def test_conf_py_is_read_quietly(recwarn):
    # Regression: a project's "https://github\.com" (not a raw string) made
    # Python print SyntaxWarnings in the middle of the log.
    conf = 'html_theme = "ulwazi"\nlinkcheck_ignore = ["https://github\\.com/.*"]\n'
    assert parse_conf(conf).theme == "ulwazi"
    assert not [w for w in recwarn if issubclass(w.category, SyntaxWarning)]


@pytest.mark.parametrize(
    ("conf", "site"),
    [
        (
            'ogp_site_url = "https://ubuntu.com/server/docs/"',
            "https://ubuntu.com/server/docs/",
        ),
        # Regression: Multipass, LXD, MAAS and 30+ more were never confirmed on
        # the RTD-proxy because a version in the f-string hid the whole URL.
        (
            (
                'html_baseurl = f"https://canonical.com/multipass/docs/{version_slug}/"\n'
                "ogp_site_url = html_baseurl"
            ),
            "https://canonical.com/multipass/docs/",
        ),
        (
            'ogp_site_url = f"https://ubuntu.com/os/docs/{os.environ.get("V", "x")}/"',
            "https://ubuntu.com/os/docs/",
        ),
        (
            (
                'slug = "data/valkey/docs"\n'
                'ogp_site_url = f"https://canonical.com/{slug}/{version}"'
            ),
            "https://canonical.com/data/valkey/docs/",
        ),
        (
            (
                'ogp_site_url = "https://ubuntu.com/docs/debcraft"\n'
                'html_baseurl = f"{ogp_site_url}/{release}/"'
            ),
            "https://ubuntu.com/docs/debcraft",
        ),
        # Nothing usable: a bare domain left after the cut, a name that is
        # not a known string, a value only Read the Docs knows.
        ('ogp_site_url = f"https://canonical.com/{slug}/"', None),
        (
            'slug = "a"\nslug = make()\nogp_site_url = f"https://canonical.com/{slug}/"',
            None,
        ),
        ('ogp_site_url = os.environ.get("READTHEDOCS_CANONICAL_URL", "/")', None),
    ],
)
def test_conf_py_site_url(conf, site):
    assert parse_conf(conf + "\n").site_url == site


def test_live_page_is_read():
    html = (
        '<meta name="readthedocs-project-slug" content="canonical-sphinx-stack" />'
        '<meta name="readthedocs-version-slug" content="4" />'
        '<link rel="stylesheet" href="../_static/css/vanilla-main.css?v=00000003" />'
        '<script>localStorage.getItem("ulwazi-theme")</script>'
    )
    assert parse_page(html) == (True, {"css/vanilla-main.css": "00000003"})
    assert parse_page('<link href="_static/furo.css?v=12345678">')[0] is False
    # The meta tag names the serving project and version, also behind the RTD-proxy.
    assert served_by(html, {"X-RTD-Project": "header"}) == "canonical-sphinx-stack"
    assert served_by("<html></html>", {"x-rtd-project": "header"}) == "header"
    assert served_version(html, {"X-RTD-Version": "latest"}) == "4"
    assert served_version("<html></html>", {"x-rtd-version": "latest"}) == "latest"


def live(*, uses: bool, css: str | None = None, ok: bool = True) -> LiveResult:
    return LiveResult(
        checked=True,
        ok=ok,
        error=None if ok else "HTTP 403",
        uses_ulwazi=uses,
        assets={"css/vanilla-main.css": css} if css else {},
    )


def repo_with(theme: str, requirement: str | None = "~=1.0") -> RepoUlwazi:
    return RepoUlwazi(
        theme=theme, requirement=Req("ulwazi", requirement) if requirement else None
    )


def test_ulwazi_resolution():
    def resolved(
        repo: RepoUlwazi | None, page: LiveResult, **kwargs: Any
    ) -> tuple[Any, ...]:
        result = resolve_ulwazi(repo, page, CATALOGUE, **kwargs)
        return result.uses, result.state, result.version, result.precision

    ulwazi = repo_with("ulwazi")
    assert resolved(ulwazi, live(uses=True, css="00000003")) == (
        True,
        "live",
        "1.0.3",
        "exact",
    )
    assert resolved(None, live(uses=True, css="00000002"))[2:] == (
        "1.0.1\u20131.0.2",
        "range",
    )
    assert resolved(None, live(uses=True, css="deadbeef"))[2:] == ("dev", "dev")
    # The repository sets the theme, the live site does not serve it yet.
    assert resolved(ulwazi, live(uses=False))[:2] == (False, "pending")
    assert resolved(repo_with("furo", None), live(uses=False))[:2] == (False, "none")
    # The site cannot be checked: the requirement and the build date decide.
    built = dt.datetime(2026, 10, 20, tzinfo=dt.UTC)
    blocked = live(uses=False, ok=False)
    assert resolved(ulwazi, blocked, built_at=built) == (
        True,
        "repo",
        "1.0.2",
        "estimated",
    )


# ---------------------------------------------------------------------------
# The pipeline: scope, redirects, the RTD-proxy, history and the safety stop
# ---------------------------------------------------------------------------


def info(name: str, *, archived: bool = False) -> RepoInfo:
    return RepoInfo(
        owner="canonical",
        name=name,
        url=f"https://github.com/canonical/{name}",
        archived=archived,
        private=False,
        default_branch="main",
        head_oid=OID,
        head_date="2026-11-26T10:00:00+00:00",
    )


def project(
    slug: str, repo: str | None = None, *, host: str = "github.com"
) -> RtdProject:
    return RtdProject(
        slug=slug,
        name=slug,
        docs_url=f"https://documentation.ubuntu.com/{slug}/",
        repo_url=f"https://{host}/canonical/{repo or slug}",
        repo_host=host,
        repo_owner="canonical",
        repo_name=repo or slug,
    )


def build_services(tmp_path: Path, extra_config: str = "") -> pipeline.Services:
    config = load_config(
        write_config(
            tmp_path, extra_config + "\n[detection]\nlive_site_checks = false\n"
        )
    )
    github = FakeGitHub(
        {
            ("canonical", "adopted", OID): {
                "docs/_dev/version": "2.0\n",
                "docs/conf.py": 'html_theme = "ulwazi"\n',
                "docs/requirements.txt": "ulwazi~=1.0\nsphinx-roles~=1.0\n",
            },
            ("canonical", "plain", OID): {
                "docs/_dev/version": "2.0\n",
                "docs/conf.py": "html_theme = 'furo'\n",
            },
            ("canonical", "mkdocs", OID): {"mkdocs.yml": ""},
            ("canonical", "retired", OID): {"docs/_dev/version": "1.6\n"},
            ("canonical", "internal-notes", OID): {"docs/_dev/version": "1.6\n"},
            **UPSTREAM_FILES,
        }
    )
    github.visible = {
        ("canonical", "adopted"): info("adopted"),
        ("canonical", "plain"): info("plain"),
        ("canonical", "mkdocs"): info("mkdocs"),
        ("canonical", "retired"): info("retired", archived=True),
        ("canonical", "internal-notes"): info("internal-notes"),
        ("canonical", PRIVATE_NAME): None,
    }
    return pipeline.Services(
        config, github, Upstream(github, "canonical/sphinx-stack"), CATALOGUE, "3.0"
    )


def process(services: pipeline.Services, projects: list[RtdProject], **kwargs: Any):
    kwargs.setdefault("previous", {})
    result = pipeline.process_projects(projects, services, today=TODAY, **kwargs)
    return {r["slug"]: r for r in result.records}


def test_scope_rules_and_errors(tmp_path):
    services = build_services(
        tmp_path, '[[exclude]]\nslug = "internal-*"\nreason = "internal"\n'
    )
    assert isinstance(services.github, FakeGitHub)
    services.github.repos["canonical", "standalone-ulwazi", OID] = {
        "docs/conf.py": 'html_theme = "ulwazi"\n',
        "pyproject.toml": '[dependency-groups]\ndocs = ["ulwazi>=1.0.3"]\n',
    }
    services.github.visible["canonical", "standalone-ulwazi"] = info(
        "standalone-ulwazi"
    )
    records = process(
        services,
        [
            project("adopted"),
            project("standalone-ulwazi"),
            project("plain"),
            project("mkdocs"),
            project("retired"),
            project("internal-notes"),
            project("launchpad-docs", host="launchpad.net"),
            project("hidden", PRIVATE_NAME),
        ],
        live=False,
    )
    # A private repository is dropped without a trace.
    assert "hidden" not in records
    assert PRIVATE_NAME not in json.dumps(records)
    adopted = records["adopted"]
    assert adopted["scope"]["reason"] is None
    assert (adopted["sphinx_stack"]["version"], adopted["ulwazi"]["state"]) == (
        "3.0",
        "repo",
    )
    standalone = records["standalone-ulwazi"]
    assert not standalone["sphinx_stack"]["detected"]
    assert standalone["ulwazi"]["uses"]
    reasons = {slug: r["scope"]["reason"] for slug, r in records.items()}
    assert reasons == {
        "adopted": None,
        "standalone-ulwazi": None,
        "plain": None,
        "mkdocs": "not_sphinx_stack",
        "retired": "archived",
        "internal-notes": "opted_out",
        "launchpad-docs": "unsupported_host",
    }
    summary = summarize(
        list(records.values()), latest_stack="3.0", latest_ulwazi="1.0.3", today=TODAY
    )
    assert (
        summary["in_scope"],
        summary["sphinx_stack"],
        summary["ulwazi"],
        summary["ulwazi_without_stack"],
        summary["ulwazi_percent"],
        summary["out_of_scope"],
    ) == (3, 2, 2, 1, 66.7, 4)

    def fail(*_args: object) -> bytes | None:
        raise pipeline.GitHubError("HTTP 502 reading canonical/adopted")

    services.github.raw = fail  # type: ignore[method-assign]
    broken = process(services, [project("adopted")], live=False)["adopted"]
    assert broken["scope"]["reason"] == "error"
    assert "502" in broken["scope"]["note"]


def test_manual_mode_and_overrides(tmp_path):
    services = build_services(
        tmp_path,
        '[tracking]\nmode = "manual"\n[[include]]\nslug = "plain"\n'
        '[[override]]\nslug = "plain"\nsphinx_stack = "3.0"\nulwazi = "1.0.2"\n',
    )
    records = process(services, [project("plain"), project("mkdocs")], live=False)
    assert records["mkdocs"]["scope"]["reason"] == "not_included"
    plain = records["plain"]
    assert (plain["sphinx_stack"]["version"], plain["ulwazi"]["version"]) == (
        "3.0",
        "1.0.2",
    )
    assert plain["manual"] == ["Sphinx Stack version", "Ulwazi version"]


def served(
    slug: str | None,
    *,
    uses: bool = False,
    url: str | None = None,
    path: str | None = "/",
    version: str | None = None,
    status: int = 200,
) -> LiveResult:
    """A fetched page, as the live check records it."""
    return LiveResult(
        checked=True,
        ok=status < 400,
        status=status,
        error=None if status < 400 else f"HTTP {status}",
        final_url=url,
        served_by=slug,
        served_version=version,
        served_path=path,
        served_status=status if slug else None,
        uses_ulwazi=uses,
        assets={"css/vanilla-main.css": "00000003"} if uses else {},
    )


def test_resolve_redirects_folds_merges_and_flags(tmp_path):
    config = load_config(write_config(tmp_path, ""))
    slugs = [*"abcdexy", "htmlroot", "to-part", "part", "gone", "own404"]
    entries = pipeline.prepare_entries([project(slug) for slug in slugs], config)
    by_slug = {e.project.slug: e for e in entries}
    pages = {
        "a": served("b"),  # a -> b -> c: both are counted as c
        "b": served("c"),
        "c": served("c"),
        "htmlroot": served("c", path="/index.html"),  # Sphinx html builder home page
        "to-part": served("part"),  # root of part, which itself serves a subpage of c
        "d": served("unlisted"),  # private and unconfirmed: never named
        "e": served(None),  # no meta tag
        "x": served("y"),  # a loop: trust neither side
        "y": served("x"),
        "part": served("c", path="/part/"),  # a part of c
        "gone": served("secret-proxy", url="https://ubuntu.com/gone/", status=404),
        # Its own address is missing, without a redirect: not a redirect error.
        "own404": served(
            "own404", url="https://documentation.ubuntu.com/own404/", status=404
        ),
    }
    for slug, page in pages.items():
        by_slug[slug].live = page

    assert pipeline.root_url(
        served("c", url="https://ubuntu.com/docs/c/", path="/index.html")
    ) == ("https://ubuntu.com/docs/c/")
    assert pipeline.root_url(
        served("c", url="https://ubuntu.com/docs/c/index.html", path="/index.html")
    ) == ("https://ubuntu.com/docs/c/")

    assert pipeline.resolve_redirects(entries, config) == (3, 2, 1)
    folded = {
        e.project.slug: e.folded_into.project.slug for e in entries if e.folded_into
    }
    assert folded == {"a": "c", "b": "c", "htmlroot": "c"}
    assert [f.project.slug for f in by_slug["c"].formerly] == ["a", "b", "htmlroot"]
    assert by_slug["part"].merged_into is by_slug["c"]
    assert by_slug["to-part"].merged_into is by_slug["c"]
    assert by_slug["gone"].error == (
        "The documentation URL redirects to https://ubuntu.com/gone/, "
        "which returns HTTP 404"
    )
    assert by_slug["own404"].error is None
    for slug in "dexy":
        entry = by_slug[slug]
        assert (entry.folded_into, entry.merged_into, entry.error) == (None, None, None)


def test_a_redirected_project_is_counted_once(tmp_path, monkeypatch):
    services = build_services(tmp_path)
    services.config = dataclasses.replace(services.config, live_site_checks=True)
    pages = {
        "adopted": served("adopted", uses=True),
        "plain": served("adopted", uses=True),  # the retired address redirects
        "mkdocs": served("hidden"),  # served by the dropped private project
    }
    monkeypatch.setattr(
        pipeline, "check_live", lambda url: pages[url.rstrip("/").rsplit("/", 1)[-1]]
    )
    records = process(
        services,
        [
            project("adopted"),
            project("plain"),
            project("mkdocs"),
            project("hidden", PRIVATE_NAME),
        ],
        previous={"plain": {"ulwazi": {"uses": True, "since": "2026-10-01"}}},
    )
    assert "plain" not in records
    adopted = records["adopted"]
    assert [item["slug"] for item in adopted["formerly"]] == ["plain"]
    # A switch of address is not an adoption: the old project's date is kept.
    assert adopted["ulwazi"]["since"] == "2026-10-01"
    assert records["mkdocs"]["scope"]["reason"] == "not_sphinx_stack"
    assert "hidden" not in json.dumps(records)

    summary = summarize(
        list(records.values()), latest_stack="3.0", latest_ulwazi=None, today=TODAY
    )
    assert (summary["total"], summary["sphinx_stack"], summary["ulwazi"]) == (2, 1, 1)
    assert (summary["ulwazi_percent"], summary["folded"]) == (100.0, 1)


@pytest.mark.parametrize(
    ("slug", "destination_uses_ulwazi", "state", "uses_ulwazi"),
    [("plain", True, "none", False), ("adopted", False, "repo", True)],
)
def test_unlisted_redirect_uses_repository_evidence(
    tmp_path, monkeypatch, slug, destination_uses_ulwazi, state, uses_ulwazi
):
    services = build_services(tmp_path)
    services.config = dataclasses.replace(services.config, live_site_checks=True)
    destination = "unlisted-project"
    page = served(
        destination,
        uses=destination_uses_ulwazi,
        url=f"https://documentation.ubuntu.com/{destination}/",
    )
    monkeypatch.setattr(pipeline, "check_live", lambda _url: page)

    record = process(services, [project(slug)])[slug]
    assert record["scope"]["reason"] is None
    ulwazi = record["ulwazi"]
    assert (ulwazi["state"], ulwazi["uses"]) == (state, uses_ulwazi)
    assert ulwazi["live_checked"]
    assert not ulwazi["live_ok"]
    assert ulwazi["primary_checksum"] is None
    assert destination not in json.dumps(record)


def test_proxied_projects_are_confirmed_before_they_are_named(
    tmp_path, monkeypatch, caplog
):
    services = build_services(tmp_path)
    services.config = dataclasses.replace(services.config, live_site_checks=True)
    github = services.github
    assert isinstance(github, FakeGitHub)
    sites = {
        "snap": None,  # found through the old public project's redirect
        "core": "https://documentation.ubuntu.com/core",  # found through conf.py
        "login": "https://ubuntu.com/docs/login",  # an SSO page: no meta tag
        "elsewhere": "https://elsewhere.example/docs",  # not a proxy domain
        "wrong": "https://ubuntu.com/docs/wrong",  # serves another project
        "closed": "https://ubuntu.com/docs/closed",  # private repository
        # conf.py with the version in an f-string, as in Multipass
        "multipass": 'f"https://canonical.com/multipass/docs/{version_slug}/"',
    }
    for name, site in sites.items():
        value = site if site and site.startswith("f") else f'"{site}"'
        conf = 'html_theme = "ulwazi"\n' + (f"ogp_site_url = {value}\n" if site else "")
        github.repos["canonical", name, OID] = {
            "docs/_dev/version": "2.0\n",
            "docs/conf.py": conf,
        }
        github.visible["canonical", name] = None if name == "closed" else info(name)
    candidates = [
        dataclasses.replace(
            project(f"{name}-proxy", name),
            docs_url=f"https://canonical-{name}.readthedocs-hosted.com/",
            default_version="latest",
        )
        for name in sites
    ]
    pages = {
        "https://documentation.ubuntu.com/snap/": served(
            "snap-proxy", url="https://ubuntu.com/docs/snap/9/", uses=True
        ),
        "https://documentation.ubuntu.com/core": served(
            "core-proxy", url="https://documentation.ubuntu.com/core/latest/"
        ),
        "https://ubuntu.com/docs/login": served(None, url="https://login.ubuntu.com/"),
        "https://ubuntu.com/docs/wrong": served(
            "core-proxy", url="https://ubuntu.com/docs/wrong/"
        ),
        "https://canonical.com/multipass/docs/": served(
            "multipass-proxy", url="https://canonical.com/multipass/docs/stable/"
        ),
    }
    fetched: list[str] = []

    def fake_live(url: str) -> LiveResult:
        fetched.append(url)
        return pages.get(url) or served(None, url=url, status=404)

    monkeypatch.setattr(pipeline, "check_live", fake_live)
    caplog.set_level("DEBUG", logger="adoption")
    records = process(
        services, [project("snap"), project("plain")], candidates=candidates
    )
    assert sorted(records) == ["core-proxy", "multipass-proxy", "plain", "snap-proxy"]
    assert records["multipass-proxy"]["docs_url"] == (
        "https://canonical.com/multipass/docs/stable/"
    )
    snap = records["snap-proxy"]
    assert (snap["access"], snap["docs_url"]) == (
        "proxied",
        "https://ubuntu.com/docs/snap/9/",
    )
    assert [item["slug"] for item in snap["formerly"]] == ["snap"]
    # Only addresses on the proxy domains are fetched.
    assert "https://elsewhere.example/docs" not in fetched
    assert "https://ubuntu.com/docs/closed" not in fetched
    # Unconfirmed candidates leave no trace in the records or the log.
    published = json.dumps(records) + caplog.text
    for name in ("login", "elsewhere", "wrong", "closed"):
        assert f"{name}-proxy" not in published

    # The confirmation itself: the right project, on a proxy domain, status 200.
    config = services.config
    good = served("p", url="https://ubuntu.com/docs/p/")
    assert confirms(good, "p", config)
    assert not confirms(good, "other", config)
    assert not confirms(
        served("p", url="https://p.readthedocs-hosted.com/"), "p", config
    )
    assert not confirms(
        served("p", url="https://ubuntu.com/x/", status=404), "p", config
    )
    assert not confirms(None, "p", config)


def test_proxied_projects_without_an_address_in_conf_py(tmp_path, monkeypatch, caplog):
    # Regression: the Ubuntu cloud docs (one sphinx-multiproject folder, seven
    # RTD projects) and Starflow (no proxy address in conf.py) stayed hidden.
    services = build_services(tmp_path, '[rtd]\norganization = "canonical"\n')
    services.config = dataclasses.replace(services.config, live_site_checks=True)
    github = services.github
    assert isinstance(github, FakeGitHub)
    env_url = 'ogp_site_url = os.environ.get("READTHEDOCS_CANONICAL_URL", "/")\n'
    github.repos["canonical", "clouds", OID] = {
        "docs/_dev/version": "2.0\n",
        "docs/conf.py": env_url
        + 'extensions = ["multiproject"]\n'
        + 'multiproject_projects = {"aws": {}, "google": {"path": "gcp"},'
        + ' "shared": {"use_config_file": False}, "up": {"path": "../x"}}\n',
        "docs/aws/conf.py": 'ogp_site_url = "https://ubuntu.com/aws/docs/"\n',
        "docs/gcp/conf.py": 'ogp_site_url = "https://ubuntu.com/gcp/docs/"\n',
    }
    github.repos["canonical", "stack", OID] = {
        "docs/_dev/version": "2.0\n",
        "docs/conf.py": env_url + 'slug = "stack-docs"\n',
    }
    github.repos["canonical", "starflow", OID] = {
        "docs/_dev/version": "2.0\n",
        "docs/conf.py": 'ogp_site_url = "https://canonical-starflow.example/"\n',
    }
    github.repos["canonical", "hidden", OID] = {
        "docs/_dev/version": "2.0\n",
        "docs/conf.py": env_url,
    }
    for name in ("clouds", "stack", "starflow", "hidden"):
        github.visible["canonical", name] = info(name)
    candidates = [
        project(slug, repo)
        for slug, repo in (
            ("canonical-aws", "clouds"),
            ("canonical-gcp", "clouds"),
            ("canonical-stack", "stack"),
            ("canonical-starflow", "starflow"),
            ("canonical-hidden", "hidden"),
        )
    ]
    pages = {
        "https://ubuntu.com/aws/docs/": served("canonical-aws"),
        "https://ubuntu.com/gcp/docs/": served("canonical-gcp"),
        "https://ubuntu.com/stack-docs/": served("canonical-stack"),
        "https://documentation.ubuntu.com/starflow/": served(
            "canonical-starflow", url="https://documentation.ubuntu.com/starflow/1/"
        ),
    }
    fetched: list[str] = []

    def fake_live(url: str) -> LiveResult:
        fetched.append(url)
        page = pages.get(url)
        if page is None:
            return served(None, url=url, status=404)
        return dataclasses.replace(page, final_url=page.final_url or url)

    monkeypatch.setattr(pipeline, "check_live", fake_live)
    caplog.set_level("DEBUG", logger="adoption")
    records = process(services, [project("plain")], candidates=candidates)
    assert sorted(records) == [
        "canonical-aws",
        "canonical-gcp",
        "canonical-stack",
        "canonical-starflow",
        "plain",
    ]
    assert records["canonical-starflow"]["docs_url"] == (
        "https://documentation.ubuntu.com/starflow/1/"
    )
    # Every address once; a folder outside the docs is never read.
    assert len(fetched) == len(set(fetched))
    assert not [url for url in fetched if "/x/" in url or "shared" in url]
    # Guesses stop at MAX_GUESSES per candidate, and leave no trace.
    assert sum("/hidden/" in url for url in fetched) <= pipeline.MAX_GUESSES
    assert "canonical-hidden" not in json.dumps(records) + caplog.text

    # Without discovery (partial runs) nothing is guessed.
    fetched.clear()
    process(services, [project("plain")], candidates=candidates[-2:], discover=False)
    assert not [url for url in fetched if "starflow" in url or "hidden" in url]


def test_history_and_weekly_changes(tmp_path):
    path = tmp_path / "history.jsonl"
    base = {"total": 10, "sphinx_stack": 8, "latest": 2, "ulwazi": 1, "out_of_scope": 2}
    path.write_text(
        "".join(
            json.dumps({"date": day, **base}) + "\n"
            for day in ("2026-11-18", "2026-11-26")
        ),
        encoding="utf-8",
    )
    summary = {"date": TODAY.isoformat(), **base, "total": 11, "ulwazi": 3}
    update_history(path, summary)
    rows = update_history(path, {**summary, "ulwazi": 4})  # the same day again
    assert [r["date"] for r in rows] == ["2026-11-18", "2026-11-26", "2026-11-27"]
    change = deltas({**summary, "ulwazi": 4}, rows, today=TODAY)
    assert (change["ulwazi"], change["total"]) == (3, 1)  # against a week ago
    assert deltas(summary, [], today=TODAY)["ulwazi"] is None


def test_run_refuses_to_replace_the_data_when_too_many_fail(tmp_path, monkeypatch):
    data = tmp_path / "data"
    services = build_services(tmp_path)

    def run() -> dict[str, Any]:
        return pipeline.run(
            config=services.config,
            data_dir=data,
            cache_dir=None,
            github_token=None,
            live=False,
            today=TODAY,
        )

    with pytest.raises(DataError, match="does not exist"):
        run()  # detection has not run yet

    write_json(
        data / "rtd-projects.json",
        {
            "schema_version": 1,
            "projects": [vars(project("adopted")), vars(project("plain"))],
        },
    )
    monkeypatch.setattr(Catalogue, "load", staticmethod(lambda *_args: CATALOGUE))
    monkeypatch.setattr(pipeline, "GitHub", lambda *_args: services.github)
    monkeypatch.setattr(pipeline, "Upstream", lambda *_args: services.upstream)
    assert run()["summary"]["sphinx_stack"] == 2
    before = (data / "adoption.json").read_text()

    def fail(*_args: object) -> bytes | None:
        raise pipeline.GitHubError("boom")

    services.github.raw = fail  # type: ignore[method-assign]
    with pytest.raises(pipeline.PublishRefusedError):
        run()
    assert (data / "adoption.json").read_text() == before
    assert (data / "adoption.rejected.json").is_file()


@pytest.mark.parametrize("lost", [("adopted",), ("adopted", "plain")])
def test_run_keeps_snapshot_and_history_when_repository_visibility_drops(
    tmp_path, monkeypatch, lost
):
    data = tmp_path / "data"
    services = build_services(tmp_path)
    write_json(
        data / "rtd-projects.json",
        {
            "schema_version": 1,
            "projects": [
                vars(project("adopted")),
                vars(project("plain")),
                vars(project("unlisted", PRIVATE_NAME)),
            ],
        },
    )
    monkeypatch.setattr(Catalogue, "load", staticmethod(lambda *_args: CATALOGUE))
    monkeypatch.setattr(pipeline, "GitHub", lambda *_args: services.github)

    def run(today):
        return pipeline.run(
            config=services.config,
            data_dir=data,
            cache_dir=None,
            github_token=None,
            live=False,
            today=today,
        )

    # A source repository that has never been visible does not count as a loss.
    assert run(TODAY)["summary"]["total"] == 2
    snapshot = (data / "adoption.json").read_bytes()
    history = (data / "history.jsonl").read_bytes()
    assert isinstance(services.github, FakeGitHub)
    for name in lost:
        services.github.visible.pop(("canonical", name))

    with pytest.raises(pipeline.PublishRefusedError):
        run(TODAY + dt.timedelta(days=1))

    assert (data / "adoption.json").read_bytes() == snapshot
    assert (data / "history.jsonl").read_bytes() == history
    rejected = (data / "adoption.rejected.json").read_text(encoding="utf-8")
    assert json.loads(rejected)["summary"]["total"] == 2 - len(lost)
    assert PRIVATE_NAME not in rejected


def test_first_full_run_refuses_an_empty_snapshot(tmp_path, monkeypatch):
    services = build_services(tmp_path)
    write_json(
        tmp_path / "rtd-projects.json",
        {"schema_version": 1, "projects": [vars(project("unlisted", PRIVATE_NAME))]},
    )
    monkeypatch.setattr(Catalogue, "load", staticmethod(lambda *_args: CATALOGUE))
    monkeypatch.setattr(pipeline, "GitHub", lambda *_args: services.github)
    with pytest.raises(pipeline.PublishRefusedError, match="No public project records"):
        pipeline.run(
            config=services.config,
            data_dir=tmp_path,
            cache_dir=None,
            github_token=None,
            live=False,
            today=TODAY,
        )
    assert not (tmp_path / "adoption.json").exists()
    assert not (tmp_path / "history.jsonl").exists()
