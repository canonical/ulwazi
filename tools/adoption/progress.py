"""A one-line progress bar for the slow phases of a run.

On a terminal the bar is redrawn in place and stays on screen, with the time
the phase took, when the phase ends::

    Inspecting repositories [##########..........]  50% (36/72)
    Inspecting repositories [####################] 100% (72/72)  41s

Elsewhere (CI logs, pipes) a bar would only make noise, so the same phase logs
one line at every 25% and one when it ends.

Log messages are printed above the bar, never through it: use
:func:`configure_logging` instead of ``logging.basicConfig``.
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import time
from collections.abc import Callable
from types import TracebackType
from typing import Self, TextIO

LOG = logging.getLogger("adoption")

BAR_WIDTH = 20
MIN_BAR_WIDTH = 8
FALLBACK_COLUMNS = 80
REDRAW_SECONDS = 0.1
LOG_STEP_PERCENT = 25
FULL = 100
SECONDS_PER_MINUTE = 60
ERASE_LINE = "\033[K"

_LOCK = threading.RLock()


class _State:
    """The bar currently on screen, if any (only one phase runs at a time)."""

    active: Progress | None = None


def format_duration(seconds: float) -> str:
    """Return ``41s`` or ``2m 05s``."""
    whole = round(seconds)
    if whole < SECONDS_PER_MINUTE:
        return f"{whole}s"
    minutes, rest = divmod(whole, SECONDS_PER_MINUTE)
    return f"{minutes}m {rest:02d}s"


def _is_interactive(stream: TextIO) -> bool:
    return stream.isatty() and os.environ.get("TERM") != "dumb"


class Progress:
    """Track one phase of ``total`` items. Safe to advance from several threads.

    Use it as a context manager. Leaving it normally ends the phase (the bar
    shows 100%); leaving it through an exception only removes the bar.
    """

    def __init__(
        self,
        label: str,
        total: int,
        *,
        stream: TextIO | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.label = label
        self.total = max(total, 0)
        self.done = 0
        self._stream = stream if stream is not None else sys.stderr
        self._clock = clock
        self._started = clock()
        self._interactive = _is_interactive(self._stream)
        self._last_draw = float("-inf")
        self._next_log = LOG_STEP_PERCENT
        self._visible = False
        self._closed = False

    # -- tracking ----------------------------------------------------------

    def advance(self, count: int = 1) -> None:
        """Record ``count`` more finished items."""
        with _LOCK:
            self.update(self.done + count)

    def update(self, done: int) -> None:
        """Record that ``done`` items are finished."""
        with _LOCK:
            if self._closed:
                return
            self.done = min(max(done, 0), self.total)
            if self._interactive:
                now = self._clock()
                if now - self._last_draw >= REDRAW_SECONDS or self.done >= self.total:
                    self._last_draw = now
                    self._draw()
            else:
                self._log_steps()

    # -- output ------------------------------------------------------------

    def line(self) -> str:
        """Return the text of the bar for the current state."""
        percent = FULL if not self.total else FULL * self.done // self.total
        counts = f" {percent:3d}% ({self.done}/{self.total})"
        columns = shutil.get_terminal_size((FALLBACK_COLUMNS, 24)).columns
        # Room left for the bar once the label, brackets and spaces are placed.
        width = min(BAR_WIDTH, columns - len(self.label) - len(counts) - 4)
        if width < MIN_BAR_WIDTH:
            return f"{self.label}{counts}"
        filled = width if not self.total else round(width * self.done / self.total)
        return f"{self.label} [{'#' * filled}{'.' * (width - filled)}]{counts}"

    def _draw(self) -> None:
        self._stream.write(f"\r{self.line()}{ERASE_LINE}")
        self._stream.flush()
        self._visible = True

    def clear(self) -> None:
        """Remove the bar from the screen (to print a message in its place)."""
        with _LOCK:
            if self._visible:
                self._stream.write(f"\r{ERASE_LINE}")
                self._stream.flush()
                self._visible = False

    def redraw(self) -> None:
        """Draw the bar again after a message was printed."""
        with _LOCK:
            if self._interactive and not self._closed:
                self._draw()

    def _log_steps(self) -> None:
        percent = FULL if not self.total else FULL * self.done // self.total
        while self._next_log < FULL and percent >= self._next_log:
            LOG.info(
                "%s: %d%% (%d/%d)",
                self.label,
                self._next_log,
                self.done,
                self.total,
            )
            self._next_log += LOG_STEP_PERCENT

    # -- lifecycle ---------------------------------------------------------

    def __enter__(self) -> Self:
        with _LOCK:
            _State.active = self
            self._started = self._clock()
            if self._interactive:
                self._draw()
            else:
                LOG.info("%s: %d items", self.label, self.total)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        with _LOCK:
            if self._closed:
                return
            if exc_type is None:
                self.done = self.total
            self.clear()
            self._closed = True
            _State.active = None
            if exc_type is not None:
                return
            took = format_duration(self._clock() - self._started)
            if self._interactive:
                self._stream.write(f"{self.line()}  {took}\n")
                self._stream.flush()
            else:
                LOG.info("%s: done in %s", self.label, took)


class _Handler(logging.StreamHandler):  # type: ignore[type-arg]
    """Print log records above the progress bar instead of through it."""

    def emit(self, record: logging.LogRecord) -> None:
        with _LOCK:
            active = _State.active
            if active is not None:
                active.clear()
            super().emit(record)
            if active is not None:
                active.redraw()


def configure_logging(*, verbose: bool) -> None:
    """Send log records to stderr in a way that cooperates with the bar."""
    handler = _Handler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO, handlers=[handler]
    )
