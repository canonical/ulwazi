PROJECT=ulwazi
UV_TEST_GROUPS := "--group=dev"
UV_DOCS_GROUPS := "--group=docs"
UV_LINT_GROUPS := "--group=lint" "--group=types" $(UV_DOCS_GROUPS)
UV_TICS_GROUPS := "--group=tics"

include common.mk

DOCS_SCRIPTS_TO_LINT := docs/preview_theme.py
SOURCES += $(DOCS_SCRIPTS_TO_LINT) tools
# Generated, compressed CSS of the adoption dashboard (see tools/adoption/Makefile).
PRETTIER_FILES += "!tools/adoption/site/vanilla-base.css"

.PHONY: format
format: format-ruff format-codespell format-prettier format-pre-commit  ## Run all automatic formatters

.PHONY: lint
lint: lint-ruff lint-codespell lint-mypy lint-prettier lint-pyright lint-shellcheck lint-twine lint-uv-lockfile  ## Run all linters

.PHONY: pack
pack: pack-pip  ## Build all packages

# Find dependencies that need installing
APT_PACKAGES :=
ifeq ($(wildcard /usr/include/libxml2/libxml/xpath.h),)
APT_PACKAGES += libxml2-dev
endif
ifeq ($(wildcard /usr/include/libxslt/xslt.h),)
APT_PACKAGES += libxslt1-dev
endif
ifeq ($(wildcard /usr/share/doc/python3-venv/copyright),)
APT_PACKAGES += python3-venv
endif

# Used for installing build dependencies in CI.
.PHONY: install-build-deps
install-build-deps:
ifeq ($(APT_PACKAGES),)
else ifeq ($(shell which apt-get),)
	$(warning Cannot install build dependencies without apt.)
	$(warning Please ensure the equivalents to these packages are installed: $(APT_PACKAGES))
else
	sudo $(APT) install $(APT_PACKAGES)
endif

# Ulwazi-specific targets
VANILLA_CSS := ulwazi/theme/ulwazi/static/css/vanilla-main.css
# Intermediate and debug output stay in node_modules (git-ignored, never packaged).
VANILLA_UNPRUNED := node_modules/.cache/ulwazi/vanilla-main.unpruned.css
VANILLA_DEBUG := node_modules/.cache/ulwazi/debug/vanilla-main.css

# The shipped stylesheet is compressed and pruned to the Vanilla classes the
# theme uses (see ulwazi/theme/ulwazi/assets/prune_vanilla.py): Read the Docs
# truncates large static files. Pruning changes every offset in the output,
# so no source map is shipped; use `make vanilla-main-debug` for one.
vanilla-main: install-npm  ## Install Vanilla and compile CSS
	npm install --no-audit --no-fund
	echo "Compiling SCSS to CSS..."

	@echo "Using local sass..."
	@mkdir -p $(dir $(VANILLA_UNPRUNED))
	@./node_modules/.bin/sass \
		--load-path=node_modules \
		--style=compressed \
		--no-source-map \
		ulwazi/theme/ulwazi/assets/main.scss \
		$(VANILLA_UNPRUNED)
	@python3 ulwazi/theme/ulwazi/assets/prune_vanilla.py \
		ulwazi $(VANILLA_UNPRUNED) $(VANILLA_CSS)
	@rm -f $(VANILLA_CSS).map

	@echo "SCSS compilation complete!"

.PHONY: vanilla-main-debug
vanilla-main-debug: install-npm  ##- Compile readable, unpruned CSS with a source map (for debugging only)
	npm install --no-audit --no-fund
	@mkdir -p $(dir $(VANILLA_DEBUG))
	./node_modules/.bin/sass \
		--load-path=node_modules \
		ulwazi/theme/ulwazi/assets/main.scss \
		$(VANILLA_DEBUG)
	@echo "Unpruned CSS and source map: $(dir $(VANILLA_DEBUG)) (not shipped)"

.PHONY: product-menu
product-menu:  ## Update the product menu
	@echo "Updating the product menu..."
	python3 ulwazi/product_menu_gen.py

.PHONY: pygments-css
pygments-css:  ## Regenerate the syntax highlighting stylesheets (pygments-light/dark.css)
	@echo "Regenerating Pygments stylesheets..."
	uv run python ulwazi/theme/ulwazi/static/css/generate_pygments_css.py
	@echo "Done. Rebuild the docs (make docs-clean && make docs) to pick up the changes."

.PHONY: rebuild
rebuild: clean docs  ## Clean the environment and rebuild the docs

.PHONY: run
run:  ## Launch an interactive preview of the docs
	$(MAKE) -C docs run

# Override tests to build HTML and PDF output as a prerequisite.
# These should be removed when the docs are built programmatically in the tests.
.PHONY: test
test: docs-html  ## Run fast tests only (excluding slow tests)
	uv run pytest -m 'not slow'

.PHONY: test-fast
test-fast: docs-html  ##- Run fast tests only (same as 'make test')
	uv run pytest -m 'not slow'

.PHONY: test-slow
test-slow: docs-html docs-pdf-prep docs-pdf   ##- Run slow tests only (PDF builds, browser checks)
	uv run pytest -m 'slow'

.PHONY: test-all
test-all: docs-html docs-pdf-prep docs-pdf  ##- Run all tests (fast and slow)
	uv run pytest

.PHONY: test-code-quality
test-code-quality:  ##- Run the code quality checks, including each linter
	uv run pytest tests/test_code_quality.py

# Build the theme and sample docs on every supported Python version.
#
# This is a slow test (PR #124 testing-strategy category #7). For each
# version it provisions a throwaway uv venv, installs the theme plus the
# ``docs`` dependency group, and builds the sample docs with
# ``--fail-on-warning``. The developer's ``.venv`` is never touched and the
# source tree stays clean (build output lives under pytest's ``tmp_path``).
#
# The version list is defined once in ``tests/test_python_versions.py``
# (``SUPPORTED_PYTHON_VERSIONS``); pytest expands it via parametrize, so this
# target does not repeat the list.
#
# ``-n auto`` runs the parametrized versions concurrently via pytest-xdist,
# which is the local parallelism we want. To run a single version instead:
#
#     uv run pytest -m slow tests/test_python_versions.py -k 3.11
#
# In CI the monthly workflow (``.github/workflows/test-python-versions.yaml``)
# uses a GitHub Actions matrix instead of pytest-xdist.
.PHONY: test-python-versions
test-python-versions:  ##- Build the theme and docs on every supported Python version (slow)
	uv run pytest -n auto -m slow tests/test_python_versions.py

# Run the test suite and report three coverage metrics:
#
#   1. Python line coverage of the ulwazi package (coverage.py). The
#      smoke/assets/features tests build the sample docs in-process via the
#      shared built_site fixture, so the theme's Sphinx hooks are measured.
#   2. JavaScript line coverage of the theme's own scripts
#      (results/js-coverage.json), collected by the slow browser journey in
#      tests/test_features.py via Chromium's V8 coverage API.
#   3. Curated feature checks: the proportion of entries in tests/features.yaml
#      whose mapped checks all pass (not an exhaustive feature inventory).
#
# Run the fast tier, the tagged JS browser journey, and the existing SCSS
# computed-colour check in one pytest session so feature coverage uses the
# same results. PDF and Python-version subprocess builds are excluded.
.PHONY: test-coverage
test-coverage: docs-html ##- Run tests and report Python, JS, and feature coverage
	# Fail rather than presenting stale metrics if a run stops early.
	rm -f results/feature-coverage.json results/js-coverage.json results/coverage.xml
ifeq ($(COVERAGE_SOURCE),)
	ULWAZI_COVERAGE_REPORT=1 uv run coverage run --source $(PROJECT) -m pytest -m 'not slow or coverage_js or coverage_style'
else
	ULWAZI_COVERAGE_REPORT=1 uv run coverage run --source $(COVERAGE_SOURCE) -m pytest -m 'not slow or coverage_js or coverage_style'
endif
	uv run coverage xml -o results/coverage.xml
	# for backwards compatibility
	# https://github.com/canonical/starflow/blob/3447d302cb7883cbb966ce0ec7e5b3dfd4bb3019/.github/workflows/test-python.yaml#L109
	cp results/coverage.xml coverage.xml
	uv run coverage report -m
	uv run coverage html
	uv run python tests/coverage_summary.py

# Adoption dashboard (tools/adoption). The automation lives in
# tools/adoption/Makefile; these are aliases with a specific prefix. Variables
# given here (ONLY, LIMIT, NO_LIVE, DATA_DIR, ...) are passed on to it; they
# are listed in `make -C tools/adoption help`. See tools/adoption/README.md.
.PHONY: adoption-scan
adoption-scan:  ## Gather adoption data from Read the Docs and GitHub (needs RTD_TOKEN)
	@$(MAKE) --no-print-directory -C tools/adoption scan

.PHONY: adoption-build
adoption-build:  ##- Regenerate the adoption dashboard page from the collected data
	@$(MAKE) --no-print-directory -C tools/adoption build

.PHONY: adoption
adoption:  ## Gather the adoption data, then regenerate the dashboard (scan + build)
	@$(MAKE) --no-print-directory -C tools/adoption all

.PHONY: adoption-serve
adoption-serve:  ##- Serve the generated dashboard locally (PORT, default 8001)
	@$(MAKE) --no-print-directory -C tools/adoption serve

.PHONY: adoption-sample
adoption-sample:  ##- Build the dashboard from the committed sample of real public data
	@$(MAKE) --no-print-directory -C tools/adoption sample

.PHONY: adoption-test
adoption-test:  ##- Run the adoption dashboard's own tests (not part of `make test`)
	@$(MAKE) --no-print-directory -C tools/adoption test
