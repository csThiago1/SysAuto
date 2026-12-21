# Contas a Pagar — entrega 1 (importação do findscar, dia a dia, conta da nota recebida)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O financeiro passa a usar só o ERP para contas a pagar: contas do findscar importadas, uso diário igual ao findscar e conta nascendo sozinha da nota recebida.

**Architecture:** Tudo no app `accounts_payable` (models, serviço, views, comando), com o gancho do manifesto em `fiscal/proprio/manifesto.py` chamando o serviço do A Pagar. Frontend no padrão do A Receber (lista do mês carregada inteira, agrupamento e seleção em `_lib` puras com Vitest).

**Tech Stack:** Django 5 + DRF, psycopg 3, django-tenants; Next.js 15, TanStack Query, Zod, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-21-contas-a-pagar-findscar-design.md`

## Global Constraints

- Telas e mensagens em português; títulos nunca apagados (cancelar com motivo); baixa estornada fica inativa, nunca apagada.
- Pagar, pagar em lote, reabrir/estornar e cancelar: `IsManagerOrAbove`; criar e editar: `IsConsultantOrAbove`.
- Importados (`origin="IMP"`) nunca têm `expense_account` nem lançamento contábil.
- Nada de PII em log; o comando nunca escreve no banco do findscar (só `SELECT`).
- Celular 390px: cards `md:hidden`, tabela `hidden md:block` com `ScrollFade`; linha de card em grid de colunas fixas.
- Hooks via `/api/proxy/`; mutations com try/catch e toast.
- Suíte backend: `docker exec -e DJANGO_SETTINGS_MODULE=config.settings.test paddock_django pytest apps/accounts_payable apps/fiscal -q -p no:cacheprovider -o addopts=""`; frontend: `pnpm --filter dscar-web test` e `tsc`.

## Review Focus

1. Reimportar duas vezes seguidas não muda nada (contagens e somas iguais, nenhuma baixa duplicada).
2. Nota recebida reentregue (mesmo XML de novo) não cria segunda conta.
3. Lote com um título já pago falha inteiro (nada é baixado).
4. Linha digitável colada com pontos e espaços é aceita; código com DV errado é recusado sem travar o formulário.
5. Parcela mensal do dia 31 cai no último dia de fevereiro (28/29) e volta ao 31 em março.

---

### Task 1: Campos novos, categoria e estorno de pagamento (backend)

**Files:**
- Modify: `backend/core/apps/accounts_payable/models.py`
- Create: migration `0011_categoria_import_estorno.py` (makemigrations)
- Modify: `backend/core/apps/accounts_payable/services.py`, `serializers.py`, `views.py`, `filters.py`, `urls.py`, `admin.py`
- Test: `backend/core/apps/accounts_payable/tests/test_dia_a_dia.py`

**Interfaces — Produces:**
- `PayableCategory(PaddockBaseModel)`: `name` (CharField 60, único entre ativos), `default_expense_account` (FK `accounting.ChartOfAccount`, null).
- `PayableDocument`: `category` (FK PayableCategory, null, PROTECT), `barcode` (CharField 48, blank), `external_ref` (CharField 40, blank, index; `UniqueConstraint` quando não vazio), `nota_recebida` (FK `fiscal.NotaRecebida`, null, SET_NULL, related `contas_a_pagar`), `needs_review` (Bool, default False).
- `PayableOrigin.IMPORT = "IMP", "Importado do findscar"`; `PaymentMethod.OTHER = "other", "Nao informada"`.
- `PayablePayment`: `imported` (Bool), `reversed_at`, `reversed_by`, `reverse_reason` (como `ReceivableReceipt`).
- Serviço: `PayableDocumentService._refresh_paid(document) -> None` (recalcula `amount_paid` e status: paid/partial/overdue/open pela data), `reverse_payment(*, document_id, payment_id, reason, user) -> PayableDocument`, `reopen_batch(*, document_ids, reason, user) -> list[PayableDocument]` (estorna todas as baixas ativas de cada um, tudo ou nada), `record_payments_batch(*, document_ids, payment_date, payment_method="pix", bank_account="", notes="", user) -> list[PayablePayment]` (igual a `record_receipts_batch`).
- `create_payable(..., category_id=None, barcode="", paid_on=None)`: categoria com conta padrão preenche `expense_account_id` quando vier vazio; `paid_on` baixa o total na data.
- `supplier_from_name(name: str) -> Person` (maiúsculas, espaços colapsados; casa com `full_name`/`fantasy_name` de quem tem papel SUPPLIER, senão cria PJ só com o nome).
- `supplier_from_cnpj(cnpj: str, name: str) -> Person` (extraído de `fiscal/services/ingestao.py`).
- Endpoints: `POST documents/pay-batch/`, `POST documents/reopen-batch/` (`{document_ids, reason}`), `POST documents/{id}/payments/{payment_id}/reverse/`, `GET/POST /accounts-payable/categories/`; create aceita `supplier_name` no lugar de `supplier_id`, `category_id`, `barcode`, `paid_on`; filtro `category` (UUID); list/detalhe devolvem `category`, `category_name`, `barcode`, `needs_review`, `origin` e os pagamentos com `is_active`/`reversed_at`.
- `cancel_payable` passa a aceitar título pago com só pagamentos importados: desativa-os antes (`reason`).

- [ ] **Step 1: Testes** — `test_lote_tudo_ou_nada` (dois títulos, um pago → `ValidationError`, nenhum `PayablePayment` novo); `test_estorno_reabre_e_estorna_lancamento` (título pago com lançamento → estorno deixa `status` `open`/`overdue`, `amount_paid` 0, pagamento `is_active=False`, `JournalEntry.is_reversed`); `test_reopen_batch`; `test_criar_ja_pago` (`paid_on` → `status=="paid"`, um pagamento); `test_categoria_preenche_conta` (categoria com conta → `expense_account_id` igual); `test_fornecedor_por_nome` (`"  fortbras  ltda"` e `"FORTBRAS LTDA"` → mesma `Person`, papel SUPPLIER); `test_cancelar_pago_so_importado`.
- [ ] **Step 2:** rodar e ver falhar.
- [ ] **Step 3:** implementar models, migration, serviço, serializers, views, rotas.
- [ ] **Step 4:** rodar `apps/accounts_payable` inteiro e ver passar.
- [ ] **Step 5:** commit `feat(financeiro): categoria, pagamento em lote e estorno no Contas a Pagar`.

### Task 2: Parcelado mensal e assinatura

**Files:** `services.py`, `views.py`, `tests/test_dia_a_dia.py`

**Interfaces — Produces:** `PayableDocumentService.create_series(base_data: dict, count: int, mode: Literal["total", "per_installment", "subscription"], user) -> list[PayableDocument]`; `add_months(d: date, n: int) -> date` (limita ao último dia). `installments/` aceita `num_parcelas` 2–360 (`mode` total/per_installment) e `mode=subscription` com 1–120; some `interval_days`.
Regras: nº do documento `"{ndoc} ({i}/{n})"` ou `"PARCELA {i}/{n}"`; assinatura repete `ndoc` ou `"ASSINATURA"`; modo total ajusta centavos na última; `paid_on` só na primeira.

- [ ] **Step 1: Testes** — `test_add_months_fim_de_mes` (`add_months(date(2026,1,31),1)==date(2026,2,28)`, `...,2)==date(2026,3,31)`); `test_parcelado_total_centavos` (100,00 em 3 → 33,33/33,33/33,34, docs `"NF1 (1/3)"`); `test_parcelado_por_parcela` (50 × 4 → total 200); `test_assinatura` (12 meses, mesmo valor, todos `"ASSINATURA"`); `test_limites` (1 parcela e 361 → 400; assinatura 121 → 400).
- [ ] **Step 2-4:** falhar, implementar, passar.
- [ ] **Step 5:** commit `feat(financeiro): parcelado mensal e assinatura no Contas a Pagar`.

### Task 3: Comando `importar_findscar_pagar`

**Files:**
- Create: `backend/core/apps/accounts_payable/management/commands/importar_findscar_pagar.py`
- Create: `backend/core/apps/accounts_payable/findscar.py` (lógica pura + gravação, testável sem o banco do findscar)
- Test: `backend/core/apps/accounts_payable/tests/test_importar_findscar.py`

**Interfaces — Produces:** `importar(linhas: list[dict], *, dry_run: bool) -> Relatorio` em `findscar.py`; `Relatorio` com `criadas`, `atualizadas`, `pagas_agora`, `reabertas`, `canceladas`, `conflitos: list[str]`, `somas_findscar` e `somas_erp` por situação. O comando lê `FINDSCAR_DATABASE_URL` (ou `--url`), roda `SELECT id, fornecedor, data, ndoc, valor, status, datapgto, categoria, obs, codigo_barras FROM dados` e chama `importar` dentro de `schema_context(--schema, padrão tenant_dscar)` e `transaction.atomic` (dry-run = rollback no fim).
Regras do spec (seção Importação). Conflito = título importado com pagamento não importado ativo, ou `updated_at` posterior ao `created_at` da importação em mais de 1 min sem ter sido tocado pela própria importação (marcar com `notes`? não: comparar com um campo `imported_at` gravado pela importação — adicionar `imported_at` DateTime null ao `PayableDocument` nesta task).

- [ ] **Step 1: Testes** — `test_primeira_importacao` (3 linhas: aberta, paga, CASA → 3 títulos `IMP`, 1 pagamento `imported`, categoria CASA criada, sem `JournalEntry`); `test_reimportar_igual_nao_muda`; `test_paga_no_findscar_ganha_pagamento`; `test_aberta_no_findscar_reabre`; `test_sumiu_do_findscar_cancela`; `test_conflito_pago_no_erp` (pagamento manual no ERP → linha nos conflitos, título intocado); `test_dry_run_nao_grava`; `test_datapgto_vazia_usa_data`.
- [ ] **Step 2-4:** falhar, implementar, passar.
- [ ] **Step 5:** commit `feat(financeiro): importação do Contas a Pagar do findscar`.

### Task 4: Conta nascendo da nota recebida

**Files:**
- Modify: `backend/core/apps/fiscal/proprio/leitura_recebidas.py` (`Duplicata(numero: str, vencimento: date | None, valor: Decimal)`; `DadosNFe.duplicatas: list[Duplicata]` lido de `cobr/dup` em `ler_proc_nfe`; `DadosNFSe.valor_liquido: Decimal` de `infNFSe/valores/vLiq`)
- Modify: `backend/core/apps/fiscal/proprio/manifesto.py` (chamar a criação depois de `importar_entrada` na NF-e completa e em `_registrar_nfse`; cancelar no evento de cancelamento NF-e/NFS-e)
- Modify: `backend/core/apps/fiscal/proprio/manifestacao.py` (desconhecimento e não realizada cancelam)
- Modify: `backend/core/apps/fiscal/services/ingestao.py` (para de criar conta; liga a NF-e de entrada às contas da nota recebida dela, se houver)
- Modify: `backend/core/config/settings/base.py` (`AP_AUTOMATICO_DESDE` = data de env, `None` sem env)
- Create: `backend/core/apps/accounts_payable/da_nota.py`
- Test: `backend/core/apps/accounts_payable/tests/test_da_nota.py`, ajustes nos testes de ingestão/manifesto existentes

**Interfaces — Produces:** `criar_contas_da_nfe(nota: NotaRecebida, dados: DadosNFe) -> list[PayableDocument]`, `criar_conta_da_nfse(nota: NotaRecebida, dados: DadosNFSe) -> PayableDocument | None`, `cancelar_contas_da_nota(nota: NotaRecebida, motivo: str) -> int`.
Regras: só produção, autorizada, NF-e com `tpNF=1` e destinatário = empresa da nota, emissão ≥ `AP_AUTOMATICO_DESDE` (sem setting, nada); não cria se a nota já tem conta; `document_number` `"{nNF}/{nDup}"`; sem duplicatas → uma conta no total vencendo na emissão com `needs_review=True`; NFS-e → `valor_liquido or valor_total`, vence na emissão, `needs_review=True`; `empresa` = `Empresa` com o CNPJ da nota (sem empresa cadastrada, fica vazia); fornecedor via `supplier_from_cnpj`; liga `nfe_entrada` quando houver. Cancelamento: abertas canceladas; com pagamento ativo não cancela e loga aviso sem PII.

- [ ] **Step 1: Testes** — `test_nfe_com_tres_duplicatas` (3 contas, vencimentos e valores do XML, `origin=="NFE_E"`, ligadas à nota); `test_reentrega_nao_duplica`; `test_sem_cobr_marca_conferencia`; `test_antes_do_corte_nao_cria` e `test_sem_setting_nao_cria`; `test_homologacao_nao_cria`; `test_nfse_valor_liquido`; `test_cancelamento_cancela_abertas`; `test_gerar_estoque_nao_cria_conta`; `test_ler_proc_nfe_duplicatas` (parser puro).
- [ ] **Step 2-4:** falhar, implementar, passar (`apps/fiscal` inteiro também).
- [ ] **Step 5:** commit `feat(financeiro): conta a pagar nasce da nota recebida pelo manifesto`.

### Task 5: Frontend — lista do mês por dia, lote e reabrir

**Files:**
- Modify: `packages/types/src/financeiro.types.ts` (campos novos de `PayableDocumentListItem`/detalhe)
- Modify: `apps/dscar-web/src/hooks/useFinanceiro.ts` (`fetchAllPayables` como `fetchAllReceivables`; `usePayBatch`, `useReopenBatch`, `useReversePayment`, `usePayableCategories`, `useCreatePayableCategory`, `useUpdatePayable`)
- Create: `apps/dscar-web/src/app/(app)/financeiro/contas-pagar/_lib/days.ts` (+ `days.test.ts`)
- Modify: `apps/dscar-web/src/app/(app)/financeiro/contas-pagar/page.tsx`
- Create: `apps/dscar-web/src/components/financeiro/PayBatchDialog.tsx` (data única obrigatória, forma, conta) e reabrir com motivo (reusar `CancelDialog` se couber)
- Modify: `apps/dscar-web/src/app/(app)/financeiro/contas-pagar/[id]/page.tsx` (estornar pagamento; editar; aviso "conferir" quando `needs_review`)

**Interfaces — Produces:** `groupPayablesByDay(docs, today) -> { day, totals: {total, paid, open, overdue}, docs }[]` (vencimento crescente) e `payableTotals(docs, today)`; seleção reaproveita `contas-receber/_lib/selection.ts` (mesmos campos `id/status/amount_remaining`); mês reaproveita `monthRange/monthOptions` de `contas-receber/_lib/month.ts`.
Tela: seletor de mês (padrão atual, opção "Todos os meses") excludente com De/Até; filtros situação, categoria, fornecedor (busca), CNPJ; cartões do topo com Total/Pago/Aberto/Vencido do que está carregado; cartão por dia com totais; caixa por linha e por dia; barra fixa com quantidade e soma → "Pagar" e "Reabrir"; rodapé com totais do filtro; categoria e selo "conferir" na linha.

- [ ] **Step 1: Testes Vitest** de `days.ts` (cancelado fora das somas; vencido pela data; dias em ordem crescente).
- [ ] **Step 2-4:** falhar, implementar, passar; `tsc` limpo.
- [ ] **Step 5:** commit `feat(dscar-web): Contas a Pagar por dia com pagamento em lote e reabrir`.

### Task 6: Frontend — formulário (novo e editar) com boleto

**Files:**
- Create: `apps/dscar-web/src/lib/boleto.ts` (+ `boleto.test.ts`)
- Modify: `apps/dscar-web/src/app/(app)/financeiro/contas-pagar/novo/page.tsx`
- Create: `apps/dscar-web/src/app/(app)/financeiro/contas-pagar/[id]/editar/page.tsx` (mesmo formulário, PATCH)

**Interfaces — Produces:** `lerBoleto(texto: string) -> { codigoBarras: string; linhaDigitavel: string; valor: number | null; vencimento: string | null } | { erro: string }`: aceita 44 (código de barras) ou 47 (linha digitável) dígitos depois de tirar tudo que não é dígito; DV geral módulo 11 (pesos 2–9, DV 0/10/11 → 1); 44 com DV errado testa invertido; arrecadação (começa com 8) devolve os dígitos crus sem valor/vencimento; valor = dígitos 10–19 / 100; vencimento = 22/02/2025 + (fator − 1000) dias; grava a linha digitável de 47.
Formulário: fornecedor com sugestão e texto livre (`supplier_name`), categoria com "+ nova", data de vencimento, nº doc, valor, CNPJ, observação, código do boleto (preenche valor e vencimento quando vazios), "Já pago em" (data), tipo Único/Parcelado (nº, valor total ou por parcela, prévia)/Assinatura (meses); descrição opcional (vazia → nome do fornecedor); conta de despesa continua opcional.

- [ ] **Step 1: Testes Vitest** de `boleto.ts`: um código real de 44 com DV válido → valor e vencimento esperados; o mesmo invertido → corrigido; a linha de 47 do mesmo boleto → mesmo resultado; arrecadação `8...` → sem valor; texto com pontos/espaços aceito; DV errado → `{erro}`.
- [ ] **Step 2-4:** falhar, implementar, passar; `tsc` limpo.
- [ ] **Step 5:** commit `feat(dscar-web): formulário do Contas a Pagar no jeito do findscar, com boleto`.

### Task 7: Verificação e publicação

- [ ] Suíte backend inteira verde; Vitest e `tsc` verdes; `make gen-api-types` regerado.
- [ ] Navegador local: lista do mês, lote, reabrir, novo com boleto, editar, em 1280px e 390px.
- [ ] Push na main; deploy do backend (`deploy.sh` na worktree `deploy-main`) com a migration.
- [ ] Em produção: `importar_findscar_pagar --dry-run` com `FINDSCAR_DATABASE_URL` e conferir somas (3.000 contas; 2.462 pagas R$ 3.226.149,03; 538 abertas R$ 1.111.812,12). A importação de verdade e a data de corte ficam para o dia da virada combinado com o Chrystyan.
