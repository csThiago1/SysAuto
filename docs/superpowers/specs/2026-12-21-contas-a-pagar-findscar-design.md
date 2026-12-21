# Contas a Pagar: importação do findscar e uso diário no ERP

Data: 21/12/2026. Pedido do Thiago nesta data.

## Intenção

O financeiro (Chrystyan e equipe) lança e paga as contas no findscar, que os usuários aprovaram.
O objetivo é que eles **parem de usar o Contas a Pagar do findscar e passem para o ERP**, levando
junto tudo o que já está lá. O ERP será o **único sistema**; o findscar será descontinuado. E,
nas palavras do Thiago, "preferencialmente tudo será automatizado, manual só em último caso ou
necessidade específica": a conta a pagar nasce sozinha da nota recebida pelo manifesto, e o
boleto se liga a ela sozinho pelo DDA (entrega 2). Para isso o ERP precisa (1) trazer as contas do findscar e (2) fazer o
dia a dia que eles fazem lá. O findscar é a especificação aprovada (ver memória
`findscar-e-o-norte` e `docs/findscar/analise-2026-11-17.json`, domínio financeiro).

## O que há no findscar (consultado em 21/12/2026, só leitura)

Tabela `dados` no Neon do findscar (`~/Downloads/Claude - Fin DSCAR`, `api/dados.js`):
`id TEXT` (ex.: `u1796132315602zws9`), `fornecedor` (texto livre), `data` (AAAA-MM-DD, é o
vencimento), `ndoc`, `valor`, `status` (`aberto`/`pago`), `datapgto` (AAAA-MM-DD ou vazio),
`categoria`, `obs`, `tipo` (`unico`/`parcelado`/`assinatura`), `codigo_barras`.

- 3.000 contas, vencimentos de 01/12/2025 a 16/10/2031; soma R$ 4,34 mi.
- 2.462 pagas (R$ 3,23 mi) e 538 em aberto (R$ 1,11 mi).
- 97 fornecedores distintos (maiúsculas/espaços ignorados); FORTBRAS, LUMI e PORTO CONSORCIO
  somam ~45% das linhas.
- Categorias: OFICINA 2.929, CASA 40, IMPOSTO 25, SAMUEL 4, OUTRO 2.
- Tipos: único 2.495, assinatura 425 (parcelas futuras já gravadas, até 2031), parcelado 80.
- 549 com código de barras.
- Não há CNPJ do grupo por conta.

## O que há no ERP de produção (21/12/2026, só contagens)

Nenhuma conta a pagar, 1 fornecedor, nenhuma despesa recorrente; usuários ativos: 3 OWNER e
1 ADMIN. Ou seja: a importação não encontra nada para duplicar hoje.

## Objetivos

1. Comando de importação, reexecutável, que traz as 3.000 contas e os 97 fornecedores.
2. Paridade do dia a dia do A Pagar com o findscar, o bastante para a virada.
3. Conta a pagar nascendo sozinha da nota recebida pelo manifesto.

## Ordem das entregas (aprovada pelo Thiago em 21/12/2026)

1. **Esta:** importação + dia a dia + conta nascendo da nota recebida.
2. DDA multi-CNPJ: o boleto chega do banco e se liga à conta pelo CNPJ do fornecedor, valor e
   vencimento. Depende de saber o banco e a API dele.
3. Painel do mês com gráficos, relatórios históricos de despesa e exportação CSV.

Depois, sem data: leitor de boleto por câmera/foto/PDF; PDF de lançamentos (só depois de
confirmar com o Chrystyan para quem vai); digitação por Enter.

## Anti-objetivos

- Sincronizar findscar e ERP continuamente (duas fontes da verdade).
- Escrever qualquer coisa no banco do findscar.
- Encher o razão contábil com um ano de lançamentos retroativos.
- Apagar título fisicamente (no ERP excluir continua sendo cancelar com motivo).

## Caminhos considerados

- **A. Comando no servidor lendo o banco do findscar (escolhido pelo Thiago).** Reexecutável,
  reconhece cada conta pelo id do findscar; roda agora para conferir e de novo no dia da virada.
  Custo: o endereço do banco do findscar fica numa variável do servidor até a virada.
- B. Arquivo exportado do findscar enviado por uma tela "Importar". Não guarda a senha, mas cada
  rodada é manual e exige tela nova.
- C. Sincronização contínua durante a transição. Descartado: conflito de baixas entre dois
  sistemas.

## Decisões

### Categoria (Thiago: "isso são categorias")
CASA e SAMUEL são categorias como as outras, sem tratamento especial. O A Pagar ganha um
cadastro simples de categorias de despesa (nome, ativo), semeado pela importação com as cinco do
findscar; o formulário escolhe da lista e permite criar uma nova na hora. A regra do razão não
muda: só gera lançamento de despesa quem tem conta de despesa (`expense_account`). *Chamada
minha:* a categoria tem uma conta de despesa padrão opcional, que pré-preenche a conta do título
novo; assim, com a categoria configurada, o título e o pagamento vão para o razão. Importados
nunca recebem conta de despesa.

### Importação
- Comando `importar_findscar_pagar` (app `accounts_payable`), com `--dry-run`, lendo a URL de
  `FINDSCAR_DATABASE_URL` com psycopg (já instalado) em conexão separada e só com `SELECT`.
  Roda no schema do tenant (`schema_context`), padrão `tenant_dscar`.
- `PayableDocument` ganha `external_ref` (id do findscar; único quando preenchido) e a origem
  nova `IMP` ("Importado do findscar").
- Mapeamento: `data` → `due_date` e `competence_date`; `ndoc` → `document_number`; `valor` →
  `amount`; `obs` → `notes`; `codigo_barras` → campo novo de código de barras; `categoria` →
  categoria; `empresa` vazia. Descrição: o findscar não tem; usar `obs` se houver, senão o nome
  do fornecedor.
- Fornecedor: casa por nome normalizado (maiúsculas, espaços colapsados) com uma `Person` que já
  tenha o papel SUPPLIER; se não houver, cria `Person` PJ só com o nome e o papel SUPPLIER.
- Pagas: o título fica `paid` com um `PayablePayment` pelo valor total, data = `datapgto` (ou
  `data` se vazio), forma "não informada" (escolha nova). **Sem lançamento contábil**: o comando
  cria o pagamento direto, sem passar por `record_payment`, e não preenche `expense_account`.
- Abertas: `open`, ou `overdue` se o vencimento já passou.
- Fornecedor com CNPJ que chegar depois (por NF-e) com outra razão social não é unificado
  automaticamente; hoje a produção tem 1 fornecedor, então não há o que casar (*chamada minha*).
- Reexecução (antes da virada o findscar manda; o A Pagar do ERP fica só para consulta até a
  virada — *chamada minha*): conta nova é criada; conta existente é
  atualizada com os dados do findscar; paga lá e aberta aqui ganha o pagamento; aberta lá e paga
  aqui tem o pagamento importado desativado; conta que sumiu do findscar é cancelada com motivo
  "Excluída no findscar" (o pagamento importado é desativado antes, porque título pago não
  cancela). Conta importada que recebeu pagamento feito no ERP, ou foi editada no ERP depois da
  importação, **não é sobrescrita**: vai para a lista de conflitos que o comando imprime. O comando imprime contagens e somas por situação dos dois lados para
  conferência.

### Dia a dia (paridade para a virada)
- **Lista por dia**: cartões por dia de vencimento com Total, Pago e Aberto; rodapé com os totais
  do filtro (calculados no servidor com os mesmos filtros). Filtro de mês (padrão mês atual, com
  "Todos os meses") excludente com período De/Até; filtros de situação, categoria, fornecedor e
  CNPJ; busca. O mês tem ~230 contas, acima do teto de 200 por página: a lista precisa trazer o
  mês inteiro.
- **Baixa em lote**: seleção por linha e por dia; barra com quantidade e soma; data única
  obrigatória que vale para todos, tudo ou nada (mesmo padrão de `record_receipts_batch` do
  A Receber); o lançamento contábil segue a regra atual (só quando a despesa foi reconhecida).
- **Reabrir**: estorno de baixa (como `reverse_receipt` do A Receber), individual e em lote; o
  título volta a aberto/vencido e o lançamento é estornado.
- **Criar já pago**: opção "Já pago em [data]" no formulário (cria e baixa).
- **Editar** título aberto ou vencido (o PATCH existe; falta a tela).
- **Fornecedor rápido**: campo com sugestão dos fornecedores; nome que não existe cria o
  fornecedor (PJ, só nome, em maiúsculas) ao salvar.
- **Parcelado e assinatura**: parcelas mensais no mesmo dia (limitado ao último dia do mês),
  2 a 360, valor por parcela ou total (centavos na última), nº do documento com sufixo (i/n);
  assinatura = N meses (1 a 120) com o mesmo valor.
- **Código do boleto colado ou digitado**: guarda a linha digitável e preenche valor e vencimento
  pelas regras do findscar (44 dígitos, DV módulo 11, tenta invertido, guarda 47; fator a partir
  de 22/02/2025; arrecadação, começando com 8, guarda os 44 crus). Lógica portada com testes.

### Permissões (*chamada minha*)
Iguais às do A Receber: criar e editar a partir de Consultor; pagar, pagar em lote, reabrir e
cancelar a partir de Gerente. Antes da virada, cada pessoa do financeiro precisa de usuário com
Gerente ou acima (hoje só existem 3 OWNER e 1 ADMIN).

### Conta nascendo da nota recebida
- Hoje a conta nasce quando alguém gera estoque a partir de uma NF-e de entrada
  (`fiscal/services/ingestao.py`, vencimento fixo em 30 dias). **Isso deixa de criar conta**: ao
  gerar estoque, a NF-e de entrada só se liga à conta que já nasceu da nota recebida (se houver).
- Gatilho: a `NotaRecebida` de NF-e ganha o XML completo (o manifesto já faz a ciência
  automática, `proprio/manifesto.py`). Só notas autorizadas em que o grupo é o destinatário da
  compra.
- Uma conta por parcela do grupo de cobrança da NF-e (`<cobr><dup>`: número, vencimento, valor);
  nº do documento = número da nota com o número da parcela. Fornecedor pelo CNPJ do emitente
  (mesma busca por hash que a ingestão já usa, criando o fornecedor se não existir); CNPJ do grupo
  (`empresa`) pelo CNPJ destinatário. Origem `NFE_E`, ligada à nota recebida, reexecução sem
  duplicar.
- NF-e sem grupo de cobrança: uma conta pelo valor total, vencendo na data de emissão, marcada
  para conferência (*chamada minha*).
- NFS-e em que o grupo é tomador (ADN): uma conta pelo valor líquido quando o XML trouxer (senão o
  total), vencendo na data de emissão, marcada para conferência (*chamada minha*: a NFS-e não tem
  vencimento).
- Nota cancelada, desconhecida ou marcada como operação não realizada: a conta aberta é
  cancelada com o motivo; se já tiver pagamento, entra num aviso para o financeiro.
- **Data de corte**: notas emitidas antes da data da virada não geram conta (essas contas vêm do
  findscar). A data fica numa configuração do servidor; sem ela, nada é gerado (*chamada minha*).
- Pré-requisito fora do código: a produção ainda não tem nenhuma nota recebida; o manifesto só
  traz notas depois que o A1 de cada CNPJ estiver cadastrado.

## Virada (roteiro)

1. Rodar o comando em `--dry-run` em produção e conferir as somas com o findscar.
2. Rodar de verdade; o financeiro confere no ERP.
3. Cadastrar o A1 de cada CNPJ (se ainda não estiver) e definir a data de corte = dia da virada.
4. No dia combinado, rodar de novo e parar de lançar no findscar.
5. Tirar `FINDSCAR_DATABASE_URL` do servidor.

## Restrições

- Padrões do repo: `PermissionsByActionMixin`, `useCreate/useUpdate/useDelete`, tipos gerados
  (`make gen-api-types`), `MONEY_FIELD_KWARGS` em campos novos, responsivo em 390px com cards no
  celular, nada de PII em log.
- Tudo em português nas telas; push direto na main e deploy pelo `deploy.sh`.

## Deixado para quem constrói

- Como a lista traz o mês inteiro (página maior só nesse endpoint ou várias páginas).
- Nome e forma do campo de código de barras e da categoria (FK para o cadastro).
- Se o pagamento importado usa um marcador próprio para ser reconhecido na reexecução.
- Layout exato da lista por dia, seguindo o padrão do A Receber.
