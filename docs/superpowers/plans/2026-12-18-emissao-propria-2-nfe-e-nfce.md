# NF-e e NFC-e próprias (SEFAZ-AM) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O ERP emite, consulta, cancela, corrige (CC-e) e inutiliza NF-e (modelo 55) e emite/consulta/cancela NFC-e (modelo 65) direto na SEFAZ-AM, com o A1 de cada CNPJ, gerando o DANFE/DANFC-e oficial — sem a Focus.

**Architecture:** O `NFeBuilder`/`NfceBuilder` atuais continuam produzindo o dicionário "flat" (regra de negócio já testada); um conversor novo (`proprio/nfe_xml.py`) transforma esse dicionário em XML NF-e 4.00, assinado com a assinatura própria (C14N inclusiva, RSA-SHA1) e validado no XSD oficial. Um emissor novo (`proprio/nfe_sefaz.py`) fala SOAP 1.2 com a SEFAZ-AM por mTLS e devolve `RespostaEmissor` com as mesmas chaves que o `FiscalService` já sabia ler da Focus; o `FiscalService` volta a ter o fluxo de NF-e/NFC-e que existia antes de `0c7830a1`, com o cliente Focus trocado pelo emissor próprio.

**Tech Stack:** Django 5, lxml, cryptography, requests (mTLS), brazilfiscalreport 1.5.0 (DANFE/DANFC-e/DACC-e), pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-emissao-propria-e-agente-fiscal-design.md` (§7.1.2, §7.3, §7.4, §7.6; fatias 3 e 8).

## Global Constraints

- Nenhum serviço de terceiro no caminho da nota; não instalar nfelib, `erpbrasil.assinatura` nem `signxml<4`. XSDs oficiais copiados (MIT, nfelib 3.4.0) para `apps/fiscal/proprio/esquemas/`.
- XML validado contra o XSD oficial **antes** de qualquer envio; falhou → não envia, erro claro.
- Assinatura: XMLDSig enveloped RSA-SHA1, C14N **inclusiva** (`assinar(..., c14n="inclusiva")` de `proprio/assinatura.py`), referência ao `Id` de `infNFe` / `infEvento` / `infInut`.
- Chave de acesso gerada e gravada em `FiscalDocument.key` **antes** do primeiro envio; retentativa usa a mesma chave; antes de reenviar após timeout/erro de rede, consultar pela chave (`NfeConsulta4`) — nota duplicada é falha do produto.
- `indSinc=1`, um documento por lote (`idLote` 15 dígitos).
- `data_emissao`/`dhEmi`/`dhEvento` sempre America/Manaus (`-04:00`), sem microssegundos.
- Homologação (`tpAmb=2`): `dest/xNome` = `NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL`; na NFC-e o `xProd` do 1º item = `NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL`.
- Regime Normal (CRT 3): CST do ICMS/PIS/COFINS; Simples (CRT 1): CSOSN 102, PIS/COFINS 07 (regras do builder atual). `valor_bruto = qty × price` sem desconto. Razão social EXATA do cadastro.
- Série própria nova por CNPJ e modelo (`serie_nfe`, `serie_nfce`, default `"2"`), número inicial = `seq_nfe`/`seq_nfce` (decisão do desenho §7.1.2, a confirmar com o contador).
- TLS da SEFAZ-AM: cadeia ICP-Brasil (AC SERPRO SSLv1 ← AC Raiz Brasileira v10), fora do `certifi` → `verify` usa um bundle `certifi` + raiz ICP-Brasil v10 (SHA-256 `6E:0B:FF:06:9A:26:99:4C:15:DE:2C:48:88:CC:54:AF:84:88:2E:54:95:B7:FB:F6:6B:E9:CC:FF:EC:74:89:F6`). Nunca `verify=False`.
- XML autorizado (`procNFe`), eventos (`procEventoNFe`) e inutilizações (`procInutNFe`) guardados em `default_storage` sob `fiscal-proprio/nfe/{ambiente}/` (S3 em prod), mínimo 5 anos.
- Certificado/senha só via `certificado_do_emissor(config)` / `SessaoMtls`; nunca em log, resposta, `FiscalEvent`. Sem `str(e)` para o usuário; sem CPF/CNPJ de pessoa em log; `logger = logging.getLogger(__name__)`; type hints + docstrings Google.
- Testes: `docker exec -e COLUMNS=250 -e DJANGO_SETTINGS_MODULE=config.settings.test paddock_django timeout 900 pytest <paths> -q -p no:cacheprovider -o addopts="" --tb=short` (`--create-db` com migration nova). Nunca dois pytest juntos. Nenhum teste faz rede (sessão falsa).
- Commits conventional PT-BR terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; `git add` só dos arquivos da task; nunca `apps/dscar-web/next-env.d.ts`.

## Fatos verificados (spikes de 18/12/2026, homologação, A1 do Simples)

- SEFAZ-AM NF-e hom: `https://homnfe.sefaz.am.gov.br/services2/services/{Servico}`; prod: `https://nfe.sefaz.am.gov.br/services2/services/{Servico}`.
- SEFAZ-AM NFC-e hom: `https://homnfce.sefaz.am.gov.br/nfce-services/services/{Servico}`; prod presumida `https://nfce.sefaz.am.gov.br/nfce-services/services/{Servico}` (confirmar na 1ª emissão real).
- Serviços (nos dois): `NfeAutorizacao4` (ns `http://www.portalfiscal.inf.br/nfe/wsdl/NFeAutorizacao4`, ação `nfeAutorizacaoLote`), `NfeRetAutorizacao4`, `NfeConsulta4` (ns `.../NFeConsultaProtocolo4`, ação `nfeConsultaNF`), `NfeStatusServico4` (ns `.../NFeStatusServico4`, ação `nfeStatusServicoNF`, respondeu cStat 107), `RecepcaoEvento4` (ns `.../NFeRecepcaoEvento4`, ação `nfeRecepcaoEvento`), `NfeInutilizacao4` (ns `.../NFeInutilizacao4`, ação `nfeInutilizacaoNF`). SOAP 1.2: `<nfeDadosMsg xmlns="{ns}">` direto no Body; resposta em `nfeResultMsg`.
- IE do Simples 06637044000103 = `042126762` (CadConsultaCadastro4, cSit 1). Precisa estar em `FiscalConfigModel.inscricao_estadual` do emissor.
- NFC-e QR Code (NT 2025.001 v1.02): versão 3 on-line = `{url_qrcode}?p={chave}|3|{tpAmb}` — **sem CSC**. Se a UF não aceitar v3 → cStat 407; aí cai na v2 (`?p={chave}|2|{tpAmb}|{idCSC}|{hash}`, hash = SHA-1 hex maiúsculo de `{chave}|2|{tpAmb}|{idCSC}{CSC}`), que exige CSC/idCSC do portal da SEFAZ-AM. Texto da NT extraído em `.superpowers/sdd/2026-12-18-emissao-propria-2-nfe-e-nfce/nt2025001.txt`.
- Assinatura, SOAP (`proprio/sefaz_soap.chamar_soap`, `validar_xsd`, `FalhaTransporte`), mTLS (`proprio/mtls.SessaoMtls`) e evento NF-e no AN (`proprio/manifestacao.py`) já existem do plano 3 — reusar.
- Fluxo NF-e/NFC-e do `FiscalService` antes da remoção da Focus: `git show 0c7830a1^:backend/core/apps/fiscal/services/fiscal_service.py` (emit_nfe, emit_manual_nfe, emit_nfce, consult/cancel/cce por tipo); views em `git show 0c7830a1^:backend/core/apps/fiscal/views.py`.

## Review Focus

1. **Timeout depois do envio** → a nota pode ter sido autorizada: a próxima tentativa consulta pela chave gravada e só reenvia se a SEFAZ disser que não existe (cStat 217); nunca gera número novo (teste na Task 4).
2. **Nota rejeitada e reenviada depois de corrigida** → reaproveita série e número do documento rejeitado (sem buraco na numeração); número abandonado aparece para inutilização (teste na Task 5).
3. **Totais** → `vProd` = soma dos `vProd` dos itens, `vNF` = `vProd − vDesc`, `vPag` = `vNF`; ICMS total = soma dos itens no Regime Normal; zero no Simples (teste na Task 2).
4. **Destinatário pessoa física / sem IE / de fora do AM** → `indIEDest=9`, `idDest` 1 ou 2 e CFOP 5102/6102 conforme a UF (teste na Task 2).
5. **Cancelamento fora do prazo ou de nota não autorizada** → recusado antes da rede (prazo 24 h da autorização; SEFAZ é a palavra final) (teste na Task 4).

---

### Task 1: Configuração do emissor e transporte da SEFAZ-AM

**Files:**
- Modify: `backend/core/apps/fiscal/models.py` (FiscalConfigModel), `admin.py`; Create migration `0018_nfe_propria.py`
- Create: `backend/core/apps/fiscal/proprio/sefaz_am.py`, `backend/core/apps/fiscal/proprio/cadeia/icp-brasil-v10.crt`
- Create: `proprio/esquemas/nfe_v4_00/` (todos os XSD de `nfelib/nfe/schemas/v4_0`), `proprio/esquemas/nfe_canc_v1_00/`, `proprio/esquemas/nfe_cce_v1_00/` (de `nfe_evento_cancel` e `nfe_evento_cce`)
- Test: `backend/core/apps/fiscal/tests/proprio/test_sefaz_am.py`

**Interfaces:**
- Produces:
  - `FiscalConfigModel.serie_nfe = CharField(max_length=3, default="2")`, `serie_nfce` idem, `csc_id = CharField(max_length=6, blank=True)`, `csc = EncryptedTextField(blank=True)` (mesmo campo criptografado que `CertificadoDigital` usa para a senha). Admin: os quatro campos no fieldset de NF-e; `csc` como senha (não exibido).
  - `proprio/sefaz_am.py`: `URLS: dict[tuple[str, str], str]` com chave `(modelo "55"|"65", ambiente "homologacao"|"producao")` → base; `SERVICOS: dict[str, tuple[str, str, str]]` nome → (caminho, ns, ação) com os 6 serviços dos fatos; `url(modelo, ambiente, servico) -> str`; `cadeia_ca() -> str` (caminho de um bundle `certifi` + `icp-brasil-v10.crt` criado uma vez por processo num arquivo temporário; o arquivo `.crt` é a raiz oficial de `https://acraiz.icpbrasil.gov.br/credenciadas/RAIZ/ICP-Brasilv10.crt` — copiar de `/private/tmp/claude-501/s/945916228283/scratchpad/icp/v10.crt` e conferir o SHA-256); `chamar_sefaz_am(sessao, modelo, ambiente, servico, xml) -> etree._Element` (usa `chamar_soap` com `verify=cadeia_ca()`; se `chamar_soap` não aceita `verify`, acrescentar o parâmetro com default atual); `status_servico(config, modelo, sessao=None) -> tuple[str, str]` (cStat, xMotivo; `consStatServ` versão 4.00, `cUF` 13, `xServ` STATUS).
  - `XSD_ENVI_NFE`, `XSD_CONS_SIT`, `XSD_INUT`, `XSD_ENV_CANC`, `XSD_ENV_CCE` (caminhos) em `sefaz_am.py`.
- [ ] **Step 1: Testes que falham:** `test_url_por_modelo_e_ambiente` (NF-e hom = `https://homnfe.sefaz.am.gov.br/services2/services/NfeAutorizacao4`; NFC-e hom = `https://homnfce.sefaz.am.gov.br/nfce-services/services/NfeAutorizacao4`; consulta usa o caminho `NfeConsulta4`); `test_cadeia_contem_raiz_icp` (o bundle contém o certificado cujo SHA-256 é o dos Global Constraints e também uma raiz do certifi); `test_status_servico_le_cstat` (sessão falsa devolvendo `retConsStatServ` cStat 107 → `("107", ...)`, e o pedido enviado valida no XSD `consStatServ_v4.00.xsd`); `test_todos_os_xsd_compilam` (cada `.xsd` das três pastas novas abre com `etree.XMLSchema`); `test_csc_criptografado` (valor salvo não aparece em texto claro no banco).
- [ ] **Step 2–4:** rodar e ver falhar → implementar → verde (`apps/fiscal`).
- [ ] **Step 5: Smoke real (fora do pytest):** `status_servico` NF-e e NFC-e em homologação com o emissor `06637044000103` no dev, `verify` ligado → cStat 107. Registrar no relatório.
- [ ] **Step 6:** Commit `feat(fiscal): emissor NF-e configurado e transporte SEFAZ-AM com cadeia ICP-Brasil`.

### Task 2: XML da NF-e/NFC-e a partir do dicionário dos builders

**Files:**
- Create: `backend/core/apps/fiscal/proprio/nfe_xml.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_nfe_xml.py`

**Interfaces:**
- Consumes: `NFeBuilder.build(...)` / `NfceBuilder.build(...)` (dicionário flat), `assinar` (Task 1 do plano 3), `validar_xsd`, `XSD_ENVI_NFE`.
- Produces:
  - `gerar_chave(cuf: str, emissao: datetime, cnpj: str, modelo: str, serie: str, numero: int, tp_emis: str, cnf: str) -> str` (44 dígitos; DV módulo 11 com pesos 2..9, resto 0 ou 1 → DV 0) e `novo_cnf(numero: int) -> str` (8 dígitos aleatórios via `secrets`, diferente do `nNF` com zeros).
  - `DadosEmissao(modelo, serie, numero, chave, cnf, tp_emis="1", ambiente, emissao: datetime)` (dataclass).
  - `montar_nfe(payload: dict, dados: DadosEmissao, config) -> bytes` — `NFe` (sem assinatura) com `infNFe Id="NFe"+chave versao="4.00"`: `ide` (cUF 13, cNF, natOp, mod, serie, nNF, dhEmi, tpNF 1, idDest, cMunFG `1302603`, tpImp 1 na NF-e / 4 na NFC-e, tpEmis, cDV, tpAmb, finNFe 1, indFinal, indPres, indIntermed 0 quando indPres ∈ {1,2,3,4,9}, procEmi 0, verProc `paddock-erp`), `emit` (CNPJ, xNome, xFant, enderEmit com cMun 1302603 / UF AM / CEP / cPais 1058 / xPais BRASIL, IE, CRT), `dest` (opcional na NFC-e; CPF ou CNPJ, xNome — trocado pelo texto de homologação —, enderDest, indIEDest, email), `det` (prod com cEAN/cEANTrib `SEM GTIN`, NCM, CFOP, uCom/qCom/vUnCom/vProd/uTrib/qTrib/vUnTrib, vDesc se houver, indTot 1; imposto: `ICMSSN102` (orig, CSOSN) no Simples ou `ICMS00` (orig, CST, modBC, vBC, pICMS, vICMS) no Normal; PIS/COFINS `PISNT`/`COFINSNT` para 07 e `PISAliq`/`COFINSAliq` para 01), `total/ICMSTot` (todos os campos obrigatórios, zeros onde não há valor), `transp` (modFrete 9), `pag/detPag` (tPag, vPag; NFC-e com `indPag` 0), `infAdic/infCpl` se houver.
  - `assinar_nfe(xml: bytes, pfx) -> bytes` (assina `infNFe`), `lote_envi(nfe_assinada: bytes, id_lote: str) -> bytes` (`enviNFe versao="4.00"`, `indSinc` 1) validado em `XSD_ENVI_NFE`.
  - `qrcode_nfce(chave, ambiente, url_qrcode, csc_id="", csc="") -> str`: v3 sem CSC por padrão; v2 com hash quando `csc_id` e `csc` vierem (fórmulas nos fatos). `infNFeSupl(qrCode, urlChave)` entra **depois** de `infNFe` e **antes** da `Signature`. URLs de consulta da NFC-e do AM (QR Code e `urlChave`) por ambiente: obter da tabela oficial (ENCAT/portal SEFAZ-AM) e citar a fonte no código; a homologação real confirma (cStat 395/464 = URL errada).
- [ ] **Step 1: Testes que falham:** `test_chave_e_dv` (chave de exemplo conhecida com DV conferido à mão); `test_nfe_simples_valida_no_xsd` (payload do `NFeBuilder` com 2 itens, Simples, PF no AM → `lote_envi` valida, CSOSN 102, PISNT 07, `indIEDest` 9, CFOP 5102); `test_nfe_normal_totais` (Regime Normal, item com desconto → `vProd` soma bruta, `vDesc`, `vNF = vProd − vDesc`, `vICMS` total = soma dos itens, `vPag = vNF`); `test_dest_fora_do_estado` (UF SP → `idDest` 2, CFOP 6102); `test_homologacao_troca_nome_dest`; `test_nfce_sem_dest_com_qrcode_v3` (NFC-e sem CPF valida no XSD; `qrCode` termina em `|3|2`; `infNFeSupl` antes da `Signature`); `test_qrcode_v2_hash` (com csc_id/csc de teste → hash SHA-1 maiúsculo conferido); `test_assinatura_inclusiva_no_infnfe` (DigestValue = SHA-1 da forma C14N inclusiva de `infNFe`).
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): XML da NF-e e NFC-e 4.00 assinado e validado no XSD`.

### Task 3: DANFE e DANFC-e das notas próprias

**Files:**
- Modify: `backend/core/apps/fiscal/proprio/danfe.py`; Create: `backend/core/apps/fiscal/proprio/danfce.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_danfe_proprio.py`

**Interfaces:**
- Consumes: `gerar_danfe_pdf(xml, cancelada)` (existente, com a logo da DS Car), `brazilfiscalreport.danfce`, `brazilfiscalreport.dacce`.
- Produces: `gerar_danfce_pdf(xml: bytes, cancelada: bool = False) -> bytes`; `gerar_dacce_pdf(xml_nfe: bytes, xml_evento: bytes) -> bytes`; `regravar_danfe(doc, situacao)` (espelho de `regravar_danfse`: regera o PDF com a tarja "CANCELADA" e grava em `caminho_pdf`).
- [ ] **Step 1: Testes que falham:** PDF começa com `%PDF` para um `procNFe` de modelo 55 e um de modelo 65 gerados pela Task 2 com protocolo falso; `cancelada=True` muda o conteúdo; DACC-e gera PDF.
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): DANFE, DANFC-e e DACC-e das notas próprias`.

### Task 4: Emissor NF-e/NFC-e da SEFAZ-AM

**Files:**
- Create: `backend/core/apps/fiscal/proprio/nfe_sefaz.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_nfe_sefaz.py`

**Interfaces:**
- Consumes: Tasks 1–3; `RespostaEmissor` e `_mascarar` de `nfse_nacional.py`; `SessaoMtls`; `guardar_xml` de `proprio/manifesto.py`.
- Produces: `class NfeSefazEmissor` (context manager como `NfseNacionalEmissor`), `__init__(config, modelo: "55"|"65", session=None)`, e métodos que devolvem `RespostaEmissor` com `data` nas chaves que o `FiscalService` já lê:
  - `emitir(payload: dict, dados: DadosEmissao) -> RespostaEmissor`: monta, assina, valida, **guarda a NFe assinada em `fiscal-proprio/nfe/{ambiente}/{chave}-NFe.xml` antes de enviar**, envia `NfeAutorizacao4` (`indSinc=1`). `cStat` do lote 104 + `protNFe` 100/150 → `{"status": "autorizado", "chave_nfe", "numero", "serie", "protocolo", "caminho_xml_nota_fiscal", "caminho_danfe", "mensagem_sefaz"}` (salva `nfeProc` em `fiscal-proprio/nfe/{ambiente}/{chave}-procNFe.xml` e o PDF ao lado); 110/301/302/303 → `"denegado"`; demais `protNFe` → `"erro_autorizacao"` com `erros=[{"codigo": cStat, "mensagem": xMotivo mascarado}]`; 204 (duplicidade) ou 539 → consulta pela chave e devolve o resultado da consulta; lote 103/105 (assíncrono) → `"processando_autorizacao"`; `FalhaTransporte` → `"processando_autorizacao"` com `mensagem_sefaz` "Sem resposta da SEFAZ; consultando…" (o `FiscalService` agenda a consulta).
  - `consultar(chave) -> RespostaEmissor`: `consSitNFe` 4.00; 100/150 → `autorizado` (monta `nfeProc` com o `protNFe` devolvido e a NFe assinada guardada antes do envio), 101/135 com evento de cancelamento → `cancelado`, 217 → HTTP 404 (não existe), outros → `erro_autorizacao`.
  - `cancelar(chave, protocolo, justificativa) -> RespostaEmissor`: evento 110111 (`detEvento versao="1.00"`, `descEvento` "Cancelamento", `nProt`, `xJust` 15–255), `cOrgao` 13, `nSeqEvento` 1, enviado ao `RecepcaoEvento4` da SEFAZ-AM; 135/155 → `{"status": "cancelado", "caminho_xml_cancelamento"}`.
  - `carta_correcao(chave, texto, sequencia) -> RespostaEmissor`: 110110 com `xCorrecao` 15–1000 e `xCondUso` texto oficial fixo; 135 → `{"status": "autorizado", "caminho_xml_carta_correcao", "caminho_pdf_carta_correcao"}` (DACC-e da Task 3). Só modelo 55.
  - `inutilizar(serie, inicio, fim, justificativa, ano) -> RespostaEmissor`: `inutNFe` 4.00 (`Id = "ID" + cUF + AA + CNPJ + mod + serie(3) + nNFIni(9) + nNFFin(9)`), assinado em `infInut`; 102 → `{"status": "autorizado", "protocolo", "caminho_xml"}`.
- [ ] **Step 1: Testes que falham** (sessão falsa que registra chamadas e devolve XML de resposta): `test_autorizada_grava_procnfe_e_pdf`; `test_rejeicao_devolve_erro_mascarado`; `test_timeout_devolve_processando` (Review Focus 1); `test_duplicidade_consulta_pela_chave`; `test_consulta_217_devolve_404`; `test_cancelamento_135`; `test_cce_sequencia_e_texto` (texto < 15 recusado sem rede); `test_inutilizacao_id_e_assinatura` (Id com 41 caracteres após "ID", valida no XSD); `test_nfce_vai_para_url_da_nfce`.
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): emissor próprio de NF-e e NFC-e na SEFAZ-AM`.

### Task 5: FiscalService, views e faturamento usando o emissor próprio

**Files:**
- Modify: `backend/core/apps/fiscal/services/fiscal_service.py`, `backend/core/apps/fiscal/views.py`, `backend/core/apps/fiscal/tasks.py` (se a consulta agendada precisar do tipo), `apps/dscar-web/src/app/(app)/os/[numero]/_components/FiscalEmissionModal.tsx` (mensagem padrão)
- Modify tests: `backend/core/apps/fiscal/tests/proprio/test_nfe_nao_disponivel.py` (vira o teste do fluxo novo) e os de views que esperavam 400
- Test: `backend/core/apps/fiscal/tests/proprio/test_fiscal_service_nfe.py`

**Interfaces:**
- Consumes: `NfeSefazEmissor` (Task 4), `next_fiscal_ref`, fluxo antigo em `git show 0c7830a1^:backend/core/apps/fiscal/services/fiscal_service.py`.
- Produces:
  - `FiscalService.emit_nfe(service_order, tax_config=None, config=None, forma_pagamento="01")`, `emit_manual_nfe(input_data, user, config=None)`, `emit_nfce(...)` (mesma assinatura atual), `consult`, `cancel`, `carta_correcao(doc, texto)` atendendo `nfe`/`nfce` além de `nfse` (cancelamento recusa antes da rede se passou de 24 h da autorização; CC-e só NF-e, `cce_count` incrementa). `_make_nfe_client(config, modelo)`.
  - Numeração: `FiscalDocument` criado **antes** do envio com `number` = seq, `series` = `config.serie_nfe|serie_nfce`, `key` = chave, `payload_enviado` com o dicionário do builder e `cnf`. Reemissão de OS cuja NF-e está `rejected`: reaproveita o mesmo documento (mesmo número/série; chave refeita só se mudar AAMM) em vez de gerar número novo (Review Focus 2). `pending` → `poll_fiscal_document` consulta pela chave.
  - `NfeInutilizacaoView` executa `NfeSefazEmissor.inutilizar` e grava o `FiscalEvent` `INUTILIZACAO` (o `NfeInutilizacaoListView` já lê esses eventos). `DanfePreviewView` devolve o PDF do DANFE de um `payload` sem enviar (XML sem protocolo, marca "SEM VALOR FISCAL"). E-mail de NF-e/NFC-e autorizada usa o mesmo `_enviar_email_proprio` (XML + PDF).
  - `_aplicar_resposta` passa a ler também as chaves da NF-e (`chave_nfe`, `numero`, `serie`, `protocolo`, `caminho_danfe`), mantendo as da NFS-e.
  - `_nao_disponivel` deixa de existir para `nfe`/`nfce`.
- [ ] **Step 1: Testes que falham** (emissor falso injetado): `test_emit_nfe_da_os_autoriza` (doc `authorized`, `key` 44 dígitos, `number` = seq, `series` "2", `caminho_xml`/`caminho_pdf` preenchidos); `test_reemissao_reaproveita_numero_rejeitado`; `test_timeout_fica_pendente_e_agenda_consulta`; `test_cancelamento_fora_de_24h_recusado`; `test_cce_incrementa_contador`; `test_inutilizacao_registra_evento`; `test_emit_nfce_manual`; `test_faturar_os_com_pecas_emite_nfe` (caminho de `service_orders/billing.py:507`).
- [ ] **Step 2–4:** falha → implementar → verde; rodar `apps/fiscal apps/service_orders`.
- [ ] **Step 5:** `make gen-api-types` (ou o comando equivalente do repositório) se algum serializer mudou; `npx tsc --noEmit` no `apps/dscar-web`.
- [ ] **Step 6:** Commit `feat(fiscal): NF-e e NFC-e próprias no faturamento e nas telas fiscais`.

### Task 6: Homologação real na SEFAZ-AM

**Files:**
- Create: `backend/core/apps/fiscal/management/commands/nfe_homologacao.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_nfe_homologacao_cmd.py`

**Interfaces:**
- Produces: `python manage.py nfe_homologacao --cnpj 06637044000103 [--modelo 55|65] [--cancelar] [--cce] [--inutilizar]` — recusa se o emissor não está em homologação; emite uma nota com 1 item de teste (NCM 87089990, CFOP 5102) para o destinatário de teste da SEFAZ (PJ `10362513000104` na NF-e; sem destinatário na NFC-e), imprime cStat/xMotivo/chave/protocolo de cada passo, sem dados do certificado.
- [ ] **Step 1: Teste** com emissor falso: a sequência emitir → CC-e → cancelar → inutilizar chama o emissor nessa ordem e recusa emissor de produção.
- [ ] **Step 2:** Commit `feat(fiscal): comando de homologação de NF-e e NFC-e`.
- [ ] **Step 3 (controlador, depois do deploy no dev):** gravar a IE `042126762` no emissor do Simples do dev; rodar `nfe_homologacao --modelo 55 --cce --cancelar --inutilizar` e `--modelo 65 --cancelar`; abrir os DANFEs gerados. Rejeição → ler o cStat, corrigir na task dona e repetir. NFC-e com cStat 407 → pendência de CSC para o Thiago.

## Fora deste plano

- Contingência (SVC-AN/SVC-RS da NF-e, `tpEmis=9` offline da NFC-e) — depois da primeira emissão real.
- Grupos IBS/CBS (`IBSCBS`, `cClassTrib`) por item: opcionais no XSD vigente e dependem da `ClassificacaoFiscal` (plano 5); a SEFAZ ainda não rejeita a falta — conferir a NT 2025.002 antes da produção do Regime Normal.
- ST na venda (CFOP 5.405, CST 60 / CSOSN 500) — plano 4/5 com os dados de ST da compra do plano 3.
- Responsável técnico (`infRespTec`): só se a SEFAZ-AM exigir na homologação (rejeição 972) — aí entra com os dados da Paddock por configuração.
- Regime com vigência por emissor (§7.1.1) e aviso de limite do Simples — plano do agente.
