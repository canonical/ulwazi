import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import pytest
import requests
import tinycss2
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

INDEX_PATH = "docs/_build/index.html"
EXPECTED_COLOR = ("rgb(128, 0, 128)", "purple")

TYPOGRAPHY_PATH = "docs/_build/content/typography-verification/index.html"
VANILLA_CSS_PATH = Path("ulwazi/theme/ulwazi/static/css/vanilla-main.css")
FONT_CDN = "https://assets.ubuntu.com/v1/"
# (element on the typography page, font-family, font-style, PostScript name of
# the font file that should draw it)
WEB_FONT_CHECKS = [
    ("article p", "Ulwazi Ubuntu Variable", "normal", "Ubuntu-Regular"),
    ("article p > em", "Ulwazi Ubuntu Variable", "italic", "Ubuntu-Italic"),
    ("article pre", "Ulwazi Ubuntu Mono Variable", "normal", "UbuntuMono-Regular"),
]

# Sidebar nav geometry: the active-item indicator bar is 3px wide at the very
# left edge of the link, and the gap between the bar and the first letter must
# be exactly 16px, so the link text inset is 3px + 16px = 19px.
NAV_INDICATOR_WIDTH = "3px"
NAV_TEXT_INSET = "19px"
PAGE_LOAD_ATTEMPTS = 3
PAGE_LOAD_TIMEOUT_MS = 15000
# Paragraph spacing is padding plus margin, so measure from the text (padding)
# edge of each block's first paragraph to the text edge of the last paragraph
# in the block before it.
TEXT_GAP_ABOVE = """blocks => blocks.map(el => {
    const pad = (p, side) => parseFloat(getComputedStyle(p)[side]);
    const paras = block => block.matches("p") ? [block] : [...block.querySelectorAll("p")];
    const first = paras(el)[0];
    const last = paras(el.previousElementSibling).at(-1);
    return first.getBoundingClientRect().top + pad(first, "paddingTop")
        - last.getBoundingClientRect().bottom + pad(last, "paddingBottom");
})"""


def _open_page(browser, path):
    """Retry a full page load with a fresh page after a transient timeout."""
    for attempt in range(PAGE_LOAD_ATTEMPTS):
        page = browser.new_page()
        try:
            page.goto(path.as_uri(), wait_until="load", timeout=PAGE_LOAD_TIMEOUT_MS)
        except PlaywrightTimeoutError:
            page.close()
            if attempt == PAGE_LOAD_ATTEMPTS - 1:
                raise
        else:
            return page
    raise AssertionError("No page load was attempted")


def test_scss_styles_propagation():
    assert Path(INDEX_PATH).exists(), f"index.html not found in {INDEX_PATH}"

    with Path(INDEX_PATH).open(encoding="utf-8") as f:
        soup = BeautifulSoup(f, "lxml")

    target = soup.find("p", class_="heading-test-scss")
    assert target is not None, "Expected <p class='heading-test-scss'> not found"
    assert "This is a test about SCSS propagation." in target.text, (
        "Expected text not found inside <p class='heading-test-scss'>"
    )


def _font_faces():
    """Return the descriptors of each shipped @font-face, plus its only ``url()``."""
    css = VANILLA_CSS_PATH.read_text(encoding="utf-8-sig")
    faces = []
    for rule in tinycss2.parse_stylesheet(
        css, skip_comments=True, skip_whitespace=True
    ):
        if rule.type != "at-rule" or rule.lower_at_keyword != "font-face":
            continue
        face = {
            declaration.lower_name: tinycss2.serialize(declaration.value).strip()
            for declaration in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True
            )
            if declaration.type == "declaration"
        }
        urls = re.findall(r"url\(\s*['\"]?([^'\")]+)", face.get("src", ""))
        assert len(urls) == 1, f"expected one url() per @font-face: {face}"
        face["url"] = urls[0]
        faces.append(face)
    return faces


def test_web_font_faces():
    """The shipped stylesheet loads the Ubuntu fonts from comma-free CDN URLs.

    assets.ubuntu.com puts the file name unquoted in Content-Disposition, so
    current Chrome rejects any font whose file name contains a comma
    (canonical/assets.ubuntu.com#329).
    """
    faces = _font_faces()
    for face in faces:
        url = face["url"]
        assert url.startswith(FONT_CDN), face
        assert "," not in unquote(url), f"comma in font file name: {url}"

    main_faces = {
        (face["font-family"].strip("\"'"), face["font-style"])
        for face in faces
        if "unicode-range" not in face
    }
    assert main_faces == {(family, style) for _, family, style, _ in WEB_FONT_CHECKS}


@pytest.mark.slow
@pytest.mark.coverage_style
def test_web_fonts_applied():
    """Body, italic and code text render with the downloaded Ubuntu fonts.

    Asks Chromium (through the DevTools protocol) which font it drew each
    element with: an installed copy of Ubuntu does not count, only the web
    font. Skips if assets.ubuntu.com is unreachable.
    """
    path = Path(TYPOGRAPHY_PATH).resolve()
    assert path.exists(), f"page not found: {path}"
    try:
        requests.head(FONT_CDN, timeout=10)
    except requests.RequestException as error:
        pytest.skip(f"assets.ubuntu.com is unreachable: {error}")

    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page()
            responses = {}
            page.on("response", lambda r: responses.setdefault(r.url, r))
            page.goto(path.as_uri(), wait_until="load", timeout=PAGE_LOAD_TIMEOUT_MS)
            page.evaluate("document.fonts.ready")

            cdp = page.context.new_cdp_session(page)
            cdp.send("DOM.enable")
            cdp.send("CSS.enable")
            root = cdp.send("DOM.getDocument")["root"]["nodeId"]
            for selector, family, _, postscript_name in WEB_FONT_CHECKS:
                stack = page.eval_on_selector(
                    selector, "el => getComputedStyle(el).fontFamily"
                )
                assert stack.startswith(f'"{family}"'), (selector, stack)
                node = cdp.send(
                    "DOM.querySelector", {"nodeId": root, "selector": selector}
                )["nodeId"]
                fonts = cdp.send("CSS.getPlatformFontsForNode", {"nodeId": node})
                used = max(fonts["fonts"], key=lambda font: font["glyphCount"])
                assert used["isCustomFont"], f"{selector}: not a web font: {used}"
                assert used["postScriptName"] == postscript_name, (selector, used)

            # Bundled Chromium still accepts a comma in Content-Disposition;
            # current Chrome does not, so check the header itself.
            for face in _font_faces():
                if "unicode-range" in face:
                    continue
                url = face["url"]
                assert url in responses, f"not downloaded: {url}"
                assert responses[url].status == 200, (url, responses[url].status)
                disposition = responses[url].headers.get("content-disposition", "")
                assert "," not in disposition, (url, disposition)
        finally:
            browser.close()


def _check_list_spacing(sample, source):
    """Multi-paragraph lists are spaced like body text; compact lists stay compact."""
    # Paragraphs (also in notes and quotes), items, and a list or quote after
    # an item's text are as far apart as body paragraphs. A note keeps its own
    # spacing, so skip the item after one.
    fixtures = "section#paragraphs-in-list-items"
    after_note = ":has(> [class^=p-notification]:last-child)"
    body, paras, items, nested = (
        sample.eval_on_selector_all(selector, TEXT_GAP_ABOVE)
        for selector in (
            "article section > p + p",
            f"{fixtures} li p + p",
            f"{fixtures} li:not({after_note}) + li",
            f"{fixtures} li > p + :is(ul, ol, blockquote)",
        )
    )
    assert body, f"{source}: missing body paragraph reference"
    assert [len(paras), len(items), len(nested)] == [7, 3, 2], (
        f"{source}: missing list paragraph fixtures"
    )
    assert min(body) > 0, f"{source}: body paragraphs overlap: {body}"
    in_lists = {"paragraphs": paras, "items": items, "nested": nested}
    assert all(abs(gap - body[0]) < 1 for gap in body + paras + items + nested), (
        f"{source}: {in_lists} not spaced like body paragraphs {body}"
    )
    compact = sample.eval_on_selector_all(
        "section#lists > ol li + li",
        "items => items.map(li => getComputedStyle(li).marginTop)",
    )
    assert compact, f"{source}: missing compact list fixture"
    assert set(compact) == {"0px"}, f"{source}: compact list items spaced: {compact}"


@pytest.mark.slow
@pytest.mark.coverage_style
def test_rendered_color():
    index_path = Path("docs/_build/index.html").resolve()
    assert Path(index_path).exists(), f"index.html not found in {index_path}"
    subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=True,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        assert browser, "Failed to launch Chromium browser"
        page = _open_page(browser, index_path)
        assert page, "Failed to create a new browser page"
        assert page.content(), "Page failed to load content"

        # Check if element exists
        assert page.query_selector("p.heading-test-scss"), (
            "Element <p class='heading-test-scss'> not found"
        )

        color = page.eval_on_selector(
            "p.heading-test-scss", "el => window.getComputedStyle(el).color"
        )
        assert color is not None, "Failed to retrieve computed color from element"

        print(f"[DEBUG] Computed color: {color}")
        assert color in EXPECTED_COLOR, (
            f"Color is not correct (check SCSS properties propagation): {color}"
        )

        # List styles remove the code block's bottom margin; the following
        # notification still needs the standard 1.5rem (24px) vertical gap.
        for source in ("test6_admonitions", "test7_admonitionsMD"):
            sample = _open_page(
                browser,
                Path(f"docs/_build/content/{source}/index.html").resolve(),
            )
            try:
                selector = (
                    "article li.p-list__item > .highlight-yaml "
                    "+ .p-notification--positive"
                )
                notice = sample.locator(selector)
                assert notice.count() == 1, f"{source}: missing list-item tip fixture"
                gap = notice.evaluate(
                    "el => el.getBoundingClientRect().top - "
                    "el.previousElementSibling.getBoundingClientRect().bottom"
                )
                assert gap == 24, f"{source}: code-to-tip gap is {gap}px, not 24px"
            finally:
                sample.close()

        # Rows end at the cell padding; paragraph spacing is padding, so skip it.
        for source in ("rst-cheat-sheet", "myst-cheat-sheet"):
            sample = _open_page(
                browser,
                Path(f"docs/_build/content/{source}/index.html").resolve(),
            )
            try:
                gaps = sample.eval_on_selector_all(
                    "section:is(#list-tables, #block-content-in-cells) tbody tr",
                    """rows => rows.map(row => Math.min(...[...row.cells].map(td => {
                        const last = td.lastElementChild;
                        const pad = el => parseFloat(getComputedStyle(el).paddingBottom);
                        return td.getBoundingClientRect().bottom - pad(td)
                            - last.getBoundingClientRect().bottom
                            + (last.tagName === "P" ? pad(last) : 0);
                    })))""",
                )
                assert len(gaps) == 9, f"{source}: missing table spacing fixtures"
                assert all(abs(gap) < 1 for gap in gaps), (
                    f"{source}: space below the last block in table rows: {gaps}"
                )
                padding = sample.eval_on_selector(
                    "#list-tables td > p:first-child:not(:last-child)",
                    "el => getComputedStyle(el).paddingBottom",
                )
                assert padding != "0px", f"{source}: no space between cell paragraphs"

                # Whatever the last block, a quote ends the same distance
                # below its last line of text.
                below = sample.eval_on_selector_all(
                    "section#blockquotes blockquote",
                    """quotes => quotes.map(q => {
                        const range = document.createRange();
                        range.selectNodeContents(q);
                        const lines = [...range.getClientRects()]
                            .filter(rect => rect.height > 0);
                        return q.getBoundingClientRect().bottom
                            - Math.max(...lines.map(rect => rect.bottom));
                    })""",
                )
                assert len(below) == 4, f"{source}: missing blockquote fixtures"
                assert max(below) - min(below) < 1, (
                    f"{source}: uneven space below blockquote text: {below}"
                )
                assert max(below) < 12, f"{source}: extra space below quotes: {below}"
                padding = sample.eval_on_selector(
                    "section#blockquotes blockquote p:first-child:not(:last-child)",
                    "el => getComputedStyle(el).paddingBottom",
                )
                assert padding != "0px", f"{source}: no space between quote paragraphs"
                _check_list_spacing(sample, source)
            finally:
                sample.close()

        browser.close()


@pytest.mark.slow
def test_sidebar_active_item_indicator_gap():
    """The active sidebar nav item must have a 16px gap between its 3px
    indicator bar (at the link's left edge) and the link text."""
    index_path = Path(INDEX_PATH).resolve()
    assert Path(index_path).exists(), f"index.html not found in {index_path}"
    subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=True,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        assert browser, "Failed to launch Chromium browser"
        page = _open_page(browser, index_path)
        assert page, "Failed to create a new browser page"
        assert page.content(), "Page failed to load content"

        active_selector = "a.p-side-navigation__link.is-active"
        assert page.query_selector(active_selector), (
            f"Expected element '{active_selector}' not found"
        )

        padding_left = page.eval_on_selector(
            active_selector, "el => window.getComputedStyle(el).paddingLeft"
        )
        assert padding_left == NAV_TEXT_INSET, (
            f"Active nav link padding-left is {padding_left}, expected {NAV_TEXT_INSET}"
        )

        indicator = page.eval_on_selector(
            active_selector,
            "el => {"
            "  const s = window.getComputedStyle(el, '::before');"
            "  return {left: s.left, width: s.width};"
            "}",
        )
        assert indicator["left"] == "0px", (
            f"Active indicator left is {indicator['left']}, expected 0px"
        )
        assert indicator["width"] == NAV_INDICATOR_WIDTH, (
            f"Active indicator width is {indicator['width']}, "
            f"expected {NAV_INDICATOR_WIDTH}"
        )

        # The gap between the indicator bar and the text must be exactly 16px:
        # 19px inset - 3px bar = 16px.
        gap_px = int(padding_left.rstrip("px")) - int(indicator["width"].rstrip("px"))
        assert gap_px == 16, f"Indicator-to-text gap is {gap_px}px, expected 16px"

        # Active and inactive links at the same level must stay left-aligned.
        inactive_selector = "a.p-side-navigation__link:not(.is-active)"
        assert page.query_selector(inactive_selector), (
            f"Expected element '{inactive_selector}' not found"
        )
        active_left = page.eval_on_selector(
            active_selector, "el => el.getBoundingClientRect().left"
        )
        inactive_left = page.eval_on_selector(
            inactive_selector, "el => el.getBoundingClientRect().left"
        )
        assert active_left == inactive_left, (
            f"Active link left ({active_left}) does not match inactive link "
            f"left ({inactive_left}); nav items are no longer left-aligned"
        )

        browser.close()


@pytest.mark.slow
def test_ordered_list_marker_matches_text_size():
    typography_path = Path(TYPOGRAPHY_PATH).resolve()
    assert typography_path.exists(), f"Typography page not found at {typography_path}"

    subprocess.run(
        [sys.executable, "-m", "playwright", "install", "chromium"],
        check=True,
    )
    with sync_playwright() as p:
        browser = p.chromium.launch()
        assert browser, "Failed to launch Chromium browser"
        page = _open_page(browser, typography_path)
        assert page, "Failed to create a new browser page"
        assert page.content(), "Page failed to load content"

        # Check if list element exists
        li_selector = "#lists-typography ol.p-list--ordered > li"
        assert page.query_selector(li_selector), (
            f"Expected element '{li_selector}' not found"
        )

        marker_size = page.eval_on_selector(
            li_selector, "el => window.getComputedStyle(el, '::marker').fontSize"
        )

        text_selector = f"{li_selector} > p"
        assert page.query_selector(text_selector), (
            f"Expected element '{text_selector}' not found"
        )

        text_size = page.eval_on_selector(
            text_selector, "el => window.getComputedStyle(el).fontSize"
        )

        assert marker_size == text_size, (
            f"Marker font-size ({marker_size}) does not match "
            f"list text font-size ({text_size})"
        )

        browser.close()
