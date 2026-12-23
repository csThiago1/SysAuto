---
name: DS Car ERP
description: Box de corrida — preto, alumínio e um único vermelho; números em condensada, cantos retos, faixa inclinada na ação.
colors:
  primary: "#ea0e03"
  surface-base: "#050505"
  surface-card: "#0f0f0f"
  surface-raised: "#171717"
  surface-inset: "#212121"
  rule: "#303030"
  ink: "#e8e8e8"
  ink-muted: "#afafaf"
  success: "#22c55e"
  warning: "#f59e0b"
  error: "#ff2424"
  info: "#3b82f6"
  approval: "#a855f7"
  paper: "#e8e8e8"
  paper-card: "#ffffff"
  paper-ink: "#0f0f0f"
typography:
  display:
    fontFamily: "Barlow Condensed, Arial Narrow, ui-sans-serif, sans-serif"
    fontSize: "34px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.01em"
  headline:
    fontFamily: "Barlow Condensed, Arial Narrow, ui-sans-serif, sans-serif"
    fontSize: "18px"
    fontWeight: 700
    lineHeight: 1
    letterSpacing: "0.02em"
  title:
    fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 600
    lineHeight: "1.25rem"
  body:
    fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: "1.25rem"
  label:
    fontFamily: "Inter, ui-sans-serif, system-ui, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "0.06em"
  metric:
    fontFamily: "Barlow Semi Condensed, Arial Narrow, ui-sans-serif, sans-serif"
    fontSize: "17px"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "0.01em"
    fontFeature: "tabular-nums"
  plate:
    fontFamily: "Rajdhani, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.375rem"
    fontWeight: 700
    lineHeight: "1.75rem"
    letterSpacing: "0.08em"
rounded:
  none: "0"
  sm: "2px"
  DEFAULT: "2px"
  md: "3px"
  lg: "4px"
  xl: "6px"
  2xl: "8px"
  card-mobile: "11px"
  full: "9999px"
spacing:
  page-gutter: "2rem"
  page-gutter-mobile: "0.5rem"
  card-padding: "1.25rem"
  card-mobile-x: "0.75rem"
  card-mobile-y: "0.625rem"
  sidebar: "248px"
  control: "40px"
  control-dense: "36px"
  control-touch: "44px"
components:
  button-primary:
    backgroundColor: "{colors.primary}"
    textColor: "#ffffff"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
    height: "40px"
    typography: "{typography.body}"
  button-outline:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
    height: "40px"
  button-secondary:
    backgroundColor: "{colors.rule}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
    height: "40px"
  button-ghost:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    height: "40px"
  button-sm:
    rounded: "{rounded.sm}"
    padding: "0 12px"
    height: "36px"
  input-default:
    backgroundColor: "{colors.surface-inset}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "4px 12px"
    height: "40px"
    typography: "{typography.body}"
  card-surface:
    backgroundColor: "{colors.surface-card}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "{spacing.card-padding}"
  card-list-mobile:
    backgroundColor: "{colors.surface-inset}"
    textColor: "{colors.ink}"
    rounded: "{rounded.card-mobile}"
    padding: "10px 12px"
  kanban-card:
    backgroundColor: "{colors.surface-card}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "10px 12px"
    width: "264px"
  nav-item:
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 12px"
    height: "36px"
  nav-item-active:
    backgroundColor: "{colors.primary}"
    textColor: "#ffffff"
  kpi-cell:
    backgroundColor: "{colors.surface-card}"
    textColor: "{colors.ink}"
    padding: "10px 12px"
    typography: "{typography.metric}"
---

# Design System: DS Car ERP

## Overview

**Creative North Star: "O Box de Corrida"**

O sistema veste a marca da DS Car, não a da software house. A paleta vem do manual de identidade da oficina: preto, grafite, alumínio, gelo e um único vermelho. A referência é o box de uma equipe de corrida: superfície preta e fosca, instrumentos de leitura imediata, números em condensada alinhados em coluna como numa torre de tempos, e uma faixa vermelha inclinada marcando o que é ação e onde você está.

A profundidade no tema escuro vem de tom (`#050505` de fundo, `#0f0f0f` no card, `#212121` no campo), não de sombra. Os cantos são quase retos (2 a 4px). Não há gradiente decorativo, vidro, ilustração nem card dentro de card. Separação entre seções se faz com um título em condensada caixa alta seguido de uma régua de 1px, não com moldura.

O vermelho é o recurso mais escasso. Ele aparece na ação primária, na página ativa do menu, no número da OS, no foco e em contagens de alerta. Tudo que é seleção de filtro ou alternância é cinza. Cor semântica (verde, âmbar, vermelho de erro, azul) reporta estado de um objeto de negócio e nada mais.

**Key Characteristics:**
- Escuro por padrão; o tema claro (gelo e papel branco) existe e é secundário
- Uma cor de marca, o vermelho DS Car, restrita a ação, posição e alerta
- Números sempre em semicondensada tabular: dinheiro, quantidade, data, placa, número de OS
- Faixa inclinada (skew de 12°) como forma-assinatura do botão primário e do item ativo
- Cantos de 2 a 4px; cápsula só em pill de status
- Toda tela nasce dos componentes de `src/components/ui`; classe solta de altura ou padding em botão é defeito
- Duas densidades: escritório denso, campo com alvo de 44px

## Colors

Uma escala de cinzas neutros puros (matiz 0) carrega tudo, e um vermelho carrega a ação. Os valores vivem como HSL em `globals.css`; os hex do frontmatter são a conversão deles.

### Primary

- **Vermelho DS Car** (`--primary`, `hsl(2 97% 46%)`): ação primária, item ativo do menu, número da OS, anel de foco (`--ring`, um passo mais claro), contador de alerta. É o mesmo nos dois temas e no login.

### Neutral

- **Preto de Pista** (`--background`, 2%): fundo da aplicação.
- **Chapa** (`--card`, 6%): card, sidebar, barra de abas do celular, linha de tabela.
- **Chapa Erguida** (`--popover`, 9%): popover, dropdown, menu.
- **Rebaixo** (`--muted`, 13%): fundo de campo, raia do Kanban, superfície secundária. Quase sempre usado com alpha (`bg-muted/50`, `bg-muted/25`).
- **Grafite** (`--secondary`, `--border`, `--input`, 19%): borda, régua, botão secundário.
- **Gelo** (`--foreground`, 91%): texto principal.
- **Alumínio** (`--muted-foreground`, 69%): texto secundário, rótulo, unidade.

### Semantic

- **Verde** (`success`): concluído, autorizado, quitado, entrada.
- **Âmbar** (`warning`): aguardando, pendente, prazo apertado.
- **Vermelho de Erro** (`error`): erro, rejeição, atraso, saída. Mais aceso que o vermelho da marca.
- **Azul** (`info`): informativo, importado.
- **Roxo** (`approval`): aprovação pendente. Categoria fechada; estado novo não entra aqui.

Texto de estado sobre superfície usa o degrau `-400` de cada escala, que é ajustado por tema (`--success-fg`, `--warning-fg`, `--error-fg`, `--info-fg`) para manter contraste AA no escuro e no claro.

### Paper (tema claro)

- **Gelo** de fundo, **Papel Branco** no card, **Preto** no texto. No claro a elevação vem de sombra neutra; no escuro, de tom.

### Named Rules

**A Regra do Vermelho Único.** O vermelho da marca marca ação, posição e alerta. Seleção de filtro, aba simples e alternância são cinza (`secondary` com borda forte quando ligado). Três blocos vermelhos empilhados numa tela é sinal de que algum deles não é ação.

**A Regra do Estado.** Cor semântica reporta estado de OS, documento fiscal, conta ou saldo. Nunca é escolhida por variedade visual.

**A Regra do Sulco.** Campo de entrada é mais fundo que o card que o contém, nunca mais claro.

**A Regra da Escala Vermelha.** `primary-600` do Tailwind é o vermelho da marca em hex, mas não acompanha tema nem override. Use `bg-primary` / `text-primary`; para vermelho de estado use `error-*`.

## Typography

**Display:** Barlow Condensed (`--font-cond`)
**Números:** Barlow Semi Condensed (`--font-num`, classe `font-mono`): mais aberta que a dos títulos, para ler em 12-13px
**Corpo:** Inter (`--font-sans`), no lugar da fonte paga do manual da marca. Substituiu a Outfit, que perdia leitura em 12px sobre fundo escuro
**Placa:** Rajdhani (`--font-rajdhani`), pesos 600 e 700

**Character:** a condensada dá a leitura de torre de tempos: títulos estreitos, fortes, em caixa alta. A Inter é o texto corrido: altura-x alta e formas abertas, escolhida por legibilidade.

**Aviso:** O nome `font-mono` e a classe `.label-mono` ficaram por compatibilidade: nenhum dos dois é monoespaçado.

### Hierarchy

- **Display** (condensada 700, caixa alta, 34px no desktop e 28px no celular): título de página, classe `.page-title`. Uma ocorrência por tela.
- **Headline** (condensada 700, caixa alta, 18px, com régua): título de seção, classe `.section-divider`.
- **Title** (Inter 600, 14px): título de card e de bloco.
- **Body** (Inter 400, 14px): corpo padrão. No celular os campos sobem para 16px para o teclado não dar zoom.
- **Label** (Inter 600, 12px, caixa alta, tracking 0.06em, cor Alumínio): rótulo de campo e cabeçalho de coluna, classe `.label-mono`.
- **Métrica** (semicondensada 600, tabular): valor de KPI, dinheiro, quantidade, data.
- **Placa** (Rajdhani 700, tracking 0.08em): `.text-plate` ou atributo `data-plate`.
- **Número de OS** (semicondensada 700, tabular, vermelho): `.text-os-number`.

### Named Rules

**A Regra do Número Tabular.** Todo número comparável entre linhas usa `font-mono` (semicondensada com `tabular-nums`). Coluna de número que dança é ilegível em varredura vertical.

**A Regra da Placa.** Placa é sempre Rajdhani 700 com tracking largo. É como o pátio chama o carro; no card do Kanban ela é o elemento principal.

**A Regra do Título Nu.** Não há sobretítulo acima do título de página, nem ícone decorativo ao lado dele.

## Layout

O shell é uma **sidebar fixa de 248px** no desktop e uma **barra de abas inferior** de cinco itens no celular, com o botão Nova OS em faixa inclinada acima dela.

A sidebar tem quatro blocos, de cima para baixo: logo grande (72px) e o botão Nova OS; as áreas (Oficina, Comercial, Financeiro, Gestão) numa linha de abas, sempre no mesmo lugar; os módulos da área ativa, único bloco que rola; usuário, busca e sino.

**Os números do pátio moram no dashboard**, não na sidebar: o total em 148px, atrasadas e saem hoje ao lado e, para gerente e acima, os motivos de parada (aguardando autorização, aguardando peças, prontos p/ entrega). No celular o topo do dashboard leva logo, busca e sino. A sidebar só mostra a contagem na linha Ordens de Serviço.

**O gutter é do layout.** `main` aplica 32px de margem no desktop e 8px no celular. Página não soma padding próprio no wrapper raiz. O ritmo vertical dentro da página é `space-y-6` entre blocos.

**Controles têm três alturas e só três:** 40px (padrão: ação de página, toolbar, formulário, rodapé de dialog, campos), 36px (`sm` e `icon-sm`: dentro de linha de tabela ou card denso; também a linha do menu) e 44px (todos, no celular).

**Responsivo, viewport de referência 390px:**

- Tabela operacional vira cards no celular: tabela em `hidden md:block`, cards em `md:hidden space-y-2`. Tabela que ainda não virou cards fica em `ScrollFade`. `overflow-hidden` em wrapper de tabela é proibido.
- KPI: `grid grid-cols-2 gap-3 lg:grid-cols-4`.
- Cabeçalho de página: `PageHeader`; as ações quebram linha.
- Toolbar e filtros: `flex flex-wrap gap-2`, campos `min-w-0 flex-1`.
- Dialog: `flex max-h-[90dvh] flex-col` com conteúdo `min-h-0 flex-1`.

### Named Rules

**A Regra do Scroll Único.** A página nunca rola para o lado. Scroll lateral existe só em containers que o declaram: Kanban, `ScrollFade`, barra de abas com fade.

**A Regra do Rodapé em Grade.** Linha de dados de card de lista usa grade de colunas fixas (`grid-cols-[minmax(0,1fr)_96px_44px]`), nunca `justify-between`.

## Elevation & Depth

Tonal no escuro, com sombra só como assentamento; no claro a sombra carrega a elevação. As sombras de card leem cor e intensidade de `--shadow-color` e `--shadow-alpha`, então a mesma classe serve aos dois temas.

### Shadow Vocabulary

- **card**: repouso de card. Quase invisível no escuro.
- **card-hover**: resposta de card clicável.
- **dropdown**: menu, popover e toast, coisas que de fato sobrepõem.
- **kanban** e **kanban-drag**: card do quadro em repouso e na mão. O salto entre os dois é a única sombra dramática do sistema.

### Named Rules

**A Regra do Tom Antes da Sombra.** Para separar duas superfícies, mude o tom. Sombra só em elemento que flutua e pode ser fechado ou solto.

## Shapes

Cantos quase retos: 2px em botão e item de menu, 3px em card e campo, 4px em dialog. As exceções são o card de lista do celular (11px) e a régua de KPI (6px). `rounded-full` é exclusivo de pill de status e contador.

**A faixa inclinada** é a forma-assinatura. No botão primário ela é um pseudo-elemento com `skew(-12deg)` atrás do texto, para o anel de foco continuar retangular e visível. No item ativo do menu é um recorte em `clip-path`.

**A faixa de status** é uma barra de 4px (3px no celular) na aresta esquerda do card, na cor do status da OS.

Bordas são de 1px na cor Grafite e servem para delimitar.

### Named Rules

**A Regra do Pill Reservado.** Cápsula é sinal de estado. Botão, card e campo nunca são totalmente arredondados.

**A Regra do Card sem Moldura no Celular.** Card de lista no celular não tem borda: separa-se por tom, raio de 11px e faixa de status.

## Components

Todo componente abaixo vive em `src/components/ui`. Tela nova compõe estes; não reimplementa.

### Buttons (`Button`)

- **default:** faixa vermelha inclinada com texto branco. Uma por contexto. Classe `bg-*` no `className` não funciona nela; para outra cor use outra variante.
- **success:** a mesma faixa em verde, para confirmar entrega, faturar, aprovar.
- **destructive:** vermelho de erro sólido e reto, para excluir e rejeitar. Não se usa em ação repetida por linha.
- **outline:** borda em `foreground/30` e fundo transparente. A ação secundária.
- **secondary:** fundo Grafite com borda. É também o estado **ligado** de alternância (`aria-pressed`), quando ganha borda forte e peso 600.
- **ghost:** só texto ou ícone com hover. Ação terciária e o estado desligado de alternância.
- **link:** texto vermelho sublinhado no hover.
- **Tamanhos:** padrão 40px; `sm` 36px; `lg` 44px; `icon` 40px; `icon-sm` 36px. Todos têm no mínimo 44px no celular.
- **Estados:** `active:scale-[0.98]`, foco `ring-2 ring-ring ring-offset-2`, `disabled` com `opacity-50`.
- **Acessibilidade:** botão só de ícone deriva `aria-label` do `title`; sem `title`, dê `aria-label`.
- **Alternância:** seletor de período, tipo ou filtro usa `aria-pressed`, `secondary` quando ligado e `ghost` quando desligado. Se o ligado carrega estado semântico (mostrar entregues, mostrar canceladas), fica `outline` com tinta da cor do estado.
- **Não é `Button`:** opção de lista ou combobox, aba, linha ou card clicável, cabeçalho de tabela ordenável, alça de arrastar, controle de câmera e assinatura.

### Page header (`PageHeader`)

Título em `.page-title`, descrição em 14px Alumínio, seta de voltar opcional (`backHref`) e ações à direita que quebram linha no celular. Páginas com badge ou número ao lado do título montam o bloco à mão com o mesmo container (`flex flex-wrap items-end justify-between gap-x-4 gap-y-3`).

### Inputs / Fields (`Input`, `NativeSelect`, `Select`, `DateField`)

- **Style:** 40px (44px no celular), fundo Rebaixo, sem borda visível no escuro, raio 3px.
- **Focus:** `ring-2` vermelho translúcido e borda vermelha.
- **Error:** `aria-invalid` pinta borda e halo de erro. O estado é dirigido por ARIA, não por classe.

### Cards / Containers

- **Desktop:** `Card` com raio 3px, borda Grafite, fundo Chapa. Blocos de dashboard usam `bg-muted/50` sem borda.
- **Celular (lista):** sem borda, raio 11px, faixa de status de 3px, padding `px-3 py-2.5`, status como texto colorido.

### Status

- **`Badge`**: chip opaco (`bg-<sem>-100` + `text-<sem>-800`) para contagens e estados curtos.
- **`StatusBadge`**: único consumidor de `SERVICE_ORDER_STATUS_CONFIG`, a fonte das cores dos 17 status. Variante pill ou ponto pulsante com rótulo.
- **`StatusPill`**: tonal alpha (`bg-<sem>-500/10` + `text-<sem>-400`) para superfície densa de escritório.

Não misture os dialetos opaco e tonal na mesma tela.

### KpiStrip

Régua contínua de KPIs: grade com `gap-px` sobre fundo Grafite, o que desenha divisores de 1px sem borda. Pastilha de ícone de 26px, rótulo de 11px, valor em semicondensada 17px tabular.

### Navigation

- **Abas de área (sidebar):** ícone de 18px sobre rótulo em condensada caixa alta de 11px. A ativa tem régua vermelha de 2px embaixo e texto Gelo; as demais em `foreground/55`.
- **Módulos:** linhas de 40px, 14px. Item ativo em faixa vermelha recortada; os demais em `foreground/75`. Grupo com mais de dois filhos abre no lugar, com régua vertical.
- **Celular, barra de abas:** 60px, ícone e rótulo sempre visíveis. A aba ativa tem o ícone sobre uma faixa vermelha inclinada e o rótulo em Gelo (vermelho em texto de 12px não aguenta sol). Contador em pill vermelho.
- **Celular, Nova OS:** faixa vermelha inclinada de 48px com ícone e rótulo, acima da barra de abas à direita. Substitui o botão flutuante redondo.
- **Celular, painel Mais:** três partes, de cima para baixo: ferramentas (busca, sino, tema); o menu inteiro, uma seção por área com `.section-divider` e módulos em linhas de 44px em duas colunas, com a faixa vermelha no ativo; conta e Sair. Não há seletor de área: tudo está à vista.

### Kanban

Construído sobre `@dnd-kit`. Fases (Entrada, Produção, Acabamento, Saída) são um título com régua; não há faixa colorida nem caixa em volta das colunas.

- **Coluna:** 264px, rótulo e contagem em uma linha, raia em `bg-muted/25` sem borda. Coluna vazia encolhe para 168px e não desenha caixa; a área de soltar aparece tracejada em vermelho quando um card passa por cima.
- **Card:** a placa manda (Rajdhani 15px), com os dias na oficina à direita. Depois veículo, cliente e um rodapé em grade com número da OS, seguradora e atraso. O status não é repetido no card: a coluna já diz, e a faixa lateral carrega a cor.
- **Arrastar:** alça dedicada à esquerda da placa, para Enter abrir a OS e Espaço arrastar sem colidir.

### Toast

Fundo Chapa, borda Grafite, sombra `dropdown`, ícone na cor do estado. Sem botão de fechar e sem faixa lateral: some sozinho e pode ser arrastado.

### Motion

- `card-in` (250ms, translateY 8px) com stagger de 40ms nos cinco primeiros cards da lista do celular.
- `section-in` (150ms) na troca de seção do workspace da OS.
- `slide-in-left` (200ms) para drawer, `fade-in` (150ms).
- `pulse-slow` (4s) no ponto de status; `pulse-red` (1.5s) em alerta ativo.

`prefers-reduced-motion` degrada as entradas para fade de 150ms. Toda animação nova precisa desse caminho.

## Do's and Don'ts

### Do:

- **Do** montar cabeçalho com `PageHeader` e toda ação com `Button`, escolhendo variante e tamanho pelas regras acima.
- **Do** usar `bg-primary` / `text-primary` para a cor da marca.
- **Do** aplicar `font-mono` em todo valor comparável entre linhas.
- **Do** separar seções com `.section-divider` antes de considerar um card.
- **Do** criar superfície por tom e deixar o campo mais fundo que o card.
- **Do** usar `aria-pressed` em alternância, com `secondary` ligado e `ghost` desligado.
- **Do** consumir `SERVICE_ORDER_STATUS_CONFIG` via `StatusBadge` para status de OS.
- **Do** testar toda tela nova a 390px, com a tabela já convertida em cards.
- **Do** dar caminho de `prefers-reduced-motion` a qualquer animação nova.

### Don't:

- **Don't** escrever `<button>` com altura, padding ou fonte à mão (`h-8`, `px-3 py-1.5`, `text-xs`). Use `Button` e a prop `size`.
- **Don't** somar padding no wrapper raiz da página. O gutter é do layout.
- **Don't** pintar de vermelho o que é seleção, filtro ou alternância.
- **Don't** usar `destructive` sólido em ação repetida por linha de tabela; ali é `outline` ou `ghost`.
- **Don't** pôr sobretítulo acima de título nem ícone decorativo ao lado dele.
- **Don't** usar faixa colorida lateral em alerta ou toast; a faixa lateral é exclusiva do status da OS em card.
- **Don't** aplicar `rounded-full` em botão, card ou campo.
- **Don't** usar `justify-between` em linha de dados de card de lista.
- **Don't** colocar `overflow-hidden` em wrapper de tabela.
- **Don't** aninhar card dentro de card.
- **Don't** repetir no card a informação que o container já dá (o nome do status dentro da coluna daquele status).
- **Don't** escrever CSS contra `--font-inter`.
- **Don't** introduzir novo estado semântico em roxo.
