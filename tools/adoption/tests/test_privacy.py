"""Regression tests for publication of authenticated metadata."""

import dataclasses
import email.message
import io
import json
import urllib.request
import urllib.response
from typing import Any

import pytest

from tools.adoption import detect, net
from tools.adoption.detect import RtdClient, RtdError, detect_from_api
from tools.adoption.net import Cache, FetchError, GitHub, GitHubError, Response
from tools.adoption.tests.test_pipeline import (
    FakeGitHub,
    build_services,
    info,
    process,
    project,
)

PRIVATE_REPO = "synthetic-private-repo"
PRIVATE_BRANCH = "synthetic-private-branch"
PRIVATE_COMMIT = "b" * 40


@pytest.mark.parametrize(
    ("config", "reason"),
    [
        ('[[exclude]]\nslug = "public-docs"\nreason = "Skipped"\n', "opted_out"),
        (
            '[tracking]\nmode = "manual"\n[[include]]\nslug = "adopted"\n',
            "not_included",
        ),
    ],
)
def test_out_of_scope_rows_preserve_only_public_repository_metadata(
    tmp_path, config, reason
):
    services = build_services(tmp_path, config)
    assert isinstance(services.github, FakeGitHub)
    services.github.visible["canonical", PRIVATE_REPO] = dataclasses.replace(
        info(PRIVATE_REPO), private=True
    )
    hidden = project("public-docs", PRIVATE_REPO)
    hidden.default_branch = PRIVATE_BRANCH
    hidden.last_build_commit = PRIVATE_COMMIT
    record = process(services, [hidden], live=False)["public-docs"]
    assert record["scope"]["reason"] == reason
    assert record["docs_url"] == hidden.docs_url
    assert record["repo"]["url"] is None
    serialized = json.dumps(record)
    assert PRIVATE_REPO not in serialized
    assert PRIVATE_BRANCH not in serialized
    assert PRIVATE_COMMIT not in serialized

    public = project("public-docs", "plain")
    public.last_build_commit = "a" * 40
    record = process(services, [public], live=False)["public-docs"]
    assert record["scope"]["reason"] == reason
    assert record["repo"]["url"] == public.repo_url
    assert record["activity"]["last_build_commit"] == public.last_build_commit


def test_repository_lookup_requires_confirmed_public_visibility(monkeypatch):
    github = GitHub(None, Cache(None))
    monkeypatch.setattr(
        github,
        "_graphql",
        lambda _query: {
            "r0": {"isPrivate": False, "nameWithOwner": "canonical/public"},
            "r1": {"isPrivate": True, "nameWithOwner": f"canonical/{PRIVATE_REPO}"},
            "r2": {"nameWithOwner": "canonical/unknown"},
        },
    )
    public, private, unknown = [
        ("canonical", name) for name in ("public", PRIVATE_REPO, "unknown")
    ]
    metadata = github.repo_infos([public, private, unknown])
    assert metadata[public] is not None
    assert metadata[private] is None
    assert metadata[unknown] is None


def test_repo_override_does_not_publish_build_commit_from_original_repo(tmp_path):
    services = build_services(
        tmp_path, '[[override]]\nslug = "public-docs"\nrepo = "canonical/plain"\n'
    )
    docs = project("public-docs", PRIVATE_REPO)
    docs.default_branch = PRIVATE_BRANCH
    docs.last_build_commit = PRIVATE_COMMIT
    record = process(services, [docs], live=False)["public-docs"]
    assert record["repo"]["url"] == "https://github.com/canonical/plain"
    assert record["repo"]["default_branch"] == "main"
    assert record["activity"]["last_build_commit"] is None


def test_detection_rereads_authenticated_details_even_without_modified_change(
    monkeypatch,
):
    client = RtdClient("https://app.readthedocs.com", "synthetic-token")
    listed = {"slug": "docs", "modified": "2026-11-24T00:00:00Z"}
    monkeypatch.setattr(client, "list_projects", lambda _organization: iter([listed]))
    details = iter(
        {"slug": "docs", "privacy_level": level} for level in ("private", "public")
    )
    monkeypatch.setattr(client, "_get", lambda _url: next(details))

    assert detect_from_api(client, "canonical", include_builds=False) == []
    assert [
        docs.slug for docs in detect_from_api(client, "canonical", include_builds=False)
    ] == ["docs"]


def test_redirects_strip_cross_origin_auth_and_refuse_http(monkeypatch):
    seen: list[tuple[str, dict[str, str]]] = []
    target_url = "https://other.example/final"

    def fake_response(url: str, code: int, location: str | None = None) -> Any:
        headers = email.message.Message()
        if location:
            headers["Location"] = location
        response: Any = urllib.response.addinfourl(
            io.BytesIO(b"ok"), headers, url, code
        )
        response.msg = "OK"
        return response

    class Handler(urllib.request.HTTPSHandler):
        def https_open(self, req: Any) -> Any:
            seen.append((req.full_url, dict(req.header_items())))
            if req.full_url == "https://origin.example/same":
                return fake_response(req.full_url, 302, "https://origin.example/done")
            if req.full_url == "https://origin.example/cross":
                return fake_response(req.full_url, 302, target_url)
            return fake_response(req.full_url, 200)

    monkeypatch.setattr(
        net, "_OPENER", urllib.request.build_opener(net._RedirectHandler, Handler)
    )
    auth = {"Authorization": "Token synthetic-secret"}

    net.request("https://origin.example/same", headers=auth, retries=0)
    assert seen[-1][1].get("Authorization") == "Token synthetic-secret"

    net.request("https://origin.example/cross", headers=auth, retries=0)
    assert seen[-1][0] == target_url
    assert "Authorization" not in {k.title() for k in seen[-1][1]}

    target_url = "http://other.example/downgrade"
    with pytest.raises(FetchError, match="non-HTTPS redirect"):
        net.request("https://origin.example/cross", headers=auth, retries=0)


def test_rtd_and_graphql_errors_never_leak_private_names(monkeypatch, caplog):
    client = RtdClient("https://app.readthedocs.com", "synthetic-token")
    requested_urls: list[str] = []

    def fake_request(url: str, **_kwargs):
        requested_urls.append(url)
        if url.endswith("/organizations/canonical/projects/?limit=100"):
            body = json.dumps(
                {
                    "results": [
                        {"slug": f"{PRIVATE_REPO}-detail"},
                        {
                            "slug": PRIVATE_REPO,
                            "privacy_level": "private",
                            "default_version": "3.6/edge",
                        },
                        {
                            "slug": "public-docs",
                            "privacy_level": "public",
                            "default_version": "latest",
                        },
                    ],
                    "next": None,
                }
            ).encode()
            return Response(200, body, url)
        if PRIVATE_REPO in url:
            raise FetchError(f"{url}: timed out")
        return Response(502, b"bad gateway", url)

    monkeypatch.setattr(detect, "request", fake_request)
    with caplog.at_level("INFO", logger="adoption"):
        kept = detect_from_api(client, "canonical")
    assert [item.slug for item in kept] == ["public-docs"]
    assert kept[0].last_build_at is None
    assert any("/versions/3.6%2Fedge/" in url for url in requested_urls)
    assert PRIVATE_REPO not in caplog.text

    with pytest.raises(RtdError) as exc_info:
        client.detail(PRIVATE_REPO)
    assert PRIVATE_REPO not in str(exc_info.value)

    with pytest.raises(RtdError, match="outside"):
        client._get("https://evil.example/api/v3/projects/")

    github = GitHub("synthetic-token", Cache(None))
    monkeypatch.setattr(
        net,
        "request",
        lambda *_a, **_kw: Response(
            200,
            json.dumps(
                {
                    "errors": [
                        {
                            "type": "INTERNAL",
                            "message": f"Failed resolving canonical/{PRIVATE_REPO}",
                        }
                    ]
                }
            ).encode(),
            "https://api.github.com/graphql",
        ),
    )
    with pytest.raises(GitHubError) as gh_exc:
        github.repo_infos([("canonical", PRIVATE_REPO)])
    assert PRIVATE_REPO not in str(gh_exc.value)
