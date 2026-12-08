"""Tests of the dashboard page, rendered from the committed sample.

The sample is a subset of real data (see ``stats.py``), so the expectations
are read from it rather than written down: ``make sample-refresh`` must not
break them. States the real data may lack (RTD-proxy, pending deploy,
version ranges, merged projects) are added to a copy of the sample.
"""

# Tests dereference elements that would fail the test anyway if missing.
# pyright: reportOptionalMemberAccess=false, reportOptionalSubscript=false

import copy
import csv
import datetime as dt
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from bs4 import BeautifulSoup

from tools.adoption.config import DataError, read_json
from tools.adoption.render import REASON_LABELS, STATIC_FILES, render_site
from tools.adoption.stats import SAMPLE_DIR, make_sample

NOW = dt.datetime(2026, 11, 29, 12, 0, tzinfo=dt.UTC)
SAMPLE = read_json(SAMPLE_DIR / "adoption.json")


def render(tmp_path: Path, data: dict[str, Any]) -> BeautifulSoup:
    source = tmp_path / "adoption.json"
    source.write_text(json.dumps(data), encoding="utf-8")
    render_site(source, SAMPLE_DIR / "history.jsonl", tmp_path / "build", now=NOW)
    return BeautifulSoup(
        (tmp_path / "build" / "index.html").read_text(encoding="utf-8"), "html.parser"
    )


def first(predicate: Any) -> dict[str, Any]:
    return next(p for p in SAMPLE["projects"] if predicate(p))


def chips(soup: BeautifulSoup, slug: str) -> list[str]:
    return [chip.text for chip in soup.select(f"tr#row-{slug} .adopt-chip")]


def test_sample_holds_only_public_projects():
    projects = SAMPLE["projects"]
    assert projects
    assert {p["access"] for p in projects} == {"public"}
    assert {p["repo"]["host"] for p in projects if p["repo"]["url"]} == {"github.com"}
    # make_sample leaves out projects on the RTD-proxy and links outside.
    data = copy.deepcopy(SAMPLE)
    data["projects"][0]["access"] = "proxied"
    data["projects"][1]["scope"]["merged_into"] = {"slug": "elsewhere", "name": "E"}
    kept = {p["slug"] for p in make_sample(data)[0]["projects"]}
    assert projects[0]["slug"] not in kept
    assert projects[1]["slug"] not in kept


def test_page_shows_the_sample(tmp_path):
    soup = render(tmp_path, SAMPLE)
    summary = SAMPLE["summary"]
    tiles = {
        tile.select_one(".adopt-tile__label").text: tile.select_one(
            ".adopt-tile__value"
        ).text
        for tile in soup.select(".adopt-tile")
    }
    assert tiles["RTD projects"] == str(summary["total"])
    assert tiles["Sphinx Stack detected"] == str(summary["sphinx_stack"])
    assert tiles["Out of scope"] == str(summary["out_of_scope"])
    percent = soup.select_one(".adopt-percent__value").text
    assert percent == f"{summary['ulwazi_percent']:g}"
    headline = " ".join(soup.select_one(".adopt-headline__text").text.split())
    assert headline == (
        f"{summary['ulwazi']} of {summary['in_scope']} in-scope projects use Ulwazi"
    )
    assert len(soup.select("tr.adopt-row")) == len(SAMPLE["projects"])

    project = first(lambda p: p["sphinx_stack"]["detected"] and p["repo"]["url"])
    row = soup.select_one(f"tr#row-{project['slug']}")
    assert row.select_one("a.adopt-name")["href"] == project["docs_url"]
    assert row.select_one("a.adopt-repo")["href"] == project["repo"]["url"]
    assert chips(soup, project["slug"])[0] == project["sphinx_stack"]["version"]

    corrected = first(lambda p: p["sphinx_stack"]["corrected"])
    assert "corrected" in soup.select_one(f"tr#row-{corrected['slug']}").text
    evidence = soup.select_one(f"tr#ev-{corrected['slug']}").get_text(" ")
    assert "known upstream problem" in evidence

    adopted = first(lambda p: p["ulwazi"]["state"] == "live")
    assert chips(soup, adopted["slug"])[1] == adopted["ulwazi"]["version"]
    plain = first(lambda p: not p["ulwazi"]["uses"] and p["sphinx_stack"]["detected"])
    assert chips(soup, plain["slug"])[1] == "N/A"

    standalone = first(
        lambda p: not p["scope"]["reason"] and not p["sphinx_stack"]["detected"]
    )
    assert standalone["ulwazi"]["uses"]
    for project in SAMPLE["projects"]:
        reason = project["scope"]["reason"]
        row = soup.select_one(f"tr#row-{project['slug']}")
        if reason:
            assert row.select_one(".adopt-reason").text == REASON_LABELS[reason]
            assert "is-out" in row["class"]
        elif not project["sphinx_stack"]["detected"]:
            assert (
                row.select_one(".adopt-reason").text
                == REASON_LABELS["not_sphinx_stack"]
            )
            assert "is-out" not in row["class"]
            assert row["data-scope"] == "in"
        for former in project["formerly"]:
            assert former["slug"] in row["data-search"]
            assert soup.select_one(f"tr#row-{former['slug']}") is None

    # The exports match the page, and the page uses only its own assets.
    build = tmp_path / "build"
    exported = json.loads((build / "adoption.json").read_text())
    assert len(exported["projects"]) == len(SAMPLE["projects"])
    with (build / "projects.csv").open(encoding="utf-8", newline="") as handle:
        rows = {row["slug"]: row for row in csv.DictReader(handle)}
    assert rows[corrected["slug"]]["sphinx_stack_corrected"] == "yes"
    assert rows[plain["slug"]]["ulwazi"] == "N/A"
    assert [link["href"] for link in soup.select("link[rel=stylesheet]")] == [
        "vanilla-base.css",
        "dashboard.css",
    ]
    assert [s["src"] for s in soup.select("script[src]")] == ["dashboard.js"]
    assert [link["href"] for link in soup.select("link[rel=icon]")] == ["favicon.png"]
    assert all((build / name).is_file() for name in STATIC_FILES)


def test_page_shows_states_missing_from_the_sample(tmp_path):
    data = copy.deepcopy(SAMPLE)
    in_scope = [p for p in data["projects"] if not p["scope"]["reason"]]
    proxied, pending, ranged, estimated, merged = in_scope[:5]
    proxied["access"] = "proxied"
    pending["ulwazi"].update(uses=False, state="pending", version=None)
    ranged["ulwazi"].update(
        uses=True, state="live", version="1.0.1\u20131.0.2", precision="range"
    )
    estimated["ulwazi"].update(
        uses=True, state="repo", version="1.0.3", precision="estimated"
    )
    merged["scope"].update(
        reason="merged", merged_into={"slug": proxied["slug"], "name": "Target"}
    )
    # A decrease is shown as 0.
    data["summary"]["deltas"] = {"total": -3, "sphinx_stack": 2}
    soup = render(tmp_path, data)

    tag = soup.select_one(f"tr#row-{proxied['slug']} .adopt-tag--info")
    assert tag.text == "RTD-proxy"
    assert "Pending deploy" in soup.select_one(f"tr#row-{pending['slug']}").text
    assert chips(soup, pending["slug"])[1] == "N/A"
    assert chips(soup, ranged["slug"])[1] == "1.0.1\u20131.0.2"
    assert chips(soup, estimated["slug"])[1] == "\u2248 1.0.3"
    reason = soup.select_one(f"tr#row-{merged['slug']} .adopt-reason")
    assert reason.text == "Merged into Target"
    deltas = [d.text for d in soup.select(".adopt-tile__delta")]
    assert deltas[:2] == ["0 this week", "+2 this week"]


def test_html_is_escaped_and_other_schemas_are_rejected(tmp_path):
    data = copy.deepcopy(SAMPLE)
    data["projects"][0]["name"] = "<script>alert(1)</script>"
    render(tmp_path, data)
    html = (tmp_path / "build" / "index.html").read_text()
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html

    with pytest.raises(DataError, match="schema_version"):
        render(tmp_path, {**SAMPLE, "schema_version": 99})


@pytest.mark.slow
def test_smoke_in_a_browser(tmp_path):
    """The table is on the first screen, filters work, contrast passes."""
    from axe_playwright_python.sync_playwright import (  # type: ignore[import-untyped]  # noqa: PLC0415
        Axe,
    )
    from playwright.sync_api import sync_playwright  # noqa: PLC0415

    render(tmp_path, SAMPLE)
    uri = (tmp_path / "build" / "index.html").as_uri()
    with sync_playwright() as playwright:
        if not Path(playwright.chromium.executable_path).is_file():
            subprocess.run(
                [sys.executable, "-m", "playwright", "install", "chromium"], check=True
            )
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1366, "height": 768})
        page.goto(f"{uri}?stack=unknown&dir=invalid")
        assert page.locator("#filter-stack").input_value() == ""
        assert page.locator("tr.adopt-row:not([hidden])").count() == len(
            SAMPLE["projects"]
        )

        page.goto(uri)
        measured = page.evaluate(
            """() => {
                const head = document.querySelector('#projects thead').getBoundingClientRect();
                const rows = [...document.querySelectorAll('tr.adopt-row')]
                  .map((row) => row.getBoundingClientRect());
                return {
                  headBottom: head.bottom,
                  visibleRows: rows.filter((r) => r.top >= head.bottom && r.bottom <= innerHeight).length,
                  overflow: document.documentElement.scrollWidth - innerWidth,
                };
            }"""
        )
        assert measured["headBottom"] < 768 / 2, "statistics take the first screen"
        assert measured["visibleRows"] >= 5
        assert measured["overflow"] <= 0

        layout_script = """() => {
            const round = (n) => Math.round(n * 10) / 10;
            const toolbar = document.querySelector('.adopt-toolbar');
            const table = document.querySelector('#projects');
            return {
              toolbarHeight: round(toolbar.getBoundingClientRect().height),
              tableTop: round(table.getBoundingClientRect().top),
              columns: [...document.querySelectorAll('#projects thead th')].map(
                (th) => round(th.getBoundingClientRect().width)
              ),
              overflow: document.documentElement.scrollWidth - innerWidth,
            };
        }"""
        for width in (1366, 1180, 900):
            page.set_viewport_size({"width": width, "height": 768})
            baseline = page.evaluate(layout_script)
            assert baseline["overflow"] <= 0
            for preset, expected_count in (
                ("stack", SAMPLE["summary"]["sphinx_stack"]),
                ("latest", SAMPLE["summary"]["latest"]),
                ("out", SAMPLE["summary"]["out_of_scope"]),
                ("all", SAMPLE["summary"]["total"]),
            ):
                page.click(f'.adopt-tile[data-preset="{preset}"]')
                assert (
                    page.locator("tr.adopt-row:not([hidden])").count() == expected_count
                )
                current = page.evaluate(layout_script)
                assert current == baseline, f"layout shifted on {preset} at {width}px"
            page.fill("#filter-q", "zzzz-no-matching-project")
            assert page.evaluate(layout_script)["columns"] == baseline["columns"]
            page.click("#filter-reset")
        page.set_viewport_size({"width": 1366, "height": 768})

        segment = page.locator(".adopt-seg").first
        segment.click()
        assert segment.get_attribute("aria-pressed") == "true"
        assert page.locator("#filter-scope").input_value() == "in"
        segment.click()
        assert segment.get_attribute("aria-pressed") == "false"
        assert page.locator("#filter-scope").input_value() == ""

        name = SAMPLE["projects"][0]["slug"]
        page.fill("#filter-q", name)
        assert page.locator("tr.adopt-row:not([hidden])").count() >= 1
        assert page.locator("tr.adopt-row:not([hidden])").count() < len(
            SAMPLE["projects"]
        )
        page.click("#filter-reset")

        violations = []
        for theme in ("light", "dark"):
            if theme == "dark":
                page.click("#theme-toggle")
            page.wait_for_timeout(300)
            results = Axe().run(
                page,
                options={
                    "runOnly": {"type": "rule", "values": ["color-contrast"]},
                    "resultTypes": ["violations"],
                },
            )
            violations.extend(
                f"{theme}: {node['target']}"
                for violation in results.response["violations"]
                for node in violation["nodes"]
            )
        browser.close()
    assert not violations, "\n".join(violations[:10])
