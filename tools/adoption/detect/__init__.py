"""Layer 1: list the public Read the Docs projects and their repositories."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from tools.adoption import SCHEMA_VERSION
from tools.adoption.models import RtdProject, write_json

RTD_PROJECTS_FILE = "rtd-projects.json"
# Private projects that may be published through the RTD-proxy. This file is
# local only: it is written outside the data folder (which is published) and
# outside the request cache (which CI shares between workflows).
PRIVATE_CANDIDATES_FILE = "rtd-private.json"


def write_rtd_projects(path: Path, projects: list[RtdProject], *, source: str) -> None:
    """Write the detection layer's output (public projects only)."""
    _write(path, projects, source=source)


def write_private_candidates(path: Path, projects: list[RtdProject]) -> None:
    """Write the private proxy candidates (local file, never published)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.parent.chmod(0o700)
    _write(path, projects, source="api")
    path.chmod(0o600)


def _write(path: Path, projects: list[RtdProject], *, source: str) -> None:
    write_json(
        path,
        {
            "schema_version": SCHEMA_VERSION,
            "generated_at": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
            "source": source,
            "projects": [
                dict(vars(project))
                for project in sorted(projects, key=lambda item: item.slug)
            ],
        },
    )
