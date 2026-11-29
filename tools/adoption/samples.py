"""A small sample of real data, for the demo page and the tests.

``make -C tools/adoption sample-refresh`` replaces ``sample/`` with a subset
of a real ``adoption.json``. Only rows of public Read the Docs projects are
kept (``access == "public"``): projects published through the RTD-proxy are
left out, and so is every link to a project outside the sample. The
statistics are recomputed for the subset, so the sample has a single history
row and no weekly changes.

    python -m tools.adoption.samples tools/adoption/data tools/adoption/sample
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any

from tools.adoption.models import read_json, write_json
from tools.adoption.process.summary import (
    HISTORY_FIELDS,
    HISTORY_FILE,
    deltas,
    summarize,
)

SAMPLE_DIR = Path(__file__).parent / "sample"
# Rows kept per combination of scope, Sphinx Stack version and Ulwazi state.
PER_GROUP = 2


def _group(project: dict[str, Any]) -> tuple[Any, ...]:
    reason = project["scope"]["reason"]
    return (
        reason,
        None if reason else project["sphinx_stack"]["version"],
        project["ulwazi"]["state"],
        project["sphinx_stack"]["corrected"],
        bool(project.get("formerly")),
    )


def select(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick a few public projects of every kind the page shows."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for project in sorted(projects, key=lambda p: p["slug"]):
        if project.get("access") == "public":
            groups.setdefault(_group(project), []).append(project)
    chosen = [p for members in groups.values() for p in members[:PER_GROUP]]
    keep = {None} | {p["slug"] for p in chosen}
    # A row merged into a project outside the sample would name that project.
    return [
        p for p in chosen if (p["scope"].get("merged_into") or {}).get("slug") in keep
    ]


def make_sample(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the sample ``adoption.json`` payload and its single history row."""
    records = select(data["projects"])
    old = data["summary"]
    today = dt.date.fromisoformat(old["date"])
    summary = summarize(
        records,
        latest_stack=old["latest_sphinx_stack"],
        latest_ulwazi=old["latest_ulwazi"],
        today=today,
    )
    history_row = {"date": summary["date"], **{k: summary[k] for k in HISTORY_FIELDS}}
    summary["deltas"] = deltas(summary, [history_row], today=today)
    payload = {
        **data,
        "summary": summary,
        "projects": sorted(records, key=lambda r: r["name"].lower()),
    }
    return payload, history_row


def refresh(source: Path, destination: Path) -> int:
    """Write a sample of ``source/adoption.json`` into ``destination``."""
    payload, history_row = make_sample(read_json(source / "adoption.json"))
    write_json(destination / "adoption.json", payload)
    (destination / HISTORY_FILE).write_text(
        json.dumps(history_row) + "\n", encoding="utf-8"
    )
    return len(payload["projects"])


if __name__ == "__main__":
    if len(sys.argv) != 3:  # noqa: PLR2004
        sys.exit("usage: python -m tools.adoption.samples DATA_DIR SAMPLE_DIR")
    count = refresh(Path(sys.argv[1]), Path(sys.argv[2]))
    print(f"Wrote {count} projects to {sys.argv[2]}")
