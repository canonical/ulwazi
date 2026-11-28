# Makefile of the Ulwazi adoption dashboard (tools/adoption).
#
# All the automation of the dashboard lives here. The repository's top-level
# Makefile only has aliases with a specific prefix (adoption-scan,
# adoption-build, adoption, adoption-serve, adoption-sample). Both work:
#
#     make adoption-scan                (from the repository root)
#     make -C tools/adoption scan       (the same thing)
#
# This file does not include common.mk (the shared Starcraft Makefile): it
# only drives the dashboard tool. Every recipe runs from the repository root,
# because `python -m tools.adoption` and node_modules/ are found from there,
# so relative paths in the variables below are relative to the repository
# root. See tools/adoption/README.md.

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
#   CACHE_DIR      request cache (default: tools/adoption/.cache)
#   BUILD_DIR      the generated site (default: tools/adoption/_build)
#   CONFIG         configuration file (default: tools/adoption/config.toml)
#   PRIVATE_DIR    local-only proxy candidates (default: tools/adoption/.private);
#                  never inside DATA_DIR or CACHE_DIR
# Detection (scan):
#   RTD_FILE       import projects from a CSV/JSON export, not the RTD API
#   NO_BUILDS      skip the RTD build dates
# Processing (scan):
#   ONLY           inspect only these RTD slugs, e.g. ONLY="juju-docs maas"
#   NO_LIVE        skip the live-site checks
# Both (scan):
#   LIMIT          stop after N projects
#   ONLY and LIMIT make a partial run: adoption.partial.json is written, the
#   real data and the history stay untouched.
# Other:
#   INPUT          the adoption.json that build renders (e.g. a partial one)
#   NO_CSS         build without compiling the SCSS (no Node.js needed)
#   PORT           port of serve (default: 8001)
#   SAMPLE_DATA_DIR  where sample writes its made-up data
#
# An empty value, 0, false and no all mean "off" for the NO_* switches.
OPTIONS := CONFIG DATA_DIR CACHE_DIR BUILD_DIR PRIVATE_DIR RTD_FILE NO_BUILDS ONLY NO_LIVE \
	LIMIT INPUT NO_CSS PORT SAMPLE_DATA_DIR

# Variables set in the environment must not change a run by accident (PORT,
# LIMIT, ... are common names): only the command line and this file count.
$(foreach option,$(OPTIONS),$(if $(filter environment,$(origin $(option))),$(eval undefine $(option))))

PORT ?= 8001
SAMPLE_DATA_DIR ?= tools/adoption/.sample-data

enabled = $(filter-out 0 false no,$(strip $(1)))

CLI = uv run --only-group adoption python -m tools.adoption \
	$(if $(CONFIG),--config "$(CONFIG)") \
	$(if $(DATA_DIR),--data-dir "$(DATA_DIR)") \
	$(if $(CACHE_DIR),--cache-dir "$(CACHE_DIR)") \
	$(if $(BUILD_DIR),--build-dir "$(BUILD_DIR)") \
	$(if $(PRIVATE_DIR),--private-dir "$(PRIVATE_DIR)")

DETECT_ARGS = $(if $(RTD_FILE),--file "$(RTD_FILE)") \
	$(if $(LIMIT),--limit $(LIMIT)) \
	$(if $(call enabled,$(NO_BUILDS)),--no-builds)
PROCESS_ARGS = $(if $(ONLY),--only $(ONLY)) \
	$(if $(LIMIT),--limit $(LIMIT)) \
	$(if $(call enabled,$(NO_LIVE)),--no-live)
RENDER_ARGS = $(if $(INPUT),--input "$(INPUT)") \
	$(if $(call enabled,$(NO_CSS)),--no-css)

# The Sass compiler (an npm package, like Vanilla Framework) compiles the
# dashboard's styles. Installed only when it is missing.
SASS := $(ROOT)/node_modules/.bin/sass

.PHONY: help
help:  ## Show this help
	@printf "Adoption dashboard targets (make -C tools/adoption <target>):\n\n"
	grep -E '^[a-z-]+:.*## ' $(firstword $(MAKEFILE_LIST)) | \
	  awk -F ':.*## ' '{ printf "  %-8s %s\n", $$1, $$2 }'
	printf "\nVariables (see the top of this file): CONFIG DATA_DIR CACHE_DIR BUILD_DIR PRIVATE_DIR\n"
	printf "  RTD_FILE NO_BUILDS ONLY NO_LIVE LIMIT INPUT NO_CSS PORT\n"
	printf "Example: make -C tools/adoption scan ONLY=\"juju-docs\" NO_LIVE=1\n"

.PHONY: scan
scan:  ## Gather the data: list the public RTD projects, then inspect each one
	cd "$(ROOT)"
	$(CLI) detect $(DETECT_ARGS)
	$(CLI) process $(PROCESS_ARGS)

.PHONY: build
build: $(if $(call enabled,$(NO_CSS)),,$(SASS))  ## Regenerate the dashboard page from the collected data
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
	$(CLI) serve --port $(PORT)

.PHONY: sample
sample: $(SASS)  ## Build the dashboard from made-up sample data (the real data is untouched)
	cd "$(ROOT)"
	PYTHONPATH=. uv run --only-group adoption python tests/adoption_samples.py "$(SAMPLE_DATA_DIR)"
	$(CLI) --data-dir "$(SAMPLE_DATA_DIR)" render

$(SASS):
	cd "$(ROOT)"
	command -v npm > /dev/null || { echo "npm is required to compile the dashboard styles (or use NO_CSS=1)."; exit 1; }
	npm install --no-audit --no-fund
