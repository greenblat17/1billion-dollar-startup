UV_VERSION := 0.7.8
PYTHON_VERSION := $(shell cat agent/.python-version)

.DEFAULT_GOAL := verify
.PHONY: generate verify verify-core verify-frontend verify-boundaries verify-agent verify-fixtures audit

generate verify verify-core verify-frontend verify-boundaries verify-agent verify-fixtures audit:
	@test "$$(uv --version | cut -d ' ' -f 2)" = "$(UV_VERSION)" || { echo "Install uv $(UV_VERSION) (see README.md)."; exit 1; }
	uv run --no-project --python $(PYTHON_VERSION) python verification/check.py $@

.PHONY: env up health logs down smoke

env:
	@set -eC; umask 077; while IFS= read -r line; do \
		case "$$line" in *=) value=$$(openssl rand -hex 32); line="$$line$$value";; esac; \
		printf '%s\n' "$$line"; \
	done < .env.example > .env

up:
	docker compose up -d --build

health:
	docker compose ps -a
	@curl -fsS --retry 10 --retry-all-errors --retry-delay 1 "http://$$(docker compose port agent 8000)/health/ready"
	@curl -fsS --retry 10 --retry-all-errors --retry-delay 1 "http://$$(docker compose port core 8080)/health/ready"

logs:
	docker compose logs --tail 80

down:
	docker compose down

smoke:
	uv run --no-project --python $(PYTHON_VERSION) python infra/smoke.py
