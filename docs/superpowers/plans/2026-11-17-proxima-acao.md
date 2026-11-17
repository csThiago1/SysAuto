# Próxima ação guiada na OS — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No topo da OS (web), mostrar de quem é a vez, o que falta para a próxima etapa com um botão/formulário por pendência, e o botão de avançar.

**Architecture:**
- **Assistente:** o corpo do assistente de transição do Kanban (`components/transition-wizard/`) é extraído para um painel inline, o `TransitionPanel`. O modal do Kanban e o novo quadro da OS usam esse mesmo painel.
- **Resolvers:** as pendências sem resolver ganham um `NavigateResolver`, que leva à seção ou rota certa.
- **Próxima etapa e responsável:** a escolha da etapa e o rótulo de quem é a vez viram funções puras em `@paddock/utils`.
- **Backend:** a única mudança é que um erro do motor deixa de virar "pode avançar".

**Tech Stack:** Next.js (App Router) + TypeScript strict + TanStack Query v5 + Vitest/Testing Library; Django + pytest no backend.

**Spec:** `docs/superpowers/specs/2026-11-17-proxima-acao-design.md`

## Global Constraints

- Repositório: `/Users/thiagocampos/Documents/Projetos/grupo-dscar/grupo-dscar`, branch `feat/proxima-acao`.
- TypeScript `strict`, nunca `any` e nunca `as Tipo` em dado da API. Python com type hints, `logger` e nada de `print`.
- Textos em PT-BR. Botões no formato verbo + objeto.
- Sem dependência nova.
- Fora do escopo: o app mobile, os ✓ de passos concluídos, mudanças nas regras do motor e telas para as lacunas (`COMPLEMENT_BILLED`, recebimento de peça da seguradora ou manual, versão autorizada fora do Cilia/IFX).
- `cancelled` e a volta para `budget` nunca são a próxima ação.
- `VEHICLE_NEEDS_REVIEW` nunca oferece liberação por gerente. O backend já recusa (`NON_OVERRIDABLE_BLOCKS`), e a UI não pode sugerir.
- Testes da web: `cd apps/dscar-web && npx vitest run <arquivo>`. Typecheck: `cd apps/dscar-web && npx tsc --noEmit -p .`.
- Testes do backend, no container: `docker exec paddock_django timeout 1800 pytest <arquivo> -q -p no:cacheprovider -o addopts=""`. Nunca rodar a suíte inteira: leva horas e já tem falhas antigas.
- O `next dev` altera `apps/dscar-web/next-env.d.ts` sozinho. Nunca commitar esse arquivo: reverter com `git checkout -- apps/dscar-web/next-env.d.ts`.
- Não tocar nos arquivos não rastreados `docs/superpowers/plans/2026-10-26-base-de-testes.md` e `infra/oracle/deploy.sh`.

## Review Focus

1. **Motor de transições quebra** (exceção em `validate`): o quadro mostra "não foi possível conferir", nunca "nada pendente" com o botão de avançar livre. Coberto nas Tasks 1 e 5.
2. **OS autorizada com peça da seguradora `aguardando_seguradora`**: a próxima ação mira `waiting_parts`, não `repair`. Coberto na Task 2.
3. **O servidor não permite a etapa que o mapa escolheria** (`allowed_transitions` sem ela): o quadro não oferece um avanço inválido. Coberto na Task 2.
4. **Depois de resolver uma pendência no quadro**: a lista se refaz pelo servidor, sem a página ficar velha. Coberto na Task 4.
5. **Pendência de navegação aberta no modal do Kanban**, que não está dentro da OS: vira link para a OS, e não um botão morto. Coberto na Task 3.

---

### Task 1: Erro do motor vira pendência, não "pode avançar"

**Files:**
- Modify: `backend/core/apps/service_orders/transition_validator.py:177-187` (o `except` de `validate_all_targets`)
- Test: `backend/core/apps/service_orders/tests/test_transition_validator.py`, na classe `TestValidateAllTargets`

**Interfaces:**
- Produces: em caso de exceção, `results[target]` passa a ter `can_proceed: false` e `hard_blocks: [{"code": "VALIDATION_ERROR", "message": "Não foi possível conferir as pendências desta etapa. Recarregue a página ou avise o suporte."}]`.

- [ ] **Step 1: Write the failing test**

```python
    def test_validator_error_becomes_blocking_item(self) -> None:
        order = _make_order(status="reception")
        with patch.object(TransitionValidator, "validate", side_effect=RuntimeError("boom")):
            results = TransitionValidator.validate_all_targets(order)
        r = results["initial_survey"]
        assert r["can_proceed"] is False
        assert [b["code"] for b in r["hard_blocks"]] == ["VALIDATION_ERROR"]
```

- [ ] **Step 2: Run it and confirm it fails**

Run: `docker exec paddock_django timeout 1800 pytest apps/service_orders/tests/test_transition_validator.py -q -p no:cacheprovider -o addopts="" -k validator_error`
Expected: FAIL, porque `can_proceed` é `True`.

- [ ] **Step 3: Implement**

No `except`, troque `logger.error(...)` por `logger.exception(...)`, mantendo a mensagem sem PII. Em vez do `ValidationResult()` vazio, devolva um `ValidationResult(hard_blocks=[ValidationBlock(code="VALIDATION_ERROR", message=<texto exato acima>)]).to_dict()`.

- [ ] **Step 4: Run the validator file and confirm it passes**

Run: `docker exec paddock_django timeout 1800 pytest apps/service_orders/tests/test_transition_validator.py -q -p no:cacheprovider -o addopts=""`
Expected: all passed.

- [ ] **Step 5: Commit**

```bash
git add backend/core/apps/service_orders/transition_validator.py backend/core/apps/service_orders/tests/test_transition_validator.py
git commit -m "fix(os): erro do validador de transição vira pendência em vez de liberar"
```

---

### Task 2: Próxima etapa e responsável (funções puras)

**Files:**
- Modify: `packages/utils/src/service-order.utils.ts` (acrescentar ao fim)
- Test: `apps/dscar-web/src/lib/next-action.test.ts` (novo; importa de `@paddock/utils`, como `src/lib/masks.test.ts`)

**Interfaces:**
- Produces:
  - `NEXT_ACTION_OWNER: Record<ServiceOrderStatus, string | null>`
  - `nextActionTargets(order: NextActionInput): ServiceOrderStatus[]`
  - `export interface NextActionInput { status: ServiceOrderStatus; allowed_transitions?: readonly ServiceOrderStatus[] | null; parts?: ReadonlyArray<{ status_peca: string }> | null }`. É estrutural: aceita o `ServiceOrder` inteiro e também literais mínimos nos testes.

Valores fixados pelo spec:

| status | `NEXT_ACTION_OWNER` | `nextActionTargets` |
|---|---|---|
| reception, initial_survey, budget, waiting_auth, authorized | `"Consultor"` | reception→`["initial_survey"]`, initial_survey→`["budget"]`, budget→`["waiting_auth"]`, waiting_auth→`["authorized"]` |
| authorized | `"Consultor"` | `["waiting_parts"]` se alguma peça de `order.parts` tem `status_peca` fora de `"recebida"`/`"bloqueada"`; senão `["repair"]` |
| waiting_parts | `"Compras / almoxarifado"` | `["repair"]` |
| repair | `"Chefe de oficina"` | todos os permitidos menos `budget` (`mechanic`, `bodywork`, `polishing`) |
| mechanic, bodywork, painting, assembly, polishing, washing | `"Chefe de oficina"` | só o primeiro permitido que não seja `budget` |
| final_survey | `"Chefe de oficina"` | `["ready"]` |
| ready | `"Consultor"` | `["delivered"]` |
| delivered, cancelled | `null` | `[]` |

O resultado sempre passa por um filtro: só sobra o que está em `order.allowed_transitions`, que é a regra do servidor. `cancelled` e `budget` nunca entram. `order.parts` ausente conta como lista vazia.

- [ ] **Step 1: Write the failing tests** em `next-action.test.ts`, um `it` para cada caso:
  - `reception` com `allowed_transitions: ["initial_survey","cancelled"]` dá `["initial_survey"]`;
  - `budget` com `["waiting_parts","repair","waiting_auth"]` dá `["waiting_auth"]`;
  - `authorized` com `parts: [{ status_peca: "aguardando_seguradora" }]` dá `["waiting_parts"]`;
  - `authorized` com `parts: [{ status_peca: "recebida" }]` dá `["repair"]`;
  - `repair` com `["mechanic","bodywork","polishing","budget"]` dá `["mechanic","bodywork","polishing"]`;
  - `washing` com `["final_survey","budget"]` dá `["final_survey"]`;
  - `initial_survey` com `allowed_transitions: ["waiting_auth"]` dá `[]` (Review Focus 3);
  - `delivered` dá `[]`, e `NEXT_ACTION_OWNER.delivered` é `null`;
  - `NEXT_ACTION_OWNER.reception === "Consultor"` e `NEXT_ACTION_OWNER.waiting_parts === "Compras / almoxarifado"`.

  Os objetos de teste são literais com `satisfies NextActionInput`. Sem `as`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `cd apps/dscar-web && npx vitest run src/lib/next-action.test.ts`
Expected: FAIL, porque `nextActionTargets` não existe.

- [ ] **Step 3: Implement `NEXT_ACTION_OWNER` and `nextActionTargets` in `packages/utils/src/service-order.utils.ts`**

Importe `ServiceOrder` de `@paddock/types` junto com o import que já existe.

- [ ] **Step 4: Run them and confirm they pass**

Run: `cd apps/dscar-web && npx vitest run src/lib/next-action.test.ts`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/utils/src/service-order.utils.ts apps/dscar-web/src/lib/next-action.test.ts
git commit -m "feat(os): próxima etapa e responsável por status"
```

---

### Task 3: Pendências que hoje não têm resolver

**Files:**
- Create: `apps/dscar-web/src/components/transition-wizard/resolvers/NavigateResolver.tsx`
- Modify:
  - `apps/dscar-web/src/components/transition-wizard/resolvers/index.ts` (registrar)
  - `apps/dscar-web/src/components/transition-wizard/resolvers/DataResolver.tsx:487` (tratar `CASUALTY_NUMBER_REQUIRED`)
  - `apps/dscar-web/src/components/transition-wizard/index.ts` (exportar o provider)
- Test: `apps/dscar-web/src/components/transition-wizard/resolvers/NavigateResolver.test.tsx`

**Interfaces:**
- Produces:
  - `OSNavigationProvider({ goTo, children }: { goTo: (target: string) => void; children: React.ReactNode })`
  - `NavigateResolver(props: ResolverProps)`, onde `ResolverProps` é o que já existe em `resolvers/index.ts`
  - `NAV_DESTINATIONS: Record<string, { label: string } & ({ section: string } | { route: (osNumber: number) => string })>`

Destinos, com os textos fixados:

| Código | label | destino |
|---|---|---|
| `ENTRY_CHECKLIST` | Fazer checklist de entrada | route `/os/{n}/checklist` |
| `BELONGINGS_NOT_RETURNED` | Devolver pertences | route `/os/{n}/checklist` |
| `EXIT_CHECKLIST` | Preencher checklist de saída | route `/os/{n}/vistoria` |
| `CLIENT_SIGNATURE` | Coletar assinatura de entrega | route `/os/{n}/vistoria` |
| `BUDGET_ITEMS_PRIVATE`, `PARTS_OR_LABOR_EXIST` | Adicionar peça ou serviço | section `services` |
| `PARTS_EXIST` | Adicionar peça | section `parts` |
| `PARTS_SOURCED` | Pedir compra das peças | section `parts` |
| `SIGNATURE_APPROVAL` | Coletar assinatura de aprovação | section `closing` |
| `INVOICE_ISSUED`, `RECEIVABLE_CREATED` | Faturar OS | section `closing` |
| `VEHICLE_NEEDS_REVIEW` | Escolher a versão do veículo | section `dados` |
| `VERSION_AUTHORIZED` | Reimportar orçamento autorizado | section `importar` |
| `TIMESHEET_CLOSED`, `ALL_TIMESHEETS_CLOSED` | Registrar e encerrar apontamento | route `/apontamento` |
| `PARTS_PURCHASED`, `PARTS_INCOMPLETE`, `PARTS_PENDING`, `ALL_PARTS_RECEIVED` | Ver compras | route `/compras` |

Comportamento:
- **route:** renderiza `next/link` para a rota.
- **section com `OSNavigationProvider` presente:** renderiza um botão que chama `goTo(section)`.
- **section sem provider** (modal do Kanban): renderiza um link `/os/{n}` com o texto "Abrir a OS".
- **`INVOICE_ISSUED` e `RECEIVABLE_CREATED` com `order.invoice_issued === true`:** renderiza o `FallbackResolver`, porque é lacuna do spec.
- O resolver não chama `onResolved`. A pendência some quando o servidor deixar de devolvê-la (Task 4).

- [ ] **Step 1: Write the failing tests**, um `it` para cada caso:
  - `ENTRY_CHECKLIST` com `order.number = 42` mostra o link "Fazer checklist de entrada" com `href="/os/42/checklist"`;
  - `SIGNATURE_APPROVAL` dentro de `<OSNavigationProvider goTo={spy}>`: o clique em "Coletar assinatura de aprovação" chama `spy("closing")`;
  - `SIGNATURE_APPROVAL` sem provider mostra o link "Abrir a OS" com `href="/os/42"` (Review Focus 5);
  - `INVOICE_ISSUED` com `invoice_issued: true` mostra o texto "Resolva em outra tela" do Fallback;
  - registro: `hasResolverFor` é verdadeiro para todos os códigos da tabela e para `CASUALTY_NUMBER_REQUIRED`, e falso para `COMPLEMENT_BILLED`;
  - `getResolver("CASUALTY_NUMBER_REQUIRED")` é o `DataResolver`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `cd apps/dscar-web && npx vitest run src/components/transition-wizard/resolvers/NavigateResolver.test.tsx`
Expected: FAIL, porque o módulo não existe.

- [ ] **Step 3: Implement**
  - `NavigateResolver.tsx`: o contexto, o provider, `NAV_DESTINATIONS` e o resolver.
  - `index.ts`: `registerResolver(Object.keys(NAV_DESTINATIONS), NavigateResolver)` e `CASUALTY_NUMBER_REQUIRED` no `DataResolver`.
  - `DataResolver`: `code === "CASUALTY_NUMBER" || code === "CASUALTY_NUMBER_REQUIRED"` abre o `CasualtyNumberForm`.

- [ ] **Step 4: Run the resolvers folder and confirm it passes**

Run: `cd apps/dscar-web && npx vitest run src/components/transition-wizard`
Expected: PASS, incluindo os testes antigos do assistente.

- [ ] **Step 5: Commit**

```bash
git add apps/dscar-web/src/components/transition-wizard
git commit -m "feat(os): botão para cada pendência sem resolver no assistente de transição"
```

---

### Task 4: Corpo do assistente como painel inline

**Files:**
- Create: `apps/dscar-web/src/components/transition-wizard/TransitionPanel.tsx`
- Modify:
  - `apps/dscar-web/src/components/transition-wizard/TransitionWizard.tsx`: o modal passa a renderizar o `<TransitionPanel>` dentro do `DialogContent`;
  - `apps/dscar-web/src/components/transition-wizard/index.ts`: exportar o `TransitionPanel`.
- Test: `apps/dscar-web/src/components/transition-wizard/TransitionPanel.test.tsx`, com os mesmos mocks do `TransitionWizard.test.tsx`.

**Interfaces:**
- Consumes: `OSNavigationProvider` da Task 3 (só para o painel ser usado dentro dele; o painel não depende disso).
- Produces: `TransitionPanel({ orderId, target, onSuccess }: { orderId: string; target: ServiceOrderStatus; onSuccess: () => void })`.

O painel recebe do `TransitionWizard` atual toda a lógica de dentro do diálogo:
- `useServiceOrder`, `useWizard`, os bloqueios do alvo;
- `WizardChecklist`, `WizardFooter`;
- a liberação por gerente (`OverrideRequestModal`, `ManagerCredentialsModal`) e o `JustificationProvider`.

O `TransitionWizard` fica só com o `Dialog`, o cabeçalho (título e descrição) e o painel. As props públicas dele não mudam.

O que o painel tem de novo:
- **Atualização ao resolver:** quando um resolver chama `onResolved`, o painel faz `markResolved(code)` e também `queryClient.invalidateQueries({ queryKey: ["service-orders", orderId] })`.
- **Limpeza dos resolvidos:** quando `order.updated_at` muda, chama `reset()`, porque a lista do servidor passa a mandar.
- **Ordem:** entre os bloqueios que travam, `AUTH_DATE_SET` vai para o fim.
- **Sem liberação para `VEHICLE_NEEDS_REVIEW`:** se esse bloqueio estiver presente, o `WizardFooter` recebe `hasSoftBlocks={false}`, o que esconde a liberação.
- **Cache de 60 s:** ações feitas fora da OS, como encerrar apontamento ou receber compra, não mudam o `updated_at`, e o `transition_requirements` fica em cache por 60 s. O atraso é aceito, sem mudança no backend. O spec deixou isso para o construtor, e o plano decide aqui.

- [ ] **Step 1: Write the failing tests**, um `it` para cada caso:
  - mostra a mensagem "Tipo de OS não definido" do bloqueio de `initial_survey` (mesmo mock do teste do modal);
  - com `hard_blocks: [{ code: "AUTH_DATE_SET" }, { code: "DEDUCTIBLE_SET" }]` em `authorized`, os itens da lista saem na ordem DEDUCTIBLE_SET, AUTH_DATE_SET;
  - com `VEHICLE_NEEDS_REVIEW`, não aparece o botão de liberação;
  - um resolver que chama `onResolved` dispara `invalidateQueries` com `["service-orders", "os-1"]`. Para isso, use o mock de `useQueryClient` com um `vi.fn()` capturável (Review Focus 4);
  - sem bloqueios, o clique em avançar chama a mutation com `{ new_status: "initial_survey" }` e depois o `onSuccess`.

- [ ] **Step 2: Run them and confirm they fail**

Run: `cd apps/dscar-web && npx vitest run src/components/transition-wizard/TransitionPanel.test.tsx`
Expected: FAIL, porque o módulo não existe.

- [ ] **Step 3: Implement the `TransitionPanel` and shrink the `TransitionWizard` to the dialog shell**

- [ ] **Step 4: Run the wizard folder and confirm it passes**

Run: `cd apps/dscar-web && npx vitest run src/components/transition-wizard`
Expected: PASS, com o `TransitionWizard.test.tsx` antigo verde sem alteração.

- [ ] **Step 5: Commit**

```bash
git add apps/dscar-web/src/components/transition-wizard
git commit -m "refactor(os): assistente de transição vira painel reaproveitável"
```

---

### Task 5: Quadro "Próxima ação" no topo da OS

**Files:**
- Create: `apps/dscar-web/src/app/(app)/os/[numero]/_v2/NextActionCard.tsx`
- Modify:
  - `apps/dscar-web/src/app/(app)/os/[numero]/_v2/OSWorkspaceV2.tsx`: renderizar o quadro no início do `<main>` (linha ~381), acima das seções; o `pendingCount` (linha ~203) passa a usar `nextActionTargets(order)[0]` em vez de `allowed_transitions[0]`;
  - `apps/dscar-web/src/app/(app)/os/[numero]/_v2/OverviewSection.tsx:141-150`: remover o bloco "Próximo passo" e os imports que sobrarem.
- Delete: `apps/dscar-web/src/app/(app)/os/[numero]/_components/TransitionRequirementsPanel.tsx`, que só a visão geral usa. Apague o teste dele também, se existir.
- Test: `apps/dscar-web/src/app/(app)/os/[numero]/_v2/NextActionCard.test.tsx`

**Interfaces:**
- Consumes:
  - `nextActionTargets` e `NEXT_ACTION_OWNER` (Task 2);
  - `OSNavigationProvider` (Task 3);
  - `TransitionPanel` (Task 4);
  - `SERVICE_ORDER_STATUS_CONFIG[status].label` de `@paddock/utils`.
- Produces: `NextActionCard({ order, onNavigate }: { order: ServiceOrder; onNavigate: (target: string) => void })`.

Comportamento:
- **Sem alvos:** `nextActionTargets(order)` vazio faz o quadro devolver `null`. Isso cobre entregue, cancelado e servidor sem a etapa.
- **Cabeçalho:** "Próxima ação", "Vez de: {NEXT_ACTION_OWNER[status]}" e "{label atual} → {label do alvo}".
- **Um alvo:** `<OSNavigationProvider goTo={onNavigate}><TransitionPanel orderId={order.id} target={alvo} onSuccess={() => router.refresh()} /></OSNavigationProvider>`.
- **Mais de um alvo** (reparação): mostra "Mandar para:" com um botão por alvo, usando o label do status. O painel só aparece depois da escolha.
- **Layout:** compacto. Uma coluna no celular e a mesma largura do conteúdo da seção no desktop, seguindo o estilo de card das seções vizinhas (`rounded-md border border-border bg-card shadow-card`).

- [ ] **Step 1: Write the failing tests**, mockando `TransitionPanel` com um stub que mostra `target` e `useRouter`. Um `it` para cada caso:
  - OS em `reception` com `allowed_transitions: ["initial_survey","cancelled"]` mostra "Vez de: Consultor" e "Recepção → Vistoria inicial", com o stub recebendo `target="initial_survey"`. Use os labels reais de `SERVICE_ORDER_STATUS_CONFIG`;
  - OS `delivered` não renderiza nada;
  - OS `repair` mostra três botões (Mecânica, Funilaria, Polimento) e nenhum painel. Clicar em "Funilaria" renderiza o stub com `target="bodywork"`;
  - nenhum caso oferece "Cancelada" como alvo;
  - com o `TransitionPanel` real e um bloqueio `VALIDATION_ERROR` em `initial_survey`, aparece a mensagem "Não foi possível conferir as pendências desta etapa" e o avanço fica bloqueado (Review Focus 1).

- [ ] **Step 2: Run them and confirm they fail**

Run: `cd "apps/dscar-web" && npx vitest run "src/app/(app)/os/[numero]/_v2/NextActionCard.test.tsx"`
Expected: FAIL, porque o módulo não existe.

- [ ] **Step 3: Implement the `NextActionCard` and wire it into `OSWorkspaceV2`; remove the old block from `OverviewSection` and delete `TransitionRequirementsPanel`**

- [ ] **Step 4: Run the whole web suite and the typecheck**

Run: `cd apps/dscar-web && npx tsc --noEmit -p . && npx vitest run`
Expected: tsc sem erro e vitest todo verde.

- [ ] **Step 5: Commit**

```bash
git checkout -- apps/dscar-web/next-env.d.ts 2>/dev/null; git add "apps/dscar-web/src/app/(app)/os/[numero]"
git commit -m "feat(os): quadro de próxima ação no topo da OS"
```

---

### Task 6: Conferência no navegador

**Files:** nenhum. Só verificação.

- [ ] **Step 1:** com o Docker no ar, subir a web com `preview_start` `dscar-web` (porta 3001). O login de dev só pode ser usado com autorização do Thiago.
- [ ] **Step 2:** abrir a OS 10001, que está em Recepção, e conferir:
  - o quadro aparece no topo em qualquer seção;
  - mostra "Vez de: Consultor" e as pendências;
  - "Fazer checklist de entrada" abre `/os/10001/checklist`;
  - um formulário inline, por exemplo cor ou KM, faz a pendência sumir sem recarregar a página.
- [ ] **Step 3:** abrir o Kanban, arrastar um card e conferir que o modal do assistente continua igual. Uma pendência de seção vira "Abrir a OS".
- [ ] **Step 4:** fazer as mesmas conferências na largura de celular (`resize_window` mobile) e tirar uma captura de tela como prova.
