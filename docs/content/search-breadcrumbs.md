---
orphan: true
myst:
  html_meta:
    description: "A sample page outside every toctree, showing a search result breadcrumb with an unlinked folder."
---

% Keep this page out of every toctree. Listed in one, its search result would
% show toctree parents instead of the unlinked "Content" folder below, and
% tests/test_features.py::test_features_slow would fail.

# Search breadcrumbs outside the navigation

This page is in no toctree, so it doesn't appear in the side navigation. Search
result breadcrumbs for such a page are built from its folders instead.

## Try it

Search these docs for **breadcrumbless**. The result for this page shows the
breadcrumb **Home › Content ›**:

- **Home** links to the home page.
- **Content** is plain text. The page is in the `content/` folder, which has no
  `index` page, so there is no page to link to.

A folder that has an `index` page is a link to that page, labelled with the
page's title.

## Pages in the navigation

A page listed in a toctree gets its toctree parents instead, including pages
under any caption of the root toctree. For example, search for
**Significantly**: the result for {doc}`test-code-headings` shows
**Home › This is a test ›**.
