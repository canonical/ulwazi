# Makefile of the Ulwazi adoption dashboard (tools/adoption).
#
# All the automation of the dashboard lives here. The repository's top-level
# Makefile only has aliases with a specific prefix (adoption-scan,
# adoption-build, adoption, adoption-serve, adoption-sample, adoption-test).
# Both work:
#
#     make adoption-scan                (from the repository root)
#     make -C tools/adoption scan       (the same thing)
#
# This file does not include common.mk (the shared Starcraft Makefile): it
# only drives the dashboard tool. Every recipe runs from the repository root,
# because `python -m tools.adoption` is found from there, so relative paths in
# the variables below are relative to the repository root. Only Python and uv
# are needed: the stylesheets are plain CSS (see vanilla-base below).
# See tools/adoption/README.md.

ROOT := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))/../..)

SHELL := bash
.SHELLFLAGS := -ec
.ONESHELL:
.DEFAULT_GOAL := help

# Same as the top-level Makefile: never update uv.lock here.
export UV_FROZEN := true

# --- Options -----------------------------------------------------------------
#
# Folders and configuration (the defaults are set by the tool itself):
#   DATA_DIR       JSON data (default: tools/adoption/data)
#   CACHE_DIR      cache of content-keyed data (default: tools/adoption/.cache)
#   BUILD_DIR      the generated site (default: tools/adoption/_build)
#   CONFIG         configuration file (default: tools/adoption/config.toml)
#   PRIVATE_DIR    local-only proxy candidates (default: tools/adoption/.private);
#                  never inside DATA_DIR or CACHE_DIR
# Detection (scan):
#   RTD_FILE       import projects from a CSV/JSON export, not the RTD API
# Processing (scan):
#   ONLY           inspect only these RTD slugs, e.g. ONLY="juju-docs maas"
#   NO_LIVE        skip the live-site checks
# Both (scan):
#   NO_BUILDS      skip the RTD build dates, including for RTD-proxy projects
#   LIMIT          stop after N projects
#   ONLY and LIMIT make a partial run: adoption.partial.json is written, the
#   real data and the history stay untouched.
# Other:
#   INPUT          the adoption.json that build renders (e.g. a partial one)
#   PORT           port of serve (default: 8001)
#
# An empty value, 0, false and no all mean "off" for the NO_* switches.
OPTIONS := CONFIG DATA_DIR CACHE_DIR BUILD_DIR PRIVATE_DIR RTD_FILE NO_BUILDS ONLY NO_LIVE \
	LIMIT INPUT PORT

# Variables set in the environment must not change a run by accident (PORT,
# LIMIT, ... are common names): only the command line and this file count.
$(foreach option,$(OPTIONS),$(if $(filter environment,$(origin $(option))),$(eval undefine $(option))))

PORT ?= 8001
# A committed public subset of real data (see stats.py).
SAMPLE_DIR := tools/adoption/sample
VANILLA_BASE := tools/adoption/site/vanilla-base.css

enabled = $(filter-out 0 false no,$(strip $(1)))
NO_BUILDS_ARG = $(if $(call enabled,$(NO_BUILDS)),--no-builds)

CLI = uv run --only-group adoption python -m tools.adoption \
	$(if $(CONFIG),--config "$(CONFIG)") \
	$(if $(DATA_DIR),--data-dir "$(DATA_DIR)") \
	$(if $(CACHE_DIR),--cache-dir "$(CACHE_DIR)") \
	$(if $(BUILD_DIR),--build-dir "$(BUILD_DIR)") \
	$(if $(PRIVATE_DIR),--private-dir "$(PRIVATE_DIR)")

DETECT_ARGS = $(if $(RTD_FILE),--file "$(RTD_FILE)") \
	$(if $(LIMIT),--limit $(LIMIT)) \
	$(NO_BUILDS_ARG)
PROCESS_ARGS = $(if $(ONLY),--only $(ONLY)) \
	$(if $(LIMIT),--limit $(LIMIT)) \
	$(if $(call enabled,$(NO_LIVE)),--no-live) \
	$(NO_BUILDS_ARG)
RENDER_ARGS = $(if $(INPUT),--input "$(INPUT)")

.PHONY: help
help:  ## Show this help
	@printf "Adoption dashboard targets (make -C tools/adoption <target>):\n\n"
	grep -E '^[a-z-]+:.*## ' $(firstword $(MAKEFILE_LIST)) | \
	  awk -F ':.*## ' '{ printf "  %-8s %s\n", $$1, $$2 }'
	printf "\nVariables (see the top of this file): CONFIG DATA_DIR CACHE_DIR BUILD_DIR PRIVATE_DIR\n"
	printf "  RTD_FILE NO_BUILDS ONLY NO_LIVE LIMIT INPUT PORT\n"
	printf "Example: make -C tools/adoption scan ONLY=\"juju-docs\" NO_LIVE=1\n"

.PHONY: scan
scan:  ## Gather the data: list the public RTD projects, then inspect each one
	cd "$(ROOT)"
	$(CLI) detect $(DETECT_ARGS)
	$(CLI) process $(PROCESS_ARGS)

.PHONY: build
build:  ## Regenerate the dashboard page from the collected data
	cd "$(ROOT)"
	$(CLI) render $(RENDER_ARGS)

# Two separate make calls keep the order even with `make -j`.
.PHONY: all
all:  ## Scan, then build (the whole run)
	$(MAKE) scan
	$(MAKE) build

.PHONY: serve
serve:  ## Serve the built dashboard on 127.0.0.1 (PORT, default 8001)
	cd "$(ROOT)"
	site="$(or $(BUILD_DIR),tools/adoption/_build)"
	test -f "$$site/index.html" || { echo "$$site/index.html is missing; run 'make build' first" >&2; exit 1; }
	uv run --only-group adoption python -m http.server --bind 127.0.0.1 --directory "$$site" $(PORT)

.PHONY: sample
sample:  ## Build the dashboard from the committed sample (public projects only)
	cd "$(ROOT)"
	$(CLI) --data-dir "$(SAMPLE_DIR)" render

# Replaces sample/ with a public subset of DATA_DIR (run a full scan first).
.PHONY: sample-refresh
sample-refresh:  ## Replace the sample with a public subset of the collected data
	cd "$(ROOT)"
	$(CLI) sample "$(SAMPLE_DIR)"
	$(MAKE) --no-print-directory -C "$(ROOT)" format-prettier PRETTIER_FILES="$(SAMPLE_DIR)/adoption.json"

.PHONY: test
test:  ## Run the dashboard tests (the slow smoke test needs Chromium)
	cd "$(ROOT)"
	uv run --only-group adoption-test python -m pytest tools/adoption/tests

# Maintainers only, after a Vanilla Framework upgrade: regenerate the vendored
# Vanilla base styles, compressed (one line; prettier and pre-commit skip it).
# Needs Node.js; nothing else in this file does.
.PHONY: vanilla-base
vanilla-base:  ## Regenerate site/vanilla-base.css (needs npm)
	cd "$(ROOT)"
	npm install --no-audit --no-fund
	version=$$(node -p 'JSON.parse(require("fs").readFileSync("node_modules/vanilla-framework/package.json")).version')
	{
	  printf '/* Vanilla Framework %s base styles (vf-base) with the Ulwazi theme settings.\n' "$$version"
	  printf '   Generated by `make -C tools/adoption vanilla-base`; do not edit. */\n'
	  printf '@import "vanilla-framework";\n@import "vanilla-settings";\n@include vf-base;\n' | \
	    node_modules/.bin/sass --stdin --load-path=node_modules \
	      --load-path=ulwazi/theme/ulwazi/assets --no-source-map --quiet-deps \
	      --style=compressed --no-charset
	} > "$(VANILLA_BASE)"
