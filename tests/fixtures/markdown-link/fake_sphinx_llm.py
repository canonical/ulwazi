"""Stand-in for sphinx-llm 1.1's sphinx_llm.txt, limited to what Ulwazi uses.

Like the real extension with the dirhtml builder, it advertises each
document's Markdown page as ``index.html.md`` next to its ``index.html``,
then writes those pages and ``llms.txt`` when the build finishes. Set
``fake_llm_fail = True`` to mimic a failed Markdown build, which writes
nothing.
"""

from pathlib import Path
from typing import Any

from sphinx.application import Sphinx

VERSION = "1.1.0"


def _add_link(
    app: Sphinx, pagename: str, _template: str, context: dict[str, Any], _doctree
) -> None:
    if pagename in app.env.found_docs:
        context["metatags"] = context.get("metatags", "") + (
            '\n<link rel="alternate" type="text/markdown" href="index.html.md">'
        )


def _write_markdown(app: Sphinx, exception: Exception | None) -> None:
    if exception or app.config.fake_llm_fail or not app.config.llms_txt_enabled:
        return
    outdir = Path(app.outdir)
    for docname in app.env.found_docs:
        folder = outdir if docname == "index" else outdir / docname
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "index.html.md").write_text(f"# {docname}\n", encoding="utf-8")
    (outdir / "llms.txt").write_text("# llms.txt\n", encoding="utf-8")


def setup(app: Sphinx, version: str = VERSION) -> dict[str, Any]:
    app.add_config_value("llms_txt_enabled", default=True, rebuild="")
    app.add_config_value("fake_llm_fail", default=False, rebuild="")
    app.connect("html-page-context", _add_link)
    app.connect("build-finished", _write_markdown, priority=101)
    return {"version": version, "parallel_read_safe": True}
