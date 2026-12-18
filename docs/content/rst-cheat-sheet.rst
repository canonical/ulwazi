:orphan:
.. |br| raw:: html

   <br />

.. vale off

.. _cheat-sheet:

.. _rst_ref:

ReStructuredText cheat sheet
============================

.. vale on

This file contains the syntax for commonly used reST markup.
Open it in your text editor to quickly copy and paste the markup you need.

See the `reStructuredText syntax reference <https://documentation.ubuntu.com/sphinx-stack/latest/reference/rst-syntax/>`_ for detailed information and conventions.

Also see the `Sphinx reStructuredText Primer <https://www.sphinx-doc.org/en/master/usage/restructuredtext/basics.html>`_ for more details on reST, and the `Canonical Documentation Style Guide <https://docs.ubuntu.com/styleguide/en>`_ for general style conventions.

H2 heading
----------

:h2:`H2 heading without TOC entry (reST-specific)`

H3 heading
~~~~~~~~~~

H4 heading
^^^^^^^^^^

H5 heading
..........

Inline formatting
-----------------

- :guilabel:`UI element`
- ``code``
- :file:`file path`
- :command:`command`
- :kbd:`Key`
- *Italic*
- **Bold**

Code blocks, ``font test``
---------------------------

Start a code block::

     code:
       - example: true

.. code:: text

     # Demonstrate a code block
     code:
       - example: true

.. code-block:: text

     # Demonstrate a code block
     code:
       - example: true

Code block captions
~~~~~~~~~~~~~~~~~~~

Use the ``:caption:`` option to add a title to a code block::

   .. code-block:: yaml
      :caption: config.yaml

      name: example
      version: 1

Result:

.. code-block:: yaml
   :caption: config.yaml

   name: example
   version: 1

Syntax highlighting
~~~~~~~~~~~~~~~~~~~

YAML:

.. code-block:: yaml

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

Shell:

.. code-block:: shell

   # Create and activate a virtual environment
   python3 -m venv .venv && source .venv/bin/activate

   # Install Sphinx and the RTD theme
   pip install sphinx sphinx-rtd-theme

   # Build HTML docs from the "docs" folder
   sphinx-build -b html docs/ _build/html

Python:

.. code-block:: python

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


Terminal blocks
---------------

Terminal blocks are useful when specific emphasis is needed, such as the user name or location the command should be ran from, or the command output.

.. terminal::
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


.. _a_section_target:

Links
-----

- `Canonical website <https://canonical.com/>`_
- `Canonical website`_ (defined in ``reuse/links.txt`` or at the bottom of the page)
- https://canonical.com/
- :ref:`a_section_target`
- :ref:`Link text <a_section_target>`
- :doc:`../../index`
- :doc:`Link text <../../index>`


Navigation
----------

Use the following syntax::

  .. toctree::
     :hidden:

     sub-page1
     sub-page2


Lists
-----

1. Step 1

   - Item 1

     * Sub-item
   - Item 2

     #. Sub-step 1
     #. Sub-step 2
#. Step 2

   #. Sub-step 1

      - Item
   #. Sub-step 2

Paragraphs in list items
~~~~~~~~~~~~~~~~~~~~~~~~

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
#. A numbered item with a note:

   .. note::

      A note with two paragraphs.

      This is the second paragraph.
#. A numbered item with a blockquote:

      A blockquote with two paragraphs.

      This is the second paragraph.

Definition lists
~~~~~~~~~~~~~~~~

Term 1
  Definition
Term 2
  Definition

Blockquotes
-----------

Use a blockquote for text quoted from another source, not for notes or tips.
A quote with an attribution, a quote with two paragraphs, and quotes that end
with a list or a code block:

   I am what I am because of who we all are.

   -- The Ubuntu philosophy

..

   A blockquote with two paragraphs.

   This is the second paragraph.

..

   A blockquote that ends with a list:

   - First item
   - Second item

..

   A blockquote that ends with a code block:

   .. code-block:: yaml

      key: value

Tables
------

rST supports four table implementations: grid, list, CSV, and simple. Grid and simple
tables can also use the table directive or the  rst-class directive to provide more
options.

Grid tables
~~~~~~~~~~~

Small grid table, default aligned (no alignment options):

+------------------------------------+----------+
| Header 1                           | Header 2 |
+====================================+==========+
| [1,1] |br| Second line             |  [1,2]   |
+------------------------------------+----------+
| [2,1]                              |  [2,2]   |
+------------------------------------+----------+

Wide grid table, default aligned (no alignment options):

+----------------------+------------+---------------+-----------+------------+-------------+-----------+-----------+------------+
| Header 1             | Header 2   |     Header 3  | Header 4  | Header 5   | Header 6    | Header 7  | Header 8  | Header 9   |
+======================+============+===============+===========+============+=============+===========+===========+============+
| [1,1]                | [1,2]      |   [1,3]       | [1,4]     | [1,5]      | [1,6]       | [1,7]     | [1,8]     | [1,9]      |
|                      |            |               |           |            |             |           |           |            |
| Second paragraph     |            |               |           |            |             |           |           |            |
+----------------------+------------+---------------+-----------+------------+-------------+-----------+-----------+------------+
| [2,1]                | [2,2]      |   [2,3]       | [2,4]     | [2,5]      | [2,6]       | [2,7]     | [2,8]     | [2,9]      |
+----------------------+------------+---------------+-----------+------------+-------------+-----------+-----------+------------+

Grid table with table directive, default aligned:

.. table::

  +----------------------+------------------+
  | Header 1             | Header 2         |
  +======================+==================+
  | [1,1]                | [1,2]            |
  |                      |                  |
  | Second paragraph     |                  |
  +----------------------+------------------+
  | [2,1]                | [2,2]            |
  +----------------------+------------------+

Grid table with table directive, right aligned:

.. table::
  :align: right

  +----------------------+------------------+
  | Header 1             | Header 2         |
  +======================+==================+
  | [1,1]                | [1,2]            |
  |                      |                  |
  | Second paragraph     |                  |
  +----------------------+------------------+
  | [2,1]                | [2,2]            |
  +----------------------+------------------+

Grid table with rst-class directive, default aligned (reST-specific):

.. rst-class:: align-default

  +----------------------+------------------+
  | Header 1             | Header 2         |
  +======================+==================+
  | [1,1]                | [1,2]            |
  |                      |                  |
  | Second paragraph     |                  |
  +----------------------+------------------+
  | [2,1]                | [2,2]            |
  +----------------------+------------------+

Grid table with rst-class directive, right aligned (reST-specific):

.. rst-class:: align-right

  +----------------------+------------------+
  | Header 1             | Header 2         |
  +======================+==================+
  | [1,1]                | [1,2]            |
  |                      |                  |
  | Second paragraph     |                  |
  +----------------------+------------------+
  | [2,1]                | [2,2]            |
  +----------------------+------------------+


List tables
~~~~~~~~~~~

List table, default aligned:

.. list-table::
   :header-rows: 1

   * - Header 1
     - Header 2
   * - [1,1]

       Second paragraph
     - [1,2]
   * - [2,1]
     - [2,2]

List table, right aligned:

.. list-table::
   :header-rows: 1
   :align: right

   * - Header 1
     - Header 2
   * - [1,1]

       Second paragraph
     - [1,2]
   * - [2,1]
     - [2,2]

CSV tables
~~~~~~~~~~

CSV table, default aligned:

.. csv-table::
  :header: "Header 1", "Header 2"
  :widths: 15, 15

  "[1,1]", "[1,2]"
  "[2,1]", "[2,2]"

CSV table, right aligned:

.. csv-table::
  :header: "Header 1", "Header 2"
  :widths: 15, 15
  :align: right

  "[1,1]", "[1,2]"
  "[2,1]", "[2,2]"

Block content in cells
~~~~~~~~~~~~~~~~~~~~~~

List table with a list, a code block, or a note at the end of a cell:

.. list-table::
   :header-rows: 1

   * - Content
     - Example
   * - Bulleted list
     - A paragraph before the list:

       - First item
       - Second item
   * - Numbered list
     - #. First step
       #. Second step
   * - Code block
     - .. code-block:: yaml

          key: value
   * - Code block with caption
     - .. code-block:: yaml
          :caption: config.yaml

          key: value
   * - Note
     - .. note::

          A note in a cell.

Simple tables (reST-specific)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Simple table, default aligned (no alignment options):

======== ========
Header 1 Header 2
======== ========
[1,1]    [1,2]
[2,1]    [2,2]
======== ========

Simple with table directive, default aligned:

.. table::
  :widths: auto

  ======== ========
  Header 1 Header 2
  ======== ========
  [1,1]    [1,2]
  [2,1]    [2,2]
  ======== ========

Simple with table directive, right aligned:

.. table::
  :widths: auto
  :align: right

  ======== ========
  Header 1 Header 2
  ======== ========
  [1,1]    [1,2]
  [2,1]    [2,2]
  ======== ========

Simple table with rst-class directive, default aligned:

.. rst-class:: align-default

  ======== ========
  Header 1 Header 2
  ======== ========
  [1,1]    [1,2]
  [2,1]    [2,2]
  ======== ========

Simple table with rst-class directive, right aligned:

.. rst-class:: align-right

  ======== ========
  Header 1 Header 2
  ======== ========
  [1,1]    [1,2]
  [2,1]    [2,2]
  ======== ========


Notes
-----

.. note::
   A note.

.. note::
   A very long note:

   Yesterday a small test note woke up inside a freshly built docs site and immediately panicked—everything around it was perfectly aligned, which felt suspicious. It cleared its throat (quietly, to avoid reflow) and announced, "I am here to provide guidance." Then it realized it didn't have any guidance, only a strong sense of responsibility and a slightly wobbly border radius.

   Determined to become useful, the note set off to find Meaning™. It asked a heading for directions, but the heading just pointed dramatically at the table of contents. It consulted a code block, which replied in monospace: ``¯\_(ツ)_/¯``. Finally it met an escaped character who whispered, "Be careful out there—one wrong backslash and you'll be someone else entirely."

   In the end, the note returned home and did what notes do best: it sat politely in the margin and made the page look organized. "Maybe," it thought, "my purpose isn't to change the world—maybe it's to prove the styling works and the spacing is consistent." And honestly, that's a noble calling. The note smiled, stayed readable at every viewport width, and lived happily ever after—until the next rebuild.

.. note::
   A weird note that once broke:

   While there are many other tools and/or approaches for creating diagrams in visualizations in your documentation (e.g. `C4 model`_, `Dia`_, `PlantUML`_, `Structurizr`_, etc), we only provide support for ``sphinxcontrib-mermaid`` in the starter pack.

.. tip::
   A tip.

.. important::
   Important information

.. caution::
   This might damage your hardware!

Sphinx directives
-----------------

Version added
~~~~~~~~~~~~~

.. versionadded:: 1.0

.. versionadded:: 1.1 A short description on the same line.

In a list:

- .. versionadded:: 1.0
- A list item

Version changed
~~~~~~~~~~~~~~~

.. versionchanged:: 1.2
   A description in the body.

   A second paragraph, with a list:

   - First item
   - Second item

Deprecated
~~~~~~~~~~

.. deprecated:: 1.3
   Use something else instead.

Version removed
~~~~~~~~~~~~~~~

.. versionremoved:: 2.0
   No longer available.


Expandable blocks
-----------------

Use raw HTML ``<details>`` tags to create a collapsible section, for example to hide the output of a command:

.. code-block:: shell

   juju version

The following tabs show the rendered block and its source:

.. tab-set::

    .. tab-item:: Rendered

        .. raw:: html

            <details>
            <summary>Output example</summary>

        .. code-block:: text

            3.5.4-genericlinux-amd64

        .. raw:: html

            </details>

    .. tab-item:: Source

        .. code-block:: rst

            .. raw:: html

               <details>
               <summary>Output example</summary>

            .. code-block:: text

               3.5.4-genericlinux-amd64

            .. raw:: html

               </details>

Split the opening and closing tags into separate ``raw`` directives so that the content in between is rendered as reStructuredText. Any markup can go inside, for example a list:

.. tab-set::

    .. tab-item:: Rendered

        .. raw:: html

            <details>
            <summary>More details</summary>

        - Item 1
        - Item 2

        .. raw:: html

            </details>

    .. tab-item:: Source

        .. code-block:: rst

            .. raw:: html

               <details>
               <summary>More details</summary>

            - Item 1
            - Item 2

            .. raw:: html

               </details>


Dropdowns
~~~~~~~~~

The Sphinx Design ``dropdown`` directive provides a styled alternative to raw HTML ``<details>`` tags, and is the recommended way to add collapsible content:

.. dropdown:: Output example

    The content of the dropdown, revealed when the header is clicked.

A dropdown with an icon and an open-by-default variant:

.. dropdown:: Dropdown with an icon
    :icon: light-bulb

    The content of the dropdown.

.. dropdown:: Open dropdown
    :open:

    This dropdown is open by default.


Images
------
Use ``.. image::`` for simple images without captions.

.. image:: https://assets.ubuntu.com/v1/b3b72cb2-canonical-logo-166.png
  :alt: Alt text

Use ``.. figure::`` to include a caption, and to reference the image in text.

.. figure:: https://assets.ubuntu.com/v1/b3b72cb2-canonical-logo-166.png
   :width: 100px
   :alt: Alt text

   Figure caption

Images can be inserted in-line |logo| via a substitution.

.. |logo| image:: https://assets.ubuntu.com/v1/fdd161e2-canonical_logo_16.png


Reuse
-----

Keys
~~~~

Keys can be defined in substitutions at the top of a file.

.. |reuse_key| replace:: This is **included** text.
.. |advanced_reuse_key| replace:: This is a substitution with inline code: ``code block``.

|reuse_key|

|advanced_reuse_key|

File inclusion
~~~~~~~~~~~~~~

.. include:: include.txt
   :start-after: [include_start]
   :end-before: [include_end]

Tabs
----

Ulwazi supports the sphinx-design extension for tabs.
**Support for the sphinx-tabs extension has been
`dropped <https://documentation.ubuntu.com/sphinx-stack/latest/reference/rst-syntax/#tabs>`_.**

.. tab-set::

    .. tab-item:: Tab 1
        :sync: key1

        Content for tab 1

    .. tab-item:: Tab 2
        :sync: key2

        Content for tab 2

    .. tab-item:: Tab 3
        :sync: key3

        Content for tab 3

    .. tab-item:: Long code

        .. code-block:: yaml

            path: /usr/share/doc/a-package-with-a-long-name/that-needs-horizontal-scrolling/to-remain-readable/and-demonstrate-that-the-entire-line-is-reachable


Metadata
--------

Optional. Every page gets working metadata by default; only add these fields
to override them for a specific page.

Open Graph tags (placed before the title, no special syntax needed):

.. code-block:: rst

   :og:title: Custom title for social media previews
   :og:description: Custom description for social media previews
   :og:image: https://example.com/preview-image.png

   Page title
   ==========

Page description (unrelated to ``og:description``):

.. code-block:: rst

   .. meta::
      :description: A one- or two-sentence summary of this page.

See :doc:`the contribution guide <contribute>` for defaults and details.

Glossary
--------

.. glossary::

   example term
     Definition of the example term.

:term:`example term`

More useful markup
------------------

- | Line 1 (reST-specific line block)
  | Line 2
  | Line 3
- :abbr:`API (Application Programming Interface)`

Custom roles
------------

Terms that should not be checked by the spelling checker: :spellexception:`PurposelyWrong`.

Use :literalref:`link text <https://canonical.com>` for a monospaced link.

Structured tables of contents
-----------------------------

Use the ``domain`` and ``slice`` directives (from the
`sphinx-structured-toc <https://github.com/canonical/sphinx-structured-toc>`_
extension) to build compact, accessible tables of contents, independent of
Sphinx ``toctree``\ s.

A *domain* is a named group of related documentation links. A *slice* is one
subsection of that group; the domain shown here, for example, groups links
into "Syntax references" and "Guides" slices. Each slice holds one ``:doc:``
link per line.

The extension renders these links in HTML and PDF. HTML adds ARIA attributes
for users of screen readers; PDF displays bold slice names and linked items,
without HTML-only ARIA attributes.

Domain named after a section heading
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

With no argument, the domain takes its *derived name* from the nearest
enclosing section heading, and items keep their visible text as their
accessible name:

.. domain::
   :suppress-warnings:

   .. slice:: Syntax references

      :doc:`This page <rst-cheat-sheet>`
      :doc:`MyST cheat sheet <myst-cheat-sheet>`

   .. slice:: Guides

      :doc:`Contribution guide <contribute>`
      :doc:`Testing strategy <testing-strategy>`

Explicit domain name
~~~~~~~~~~~~~~~~~~~~

An argument overrides the derived name. The trailing ``slice`` and ``domain``
keywords add that context to an item's accessible name, so links that share
visible text (``Overview`` below) stay distinguishable for users of screen
readers. ``:suppress-warnings:`` silences the resulting ambiguity warnings:

.. domain:: Ulwazi cheat sheet links
   :suppress-warnings:

   .. slice:: Reference

      :doc:`Overview <../index>` slice
      :doc:`Roadmap <roadmap>` slice

   .. slice:: Meta

      :doc:`Overview <testing-strategy>` domain
      :doc:`Tests <tests/index>` domain

.. Custom extensions
.. -----------------

.. Related links at the top of the page::

..   :relatedlinks: https://github.com/canonical/lxd-sphinx-extensions, [RTFM](https://www.google.com)
..   :discourse: 12345

.. A single-line terminal view that separates input from output:

.. .. terminal::
..    :input: command
..    :user: root
..    :host: vampyr
..    :dir: /home/user/directory/

..    the output

.. A multi-line version of the same:

.. .. terminal::
..    :user: root
..    :host: vampyr
..    :dir: /home/user/directory/

..    :input: command 1
..    output 1
..    :input: command 2
..    output 2

.. A link to a YouTube video:

.. .. youtube:: https://www.youtube.com/watch?v=iMLiK1fX4I0
..           :title: Demo



.. LINKS
.. _Canonical website: https://canonical.com/
.. _C4 model: https://c4model.com/
.. _Dia: http://dia-installer.de/
.. _PlantUML: https://plantuml.com/
.. _Structurizr: https://structurizr.com/
