# Próxima ação guiada na OS: desenho

Data: 17/11/2026 · Status: aguardando aprovação do Thiago
Contexto: primeiro de dois projetos. O segundo é o pátio (vagas, QR, mapa 3D, apontamento pelo box), que vai reaproveitar este quadro no painel do carro.

## Por que

O consultor abre a OS e não sabe o que fazer. Os números de produção de 17/11 mostram isso:
- de 25 OS abertas, 17 estão paradas em "Recepção";
- desde o início, só 14 mudanças de etapa foram registradas;
- só 2 OS têm previsão de entrega.

Ninguém atualiza a etapa, e o sistema não indica a próxima ação: o usuário precisa adivinhar ou já conhecer o fluxo.

O sistema já sabe o que falta. O motor de transições (`backend/core/apps/service_orders/transition_validator.py`) devolve, para cada etapa seguinte, as pendências com código e mensagem. O quadro "Próximo passo" da OS mostra essas mensagens como texto solto, sem dizer onde se resolve cada uma. Esse quadro fica no meio da visão geral.

## Objetivo

Ao abrir a OS, a pessoa vê no topo:
- de quem é a vez;
- o que falta para a próxima etapa, em ordem;
- em cada item, um botão ou formulário que resolve ali mesmo ou leva ao lugar certo;
- no fim, o botão para avançar a etapa.

**Sucesso:** as OS saem da Recepção. Dá para medir pelo `StatusTransitionLog`: o número de mudanças de etapa por semana tem que subir a partir do deploy.

## Fora do escopo
- Mostrar os passos já concluídos (✓). Isso é a abordagem B e fica para depois.
- Mudar regras do motor de transições.
- O app mobile. Ele entra quando o build do iOS sair, reaproveitando o mesmo registro de ações.
- Criar telas para as lacunas listadas abaixo.

## O que não pode acontecer
- O quadro dizer "nada pendente" quando há pendência.
- Oferecer liberação por gerente para `VEHICLE_NEEDS_REVIEW`, que não pode ser liberado.
- Sugerir cancelar a OS ou voltar para Orçamento como "próxima ação".

## Abordagens consideradas
- **A, a escolhida pelo Thiago:** mostrar só o que falta, com um botão por item, a partir das pendências que a API já devolve. O backend não muda.
- **B:** o motor passa a devolver todos os passos com ✓. Mexe no motor, no serializer e nos testes, e os ✓ não ajudam a decidir o que fazer agora. Fica como evolução.
- **Descartada, um guia fixo por etapa escrito à mão:** não sabe o que já foi feito e desatualiza na primeira mudança de regra.

## Desenho

### Reaproveitar o assistente do Kanban
O Kanban já tem um assistente de transição em `apps/dscar-web/src/components/transition-wizard/`:
- um registro que liga o código da pendência a um formulário (`resolvers/index.ts`);
- os resolvers `DataResolver`, `PhotoResolver`, `FileResolver`, `InsurerResolver` e `CancelJustificationResolver`, além do `FallbackResolver`;
- a lista de pendências (`WizardChecklist`) e o botão de avançar com a liberação por gerente (`WizardFooter`, `OverrideRequestModal`, `ManagerCredentialsModal`).

O quadro "Próxima ação" é esse assistente renderizado dentro da página da OS, e não num modal. Nada de componente novo onde um existente serve.

### Onde aparece
- **Posição:** no topo da OS (`OSWorkspaceV2`), acima das seções, visível em qualquer seção.
- **O quadro antigo:** o "Próximo passo" da visão geral (`OverviewSection` + `TransitionRequirementsPanel`) sai, para não ter dois.
- **Etapa final:** em OS entregue ou cancelada, o quadro não aparece.

### Qual é a próxima etapa
Hoje a etapa-alvo é a primeira de `allowed_transitions`. Isso erra, porque em `budget` a primeira é `waiting_parts`. O quadro passa a usar uma escolha explícita:

| Etapa atual | Próxima ação mira |
|---|---|
| reception | initial_survey |
| initial_survey | budget |
| budget | waiting_auth |
| waiting_auth | authorized |
| authorized | waiting_parts se houver peça não recebida; senão repair |
| waiting_parts | repair |
| repair | sem alvo único: mostra os setores permitidos para o chefe escolher |
| setores (mechanic…washing) | o primeiro alvo permitido que não seja `budget` |
| final_survey | ready |
| ready | delivered |

`cancelled` e a volta para `budget` nunca são a próxima ação. Continuam disponíveis pelo Kanban.

### De quem é a vez
Hoje não existe no código nenhum mapa de etapa para responsável. Entra uma constante no pacote compartilhado, `packages/utils`, ao lado de `SERVICE_ORDER_STATUS_CONFIG`:

| Etapas | Vez de |
|---|---|
| reception a authorized | Consultor |
| waiting_parts | Compras / almoxarifado |
| repair a washing | Chefe de oficina |
| final_survey | Chefe de oficina |
| ready | Consultor (o faturamento é do financeiro) |

Isso é só um rótulo: não muda permissão nenhuma. O pátio vai usar a mesma constante.

### Pendência → ação
Já cadastradas no registro, com formulário na hora:
- `VEHICLE_BASIC_DATA`, `CUSTOMER_TYPE_SET`, `CUSTOMER_LINKED`, `MILEAGE_IN`, `MILEAGE_OUT`, `FUEL_TYPE`, `VEHICLE_COLOR`, `VEHICLE_YEAR`, `DEDUCTIBLE_SET`, `CASUALTY_NUMBER`, `AUTH_DATE_SET`, `ENTRY_DATE_SET`;
- fotos (`PHOTOS_MIN_12`, `FINAL_PHOTOS_12`, `PROGRESS_PHOTO`);
- `INSURER_DATA`, `BUDGET_PDF_INSURER`.

A cadastrar neste projeto:

| Código | Ação no quadro |
|---|---|
| `CASUALTY_NUMBER_REQUIRED` | mesmo formulário do `CASUALTY_NUMBER` (hoje cai no Fallback) |
| `ENTRY_CHECKLIST` | botão "Fazer checklist de entrada" → `/os/[numero]/checklist` |
| `BUDGET_ITEMS_PRIVATE`, `PARTS_EXIST`, `PARTS_OR_LABOR_EXIST` | botão → seção de peças/serviços (`goTo('services')` ou `goTo('parts')`) |
| `SIGNATURE_APPROVAL` | botão → seção Fechamento, assinatura de aprovação (`goTo('closing')`) |
| `VEHICLE_NEEDS_REVIEW` | botão "Escolher a versão do veículo" → Dados (`goTo('dados')`) |
| `VERSION_AUTHORIZED` | botão "Reimportar orçamento autorizado" → `goTo('importar')` |
| `EXIT_CHECKLIST`, `CLIENT_SIGNATURE` | botão → `/os/[numero]/vistoria` |
| `INVOICE_ISSUED`, `RECEIVABLE_CREATED` | botão → Fechamento (`goTo('closing')`), enquanto a OS não estiver faturada |
| `BELONGINGS_NOT_RETURNED` | botão → `/os/[numero]/checklist` |
| `TIMESHEET_CLOSED`, `ALL_TIMESHEETS_CLOSED` | botão → `/apontamento` |
| `PARTS_SOURCED` | botão → seção de peças (pedido de compra) |
| `PARTS_PURCHASED`, `PARTS_INCOMPLETE`, `PARTS_PENDING`, `ALL_PARTS_RECEIVED` | texto + botão → `/compras` |

O formato do botão de navegação fica a cargo do construtor: pode ser um resolver genérico "ir para" que recebe o destino por código. Ele chama o `goTo` da página ou navega para a rota.

**Lacunas conhecidas (sem tela para resolver hoje):**
- `COMPLEMENT_BILLED`;
- recebimento de peça fornecida pela seguradora ou manual;
- `VERSION_AUTHORIZED` quando o orçamento não veio do Cilia ou do IFX.

Elas aparecem com o texto do motor e "peça ao gerente liberar", pelo `FallbackResolver` com o caminho de liberação que já existe. Ficam anotadas como follow-up.

### Ordem
A ordem é a que o motor devolve: primeiro as pendências que travam, depois as que pedem liberação, depois os avisos. Dentro de cada grupo, vale a ordem do motor, que é estável.

Exceção: `AUTH_DATE_SET` vai por último entre as que travam. Preencher a data de autorização dispara a mudança de etapa sozinha, e ela falha se ainda houver outra pendência.

### Dados sempre atualizados
O quadro lê a OS pelo hook de cliente que o assistente já usa (`useServiceOrder`), e não pela prop do servidor. Assim, ao resolver uma pendência, a lista se refaz sem recarregar a página.

As ações que não atualizam o `updated_at` da OS, como encerrar apontamento ou receber compra, podem deixar o cache de 60 s do `transition_requirements` velho. O construtor decide se invalida esse cache nessas ações ou aceita o atraso.

### Erro do motor
`validate_all_targets` engole exceções e devolve "pode avançar". Nesse caso o quadro não pode mostrar "nada pendente". O construtor escolhe a forma: um campo de erro na resposta ou um log com alerta. Esse é o único ponto em que o backend pode precisar mudar.

## O que fica para o construtor
- O visual do quadro, seguindo o tema atual da OS: mais compacto no celular, sem empurrar o conteúdo.
- Os textos dos botões. A tabela acima dá o sentido, e a regra é verbo + objeto, em PT-BR.
- Os testes: o mapa de próxima etapa, o mapa de responsável, o registro (todo código do motor tem ação ou cai no Fallback de propósito) e o quadro renderizando uma OS em Recepção.

## Riscos
- O "Faltam N fotos" depende de ler o texto da mensagem (regex em `PhotoResolver`). Se a mensagem do backend mudar, o número some. É aceitável agora.
- A entrega (`POST /deliver/`) não roda o motor de transições. Isso é anterior a este projeto e fica anotado.
