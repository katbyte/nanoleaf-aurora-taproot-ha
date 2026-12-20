# plain `make` runs every check CI runs
.DEFAULT_GOAL := check
# recipes use bash for pipefail support (ubuntu's default sh is dash)
SHELL := /bin/bash

# the Python checks run from a venv made from requirements_test.txt, the one file dependabot keeps up to date; CI builds the same venv.
# The Python version is in .python-version, which CI reads too.
PYTHON=python$(shell cat .python-version)
VENV=.venv
PY=$(VENV)/bin/python
VENV_DONE=$(VENV)/.installed

# the other tools live in .tools (gitignored) at the versions pinned here, as in the other katbyte repos; dependabot cannot bump these
TOOLS_BIN=.tools/bin
CURL=curl -sSfL --retry 5 --retry-delay 2 --retry-all-errors
ACTIONLINT_VERSION=1.7.12
BIOME_VERSION=2.6.11
MARKDOWNLINT_CLI2_VERSION=0.23.2
SHELLCHECK_VERSION=v0.12.0
TYPOS_VERSION=v1.53.0
YAMLLINT_VERSION=1.38.0
ZIZMOR_VERSION=v1.33.1
ACTIONLINT=$(TOOLS_BIN)/actionlint
BIOME=$(TOOLS_BIN)/biome
MARKDOWNLINT=$(TOOLS_BIN)/markdownlint-cli2
SHELLCHECK=$(TOOLS_BIN)/shellcheck
TYPOS=$(TOOLS_BIN)/typos
YAMLLINT=$(TOOLS_BIN)/yamllint
ZIZMOR=$(TOOLS_BIN)/zizmor

CARD=custom_components/nanoleaf_aurora/frontend/nanoleaf-aurora-card.js
MARKDOWN_INPUTS='*.md' '.github/**/*.md'
COVERDIR=.coverage-report
# CI fails when the tests cover less than this much of the integration
COVER_MIN=80

$(VENV_DONE): requirements_test.txt
	@echo "==> installing the test requirements into $(VENV)..."
	@[ -x $(PY) ] || $(PYTHON) -m venv $(VENV)
	@$(PY) -m pip install -q -r requirements_test.txt && touch $@

$(ACTIONLINT): makefile
	@echo "==> downloading actionlint $(ACTIONLINT_VERSION)..."
	@mkdir -p $(TOOLS_BIN)
	@os=$$(uname | tr 'A-Z' 'a-z'); arch=$$(uname -m); [ "$$arch" = "x86_64" ] && arch=amd64; [ "$$arch" = "aarch64" ] && arch=arm64; $(CURL) "https://github.com/rhysd/actionlint/releases/download/v$(ACTIONLINT_VERSION)/actionlint_$(ACTIONLINT_VERSION)_$${os}_$${arch}.tar.gz" | tar -xz -O actionlint > $@ && chmod +x $@

$(BIOME): makefile
	@echo "==> downloading biome $(BIOME_VERSION)..."
	@mkdir -p $(TOOLS_BIN)
	@case "$$(uname)" in Darwin) os=darwin;; *) os=linux;; esac; arch=$$(uname -m); [ "$$arch" = "x86_64" ] && arch=x64; [ "$$arch" = "aarch64" ] && arch=arm64; $(CURL) -o $@ "https://github.com/biomejs/biome/releases/download/%40biomejs%2Fbiome%40$(BIOME_VERSION)/biome-$$os-$$arch" && chmod +x $@

$(MARKDOWNLINT): makefile
	@command -v npm >/dev/null || (echo "npm is required to install markdownlint-cli2 (macOS: brew install node; Debian/Ubuntu: apt install npm)" && exit 1)
	@echo "==> installing markdownlint-cli2 $(MARKDOWNLINT_CLI2_VERSION) into .tools/npm..."
	@mkdir -p $(TOOLS_BIN)
	@npm install --silent --no-audit --no-fund --prefix .tools/npm markdownlint-cli2@$(MARKDOWNLINT_CLI2_VERSION) && ln -sf ../npm/node_modules/.bin/markdownlint-cli2 $@

$(SHELLCHECK): makefile
	@echo "==> downloading shellcheck $(SHELLCHECK_VERSION)..."
	@mkdir -p $(TOOLS_BIN)
	@os=$$(uname | tr 'A-Z' 'a-z'); arch=$$(uname -m); [ "$$arch" = "arm64" ] && arch=aarch64; $(CURL) "https://github.com/koalaman/shellcheck/releases/download/$(SHELLCHECK_VERSION)/shellcheck-$(SHELLCHECK_VERSION).$$os.$$arch.tar.xz" | tar -xJ -O shellcheck-$(SHELLCHECK_VERSION)/shellcheck > $@ && chmod +x $@

$(TYPOS): makefile
	@echo "==> downloading typos $(TYPOS_VERSION)..."
	@mkdir -p $(TOOLS_BIN)
	@case "$$(uname)" in Darwin) target=apple-darwin;; *) target=unknown-linux-musl;; esac; arch=$$(uname -m); [ "$$arch" = "arm64" ] && arch=aarch64; $(CURL) "https://github.com/crate-ci/typos/releases/download/$(TYPOS_VERSION)/typos-$(TYPOS_VERSION)-$$arch-$$target.tar.gz" | tar -xz -O ./typos > $@ && chmod +x $@

$(YAMLLINT): makefile
	@echo "==> installing yamllint $(YAMLLINT_VERSION) into .tools/venv..."
	@mkdir -p $(TOOLS_BIN)
	@python3 -m venv .tools/venv && .tools/venv/bin/pip install -q yamllint==$(YAMLLINT_VERSION) && ln -sf ../venv/bin/yamllint $@

$(ZIZMOR): makefile
	@echo "==> downloading zizmor $(ZIZMOR_VERSION)..."
	@mkdir -p $(TOOLS_BIN)
	@case "$$(uname)" in Darwin) target=apple-darwin;; *) target=unknown-linux-gnu;; esac; arch=$$(uname -m); [ "$$arch" = "arm64" ] && arch=aarch64; $(CURL) "https://github.com/zizmorcore/zizmor/releases/download/$(ZIZMOR_VERSION)/zizmor-$$arch-$$target.tar.gz" | tar -xz -O zizmor > $@ && chmod +x $@

# a download that fails part way must not leave a truncated binary that later looks up to date
.DELETE_ON_ERROR:

help: ## Show this help
	@awk 'BEGIN {FS = ":.*##"; printf "Usage: make \033[36m<target>\033[0m\n"} /^[a-zA-Z0-9_-]+:.*?##/ { printf "  \033[36m%-16s\033[0m%s\n", $$1, $$2 } /^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5) }' $(MAKEFILE_LIST)

tools: $(VENV_DONE) $(ACTIONLINT) $(BIOME) $(MARKDOWNLINT) $(SHELLCHECK) $(TYPOS) $(YAMLLINT) $(ZIZMOR) ## Install every pinned tool

check: lint test jslint typos markdownlint shellcheck actionlint yamllint zizmor ## Run every check CI runs, but CodeQL and Home Assistant's own

##@ Python
fmt: $(VENV_DONE) ## Format the Python and apply ruff's fixes
	@$(PY) -m ruff format .
	@$(PY) -m ruff check --fix .

lint: $(VENV_DONE) ## Check the Python with ruff (every rule, less those pyproject.toml says) and mypy (strict)
	@echo "==> Checking the Python with ruff..."
	@$(PY) -m ruff check .
	@$(PY) -m ruff format --check .
	@echo "==> Checking types with mypy..."
	@$(PY) -m mypy

test: $(VENV_DONE) ## Run the tests, against fake controllers only
	@$(PY) -m pytest -q

cover: $(VENV_DONE) ## Run the tests with coverage, and fail below COVER_MIN percent
	@rm -rf $(COVERDIR) && mkdir -p $(COVERDIR)
	@$(PY) -m pytest -q --cov=custom_components/nanoleaf_aurora --cov-branch --cov-report=term --cov-report=json:$(COVERDIR)/coverage.json --cov-report=markdown:$(COVERDIR)/coverage.md --cov-fail-under=$(COVER_MIN)

##@ Everything else
jslint: $(BIOME) ## Check the card with biome (config in biome.jsonc) and node
	@echo "==> Checking the card..."
	@node --check $(CARD)
	@$(BIOME) lint $(CARD)

typos: $(TYPOS) ## Check all files for spelling mistakes (config in .typos.toml)
	@echo "==> Checking for typos..."
	@$(TYPOS)

typos-fix: $(TYPOS) ## Fix spelling mistakes typos finds
	@$(TYPOS) --write-changes

markdownlint: $(MARKDOWNLINT) ## Check the markdown (config in .markdownlint.yml)
	@echo "==> Checking markdown with markdownlint..."
	@$(MARKDOWNLINT) $(MARKDOWN_INPUTS)

shellcheck: $(SHELLCHECK) ## Check the shell scripts
	@echo "==> Checking shell scripts with shellcheck..."
	@$(SHELLCHECK) scripts/*.sh

actionlint: $(ACTIONLINT) $(SHELLCHECK) ## Check the workflows with actionlint, and shellcheck on their run blocks
	@echo "==> Checking workflows with actionlint..."
	@$(ACTIONLINT) -shellcheck=$(SHELLCHECK)

yamllint: $(YAMLLINT) ## Check the YAML (config in .yamllint.yml)
	@echo "==> Checking YAML files with yamllint..."
	@$(YAMLLINT) -s .

zizmor: $(ZIZMOR) ## Audit the workflows for security problems
	@echo "==> Auditing workflows with zizmor..."
	@$(ZIZMOR) .

.PHONY: help tools check fmt lint test cover jslint typos typos-fix markdownlint shellcheck actionlint yamllint zizmor
