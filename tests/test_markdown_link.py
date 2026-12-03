# This file is part of Ulwazi.
#
# Copyright 2026 Canonical Ltd.
#
# This program is free software: you can redistribute it and/or modify it under the
# terms of the GNU General Public License version 3, as published by the Free
# Software Foundation.
#
# This program is distributed in the hope that it will be useful, but WITHOUT ANY
# WARRANTY; without even the implied warranties of MERCHANTABILITY, SATISFACTORY
# QUALITY, or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public
# License for more details.
#
# You should have received a copy of the GNU General Public License along with
# this program.  If not, see <http://www.gnu.org/licenses/>.

"""Tests for ``ulwazi_markdown_link``: the view-source icon links to Markdown.

Most builds use small stand-ins for sphinx-llm (see
``fixtures/markdown-link/fake_sphinx_llm.py``), so every fallback path is
covered regardless of the installed sphinx-llm version. One build uses the
installed sphinx-llm itself.
"""

import importlib.metadata
import io
import shutil
from pathlib import Path

import pytest
import ulwazi
from bs4 import BeautifulSoup
from bs4.element import Tag
from sphinx.application import Sphinx
from sphinx.util.docutils import docutils_namespace, patch_docutils

FIXTURE = Path(__file__).parent / "fixtures" / "markdown-link"
GITHUB_BLOB = "https://github.com/example/markdown-link/blob/main/docs/"


def _build(
    root: Path,
    overrides: dict[str, object],
    *,
    buildername: str = "dirhtml",
    source: Path = FIXTURE,
) -> tuple[Path, str, str]:
    """Build the fixture; return the output folder, warnings, and status log."""
    output = root / "_build"
    warnings = io.StringIO()
    status = io.StringIO()
    with patch_docutils(str(source)), docutils_namespace():
        app = Sphinx(
            srcdir=str(source),
            confdir=str(source),
            outdir=str(output),
            doctreedir=str(root / "_doctrees"),
            buildername=buildername,
            confoverrides=overrides,
            status=status,
            warning=warnings,
            freshenv=True,
        )
        app.build()
    assert app.statuscode == 0, warnings.getvalue()
    return output, warnings.getvalue(), status.getvalue()


def _view_icon(output: Path, page: str) -> Tag:
    soup = BeautifulSoup((output / page).read_text(encoding="utf-8"), "html.parser")
    icon = soup.select_one(".p-toc-feedback-block .view-source a.p-icon--show")
    assert icon is not None, f"view-source icon missing from {page}"
    return icon


def _assert_github_link(icon: Tag, docname: str) -> None:
    assert icon.get("href") == f"{GITHUB_BLOB}{docname}.rst"
    assert icon.get("title") == "View page source code"
    assert icon.get("type") is None


def _assert_markdown_link(icon: Tag) -> None:
    assert icon.get("href") == "index.html.md"
    assert icon.get("type") == "text/markdown"
    assert icon.get("title") == "View this page as Markdown"
    assert icon.get_text(strip=True) == "View this page as Markdown"


@pytest.fixture
def fake_llm(monkeypatch: pytest.MonkeyPatch) -> str:
    """Make Ulwazi treat the sphinx-llm 1.1 stand-in as sphinx-llm."""
    monkeypatch.setattr(ulwazi, "SPHINX_LLM_EXTENSION", "fake_sphinx_llm")
    return "fake_sphinx_llm"


@pytest.mark.parametrize(
    ("metatags", "expected"),
    [
        (
            '<link rel="alternate" type="text/markdown" href="index.html.md">',
            "index.html.md",
        ),
        (
            '<link rel="alternate" type="text/markdown" href="../a.md?x=1&amp;y=2">',
            "../a.md?x=1&y=2",
        ),
        ('<link rel="alternate" type="application/rss+xml" href="feed.xml">', ""),
        ('<link rel="describedby" type="text/markdown" href="llms.txt">', ""),
        ('<link rel="alternate" type="text/markdown" href=" ">', ""),
        ('<link rel="alternate" type="text/markdown">', ""),
        ("", ""),
    ],
    ids=[
        "markdown",
        "escaped",
        "other-type",
        "other-rel",
        "blank-href",
        "no-href",
        "empty",
    ],
)
def test_markdown_url_from_metatags(metatags: str, expected: str) -> None:
    tags = '<meta name="viewport" content="width=device-width">\n' + metatags
    assert ulwazi.markdown_url_from_metatags(tags) == expected


def test_markdown_link(tmp_path: Path, fake_llm: str) -> None:
    """Documents link to their Markdown; generated pages keep the GitHub link."""
    output, warnings, _ = _build(
        tmp_path, {"extensions": ["ulwazi", fake_llm], "ulwazi_markdown_link": True}
    )
    assert "markdown_link" not in warnings
    _assert_markdown_link(_view_icon(output, "index.html"))
    _assert_markdown_link(_view_icon(output, "guide/index.html"))
    assert (output / "guide" / "index.html.md").is_file()
    _assert_github_link(_view_icon(output, "genindex/index.html"), "genindex")


def test_markdown_link_off_by_default(tmp_path: Path, fake_llm: str) -> None:
    output, warnings, _ = _build(tmp_path, {"extensions": ["ulwazi", fake_llm]})
    assert "markdown_link" not in warnings
    _assert_github_link(_view_icon(output, "index.html"), "index")


@pytest.mark.parametrize(
    ("extension", "overrides", "message"),
    [
        (
            "fake_sphinx_llm",
            {"extensions": ["ulwazi"]},
            "requires the fake_sphinx_llm extension, which isn't loaded",
        ),
        (
            "fake_sphinx_llm_old",
            {"extensions": ["ulwazi", "fake_sphinx_llm_old"]},
            "requires sphinx-llm 1.1 or later, found 1.0.0",
        ),
        (
            "fake_sphinx_llm",
            {"extensions": ["ulwazi", "fake_sphinx_llm"], "fake_llm_fail": True},
            "sphinx-llm didn't generate the Markdown pages",
        ),
    ],
    ids=["extension-missing", "extension-too-old", "markdown-build-failed"],
)
def test_markdown_link_warns(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    extension: str,
    overrides: dict[str, object],
    message: str,
) -> None:
    """Misconfigurations and failed Markdown builds warn instead of failing."""
    monkeypatch.setattr(ulwazi, "SPHINX_LLM_EXTENSION", extension)
    output, warnings, _ = _build(
        tmp_path,
        {**overrides, "ulwazi_markdown_link": True, "show_warning_types": True},
    )
    assert message in warnings
    # The warning type lets projects silence it with suppress_warnings.
    assert "[ulwazi.markdown_link]" in warnings
    icon = _view_icon(output, "index.html")
    if "fake_llm_fail" in overrides:
        # The links still point at the Markdown pages that should exist.
        _assert_markdown_link(icon)
    else:
        _assert_github_link(icon, "index")


def test_markdown_link_sphinx_llm_disabled(tmp_path: Path, fake_llm: str) -> None:
    """Disabling sphinx-llm on purpose (as `make run` does) only logs a note."""
    output, warnings, status = _build(
        tmp_path,
        {
            "extensions": ["ulwazi", fake_llm],
            "ulwazi_markdown_link": True,
            "llms_txt_enabled": False,
        },
    )
    assert "markdown_link" not in warnings
    assert "sphinx-llm is disabled (llms_txt_enabled)" in status
    _assert_github_link(_view_icon(output, "index.html"), "index")


def test_markdown_link_unsupported_builder(tmp_path: Path, fake_llm: str) -> None:
    output, warnings, status = _build(
        tmp_path,
        {"extensions": ["ulwazi", fake_llm], "ulwazi_markdown_link": True},
        buildername="singlehtml",
    )
    assert "markdown_link" not in warnings
    assert "generates no Markdown for the singlehtml builder" in status
    soup = BeautifulSoup((output / "index.html").read_text(encoding="utf-8"), "lxml")
    assert soup.select_one('a[type="text/markdown"]') is None


def test_markdown_link_real_sphinx_llm(tmp_path: Path) -> None:
    """With the installed sphinx-llm: a working link, or a version warning."""
    # sphinx-llm builds the Markdown in a subprocess that rereads conf.py
    # without the extensions override, so list the extension in conf.py.
    source = tmp_path / "source"
    shutil.copytree(FIXTURE, source, ignore=shutil.ignore_patterns("__pycache__"))
    with (source / "conf.py").open("a", encoding="utf-8") as conf:
        conf.write('\nextensions.append("sphinx_llm.txt")\n')
    output, warnings, _ = _build(
        tmp_path, {"ulwazi_markdown_link": True}, source=source
    )
    version = ulwazi._version_tuple(importlib.metadata.version("sphinx-llm"))
    assert version is not None
    if version < ulwazi.SPHINX_LLM_MIN_VERSION:
        assert "requires sphinx-llm 1.1 or later" in warnings
        _assert_github_link(_view_icon(output, "guide/index.html"), "guide")
        return
    assert "markdown_link" not in warnings
    icon = _view_icon(output, "guide/index.html")
    _assert_markdown_link(icon)
    assert (output / "guide" / "index.html.md").is_file()
