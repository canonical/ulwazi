---
orphan: true
myst:
    substitutions:
      reuse_key: "This is **included** text."
      advanced_reuse_key: "This is a substitution with inline code: `code block`."
---

(myst-ref)=
# Markdown/MyST cheat sheet

This file contains the syntax for commonly used Markdown and MyST markup.
Open it in your text editor to quickly copy and paste the markup you need.

See the [MyST style guide](https://canonical-starter-pack.readthedocs-hosted.com/latest/reference/style-guide-myst/) for detailed information and conventions.

Also see the [MyST documentation](https://myst-parser.readthedocs.io/en/latest/index.html) for detailed information on MyST, and the [Canonical Documentation Style Guide](https://docs.ubuntu.com/styleguide/en) for general style conventions.

## H2 heading

### H3 heading

#### H4 heading

##### H5 heading

## Inline formatting

- {guilabel}`UI element`
- `code`
- {file}`file path`
- {command}`command`
- {kbd}`Key`
- *Italic*
- **Bold**

## Code blocks, `font test`

Start a code block:

    code:
      - example: true

```{code-block} text
# Demonstrate a code block
code:
  - example: true
```

```text
# Demonstrate a code block
code:
  - example: true
```

### Code block captions

Use the `caption` option to add a title to a code block:

````text
```{code-block} yaml
:caption: config.yaml

name: example
version: 1
```
````

Result:

```{code-block} yaml
:caption: config.yaml

name: example
version: 1
```

### Syntax highlighting

YAML:

```yaml
# Required
version: 2

# Set the version of Python and other tools you might need
build:
  os: ubuntu-22.04
  tools:
    python: "3.11"
  jobs:
    post_create_environment:
    - pip install sphinx build
    - python -m build
    - pip install dist/ulwazi-*.tar.gz
    post_checkout:
    - git fetch --unshallow || true

# Build documentation in the docs/ directory with Sphinx
sphinx:
  builder: dirhtml
  configuration: docs/conf.py
  fail_on_warning: true

# If using Sphinx, optionally build your docs in additional formats such as PDF
formats:
- pdf

# Optionally declare the Python requirements required to build your docs
python:
  install:
  - requirements: requirements.txt
```

Shell:

```shell
# Create and activate a virtual environment
python3 -m venv .venv && source .venv/bin/activate

# Install Sphinx and the RTD theme
pip install sphinx sphinx-rtd-theme

# Build HTML docs from the "docs" folder
sphinx-build -b html docs/ _build/html
```

Python:

```python
import datetime
import os
import yaml
from urllib.parse import urlsplit

copyright = "%s CC-BY-SA, %s" % (datetime.date.today().year, author)

if "READTHEDOCS_VERSION" in os.environ:
    version = os.environ["READTHEDOCS_VERSION"]
  path = urlsplit(os.environ.get("READTHEDOCS_CANONICAL_URL", "")).path
  segments = [segment for segment in path.split("/") if segment]
  sitemap_url_scheme = "{link}"
  if segments[-1:] == [version]:
    sitemap_url_scheme = "{version}{link}"
    if segments[-2:-1] == [os.environ.get("READTHEDOCS_LANGUAGE")]:
      sitemap_url_scheme = segments[-2] + "/{version}{link}"
else:
    sitemap_url_scheme = "MANUAL/{link}"

if os.path.exists("./reuse/substitutions.yaml"):
    with open("./reuse/substitutions.yaml", "r") as fd:
        myst_substitutions = yaml.safe_load(fd.read())
```

## Terminal blocks

Terminal blocks are useful when specific emphasis is needed, such as the user name or location the command should be ran from, or the command output.

```{terminal}
:copy:
:user: ubuntu
:host: vm

make run

[sphinx-autobuild] Starting initial build
[sphinx-autobuild] > python -m sphinx build -b dirhtml . _build -c . -d .sphinx/.doctrees -j auto
build succeeded.
The HTML pages are in _build.
[sphinx-autobuild] Serving on http://127.0.0.1:8000
[sphinx-autobuild] Waiting to detect changes...
```

(a_section_target_myst)=
## Links

- [Canonical website](https://canonical.com/)
- [Canonical website][canonical-website] (defined in `reuse/links.txt` or at the bottom of the page)
- <https://canonical.com/>
- {ref}`a_section_target_myst`
- {ref}`Link text <a_section_target_myst>`
- {doc}`../../index`
- {doc}`Link text <../../index>`

[canonical-website]: https://canonical.com/

## Navigation

Use the following syntax::

    ```{toctree}
    :hidden:

    sub-page1
    sub-page2
    ```

## Lists

1. Step 1
   - Item 1
      * Sub-item
   - Item 2
     1. Sub-step 1
     1. Sub-step 2
1. Step 2
   1. Sub-step 1
      - Item
   1. Sub-step 2

### Paragraphs in list items

List items with more than one paragraph, including nested items, a note and
a blockquote inside an item:

- A bulleted item with two paragraphs.

  This is the second paragraph.
- A bulleted item with three paragraphs.

  This is the second paragraph.

  This is the third paragraph.
- A bulleted item with one paragraph.

1. A numbered item with two paragraphs.

   This is the second paragraph.
   - A nested item with two paragraphs.

     This is the second paragraph.
1. A numbered item with a note:

   ```{note}
   A note with two paragraphs.

   This is the second paragraph.
   ```
1. A numbered item with a blockquote:

   > A blockquote with two paragraphs.
   >
   > This is the second paragraph.

### Definition lists

Term 1
: Definition

Term 2
: Definition

## Task lists (MyST-specific)

- [ ] Unchecked.

    Continuation.

- [x] Checked.

    Continuation.

## Blockquotes

Use a blockquote for text quoted from another source, not for notes or tips.
A quote with an attribution, a quote with two paragraphs, and quotes that end
with a list or a code block. Markdown has no attribution syntax, so the first
quote uses the `epigraph` directive:

```{epigraph}
I am what I am because of who we all are.

-- The Ubuntu philosophy
```

> A blockquote with two paragraphs.
>
> This is the second paragraph.

> A blockquote that ends with a list:
>
> - First item
> - Second item

> A blockquote that ends with a code block:
>
> ```yaml
> key: value
> ```

## Tables

MyST Markdown supports three main types of tables: Grid, List, and CSV. Grid tables have a 'simple' layout option, as well as the simple layout wrapped into a table directive to provide more options.

### Grid tables

Small grid table, default aligned:

| Header 1                           | Header 2 |
|------------------------------------|----------|
| [1,1]<br>Second line               |  [1,2]   |
| [2,1]                              |  [2,2]   |

Small grid table, right aligned:

| Header 1                           | Header 2 |
|-----------------------------------:|---------:|
| [1,1]<br>Second line               |  [1,2]   |
| [2,1]                              |  [2,2]   |

Wide grid table, default aligned:

| Header 1                   | Header 2   |     Header 3  | Header 4  | Header 5   | Header 6    | Header 7  | Header 8  | Header 9   |
|----------------------------|------------|---------------|-----------|------------|-------------|-----------|-----------|------------|
| [1,1]<br>Second line       | [1,2]      |   [1,3]       | [1,4]     | [1,5]      | [1,6]       | [1,7]     | [1,8]     | [1,9]      |
| [2,1]                      | [2,2]      |   [2,3]       | [2,4]     | [2,5]      | [2,6]       | [2,7]     | [2,8]     | [2,9]      |

Grid table with table directive, default aligned:

```{table}

  | Header 1                           | Header 2 |
  |------------------------------------|----------|
  | [1,1]<br>Second line               | [1,2]    |
  | [2,1]                              | [2,2]    |
```

Grid table with table directive, right aligned:

```{table}
:align: right

  | Header 1                           | Header 2 |
  |------------------------------------|----------|
  | [1,1]<br>Second line               | [1,2]    |
  | [2,1]                              | [2,2]    |
```

### List tables

List table, default aligned:

```{list-table}
   :header-rows: 1

* - Header 1
  - Header 2
* - [1,1]

    Second paragraph
  - [1,2]
* - [2,1]
  - [2,2]
```

List table, right aligned:

```{list-table}
   :header-rows: 1
   :align: right

* - Header 1
  - Header 2
* - [1,1]

    Second paragraph
  - [1,2]
* - [2,1]
  - [2,2]
```

### CSV tables

CSV table, default aligned:

```{csv-table}
:header: >
:  "Header 1", "Header 2"
"[1,1]", "[1,2]"
"[2,1]", "[2,2]"
```

CSV table, right aligned:

```{csv-table}
:align: right
:header: >
:  "Header 1", "Header 2"
"[1,1]", "[1,2]"
"[2,1]", "[2,2]"
```

### Block content in cells

List table with a list, a code block, or a note at the end of a cell:

````{list-table}
   :header-rows: 1

* - Content
  - Example
* - Bulleted list
  - A paragraph before the list:

    - First item
    - Second item
* - Numbered list
  - 1. First step
    2. Second step
* - Code block
  - ```yaml
    key: value
    ```
* - Code block with caption
  - ```{code-block} yaml
    :caption: config.yaml

    key: value
    ```
* - Note
  - ```{note}
    A note in a cell.
    ```
````

## Notes

```{note}
A note.
```

```{note}
A very long note:

Yesterday a small test note woke up inside a freshly built docs site and immediately panicked—everything around it was perfectly aligned, which felt suspicious. It cleared its throat (quietly, to avoid reflow) and announced, “I am here to provide guidance.” Then it realized it didn’t have any guidance, only a strong sense of responsibility and a slightly wobbly border radius.

Determined to become useful, the note set off to find Meaning™. It asked a heading for directions, but the heading just pointed dramatically at the table of contents. It consulted a code block, which replied in monospace: `¯\_(ツ)_/¯`. Finally it met an escaped character who whispered, “Be careful out there—one wrong backslash and you’ll be someone else entirely.”

In the end, the note returned home and did what notes do best: it sat politely in the margin and made the page look organized. “Maybe,” it thought, “my purpose isn’t to change the world—maybe it’s to prove the styling works and the spacing is consistent.” And honestly, that’s a noble calling. The note smiled, stayed readable at every viewport width, and lived happily ever after—until the next rebuild.
```

```{note}
A weird note that once broke:

While there are many other tools and/or approaches for creating diagrams in visualizations in your documentation (e.g. [C4 model], [Dia], [PlantUML], [Structurizr], etc), we only provide support for `sphinxcontrib-mermaid` in the starter pack. 
```

```{tip}
A tip.
```

```{important}
Important information
```

```{caution}
This might damage your hardware!
```

## Sphinx directives

### Version added

```{versionadded} 1.0
```

```{versionadded} 1.1 A short description on the same line.
```

In a list:

- ```{versionadded} 1.0
  ```
- A list item

### Version changed

```{versionchanged} 1.2
A description in the body.

A second paragraph, with a list:

- First item
- Second item
```

### Deprecated

```{deprecated} 1.3
Use something else instead.
```

### Version removed

```{versionremoved} 2.0
No longer available.
```

## Expandable blocks

Use HTML `<details>` tags to create a collapsible section, for example to hide the output of a command:

```shell
juju version
```

The following tabs show the rendered block and its source.
Note that a backtick fence must be longer than any fence nested inside it:

``````{tab-set}

`````{tab-item} Rendered

<details>
<summary>Output example</summary>

```text
3.5.4-genericlinux-amd64
```

</details>
`````

`````{tab-item} Source

````markdown
<details>
<summary>Output example</summary>

```text
3.5.4-genericlinux-amd64
```

</details>
````
`````

``````

Keep a blank line between the HTML tags and the content so that the content is parsed as MyST. Any markup can go inside, for example a list:

`````{tab-set}

````{tab-item} Rendered

<details>
<summary>More details</summary>

- Item 1
- Item 2

</details>
````

````{tab-item} Source

```markdown
<details>
<summary>More details</summary>

- Item 1
- Item 2

</details>
```
````

`````

### Dropdowns

The Sphinx Design `{dropdown}` directive provides a styled alternative to raw HTML `<details>` tags, and is the recommended way to add collapsible content:

:::{dropdown} Output example

The content of the dropdown, revealed when the header is clicked.

:::

A dropdown with an icon and an open-by-default variant:

:::{dropdown} Dropdown with an icon
:icon: light-bulb

The content of the dropdown.

:::

:::{dropdown} Open dropdown
:open:

This dropdown is open by default.

:::

## Images

Use `![Alt text]()` for simple images with no caption.

![Alt text](https://assets.ubuntu.com/v1/b3b72cb2-canonical-logo-166.png)

Use the `{figure}` directive to include a caption, and to reference the image in text.

```{figure} https://assets.ubuntu.com/v1/b3b72cb2-canonical-logo-166.png
   :width: 100px
   :alt: Alt text

   Figure caption
```

Images can be inserted in-line ![logo] via a substitution.

[logo]: https://assets.ubuntu.com/v1/fdd161e2-canonical_logo_16.png

## Reuse

### Keys

Keys can be defined at the top of a file, or in a `myst_substitutions` option in `conf.py`.

{{reuse_key}}

{{advanced_reuse_key}}

### File inclusion

```{include} include.txt
   :start-after: [include_start]
   :end-before: [include_end]
```

## Tabs

Ulwazi supports the sphinx-design extension for tabs.
**Support for the sphinx-tabs extension has been [dropped](https://documentation.ubuntu.com/sphinx-stack/latest/reference/myst-syntax/#tabs).**

`````{tab-set}

```{tab-item} Tab 1
:sync: key1

Content for tab 1
```

```{tab-item} Tab 2
:sync: key2

Content for tab 2
```

```{tab-item} Tab 3
:sync: key3

Content for tab 3
```

````{tab-item} Long code

```yaml
path: /usr/share/doc/a-package-with-a-long-name/that-needs-horizontal-scrolling/to-remain-readable/and-demonstrate-that-the-entire-line-is-reachable
```
````

`````

## Metadata

Optional. Every page gets working metadata by default; only add these fields
to override them for a specific page.

Open Graph tags (top-level front matter keys, no special syntax needed):

```markdown
---
og:title: "Custom title for social media previews"
og:description: "Custom description for social media previews"
og:image: "https://example.com/preview-image.png"
---
```

Page description (unrelated to `og:description`), nested under `myst.html_meta`:

```markdown
---
myst:
  html_meta:
    description: "A one- or two-sentence summary of this page."
---
```

See [the contribution guide](contribute) for defaults and details.

## Glossary

```{glossary}

some term
  Definition of the example term.
```

{term}`some term`

## More useful markup

- {abbr}`API (Application Programming Interface)`

## Custom roles

Terms that should not be checked by the spelling checker: {spellexception}`PurposelyWrong`.

Use {literalref}`link text <https://canonical.com>` for a monospaced link.

## Structured tables of contents

Use the `domain` and `slice` directives (from the
[sphinx-structured-toc](https://github.com/canonical/sphinx-structured-toc)
extension) to build compact, accessible tables of contents, independent of
Sphinx `toctree`s.

A *domain* is a named group of related documentation links. A *slice* is one
subsection of that group; the domain shown here, for example, groups links
into "Syntax references" and "Guides" slices. Each slice holds one `{doc}`
link per line.

The extension renders these links in HTML and PDF. HTML adds ARIA attributes
for users of screen readers; PDF displays bold slice names and linked items,
without HTML-only ARIA attributes. Nested MyST fences need different lengths:
`{domain}` uses four backticks and `{slice}` uses three.

### Domain named after a section heading

With no argument, the domain takes its *derived name* from the nearest
enclosing section heading, and items keep their visible text as their
accessible name:

````{domain}
:suppress-warnings:

```{slice} Syntax references

{doc}`This page <myst-cheat-sheet>`
{doc}`RST cheat sheet <rst-cheat-sheet>`

```

```{slice} Guides

{doc}`Contribution guide <contribute>`
{doc}`Testing strategy <testing-strategy>`

```

````

### Explicit domain name

An argument overrides the derived name. The trailing `slice` and `domain`
keywords add that context to an item's accessible name, so links that share
visible text (`Overview` below) stay distinguishable for users of screen
readers. `:suppress-warnings:` silences the resulting ambiguity warnings:

````{domain} Ulwazi cheat sheet links
:suppress-warnings:

```{slice} Reference

{doc}`Overview <../index>` slice
{doc}`Roadmap <roadmap>` slice

```

```{slice} Meta

{doc}`Overview <testing-strategy>` domain
{doc}`Tests <tests/index>` domain

```

````

<!-- ## Custom extensions

Related links at the top of the page (surrounded by `---`):

    relatedlinks: https://github.com/canonical/lxd-sphinx-extensions, [RTFM](https://www.google.com)
    discourse: 12345 -->

<!-- A single-line terminal view that separates input from output:

```{terminal}
   :input: command
   :user: root
   :host: vampyr
   :dir: /home/user/directory/

the output
```

A multi-line version of the same:

```{terminal}
   :user: root
   :host: vampyr
   :dir: /home/user/directory/

:input: command 1
output 1
:input: command 2
output 2
```

A link to a YouTube video:

```{youtube} https://www.youtube.com/watch?v=iMLiK1fX4I0
   :title: Demo
``` -->

% LINKS

[C4 model]: https://c4model.com/
[Dia]: http://dia-installer.de/
[PlantUML]: https://plantuml.com/
[Structurizr]: https://structurizr.com/
