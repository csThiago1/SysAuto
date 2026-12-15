# Base de testes — o que ficou depois da limpeza (14/12/2026)

Suíte do backend: **1817 passando, 0 falhando, 7 xfail(strict)**, ~95 s (`pytest --create-db`
com as variáveis do CI). Antes: 321 falhas e 4h25 por rodada no CI.

Nenhum teste foi apagado. Cada xfail é `strict=True`: se o comportamento mudar, o teste quebra e
pede para tirar a marca.

## Pendências reais (xfail)

| Teste | O que é | Decisão / próximo passo |
|---|---|---|
| `persons/tests/test_serializers_lgpd.py` (2) | O serializer "mascarado" devolve o CPF aberto em `value` para todo usuário autenticado (desde 4c436941, 07/05/2026, "unmask PII for staff"). | **Decisão do Thiago (LGPD):** manter CPF aberto para a equipe ou voltar a mascarar. |
| `parts_catalog/tests/test_models.py::test_unique_constraint_same_part_make_model_source` | `uq_part_app_ref_make_model_source` não barra duplicata com `model=None` (NULL é distinto no Postgres). | Bug. Corrigir com `nulls_distinct=False` + migration que remova duplicatas antes. |
| `signatures/tests/test_signatures.py::test_capture_emits_event` | `SignatureService.capture` nunca gravou o evento `SIGNATURE_CAPTURED` na OS (teste veio do port ab986c10). | Produto: a timeline da OS deve mostrar a assinatura? |
| `tests/test_auth_flows.py::TestKeycloakJWTMockedJWKS` (3) | `KeycloakJWTAuthentication` é DEPRECATED, saiu do dev; produção na VM usa só NativeJWT. | Remover o backend do Keycloak e esses testes juntos. |

## O que mudou na base (resumo)

- `config/settings/test.py`: cache LocMem, sem throttle, hasher MD5, chave Fernet própria,
  middleware de tenant que lê `X-Tenant-Domain` como em produção, autenticação NativeJWT + DevJWT
  como em dev, `PRICING_API_ENABLED = True`.
- `apps/tests/base.py`: `TenantTestCase` reaproveita o schema `test` entre classes, roda
  `setUpTestData` e volta ao schema do tenant a cada teste. `conftest.py` raiz: fixtures
  `tenant_schema`/`tenant` para testes pytest.
- Rotas do motor de precificação: `if DEBUG` → `if PRICING_API_ENABLED` (falso em produção).
- Bugs de produção corrigidos no caminho: chaves de cache do dashboard/catálogo/compras por tenant;
  `/pricing/fornecedores/` responde 410 em vez de 403.
