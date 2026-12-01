"""Statistics, history and the committed sample of real data.

``make -C tools/adoption sample-refresh`` replaces ``sample/`` with a subset
of a real ``adoption.json``. Only rows of public Read the Docs projects are
kept (``access == "public"``): projects published through the RTD-proxy are
left out, and so is every link to a project outside the sample. The
statistics are recomputed for the subset, so the sample has a single history
row and no weekly changes.
"""

from __future__ import annotations

import datetime as dt
import json
from collections import Counter
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from tools.adoption.config import read_json, write_json

# --- Statistics and history --------------------------------------------------

HISTORY_FILE = "history.jsonl"

DELTA_DAYS = 7

HISTORY_FIELDS = ("total", "sphinx_stack", "latest", "ulwazi", "out_of_scope")


def _version_key(text: str) -> tuple[int, Version]:
    try:
        return 1, Version(text)
    except InvalidVersion:
        return 0, Version("0")


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return dict(
        sorted(counter.items(), key=lambda item: _version_key(item[0]), reverse=True)
    )


def in_scope(record: dict[str, Any]) -> bool:
    """Return True when the project is tracked and uses Sphinx Stack or Ulwazi."""
    return record["scope"]["reason"] is None and bool(
        record["sphinx_stack"]["detected"] or record["ulwazi"]["uses"]
    )


def summarize(
    records: list[dict[str, Any]],
    *,
    latest_stack: str | None,
    latest_ulwazi: str | None,
    today: dt.date,
) -> dict[str, Any]:
    """Compute the numbers shown at the top of the dashboard."""
    tracked = [r for r in records if in_scope(r)]
    stack = [r for r in tracked if r["sphinx_stack"]["detected"]]
    ulwazi = [r for r in tracked if r["ulwazi"]["uses"]]
    standalone = [r for r in ulwazi if not r["sphinx_stack"]["detected"]]
    elsewhere = [r for r in records if not in_scope(r) and r["ulwazi"]["uses"]]
    reasons = Counter(r["scope"]["reason"] for r in records if r["scope"]["reason"])
    stack_versions = Counter(r["sphinx_stack"]["version"] for r in stack)
    ulwazi_versions = Counter(r["ulwazi"]["version"] or "unknown" for r in ulwazi)
    repos = {r["repo"]["url"] for r in tracked if r["repo"]["url"]}
    return {
        "date": today.isoformat(),
        "total": len(records),
        "in_scope": len(tracked),
        "sphinx_stack": len(stack),
        "latest": sum(1 for r in stack if r["sphinx_stack"]["is_latest"]),
        "ulwazi": len(ulwazi),
        "ulwazi_percent": round(100 * len(ulwazi) / len(tracked), 1)
        if tracked
        else 0.0,
        "ulwazi_without_stack": len(standalone),
        "ulwazi_elsewhere": len(elsewhere),
        "pending_deploy": sum(1 for r in tracked if r["ulwazi"]["state"] == "pending"),
        "corrected": sum(1 for r in stack if r["sphinx_stack"]["corrected"]),
        "proxied": sum(1 for r in tracked if r.get("access") == "proxied"),
        "folded": sum(len(r.get("formerly") or []) for r in records),
        "out_of_scope": len(records) - len(tracked),
        "out_of_scope_reasons": dict(sorted(reasons.items())),
        "unique_repositories": len(repos),
        "errors": reasons.get("error", 0),
        "latest_sphinx_stack": latest_stack,
        "latest_ulwazi": latest_ulwazi,
        "sphinx_stack_versions": _sorted_counts(stack_versions),  # pyright: ignore[reportArgumentType]
        "ulwazi_versions": _sorted_counts(ulwazi_versions),
    }


def read_history(path: Path) -> list[dict[str, Any]]:
    """Read ``history.jsonl`` (missing file means no history yet)."""
    if not path.is_file():
        return []
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    return sorted(rows, key=lambda row: row["date"])


def update_history(path: Path, summary: dict[str, Any]) -> list[dict[str, Any]]:
    """Add today's row (replacing an earlier row of the same day) and save."""
    rows = [row for row in read_history(path) if row["date"] != summary["date"]]
    rows.append({"date": summary["date"], **{k: summary[k] for k in HISTORY_FIELDS}})
    rows.sort(key=lambda row: row["date"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return rows


def deltas(
    summary: dict[str, Any], history: list[dict[str, Any]], *, today: dt.date
) -> dict[str, int | None]:
    """Change of each headline number versus about a week ago (``None`` if unknown)."""
    cutoff = (today - dt.timedelta(days=DELTA_DAYS)).isoformat()
    earlier = [row for row in history if row["date"] <= cutoff]
    if not earlier:
        return dict.fromkeys(HISTORY_FIELDS)
    base = earlier[-1]
    return {key: summary[key] - base[key] for key in HISTORY_FIELDS}


# --- Sample data -------------------------------------------------------------

SAMPLE_DIR = Path(__file__).parent / "sample"

# Sphinx Stack versions shown as they are in the sample; the others by series.
SAMPLE_STACK_VERSIONS = ("< 1.0", "2.0", "3.0")


def _group(project: dict[str, Any]) -> tuple[Any, ...]:
    reason = project["scope"]["reason"]
    version = project["sphinx_stack"]["version"]
    if version and version not in SAMPLE_STACK_VERSIONS:
        version = version.split(".")[0] + ".x"
    return (
        reason,
        None if reason else version,
        project["ulwazi"]["state"],
        project["sphinx_stack"]["corrected"],
        bool(project.get("formerly")),
    )


def select(projects: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pick one public project of every kind the page shows."""
    groups: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for project in sorted(projects, key=lambda p: p["slug"]):
        if project.get("access") == "public":
            groups.setdefault(_group(project), []).append(project)
    chosen = [members[0] for members in groups.values()]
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
