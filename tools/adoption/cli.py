"""Command-line interface: ``python -m tools.adoption <command>``."""

from __future__ import annotations

import argparse
import logging
import os
from collections.abc import Sequence
from pathlib import Path

from tools.adoption import pipeline
from tools.adoption.config import (
    Config,
    ConfigError,
    DataError,
    RtdProject,
    load_config,
)
from tools.adoption.detect import (
    PRIVATE_CANDIDATES_FILE,
    RTD_PROJECTS_FILE,
    RtdClient,
    RtdError,
    detect_from_api,
    detect_from_file,
    write_private_candidates,
    write_rtd_projects,
)
from tools.adoption.net import FetchError, GitHubError, find_token
from tools.adoption.render import RenderError, render_site
from tools.adoption.stats import refresh

HERE = Path(__file__).parent
LOG = logging.getLogger("adoption")
EXIT_FAILURE = 1
EXIT_REFUSED = 2


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser."""
    parser = argparse.ArgumentParser(
        prog="python -m tools.adoption",
        description="Track Ulwazi and Sphinx Stack adoption in Read the Docs projects.",
    )
    parser.add_argument("--config", type=Path, default=None, help="path to config.toml")
    parser.add_argument("--data-dir", type=Path, default=HERE / "data")
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--build-dir", type=Path, default=HERE / "_build")
    parser.add_argument(
        "--private-dir",
        type=Path,
        default=HERE / ".private",
        help="local-only folder for private projects that may be public through "
        "the RTD-proxy (never put it inside --data-dir or --cache-dir)",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    commands = parser.add_subparsers(dest="command", required=True)

    detect = commands.add_parser("detect", help="layer 1: list public RTD projects")
    detect.add_argument(
        "--file", type=Path, help="import projects from a CSV/JSON export"
    )
    detect.add_argument(
        "--assume-public",
        action="store_true",
        help="treat rows without privacy_level as public (file import)",
    )
    detect.add_argument("--no-builds", action="store_true", help="skip RTD build dates")
    detect.add_argument("--limit", type=int, help="stop after this many projects")

    process = commands.add_parser("process", help="layer 2: detect versions")
    process.add_argument("--only", nargs="+", metavar="SLUG", help="process only these")
    process.add_argument("--no-live", action="store_true", help="skip live-site checks")
    process.add_argument(
        "--no-builds",
        action="store_true",
        help="skip build dates for RTD-proxy projects",
    )
    process.add_argument(
        "--limit", type=int, help="process only the first N projects (partial run)"
    )

    render = commands.add_parser("render", help="layer 3: build the dashboard")
    render.add_argument("--input", type=Path, help="adoption.json to render")

    sample = commands.add_parser(
        "sample", help="write a public subset of --data-dir to OUTPUT"
    )
    sample.add_argument("output", type=Path)
    return parser


def _detect(args: argparse.Namespace, config: Config) -> None:
    output = args.data_dir / RTD_PROJECTS_FILE
    if args.file:
        projects = detect_from_file(
            args.file,
            base_url=config.rtd_base_url,
            assume_public=args.assume_public,
            limit=args.limit,
        )
        source = "file"
    else:
        token = os.environ.get("RTD_TOKEN")
        if not token:
            raise RtdError(
                "Set RTD_TOKEN to a Read the Docs API token, or use --file with an export"
            )
        client = RtdClient(config.rtd_base_url, token)
        candidates: list[RtdProject] = []
        projects = detect_from_api(
            client,
            config.rtd_organization,
            include_builds=not args.no_builds,
            assume_public=args.assume_public,
            limit=args.limit,
            private_candidates=candidates if config.include_proxied else None,
        )
        source = "api"
        if config.include_proxied:
            _check_private_dir(args)
            write_private_candidates(
                args.private_dir / PRIVATE_CANDIDATES_FILE, candidates
            )
            LOG.info(
                "Kept %d private projects to check on the RTD-proxy", len(candidates)
            )
    if not projects:
        raise DataError("No public projects were found")
    write_rtd_projects(output, projects, source=source)
    LOG.info("Wrote %s (%d projects)", output, len(projects))


def _check_private_dir(args: argparse.Namespace) -> None:
    """Refuse a private folder inside the published data or the shared cache."""
    private = args.private_dir.resolve()
    for name, folder in (
        ("--data-dir", args.data_dir),
        ("--cache-dir", args.cache_dir),
    ):
        if private.is_relative_to(folder.resolve()):
            raise DataError(f"--private-dir must not be inside {name} ({folder})")


def _process(args: argparse.Namespace, config: Config) -> None:
    token = os.environ.get("RTD_TOKEN")
    rtd = (
        RtdClient(config.rtd_base_url, token) if token and not args.no_builds else None
    )
    _check_private_dir(args)
    pipeline.run(
        config=config,
        data_dir=args.data_dir,
        cache_dir=args.cache_dir,
        github_token=find_token(),
        only=args.only,
        limit=args.limit,
        live=not args.no_live,
        private_file=args.private_dir / PRIVATE_CANDIDATES_FILE,
        rtd=rtd,
    )


def _render(args: argparse.Namespace) -> None:
    render_site(
        args.input or args.data_dir / pipeline.ADOPTION_FILE,
        args.data_dir / "history.jsonl",
        args.build_dir,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the tool and return the process exit code."""
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )
    try:
        if args.command == "detect":
            _detect(args, load_config(args.config))
        elif args.command == "process":
            _process(args, load_config(args.config))
        elif args.command == "render":
            _render(args)
        else:
            count = refresh(args.data_dir, args.output)
            LOG.info("Wrote %d projects to %s", count, args.output)
    except pipeline.PublishRefusedError as error:
        LOG.error("%s", error)  # noqa: TRY400 - a message, not a traceback
        return EXIT_REFUSED
    except (
        ConfigError,
        DataError,
        RtdError,
        GitHubError,
        FetchError,
        RenderError,
    ) as error:
        LOG.error("%s", error)  # noqa: TRY400 - a message, not a traceback
        return EXIT_FAILURE
    return 0
