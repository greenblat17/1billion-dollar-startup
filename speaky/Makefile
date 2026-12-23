UV_VERSION := 0.7.8
PYTHON_VERSION := $(shell cat agent/.python-version)

.DEFAULT_GOAL := verify
.PHONY: verify verify-core verify-agent verify-fixtures audit

verify verify-core verify-agent verify-fixtures audit:
	@test "$$(uv --version | cut -d ' ' -f 2)" = "$(UV_VERSION)" || { echo "Install uv $(UV_VERSION) (see README.md)."; exit 1; }
	uv run --no-project --python $(PYTHON_VERSION) python verification/check.py $@
