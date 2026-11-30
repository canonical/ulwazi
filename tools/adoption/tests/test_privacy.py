"""Regression tests for publication of authenticated metadata."""

import dataclasses
import json

import pytest

from tools.adoption.detect import RtdClient, detect_from_api
from tools.adoption.net import Cache, GitHub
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
