# ─────────────────────────────────────────────────────────────────────────────
# Grupo DS Car — Makefile
# ─────────────────────────────────────────────────────────────────────────────

COMPOSE = docker compose -f infra/docker/docker-compose.dev.yml
BACKEND  = cd backend/core

.PHONY: dev dev-stop dev-ps dev-logs dev-web dev-kill-ports migrate shell \
        test test-backend test-web lint format typecheck sprint-baseline help

## ─ Desenvolvimento ──────────────────────────────────────────────────────────

dev: ## Sobe todos os serviços Docker + apps em modo dev
	$(COMPOSE) up -d
	@echo "✅  Serviços Docker subindo..."
	@echo "   PostgreSQL : http://localhost:5432"
	@echo "   Redis      : http://localhost:6379"
	@echo "   Django API : http://localhost:8000 (rode: make dev-api)"
	@echo "   DS Car ERP : http://localhost:3001 (rode: make dev-dscar)"

dev-api: ## Inicia o servidor Django
	$(BACKEND) && .venv/bin/python manage.py runserver --settings=config.settings.dev

dev-dscar: ## Inicia o app DS Car ERP (Next.js)
	cd apps/dscar-web && npm run dev

dev-web: ## Mata portas ocupadas e sobe todos os apps Next.js via Turborepo
	@$(MAKE) dev-kill-ports
	npx turbo run dev

dev-kill-ports: ## Mata processos fantasma na porta 3001
	@for port in 3001; do \
		pid=$$(lsof -ti :$$port 2>/dev/null); \
		if [ -n "$$pid" ]; then \
			echo "⚠️  Matando processo $$pid na porta $$port"; \
			kill $$pid 2>/dev/null || true; \
		fi; \
	done
	@echo "✅  Porta 3001 livre"

dev-stop: ## Para todos os serviços Docker
	$(COMPOSE) down

dev-ps: ## Status dos serviços Docker
	$(COMPOSE) ps

dev-logs: ## Logs em tempo real dos serviços Docker
	$(COMPOSE) logs -f

dev-reset: ## Para, remove volumes (limpa banco) e recria tenants
	$(COMPOSE) down -v
	@echo "⚠️  Banco limpo. Rode 'make dev && make dev-seed' para recriar tenants."

dev-seed: ## Cria tenants (public + dscar) — rodar após dev-reset
	@echo "🌱  Criando tenants..."
	@$(COMPOSE) exec -T django python manage.py shell -c "\
from apps.tenants.models import Company, Domain; \
pub, _ = Company.objects.get_or_create(schema_name='public', defaults={'name': 'Paddock Solutions', 'slug': 'public'}); \
Domain.objects.get_or_create(domain='localhost', tenant=pub, defaults={'is_primary': True}); \
dscar, _ = Company.objects.get_or_create(schema_name='tenant_dscar', defaults={'name': 'DS Car Centro Automotivo', 'slug': 'dscar'}); \
Domain.objects.get_or_create(domain='dscar.localhost', tenant=dscar, defaults={'is_primary': True}); \
print('✅  Tenants criados: public + tenant_dscar')"

## ─ Banco de dados ───────────────────────────────────────────────────────────

migrate: ## Roda migrations em todos os tenants (dentro do container Django)
	$(COMPOSE) exec django python manage.py migrate_schemas --settings=config.settings.dev

migrate-shared: ## Roda migrations apenas no schema public (dentro do container)
	$(COMPOSE) exec django python manage.py migrate_schemas --shared --settings=config.settings.dev

shell: ## Django shell com contexto de tenant (dentro do container)
	$(COMPOSE) exec django python manage.py shell --settings=config.settings.dev

## ─ Testes ───────────────────────────────────────────────────────────────────

test: test-backend test-web ## Todos os testes

test-backend: ## Apenas pytest (backend Django), no container com os settings de teste
	$(COMPOSE) exec -e DJANGO_SETTINGS_MODULE=config.settings.test django pytest

test-web: ## Vitest + Playwright (frontend)
	npm run test --workspace=dscar-web

## ─ Qualidade de código ──────────────────────────────────────────────────────

lint: ## ESLint + Black + isort (verificação)
	npm run lint
	$(BACKEND) && .venv/bin/black --check . && .venv/bin/isort --check-only .

format: ## Black + isort (correção automática)
	$(BACKEND) && .venv/bin/black . && .venv/bin/isort .

typecheck: ## mypy + tsc
	$(BACKEND) && .venv/bin/mypy .
	npm run typecheck

gen-api-types: ## Gera tipos TS do schema OpenAPI (Django → dscar-web/src/types/api.d.ts)
	@echo "🔧  Extraindo schema OpenAPI do Django..."
	@$(COMPOSE) exec -T django python manage.py spectacular --format openapi-json 2>/dev/null > /tmp/paddock-schema.json
	@echo "🔧  Gerando tipos TypeScript..."
	@cd apps/dscar-web && npm run gen-api-types
	@echo "✅  Tipos gerados em apps/dscar-web/src/types/api.d.ts"

sprint-baseline: ## Roda baseline de sprint: Django check, coleta pytest e typecheck
	@bash scripts/sprint-baseline.sh

## ─ Setup inicial ────────────────────────────────────────────────────────────

setup: ## Configura o ambiente pela primeira vez
	@echo "🏁 Configurando ambiente Paddock Solutions..."
	@$(MAKE) setup-python
	@$(MAKE) setup-node
	@$(MAKE) dev
	@echo "✅  Ambiente pronto! Rode 'make migrate' para criar o banco."

setup-python: ## Configura o ambiente Python
	@echo "🐍 Configurando Python..."
	cd backend/core && python3 -m venv .venv
	cd backend/core && .venv/bin/pip install --upgrade pip
	cd backend/core && .venv/bin/pip install -r requirements/dev.txt

setup-node: ## Instala dependências Node.js
	@echo "📦 Instalando dependências Node.js..."
	npm install

## ─ Git / Sprint ─────────────────────────────────────────────────────────────

sprint-close: ## Fecha sprint com commits por domínio. Uso: make sprint-close SPRINT=14
	@bash scripts/sprint-close.sh $(SPRINT)

install-hooks: ## Instala git hooks do projeto (pre-commit)
	@cp -f scripts/sprint-close.sh scripts/sprint-close.sh
	@chmod +x .git/hooks/pre-commit
	@echo "✅  Hooks instalados."

## ─ Help ─────────────────────────────────────────────────────────────────────

help: ## Mostra esta mensagem de ajuda
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

.DEFAULT_GOAL := help
