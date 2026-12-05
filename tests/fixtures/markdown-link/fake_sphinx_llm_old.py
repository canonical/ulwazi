"""Stand-in for a sphinx-llm release older than 1.1."""

from typing import Any

import fake_sphinx_llm
from sphinx.application import Sphinx


def setup(app: Sphinx) -> dict[str, Any]:
    return fake_sphinx_llm.setup(app, version="1.0.0")
