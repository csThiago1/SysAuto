# Emissão fiscal própria e agente fiscal — desenho

Data: 14/12/2026 · Status: para aprovação do Thiago (revisado com as respostas de 14/12)

## 1. Intenção

O ERP passa a emitir sozinho as notas da DS Car (NFS-e, NF-e e NFC-e), assinando com o
certificado digital A1 de cada CNPJ do grupo, sem a Focus NF-e nem outro serviço de terceiros
no caminho da nota.

O porquê, nas palavras do Thiago: ter **agentes próprios** cuidando sempre do módulo fiscal —
emitir da melhor forma, ajustar os códigos, tratar a substituição tributária das peças e fazer
o possível para melhorar os tributos. A emissão própria é a base: o agente só consegue cuidar
do que o próprio ERP emite e enxerga.

Contexto que já existe:
- Multi-CNPJ num tenant só, CNPJ escolhido por título/nota (entregue em `ba4cc654`).
  `pricing_profile.Empresa` é o CNPJ do grupo; `FiscalConfigModel` é o emissor de um CNPJ
  (casados pelo CNPJ; `FiscalService.get_config(cnpj=...)`).
- `apps/fiscal` (~6 mil linhas) faz tudo pela Focus: builders de NFS-e nacional
  (`services/manaus_nfse.py`), NF-e (`nfe_builder.py`), NFC-e (`nfce_builder.py`), consulta,
  cancelamento, CC-e, inutilização, NF-e recebidas (`ingestao.py`, `auto_import.py`), DANFE,
  e-mail e webhooks. `FiscalDocument`, `FiscalDocumentItem`, `FiscalEvent`, `NFeEntrada`,
  `NFeEntradaItem` já existem.
- **Produção nunca emitiu nota pelo ERP** (nenhum `FiscalConfigModel` cadastrado em
  14/12/2026). Não há emissão em uso para migrar.
- **As duas empresas do grupo** (Thiago, 14/12/2026), ambas já emitindo nota hoje por outro
  sistema, cada uma com o seu A1:
  - *Principal* — Lucro Presumido (CRT 3). Cuida de praticamente tudo; vai ser desligada mais
    à frente.
  - *Segunda* — Simples Nacional (CRT 1). Hoje só particulares; vai receber outros serviços
    até substituir a principal por completo. Somados, os faturamentos dão cerca de
    R$ 9 mi/ano, então a segunda vai sair do Simples (limite R$ 4,8 mi; sublimite de ICMS/ISS
    R$ 3,6 mi) quando absorver a principal.
- Seguradoras com vários CNPJs já são tratadas: `Insurer.cnpjs`, `ServiceOrder.insurer_cnpj`
  vindo do orçamento (Cilia e o leitor HTML da HDI), e o faturamento trava se o CNPJ do
  sinistro não tem tomador cadastrado.

## 2. Objetivos

1. Emitir, consultar, cancelar e substituir NFS-e direto na API nacional (Manaus usa só a
   NFS-e Padrão Nacional desde 01/01/2026).
2. Emitir, consultar, cancelar, corrigir (CC-e) e inutilizar NF-e direto na SEFAZ-AM;
   NFC-e na sequência.
3. Buscar as NF-e recebidas de cada CNPJ direto no Ambiente Nacional (distribuição DF-e) e
   guardar, por item, o ICMS-ST retido na compra.
4. Na venda de peça, aplicar o ICMS-ST certo por item: ST já pago na compra → sai como ST
   retido (CFOP 5.405; CST 60 no Regime Normal, CSOSN 500 no Simples), sem pagar ICMS duas vezes.
5. Agente fiscal que classifica os itens, decide e **emite sozinho as notas rotineiras**, manda
   o resto para aprovação, entende rejeições, cuida do CNPJ do sinistro nas seguradoras que
   mudam de CNPJ (HDI) e leva ao contador as oportunidades de pagar menos imposto.
6. Desligar a Focus.

## 3. Não-objetivos

- Mudar regime tributário, enquadramento ou benefício fiscal de um CNPJ: o agente aponta e
  mostra a conta; o contador decide e alguém altera o cadastro.
- Gerar guia de ISS (segue no Nota Manaus) ou apurar impostos (SPED, EFD) neste projeto.
- Emitir CT-e, MDF-e ou nota de entrada própria.
- Escolha de peça (genuína × similar) ou troca × reparo no orçamento.

## 4. Anti-objetivos (falha mesmo que "funcione")

- Nota duplicada ou numeração furada por retentativa após timeout.
- Nota que sai diferente a cada vez para o mesmo caso (decisão de IA sem regra por trás).
- IA montando XML ou transmitindo sem passar pelo validador determinístico.
- Certificado, senha ou PII em log, em resposta de API ou no prompt da IA.
- Emissão automática de caso que nenhuma regra aprovada cobre.
- Ficar refém de um terceiro de novo (serviço de emissão, agregador, API paga de CNPJ).

## 5. Restrições

- Documento fiscal tem valor legal: XML validado contra o schema oficial vigente antes do
  envio; XML autorizado guardado (mínimo 5 anos, S3/MEDIA) junto com o protocolo.
- Cada CNPJ tem o seu A1, sua numeração e seu ambiente (homologação/produção).
- Prazos: NF-e cancela em até 24 h da autorização; NFS-e de Manaus é substituída em até 9 dias.
- IBS/CBS: preenchimento obrigatório por lei desde 2026; a rejeição automática pela SEFAZ
  foi adiada sem data (fontes divergem). Os builders já nascem com os grupos IBS/CBS e o
  `cClassTrib` por item; conferir a NT 2025.002 vigente antes de cada fatia.
- Dependências: o backend roda `cryptography` 51 e `pyOpenSSL` 26. O extra `sign` da nfelib
  (via `erpbrasil.assinatura`) exige `pyOpenSSL<24.3` e `signxml<4`, o que derrubaria a
  criptografia que o login e os campos criptografados usam. **Não instalar os extras `sign`,
  `nfse` nem `soap` da nfelib.**
- Regras da casa: Celery recebe `tenant_schema`; nada de `str(e)` para o usuário; LGPD (CPF/CNPJ
  de pessoa física criptografados; sem PII em log).

## 6. Abordagens consideradas

**Emissor**
1. *Sobre biblioteca aberta (escolhida pelo Thiago).* `nfelib` 3.4 (MIT, Akretion, release
   06/12/2026): classes geradas dos schemas oficiais de NF-e, NFC-e e NFS-e nacional,
   atualizadas a cada nota técnica. Roda dentro do ERP; não é serviço de terceiro. Nós
   escrevemos assinatura, transporte, numeração, guarda, DANFE, eventos e fila.
2. *Tudo nosso a partir dos XSD.* Controle total, mas meses a mais e cada NT nova vira
   trabalho nosso. Só se a nfelib se mostrar ruim no spike.

**Agente**
- *Regras e histórico primeiro, IA só onde há julgamento* (a única que faz sentido). IA
  decidindo cada nota foi descartada: cara, não auditável e não repetível.

## 7. Desenho

### 7.1 Certificado A1 por empresa
- Novo model `CertificadoDigital` (app `fiscal`): FK `pricing_profile.Empresa`, PFX
  criptografado (base64 em `EncryptedTextField`), senha criptografada, `titular_cnpj`,
  `valido_de`, `valido_ate`, `ativo`. Upload só ADMIN+; o upload abre o PFX, confere que o
  CNPJ do certificado é o da empresa e grava as datas.
- O PFX só é aberto em memória na hora de assinar/conectar; arquivo temporário (se o
  `requests` exigir PEM) com permissão 0600, apagado no `finally`.
- Aviso 30, 15 e 5 dias antes do vencimento (tarefa diária + notificação no ERP).

### 7.1.1 Regime por emissor, com data
- O regime (`regime_tributario`) deixa de ser um valor solto: cada emissor guarda o regime
  com início de vigência, porque a segunda empresa vai trocar de Simples para outro regime.
  CST × CSOSN, ST e `cClassTrib` saem do regime vigente na data da nota.
- O agente acompanha o faturamento acumulado de 12 meses da empresa do Simples e avisa
  com antecedência (ex.: a 80 % e 95 % do sublimite e do limite) — decisão e mudança de
  regime ficam com o contador.

### 7.1.2 Numeração (as duas já emitem por outro sistema)
- *Decisão do desenho, a confirmar com o contador:* enquanto o sistema atual ainda emitir, o
  ERP usa **série própria nova** por CNPJ e tipo de documento (ex.: série 2 de NF-e e de DPS),
  com número inicial cadastrado na configuração. Assim os dois sistemas convivem sem
  duplicidade; quando o antigo parar, o ERP segue na sua série.

### 7.2 Provedor por emissor (troca sem big bang)
- `FiscalConfigModel.provedor` = `focus` | `proprio` (default `focus` para não mudar dev).
- `FiscalService` chama uma interface única por tipo de documento:
  `emitir`, `consultar`, `cancelar`, `substituir` (NFS-e), `cce`, `inutilizar` (NF-e/NFC-e).
  `FocusEmissor` embrulha o cliente atual; `EmissorProprio` é o novo. Volta para a Focus é
  trocar o campo — vale enquanto a Focus não for desligada (fatia 9).
- Os builders atuais deixam de produzir o JSON "flat" da Focus e passam a produzir um modelo
  interno (dados da nota) que cada provedor converte. O `EmissorProprio` converte para as
  classes da nfelib → XML.

### 7.3 Emissor próprio — pipeline comum
1. Número: `select_for_update` no `FiscalConfigModel` (já existe `seq_*`).
2. Modelo interno → classes nfelib → XML.
3. Validação contra o XSD da versão vigente (nfelib/xsdata). Falhou → não envia; erro claro.
4. Assinatura XMLDSig enveloped com o A1 (§7.4).
5. Envio com TLS mútuo usando o A1 (`requests` + certificado do cliente).
6. Resposta → status, chave, protocolo, mensagem; XML autorizado (`procNFe`/NFS-e) salvo.
7. `FiscalEvent` registra cada passo (payload sem PII sensível, duração, erro).

**Idempotência (anti-duplicata).** Antes de reenviar após timeout ou erro de rede, consultar
o documento pela chave (NF-e/NFC-e) ou pelo identificador da DPS (NFS-e). Só reenvia se a
consulta disser que não existe. A chave/Id da DPS é gerada antes do primeiro envio e gravada
no `FiscalDocument` — retentativa usa a mesma.

**Síncrono.** NF-e/NFC-e com `indSinc=1` (um documento por lote); NFS-e nacional responde
na hora. Webhooks da Focus deixam de ser necessários no provedor próprio.

**DANFE / DANFSe / DANFCe.** `brazilfiscalreport` (LGPL, usada como biblioteca, sem
alteração) ou templates WeasyPrint já usados em `apps.documents` — decidir no spike.
E-mail ao destinatário com XML + PDF pelo e-mail do ERP (hoje `email: not_configured` em
produção: dependência a resolver antes da fatia 2 ir para produção).

### 7.4 Assinatura
- NF-e/NFC-e 4.00 exigem RSA-SHA1 + C14N, referência ao `Id` de `infNFe`. `signxml` 4+ não
  assina SHA-1. Caminho: assinatura enveloped própria com `lxml` (C14N) + `cryptography`
  (PKCS#1 v1.5), ~80 linhas com testes contra XML assinado de referência; ou `xmlsec`
  (python-xmlsec) se a imagem Docker aceitar `libxmlsec1`. Decidir no spike.
- NFS-e nacional: algoritmo conforme o manual da DPS vigente (conferir no spike).

### 7.5 NFS-e nacional (Manaus)
- DPS montada a partir do builder atual de `manaus_nfse.py` (código de serviço 14.12.01,
  NBS 1.2001.31.00, ISS 2 %), XML assinado, compactado (GZip) e enviado em Base64 à API
  Sefin Nacional; endpoints de produção restrita para homologação.
- Consulta por Id da DPS/chave; cancelamento por evento; **substituição** (prazo de 9 dias)
  ligada a `FiscalDocument.substituida_por`.
- Conferir no Swagger oficial: versão do leiaute, códigos de ambiente, status da API de
  DANFSe (relatos de desativação em 08/2026 → gerar o DANFSe nós mesmos).

### 7.5.1 Uma OS, vários documentos
- Serviços e peças da mesma OS podem sair por CNPJs diferentes (decisão de 14/12/2026; o
  faturamento já grava o CNPJ por título). A idempotência deixa de ser "uma NF-e por OS" e
  passa a ser por (OS, CNPJ emissor, tipo de documento, título).
- **Uma nota por título.** A nota de cada título tem o valor e o destinatário daquele título.
- **Franquia** (Thiago: o segurado paga a franquia dele, e a oficina às vezes dá desconto por
  promoção). Hoje a franquia vira só título, sem nota. No desenho:
  - a seguradora recebe nota do que ela paga (total menos a franquia), como o faturamento já
    divide;
  - o cliente recebe nota da franquia pelo valor cobrado; o desconto da oficina aparece
    como desconto na nota do cliente, nunca escondido no valor;
  - a franquia cobre primeiro os serviços e depois as peças (regra atual do faturamento),
    então a nota do cliente pode ser NFS-e, NF-e ou as duas.
  - *A confirmar com o contador* antes da fatia 2 ir para produção.
- *Decisão do desenho, a confirmar com o contador:* peça fornecida pela seguradora
  (`origem=seguradora`) não entra na NF-e — não é venda da DS Car.

### 7.5.2 Gatilho (Thiago: "Faturar OS")
- O clique em **Faturar OS** continua sendo o gatilho. Nota rotineira sai na hora.
- Nota que cai na revisão: o título nasce igual, o faturamento não espera; a nota sai depois
  de aprovada, ligada ao título, e o título mostra "nota pendente de revisão".

### 7.6 NF-e e NFC-e (SEFAZ-AM)
- Web services SOAP 4.00 da SEFAZ-AM (autorização, retorno, consulta protocolo, status
  serviço, eventos, inutilização); contingência conforme a NT vigente para o AM (SVC).
- NFC-e: CSC e id do CSC por emissor (`FiscalConfigModel`), QR Code, contingência offline
  (`tpEmis=9`) com transmissão posterior.
- CFOP e CST/CSOSN por item vêm da classificação (§7.8), não mais de
  `cst_icms_saida` fixo para a nota inteira.

### 7.7 NF-e recebidas e ICMS-ST da compra
- Distribuição DF-e do Ambiente Nacional por CNPJ com o A1: `ultNSU` guardado por empresa,
  manifestação (ciência) para baixar o XML completo. Substitui `listar_nfes_recebidas` da Focus
  e alimenta `NFeEntrada` como hoje.
- `NFeEntradaItem` ganha os dados fiscais do item de compra: `cfop`, `cst_icms`/`csosn`,
  `cest`, `orig`, `vBCSTRet`, `pST`, `vICMSSubstituto`, `vICMSSTRet`, `vBCST`, `vICMSST`.
- `NFeEntrada` passa a guardar o **CNPJ destinatário** (qual empresa do grupo comprou); a
  distribuição DF-e já busca por CNPJ.
- Histórico por peça: compras da peça **feitas pelo mesmo CNPJ que vai vender**. ST pago pela
  outra empresa não vale para esta (as duas são empresas diferentes: passar peça de uma para a
  outra é venda entre empresas, não transferência).
- **Compra sem nota** (recibo, cupom etc. — Thiago: acontece muito): a peça não tem prova de
  ST nem de origem. Regra: sai com tributação normal (nunca como ST retido) e entra no
  relatório do contador com o valor de ICMS que se deixou de aproveitar. O risco fiscal de
  revender mercadoria comprada sem nota (presunção de omissão de entrada) é assunto do
  contador; o agente mostra o tamanho do problema todo mês para a decisão de passar a comprar
  sempre com nota.

### 7.8 Classificação fiscal e ICMS-ST na venda
- Novo model `ClassificacaoFiscal` por item vendável. *Chave (decisão do desenho):* o
  `inventory.Product` da peça quando existe; senão `part_number` normalizado + descrição
  normalizada (peças do Cilia em texto livre); serviço pelo item do catálogo. Conciliar com o
  catálogo não vira pré-requisito do faturamento. Campos: NCM, CEST, origem, CFOP interno/interestadual, CST ou CSOSN conforme o regime do
  emissor, `cClassTrib` IBS/CBS, `fonte` (regra, histórico, IA), `status` (proposta,
  aprovada), `aprovada_por`, `aprovada_em`.
- Nova tabela `RegraST` (NCM/CEST, vigência, observação) com os NCMs sujeitos a ST no AM,
  cadastrada e conferida pelo contador. O agente usa; não inventa.
- Decisão por item de peça na NF-e:
  - NCM na `RegraST` **e** última compra da peça com ST retido → CFOP 5.405 (6.404 fora do
    estado, a confirmar), CST 60 / CSOSN 500, informando `vBCSTRet`/`vICMSSTRet` da compra.
  - NCM fora da `RegraST` → tributação normal da classificação.
  - NCM na `RegraST` e compra **sem** retenção (ou peça sem histórico) → **não é rotineira**:
    vai para a fila com o alerta "pode haver ST a recolher na entrada — ver com o contador".

### 7.9 Agente fiscal
**Núcleo determinístico (sem IA).** Para cada nota a emitir:
1. Destinatário: tomador existe para o CNPJ certo (seguradora: `insurer_cnpj` do sinistro).
2. Cada item tem `ClassificacaoFiscal` **aprovada**; peças passam pela decisão de ST (§7.8).
3. Valores conferem com a OS/título; XML passa no XSD; certificado válido.
Tudo verde → **nota rotineira → emite sozinho**. Qualquer item vermelho → fila "Revisão
fiscal" com a proposta do agente e o motivo.

**IA (Claude, via `anthropic` já instalado), só nestes pontos:**
- Item sem classificação: propõe NCM/CEST/CFOP/CST/`cClassTrib` a partir da descrição, da
  NF-e de compra e da tabela de NCM; resposta estruturada (JSON validado), fica `proposta`
  até alguém aprovar. Aprovada uma vez, vira regra e as próximas são rotineiras.
- Rejeição da SEFAZ/Sefin: lê `cStat`/mensagem, explica em português simples e propõe a
  correção; correção que muda classificação volta para aprovação.
- Seguradoras com CNPJ por sinistro (HDI): orçamento sem CNPJ, CNPJ diferente entre versões
  do orçamento, CNPJ novo sem tomador → avisa e deixa o tomador pré-preenchido para alguém
  confirmar; nota emitida para o CNPJ errado → prepara a substituição dentro do prazo.
- Relatório mensal de oportunidades para o contador (ex.: ST paga em dobro, NCM com
  tributação melhor, crédito não aproveitado, compras sem nota, distância do limite do
  Simples), com a conta; nada é aplicado sozinho.

A IA nunca monta XML, nunca transmite, nunca altera `FiscalConfigModel`/regime e só vê os
dados necessários (sem CPF, sem certificado). Cada proposta e decisão vira registro auditável
(quem/qual regra/qual modelo, antes/depois).

**Quem aprova a fila:** papel a definir (ver §9); o contador pode ter acesso só à fila e
aos relatórios.

## 8. Fatias (ordem)

0. **Spike** (descartável): nfelib gera NF-e e DPS válidas no XSD; assinatura SHA-1 aceita
   pelo validador da SEFAZ; envio em homologação de 1 NFS-e e 1 NF-e com o A1 real de um CNPJ.
1. Certificado A1 por empresa + `provedor` por emissor + interface de emissor (Focus embrulhada).
2. NFS-e nacional própria: emitir, consultar, cancelar, substituir, DANFSe, e-mail.
3. NF-e própria SEFAZ-AM: emitir, consultar, cancelar, CC-e, inutilizar, DANFE, contingência.
4. Distribuição DF-e por CNPJ + dados de ST por item de compra.
5. `ClassificacaoFiscal` + `RegraST` + ST por item na venda.
6. Agente: núcleo determinístico, fila "Revisão fiscal", emissão automática das rotineiras,
   IA para classificar itens novos.
7. Agente: rejeições, CNPJ por sinistro (HDI), relatório para o contador.
8. NFC-e (CSC, QR Code, contingência offline) — só se alguma empresa vender no balcão com
   NFC-e (em aberto).
9. Desligar a Focus (remover cliente, webhooks, token, comando `register_focus_webhook`).

Cada fatia: homologação primeiro, produção só depois de notas reais conferidas.

## 9. Em aberto

- Quem aprova a fila "Revisão fiscal" (papel) e se o contador entra no ERP.
- Se alguma empresa emite NFC-e (decide se a fatia 8 existe).
- De onde vêm os dados (razão social, endereço, IE/IM) de um CNPJ novo de seguradora sem
  usar API paga de terceiros: do próprio orçamento da seguradora, de digitação, ou de consulta
  pública oficial — a definir.
- Com o contador: notas da franquia (§7.5.1), série nova (§7.1.2), peça fornecida pela
  seguradora fora da NF-e, compras sem nota (§7.7), CFOP interestadual para ST.
- Confirmar no spike: algoritmo da assinatura da DPS, leiaute vigente, contingência do AM.
- Antes da fatia 0: A1 de uma das empresas disponível para o teste em homologação.

## 10. O que fica para quem constrói

Nomes de módulos e arquivos, formato do modelo interno da nota, estratégia de testes
(XML de referência, homologação), tela da fila (seguindo o padrão do A Receber), modelo
Claude (o mais recente disponível), cadência das tarefas Celery.

## Fontes consultadas
- Manaus NFS-e Padrão Nacional: coad.com.br/home/noticias-detalhe/136986; portaldoholanda.com.br (NFS-e Nacional Manaus)
- API Sefin/ADN (DPS assinada com A1, mTLS): github.com/heviane/nfse-nacional-api; notagateway.com.br/blog/api-nfse-nacional
- IBS/CBS na NF-e 2026: taxcel.com.br/ibs-cbs-nota-fiscal-2026-obrigatorio-rejeicao; triviumcontabil.com.br/ibs-e-cbs-na-nota-fiscal
- nfelib: pypi.org/project/nfelib (MIT, 3.4.0, 06/12/2026)
