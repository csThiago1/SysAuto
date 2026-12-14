# Base de Testes — Plano de Implementação

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A suíte do backend roda em minutos, sai verde no CI do GitHub e dá o mesmo resultado no container local e no CI, para servir de rede de segurança às Ondas 1 a 4 da auditoria.

**Architecture:** O plano ataca as causas raiz achadas na investigação de 26/10/2026, sem corrigir teste a teste:
- uma base de teste do projeto, montada sobre o `FastTenantTestCase`, que também liga o atomic de classe e o `setUpTestData`;
- settings de teste usados nos dois ambientes;
- correções pontuais por padrão.

O que sobrar depois disso é tratado causa por causa, a partir da lista real de falhas.

**Tech Stack:** Django 5.0.10, django-tenants 3.6.1, pytest 8.3 + pytest-django 4.9, GitHub Actions, Postgres 16 + pgvector, Redis 7.

**Spec:** não há spec de produto. Os requisitos vêm do pedido do dono ("Vamos fazer", com a base de testes antes das ondas) e da investigação, que está nos três relatórios copiados para o workspace da execução, em `.superpowers/sdd/2026-10-26-base-de-testes/` (`inv-slowness.md`, `inv-ci.md`, `inv-patterns.md`). As causas e os números abaixo foram copiados deles.

## Situação de partida

A suíte tem 1.579 testes. No ponto `05b1b0e` havia 276 falhas (277 no fim do PR #25). No container, a suíte completa leva cerca de 3 h.
- **O CI não roda nenhum teste.** O `backend-ci.yml` não define `FIELD_ENCRYPTION_KEY`, e o `encrypted_model_fields` quebra no import. O serviço do CI é `postgres:16`, que não tem pgvector; o `pricing_catalog` 0001 cria a extensão `vector`.
- **Lentidão:** são 227 classes `TenantTestCase`. Cada uma roda `migrate_schemas` no public, cria e migra o schema `test` do zero (~190 migrations) e o dropa no fim, o que dá ~45 s por classe.
- **P1:** cerca de 70 testes usam model de TENANT_APPS com `TestCase` ou `django_db` no schema public e dão "relation does not exist". Estão em `hr/tests/test_models.py`, nos `test_models_lgpd.py`, `test_serializers_lgpd.py` e `test_etl_persons.py` de `persons/tests/`, em `signatures/tests/test_signatures.py` e em `apps/tests/test_service_connectivity.py`.
- **P2:** 73 testes de `service_orders` dependem de `setUpTestData`, que nunca roda: o `TenantTestCase.setUpClass` do django-tenants não chama `super()`. São `test_calendar`, `test_complement`, `test_financial_summary`, `test_history_logging`, `test_overdue`, `test_override` e `test_parts_labor`. O `@override_settings` de classe é ignorado pelo mesmo motivo (`test_photos.py:27`).
- **P3:** os testes usam o cache real do Redis. As chaves `dashboard:manager` (`service_orders/views/dashboard.py:87`), `service_catalog:active` (`views/catalog.py:51`) e `dashboard:compras` (`purchasing/views.py:855`) não levam o tenant, o que é **também um bug de produção** (vazam dados entre tenants).
- **P4:** o container roda com `config.settings.dev`, porque a env vence o ini, e o CI roda com `config.settings.test`. Os resultados divergem: Celery não é eager no container, e `test_auth_flows` depende do `DevJWTAuthentication`.
- **P5:** cerca de 16 testes chamam código renomeado.
  - `fiscal/tests/test_tasks.py`: a assinatura de `poll_fiscal_document` mudou, e ele importa `_map_focus_status`, que não existe mais.
  - `insurers/tests/test_tenant_profile.py:31` usa `tenant_profile`, mas o accessor agora é `tenant_profiles`.
  - `imports/tests/test_services.py:88,107,137` faz patch em `apps.cilia.sources.cilia_client`; o alvo agora é `apps.cilia.client`.
  - `signatures/tests/test_signatures.py` usa `person_type`, `os_number` e `vehicle_plate`, que viraram `number` e `plate`.
  - `service_orders/tests/test_history_logging.py` chama `/api/service-orders/`, sem o `/v1`.
- **P6a:** `config/urls.py:56-69` só registra as rotas de pricing com `settings.DEBUG`, e o pytest-django desliga o DEBUG. São cerca de 59 testes com 404.
- **P6b:** alguns testes usam um host que não é o do domínio de teste. É o caso de `SERVER_NAME="dscar.localhost"` e dos testes sem host em `parts_catalog/tests/test_views.py`.
- **P6c:** a fixture `tenant` do fiscal (`fiscal/tests/conftest.py`) não dropa o schema `test_fiscal` e usa `transactional_db`. Por isso ~17 testes dão IntegrityError no CNPJ único.
- **Mais:** `accounting` tem 31 falhas que os padrões acima não explicam. A Task 7 trata isso, junto com o resto da lista real.

## Global Constraints

- **Branch:** `fix/dscar-base-de-testes`, a partir de `main` depois do merge dos PRs #24 e #25.
- **Comando de teste** nas tasks:
  - `docker exec -e DJANGO_SETTINGS_MODULE=config.settings.test paddock_django timeout 1800 pytest <paths> -q -p no:cacheprovider -o addopts=""`;
  - só os arquivos e apps tocados;
  - nunca a suíte inteira dentro de uma task antes da Task 2, nunca em segundo plano.
  - Depois da Task 2, a suíte inteira cabe em `timeout 3600`.
- **Nada de esconder falha:**
  - um teste só pode virar `xfail` com `strict=True` e com uma razão que nomeie o bug real e onde ele vai ser corrigido (qual Onda);
  - `skip` só para dependência de ambiente que não existe no teste;
  - nunca apagar um teste para passar.
- **Escopo de produção:** código de produção só muda para corrigir um bug que um teste revela e que caiba na task. A exceção é a chave de cache por tenant (Task 6). Bug maior vira `xfail(strict=True)` com a razão, e é anotado para a onda dona.
- **Backend:** type hints, logger, sem raw SQL em produção (em teste, só onde a task disser), Black (linha 100) e isort nos arquivos tocados.
- **Commits:** Conventional Commits em PT-BR, no imperativo. A mensagem termina com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Vazamento entre classes depois da base Fast.** Uma classe que grava algo fora do atomic (por exemplo `GlobalUser` em `setUpClass` com `super()`) contamina as classes seguintes. A Task 2 prova o isolamento com um teste.
2. **`setUpTestData` revivido:** as 10 classes podem mostrar falhas reais que estavam escondidas atrás do AttributeError. Elas viram falha conhecida, nunca são silenciadas.
3. **Divergência container × CI:** depois da Task 1, a mesma lista de falhas tem de aparecer nos dois. A Task 8 compara as duas listas.
4. **Chave de cache por tenant:** o dashboard de um tenant não pode ler o de outro. A Task 6 prova isso com dois schemas.
5. **CI verde por motivo honesto:** cada `xfail` ou `skip` novo aparece listado no PR, com a razão.

---

### Task 1: Settings de teste únicos e linha de base

**Files:**
- Modify: `backend/core/config/settings/test.py`:
  - `FIELD_ENCRYPTION_KEY = config("FIELD_ENCRYPTION_KEY", default=Fernet.generate_key().decode())` (chave descartável, nunca fixa no repositório);
  - `CACHES` com LocMem;
  - `REST_FRAMEWORK` sem `DEFAULT_THROTTLE_CLASSES`;
  - `PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]`;
  - `CELERY_TASK_ALWAYS_EAGER = True` e `CELERY_TASK_EAGER_PROPAGATES = True` (conferir se já existem).
- Modify:
  - `backend/core/pyproject.toml`: `addopts = "--tb=short -q"` (hoje `-v` e `-q` se anulam);
  - `Makefile`: `test-backend` passa a ser `docker compose ... exec -e DJANGO_SETTINGS_MODULE=config.settings.test django pytest`.
- Create: `backend/core/conftest.py`, com um `cache.clear()` autouse por teste.
- Test:
  - `apps/tests/test_settings_test.py`: `settings.CACHES` é LocMem, a chave Fernet é válida e o throttle está desligado;
  - a linha de base de falhas sob `config.settings.test` é gravada em `docs/superpowers/plans/2026-10-26-base-de-testes-baseline.txt`.

- [ ] **Step 1:** escrever `test_settings_test.py`, ver falhar e implementar os settings.
- [ ] **Step 2:** gravar a linha de base, com uma linha por id de teste que falha, rodando app por app sob `config.settings.test` (cada app com `timeout 3600`). Esta é a régua do plano: nenhuma task pode acrescentar ids a ela.
- [ ] **Step 3: Commit** `test(dscar): settings de teste únicos para container e CI`

### Task 2: Base de teste do projeto sobre FastTenantTestCase

**Files:**
- Create: `backend/core/apps/tests/base.py`, com a classe `TenantTestCase(FastTenantTestCase)`:
  - `get_test_schema_name()` devolve `"test"`;
  - `get_test_tenant_domain()` devolve `"tenant.test.com"`;
  - `setUpClass` chama `FastTenantTestCase.setUpClass.__func__(cls)` e depois `TestCase.setUpClass.__func__(cls)`, o que liga o atomic de classe, o `setUpTestData` e o `override_settings` de classe;
  - `tearDownClass` chama `TestCase.tearDownClass.__func__(cls)` e depois `connection.set_schema_to_public()`.
- Modify: os 108 arquivos com `from django_tenants.test.cases import TenantTestCase` passam a importar `from apps.tests.base import TenantTestCase`, num único commit, com sed. Inclui as bases intermediárias (`accounting/tests/base.py`, `hr/tests/test_employee_views.py`, `budgets/tests/test_views.py` e outras).
- Test: `apps/tests/test_base_case.py`.
  - `test_setup_test_data_roda`: um atributo criado em `setUpTestData` existe.
  - `test_override_settings_de_classe_vale`.
  - `test_isolamento_entre_classes`: duas classes; a primeira grava um `GlobalUser` em `setUpTestData`, e a segunda não o vê.
  - `test_mesmo_schema_reaproveitado`.

- [ ] **Step 1:** escrever `test_base_case.py`, ver falhar, criar a base e aplicar o sed.
- [ ] **Step 2:** conferir que nenhum `from django_tenants.test.cases import TenantTestCase` sobrou (`rg`).
- [ ] **Step 3: Medir.** Antes e depois, rode `time` de `pytest apps/service_orders`. O esperado é cair de horas para minutos. Registre os dois números no commit.
- [ ] **Step 4:** rodar os apps com mais classes Tenant (`service_orders`, `inventory`, `accounting`).
  - As falhas do P2 somem ou viram falha real.
  - Uma falha real revelada é corrigida, se for de teste, ou vira `xfail(strict=True, reason="bug: …; Onda N")`.
  - Nenhum id novo entra na linha de base.
- [ ] **Step 5: Commit** `test(dscar): base de teste com tenant reaproveitado e setUpTestData funcionando`

### Task 3: Testes de model de tenant fora do schema public (P1)

**Files:**
- Modify:
  - `apps/hr/tests/test_models.py`;
  - `apps/persons/tests/test_models_lgpd.py`, `test_serializers_lgpd.py` e `test_etl_persons.py`;
  - `apps/signatures/tests/test_signatures.py`;
  - `apps/tests/test_service_connectivity.py`.
- Test: os próprios arquivos.

**O que fazer:**
- **Classes:** a base passa a ser `apps.tests.base.TenantTestCase`.
- **Testes pytest:** usam uma fixture de tenant de sessão em `backend/core/conftest.py`, chamada `tenant_schema`, que reaproveita o tenant `test` da base. A fixture faz `connection.set_tenant` e, no fim, volta para o public.
- **`test_service_connectivity`:** os testes que exigem o schema `tenant_dscar` passam a usar o tenant de teste. Os que conferem o modo eager do Celery passam a afirmar o `settings.test`.

- [ ] **Step 1:** corrigir os arquivos e rodar cada um. Os ~70 ids do P1 saem da linha de base.
- [ ] **Step 2: Commit** `test(dscar): testes de model de tenant rodam no schema do tenant`

### Task 4: Rotas de pricing, host do tenant e fixture do fiscal (P6a, P6b, P6c)

**Files:**
- Modify:
  - `backend/core/config/urls.py:56-69`: a condição deixa de ser `settings.DEBUG` e passa a ser `settings.PRICING_API_ENABLED`;
  - `config/settings/base.py`: `PRICING_API_ENABLED = config("PRICING_API_ENABLED", default=False, cast=bool)`;
  - `dev.py` e `test.py`: `PRICING_API_ENABLED = True`.
- Modify: os testes com `SERVER_NAME="dscar.localhost"` (`test_calendar`, `test_complement`, `test_financial_summary` e `test_overdue`) e os sem host (`parts_catalog/tests/test_views.py`, `test_history_logging`) passam a usar `self.domain.domain`.
- Modify: `apps/fiscal/tests/conftest.py`. O tenant `test_fiscal` passa a ter escopo de sessão, com `db` no lugar de `transactional_db`. O desenho está em `inv-slowness.md` §3.
- Test: os arquivos tocados.

- [ ] **Step 1:** fazer as mudanças e rodar `pricing_catalog`, `pricing_engine`, `pricing_profile`, `parts_catalog`, `fiscal` e os 4 de `service_orders`.
- [ ] **Step 2: Commit** `test(dscar): rotas de pricing por setting, host do tenant e fixture do fiscal`

### Task 5: Testes que chamam código renomeado (P5) e autenticação por ambiente (P4/P6d)

**Files:**
- Modify:
  - `apps/fiscal/tests/test_tasks.py`: a assinatura atual de `poll_fiscal_document(document_id, tenant_schema)`. O teste de `_map_focus_status` passa a testar a função que substituiu essa, se houver; se não houver, ele é removido, e o motivo vai no commit;
  - `apps/insurers/tests/test_tenant_profile.py`: o accessor `tenant_profiles`.
- Modify:
  - `apps/imports/tests/test_services.py`: o alvo do patch vira `apps.cilia.client.CiliaClient`;
  - `apps/signatures/tests/test_signatures.py`: os campos `number` e `plate`, e o `person_type`, que agora é uma property;
  - `test_history_logging.py`: as URLs com `/api/v1/`.
- Modify: `apps/tests/test_auth_flows.py`. Os testes que dependem do `DevJWTAuthentication` usam `override_settings` com a classe de autenticação que testam, para rodar igual sob o `settings.test`.
- Test: os arquivos tocados.

- [ ] **Step 1:** corrigir e rodar cada arquivo.
- [ ] **Step 2: Commit** `test(dscar): testes atualizados para as assinaturas e rotas atuais`

### Task 6: Chave de cache por tenant (bug de produção do P3)

**Files:**
- Modify:
  - `apps/service_orders/views/dashboard.py:87-94`;
  - `apps/service_orders/views/catalog.py:51-56`;
  - `apps/purchasing/views.py:855`.

  As chaves passam a incluir `connection.schema_name`, como em `dashboard:manager:{schema}`. Faça um `rg "cache\.(get|set)\(" apps` e corrija toda chave que dependa de dados do tenant sem levar o schema.
- Test: `apps/service_orders/tests/test_cache_por_tenant.py`. Com dois tenants (o de teste e um segundo, criado no teste), o dashboard do segundo não lê o valor em cache do primeiro. Para o catálogo de serviços, o teste vai no arquivo do catálogo.

- [ ] **Step 1:** escrever o teste e ver falhar (o segundo tenant lê o valor do primeiro).
- [ ] **Step 2:** corrigir as chaves e rodar o teste.
- [ ] **Step 3: Commit** `fix(dscar): chaves de cache do dashboard e do catálogo isoladas por tenant`

### Task 7: Falhas restantes, causa por causa

**Files:** definidos pela lista. Ela é a diferença entre a linha de base da Task 1 e o resultado depois das Tasks 2 a 6, incluindo as 31 falhas de `accounting`.

**O que fazer:**
1. Rodar a suíte inteira, que depois da Task 2 cabe em `timeout 3600`.
2. Agrupar as falhas restantes pela primeira linha do erro.
3. Atacar cada grupo pela causa raiz, seguindo `superpowers:systematic-debugging`.
4. Cada grupo termina corrigido (teste ou bug pequeno de produção) ou em `xfail(strict=True, reason="bug: … — Onda N")`.

- [ ] **Step 1:** gravar a lista agrupada em `docs/superpowers/plans/2026-10-26-base-de-testes-restantes.md`, com grupo, contagem, causa e destino.
- [ ] **Step 2:** corrigir grupo por grupo, com um commit por grupo, até a suíte ficar verde, contando os `xfail` declarados.
- [ ] **Step 3: Commit final** `test(dscar): suíte do backend verde com as pendências reais declaradas`

### Task 8: CI do backend rodando e verde

**Files:**
- Modify: `.github/workflows/backend-ci.yml`.
  - O serviço Postgres passa a usar a imagem `pgvector/pgvector:pg16`.
  - As variáveis viram `DB_HOST`, `DB_USER`, `DB_PASSWORD` e `DB_NAME`. O `DATABASE_URL`, que ninguém lê, sai.
  - O `FIELD_ENCRYPTION_KEY` vem do default gerado no `test.py`, sem passo extra.
  - O job ganha `timeout-minutes: 45`.
  - O comando passa a ser `pytest --create-db`.
  - O `pytest-xdist` (`-n auto`) entra no `requirements/dev.txt` só se a suíte passar com ele. Senão, fica de fora, e o motivo vai no commit.
- Test: o próprio CI no PR.

- [ ] **Step 1:** ajustar o workflow, fazer o push e abrir o PR contra `main`. O check Pytest tem de sair verde.
- [ ] **Step 2:** comparar a lista de falhas do CI com a do container (Review Focus 3). Elas têm de ser iguais, ou seja, nenhuma.
- [ ] **Step 3: Commit** `ci(dscar): pytest do backend roda no CI com pgvector e settings de teste`
