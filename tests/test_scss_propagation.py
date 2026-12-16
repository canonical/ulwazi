import re
import subprocess
import sys
from pathlib import Path

import pytest
import tinycss2
from bs4 import BeautifulSoup
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

INDEX_PATH = "docs/_build/index.html"
EXPECTED_COLOR = ("rgb(128, 0, 128)", "purple")

TYPOGRAPHY_PATH = "docs/_build/content/typography-verification/index.html"

# Sidebar nav geometry: the active-item indicator bar is 3px wide at the very
# left edge of the link, and the gap between the bar and the first letter must
# be exactly 16px, so the link text inset is 3px + 16px = 19px.
NAV_INDICATOR_WIDTH = "3px"
NAV_TEXT_INSET = "19px"
PAGE_LOAD_ATTEMPTS = 3
PAGE_LOAD_TIMEOUT_MS = 15000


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


def test_web_font_faces_self_hosted():
    """The shipped stylesheet serves the variable fonts locally, first.

    Vanilla's own faces point at assets.ubuntu.com, whose unquoted
    comma-bearing Content-Disposition filename makes current Chrome
    reject the two-axis Ubuntu files outright
    (ERR_RESPONSE_HEADERS_MULTIPLE_CONTENT_DISPOSITION). Ulwazi
    therefore emits self-hosted faces first in each src list, with the
    CDN address only as fallback. This static gate stays green in
    engines that tolerate the broken header, so it asserts the src
    order directly instead of relying on a browser to fail.
    """
    css_path = Path("ulwazi/theme/ulwazi/static/css/vanilla-main.css")
    fonts_dir = Path("ulwazi/theme/ulwazi/static/fonts")
    rules = tinycss2.parse_stylesheet(
        css_path.read_text(encoding="utf-8-sig"),
        skip_comments=True,
        skip_whitespace=True,
    )
    faces = []
    for rule in rules:
        if rule.type != "at-rule" or rule.lower_at_keyword != "font-face":
            continue
        declarations = {
            declaration.lower_name: tinycss2.serialize(declaration.value).strip()
            for declaration in tinycss2.parse_declaration_list(
                rule.content, skip_comments=True, skip_whitespace=True
            )
            if declaration.type == "declaration"
        }
        faces.append(declarations)

    expected = {
        ("Ulwazi Ubuntu Variable", "normal"): "ubuntu-variable-latin-v0.896a.woff2",
        ("Ulwazi Ubuntu Variable", "italic"): (
            "ubuntu-variable-italic-latin-v0.896a.woff2"
        ),
        ("Ulwazi Ubuntu Mono Variable", "normal"): (
            "ubuntu-mono-variable-latin-v0.869.woff2"
        ),
    }
    for (family, style), filename in expected.items():
        matching = [
            face
            for face in faces
            if face.get("font-family", "").strip("'\" ") == family
            and face.get("font-style") == style
        ]
        assert matching, f"no @font-face for {family} ({style}): {faces}"
        first_src = re.search(r"url\((.*?)\)", matching[0]["src"], re.DOTALL)
        assert first_src is not None, matching[0]["src"]
        assert first_src.group(1).strip("'\" ") == f"../fonts/{filename}", matching[0][
            "src"
        ]
        font_path = fonts_dir / filename
        data = font_path.read_bytes()
        assert data[:4] == b"wOF2", font_path
        assert 0 < len(data) < 200_000, (font_path, len(data))

    for face in faces:
        first_src = re.search(r"url\((.*?)\)", face["src"], re.DOTALL)
        assert first_src is not None
        assert (
            not first_src.group(1).strip("'\" ").startswith(("http://", "https://"))
        ), face["src"]


@pytest.mark.slow
@pytest.mark.coverage_style
def test_web_fonts_load_locally():
    """Body and code text load the self-hosted variable fonts.

    Opens the built site (a real page, so relative font URLs resolve
    against the stylesheet location — injecting the CSS into a blank
    page would resolve them against the wrong base) and loads the
    three faces explicitly. CDN font requests are aborted first: that
    simulates current Chrome rejecting the CDN faces' malformed
    Content-Disposition header, and keeps the assertion meaningful in
    engines tolerant enough to load the CDN copies. Later
    stylesheets on the same page (the cookie banner) define CDN faces
    under the Vanilla family names, which is why the self-hosted
    faces use distinct Ulwazi family names leading the stacks.
    """
    index_path = Path(INDEX_PATH).resolve()
    assert index_path.exists(), f"index.html not found at {index_path}"

    expected_faces = [
        (
            '400 16px "Ulwazi Ubuntu Variable"',
            "Ulwazi Ubuntu Variable",
            "normal",
            "ubuntu-variable-latin-v0.896a.woff2",
        ),
        (
            'italic 400 16px "Ulwazi Ubuntu Variable"',
            "Ulwazi Ubuntu Variable",
            "italic",
            "ubuntu-variable-italic-latin-v0.896a.woff2",
        ),
        (
            '400 16px "Ulwazi Ubuntu Mono Variable"',
            "Ulwazi Ubuntu Mono Variable",
            "normal",
            "ubuntu-mono-variable-latin-v0.869.woff2",
        ),
    ]

    font_requests = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            context = browser.new_context()
            context.route(
                "https://assets.ubuntu.com/**/*.woff2",
                lambda route: route.abort(),
            )
            page = None
            for _attempt in range(PAGE_LOAD_ATTEMPTS):
                candidate = context.new_page()
                candidate.on(
                    "request",
                    lambda request: (
                        font_requests.append(request.url)
                        if request.url.endswith(".woff2")
                        else None
                    ),
                )
                try:
                    candidate.goto(
                        index_path.as_uri(),
                        wait_until="load",
                        timeout=PAGE_LOAD_TIMEOUT_MS,
                    )
                except PlaywrightTimeoutError:
                    candidate.close()
                    continue
                page = candidate
                break
            assert page is not None, "index page load timed out on all attempts"
            try:
                for spec, _family, _style, _filename in expected_faces:
                    loaded = page.evaluate(
                        "async spec => (await document.fonts.load(spec)).length",
                        spec,
                    )
                    assert loaded > 0, spec
                page.evaluate("document.fonts.ready")

                faces = page.evaluate(
                    """() => Array.from(document.fonts, font => ({
                        family: font.family, style: font.style, status: font.status
                    }))"""
                )
                for _spec, family, style, _filename in expected_faces:
                    assert any(
                        face["family"].strip('"') == family
                        and face["style"] == style
                        and face["status"] == "loaded"
                        for face in faces
                    ), f"{family} ({style}) not loaded: {faces}"

                for _spec, _family, _style, filename in expected_faces:
                    assert any(
                        f"/_static/fonts/{filename}" in url for url in font_requests
                    ), font_requests

                stacks = page.evaluate(
                    """() => {
                        const probes = {};
                        for (const [tag, key] of [['p', 'p'], ['input', 'input'],
                                                  ['pre', 'pre']]) {
                            const el = document.createElement(tag);
                            document.body.appendChild(el);
                            probes[key] = getComputedStyle(el).fontFamily;
                        }
                        return probes;
                    }"""
                )
                for key, family in (
                    ("p", "Ulwazi Ubuntu Variable"),
                    ("input", "Ulwazi Ubuntu Variable"),
                    ("pre", "Ulwazi Ubuntu Mono Variable"),
                ):
                    assert stacks[key].split(",")[0].strip('" ') == family, stacks[key]
            finally:
                page.close()
        finally:
            browser.close()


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
