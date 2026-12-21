# LLMGate — comandos del proyecto (sin red ni gasto en `check`).
SHELL := /usr/bin/env bash
.SHELLFLAGS := -euo pipefail -c
.DEFAULT_GOAL := help

HAS_PY  := $(wildcard pyproject.toml)
HAS_WEB := $(wildcard web/package.json)
HAS_COMPOSE := $(wildcard docker-compose.yml)

.PHONY: help check smoke structure lint format-check test web-check web-install contract panel-static release-check migrate project-key import-runs export-panel

help: ## Muestra los comandos disponibles
	@grep -hE '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

check: structure lint format-check test web-check ## Lint + formato + tests + estructura (sin red, 0 €)
	@echo "make check: OK"

structure: ## Comprobaciones de esqueleto e higiene de secretos
	@scripts/check_skeleton.sh
	@uv run --frozen python scripts/check_public_docs.py

lint: ## ruff check (desde Fase 1)
ifneq ($(HAS_PY),)
	uv run ruff check .
else
	@echo "lint: sin pyproject.toml (Fase 0), se omite"
endif

format-check: ## ruff format --check (desde Fase 1)
ifneq ($(HAS_PY),)
	uv run ruff format --check .
else
	@echo "format-check: sin pyproject.toml (Fase 0), se omite"
endif

test: ## pytest (desde Fase 1)
ifneq ($(HAS_PY),)
	uv run pytest -q
else
	@echo "test: sin pyproject.toml (Fase 0), se omite"
endif

web-check: ## Contrato, lint, tipos y build del panel (sin red)
ifneq ($(HAS_WEB),)
	@test -d web/node_modules || { echo "web-check: ejecuta antes 'make web-install'" >&2; exit 1; }
	scripts/check_types.sh
	cd web && npm run lint && npm run typecheck && npm run build
else
	@echo "web-check: sin web/ (antes de Fase 3), se omite"
endif

web-install: ## Instala las dependencias fijadas del panel (usa la red)
	npm ci --prefix web --ignore-scripts

contract: ## Regenera el contrato y los tipos del panel (cambio deliberado; ruta protegida)
	uv run python scripts/contract.py contracts
	scripts/check_types.sh --write

smoke: structure ## Smoke real determinista (local, 0 €)
ifneq ($(HAS_COMPOSE),)
	@scripts/smoke.sh
else
	@echo "smoke: sin docker-compose.yml todavía"
endif

migrate: ## Aplica las migraciones de Alembic sobre la base llmgate
	docker compose --profile migrate run --build --rm migrate

KEYS_DIR ?= .keys
OUT ?= dist/panel-export.json

project-key: ## Crea una clave virtual de proyecto registrada en budgets
	@PROJECT="$(PROJECT)" PROVENANCE="$(PROVENANCE)" BUDGET="$(BUDGET)" PERIOD="$(PERIOD)" MODELS="$(MODELS)" KEYS_DIR="$(KEYS_DIR)" scripts/project_key.sh

import-runs: ## Importa informes del Eval Gate y del experimento en eval_runs
	@scripts/tools.sh import-runs

export-panel: ## Exporta el JSON estático del panel (OUT=dist/panel-export.json)
	@scripts/tools.sh export-panel --out "$(OUT)"

panel-static: ## Compila el panel en modo estático y copia dist/panel-export.json a web/dist/
	@test -f dist/panel-export.json || { echo "panel-static: falta dist/panel-export.json. Ejecuta antes 'make export-panel'." >&2; exit 1; }
	@test -d web/node_modules || { echo "panel-static: ejecuta antes 'make web-install'" >&2; exit 1; }
	VITE_DATA_SOURCE=static npm run build --prefix web
	cp dist/panel-export.json web/dist/panel-export.json
	cp deploy/vercel.json web/dist/vercel.json

release-check: panel-static ## Verifica dist/release/ (huellas, vercel.json, contrato y compilación limpia) sin red
	uv run --frozen python scripts/release_check.py --built web/dist
