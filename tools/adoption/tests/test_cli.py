"""Offline tests of the adoption commands."""

import pytest

from tools.adoption import cli, pipeline
from tools.adoption.config import read_json
from tools.adoption.detect import RTD_PROJECTS_FILE, RtdClient
from tools.adoption.tests.test_pipeline import FakeGitHub, build_services, served
from tools.adoption.ulwazi import Catalogue


@pytest.mark.parametrize("skip_builds", [False, True], ids=["default", "no-builds"])
def test_build_dates_for_public_and_proxied_projects(
    tmp_path, monkeypatch, skip_builds
):
    build_date = "2026-11-22T10:00:00+00:00"
    build_requests = []

    class FixtureRtd(RtdClient):
        def list_projects(self, organization):
            yield {
                "slug": "adopted",
                "privacy_level": "public",
                "default_version": "latest",
                "repository": {"url": "https://github.com/canonical/adopted"},
            }
            yield {
                "slug": "proxied",
                "privacy_level": "private",
                "default_version": "latest",
                "repository": {"url": "https://github.com/canonical/plain"},
            }

        def version_privacy(self, slug, version):
            return "private"

        def last_successful_build(self, slug, version):
            build_requests.append((slug, version))
            return build_date, None

    services = build_services(tmp_path)
    monkeypatch.setenv("RTD_TOKEN", "fixture-token")
    monkeypatch.setattr(cli, "RtdClient", FixtureRtd)
    monkeypatch.setattr(cli, "find_token", lambda: "fixture-token")
    monkeypatch.setattr(pipeline, "GitHub", lambda *_args: services.github)
    monkeypatch.setattr(Catalogue, "load", lambda *_args: services.catalogue)
    monkeypatch.setattr(
        pipeline,
        "check_live",
        lambda _url: served(
            "proxied", url="https://ubuntu.com/docs/proxied/", uses=True
        ),
    )

    data = tmp_path / "data"
    args = [
        "--data-dir",
        str(data),
        "--cache-dir",
        str(tmp_path / "cache"),
        "--private-dir",
        str(tmp_path / "private"),
    ]
    build_args = ["--no-builds"] if skip_builds else []
    assert cli.main([*args, "detect", *build_args]) == 0
    assert cli.main([*args, "process", *build_args]) == 0

    [public] = read_json(data / RTD_PROJECTS_FILE)["projects"]
    [proxied] = read_json(data / pipeline.ADOPTION_FILE)["projects"]
    assert public["slug"] == "adopted"
    assert (proxied["slug"], proxied["access"]) == ("proxied", "proxied")
    expected_date = None if skip_builds else build_date
    assert public["last_build_at"] == expected_date
    assert proxied["activity"]["last_build_at"] == expected_date
    assert build_requests == (
        [] if skip_builds else [("adopted", "latest"), ("proxied", "latest")]
    )


def test_live_served_version_fills_missing_build_dates(tmp_path, monkeypatch):
    build_date = "2026-11-22T10:00:00+00:00"
    build_requests: list[tuple[str, str | None]] = []

    class FixtureRtd(RtdClient):
        def list_projects(self, organization):
            yield {
                "slug": "adopted",
                "privacy_level": "public",
                "default_version": "latest",
                "repository": {"url": "https://github.com/canonical/adopted"},
            }
            yield {
                "slug": "proxied",
                "privacy_level": "private",
                "default_version": "latest",
                "repository": {"url": "https://github.com/canonical/plain"},
            }

        def version_privacy(self, slug, version):
            return "private"

        def last_successful_build(self, slug, version):
            build_requests.append((slug, version))
            if (slug, version) in {("adopted", "standalone"), ("proxied", "9")}:
                return build_date, None
            return None

    services = build_services(tmp_path)
    assert isinstance(services.github, FakeGitHub)
    services.github.repos["canonical", "plain", "a" * 40]["docs/conf.py"] = (
        'html_theme = "furo"\nogp_site_url = "https://ubuntu.com/docs/proxied/"\n'
    )
    pages = {
        "https://adopted.readthedocs-hosted.com/": served(
            "adopted",
            url="https://adopted.readthedocs-hosted.com/",
            version="standalone",
            uses=True,
        ),
        "https://ubuntu.com/docs/proxied/": served(
            "proxied",
            url="https://ubuntu.com/docs/proxied/9/",
            version="9",
        ),
    }
    monkeypatch.setenv("RTD_TOKEN", "fixture-token")
    monkeypatch.setattr(cli, "RtdClient", FixtureRtd)
    monkeypatch.setattr(cli, "find_token", lambda: "fixture-token")
    monkeypatch.setattr(pipeline, "GitHub", lambda *_args: services.github)
    monkeypatch.setattr(Catalogue, "load", lambda *_args: services.catalogue)
    monkeypatch.setattr(pipeline, "check_live", lambda url: pages[url])

    data = tmp_path / "data"
    args = [
        "--data-dir",
        str(data),
        "--cache-dir",
        str(tmp_path / "cache"),
        "--private-dir",
        str(tmp_path / "private"),
    ]
    assert cli.main([*args, "detect"]) == 0
    assert cli.main([*args, "process"]) == 0

    by_slug = {
        p["slug"]: p for p in read_json(data / pipeline.ADOPTION_FILE)["projects"]
    }
    assert by_slug["adopted"]["activity"]["last_build_at"] == build_date
    assert by_slug["proxied"]["activity"]["last_build_at"] == build_date
    assert build_requests == [
        ("adopted", "latest"),
        ("adopted", "standalone"),
        ("proxied", "9"),
    ]
