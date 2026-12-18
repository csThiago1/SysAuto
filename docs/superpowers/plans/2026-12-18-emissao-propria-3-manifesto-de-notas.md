# Emissão própria 3 — Manifesto de notas (NF-e e NFS-e recebidas) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O ERP busca sozinho, com o A1 de cada CNPJ do grupo, todas as NF-e emitidas contra ele (Distribuição DF-e do Ambiente Nacional) e todas as NFS-e em que ele é tomador (ADN), faz a manifestação do destinatário e mostra tudo na tela "Notas recebidas", ligando a NF-e completa à entrada de estoque com o ICMS-ST de cada item guardado.

**Architecture:** Peças puras em `apps/fiscal/proprio/` (transporte SOAP com TLS mútuo, leitura dos documentos, montagem do evento) e três serviços com estado no banco: distribuição NF-e (`ultNSU` por CNPJ/ambiente, regra do consumo indevido), distribuição NFS-e (NSU do ADN) e manifestação. Um model novo `NotaRecebida` é o manifesto (NF-e resumida ou completa, NFS-e de tomador); quando chega o XML completo da NF-e, nasce (ou é ligada) a `NFeEntrada` com os itens, que o estoque e as compras já usam. Sincronização por Celery (hora em hora) **e** por botão na tela (o worker de produção está parado desde 14/08).

**Tech Stack:** Django 5 + DRF, `requests` (mTLS), `lxml` (XML, XSD, C14N), `cryptography` (assinatura), `brazilfiscalreport` 1.5.0 (DANFE/DANFSe já usados), Next.js 15 + TanStack Query.

**Spec:** `docs/superpowers/specs/2026-12-14-emissao-propria-e-agente-fiscal-design.md` (fatia 4, §7.7; objetivo 3). Pedido do Thiago de 18/12/2026 amplia a fatia: manifestação completa (210200/210210/210220/210240), NFS-e de tomador pelo ADN e a tela de manifesto.

## Fatos confirmados no spike de 18/12/2026 (homologação, A1 do CNPJ 06637044000103)

- `POST https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx` (SOAP 1.2, mTLS, `verify=True` funciona) responde `retDistDFeInt` 1.01. A segunda consulta seguida devolveu **656 "Consumo Indevido (Deve ser aguardado 1 hora…)"** com `ultNSU`/`maxNSU` zerados — próxima consulta deste CNPJ em homologação só depois das 14h de 18/12.
- `GET https://adn.producaorestrita.nfse.gov.br/contribuintes/DFe/0?cnpjConsulta=06637044000103&lote=true` (mTLS) → `{"TipoConsulta":"CnpjBase","StatusProcessamento":"DOCUMENTOS_LOCALIZADOS","LoteDFe":[{"NSU":1,"ChaveAcesso":…,"TipoDocumento":"NFSE"|"EVENTO","TipoEvento":"CANCELAMENTO",…,"ArquivoXml": GZip+Base64,"DataHoraGeracao"}],"Alertas":[],"Erros":[],"TipoAmbiente":"HOMOLOGACAO"}`. Consulta pela raiz do CNPJ: vêm também as notas em que a empresa é **prestadora** (devem ser ignoradas aqui). A 1ª tentativa deu timeout de conexão (instável): tratar como "tente de novo", nunca como erro fatal.
- XSDs oficiais de `distDFeInt`/`retDistDFeInt`/`resNFe`/`resEvento` (1.01) e da manifestação (`envConfRecebto` 1.00, `e210200…e210240`) estão no wheel da nfelib 3.4.0 (MIT); copiar os arquivos `.xsd`, sem instalar a nfelib.

## Global Constraints

- Nenhum serviço de terceiro: o ERP fala direto com o Ambiente Nacional (NF-e) e o ADN (NFS-e).
- Não instalar a nfelib nem `erpbrasil.assinatura`/`signxml<4` (derrubam `cryptography` 51 / `pyOpenSSL` 26).
- Certificado/senha: só via `certificado_do_emissor(config)`; PEM temporário 0600 apagado no `close()`; nunca em log, resposta de API, `FiscalEvent` ou arquivo que sobreviva.
- Consumo indevido: depois de `cStat` 137, de `ultNSU == maxNSU` ou de 656, **nenhuma** nova chamada `distDFeInt` daquele CNPJ/ambiente antes de 1 h + 5 min de folga; 656 nunca zera o `ultNSU` guardado; `ultNSU` sempre o último recebido, em sequência.
- Ciência da operação (210210) pode ser automática; confirmação (210200), desconhecimento (210220) e operação não realizada (210240) **só** por pedido de um usuário (MANAGER+), nunca por tarefa.
- Operação não realizada exige justificativa de 15 a 255 caracteres.
- Prazo da manifestação conclusiva: **90 dias da autorização** (`PRAZO_MANIFESTACAO_DIAS = 90`; Ajuste SINIEF 14/2026 e NT 2020.001 v1.60, vigentes desde 01/06/2026 — antes eram 180). A tela mostra; a SEFAZ é quem recusa.
- XML recebido guardado em `default_storage` sob `fiscal-proprio/recebidas/` (S3 em prod), mínimo 5 anos.
- XML de terceiros é lido com `lxml` sem entidades e sem rede (`resolve_entities=False, no_network=True`) — XXE.
- DANFE/DANFSe de nota recebida **sem** a logo da DS Car (o emitente é outro).
- Erros para o usuário nunca com `str(e)`; sem CNPJ/CPF de pessoa em log; `logger = logging.getLogger(__name__)`; type hints e docstrings Google.
- Celery recebe `tenant_schema`; tarefa "all tenants" no padrão de `apps/accounts_payable/tasks.py`.
- Testes: `docker exec -e COLUMNS=250 -e DJANGO_SETTINGS_MODULE=config.settings.test paddock_django timeout 900 pytest <paths> -q -p no:cacheprovider -o addopts="" --tb=short` (`--create-db` quando houver migration nova). Nunca dois pytest ao mesmo tempo. Nenhum teste faz chamada de rede (sessão falsa).
- Commits: conventional em PT-BR, terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; `git add` só dos arquivos da task (outra sessão pode estar mexendo no checkout); nunca commitar `apps/dscar-web/next-env.d.ts`.

## Review Focus

1. **Nota resumida que depois chega completa** → uma única `NotaRecebida` (mesma chave), `xml_completo=True`, manifestação preservada; e uma única `NFeEntrada` mesmo que a distribuição devolva o mesmo procNFe duas vezes (teste na Task 4).
2. **Duas sincronizações ao mesmo tempo (botão + Celery)** → só uma chama a SEFAZ; a outra responde "sincronização em andamento" sem 656 (teste na Task 4).
3. **Evento de cancelamento do emitente (110111) chegando antes ou depois da nota** → nota marcada cancelada nos dois casos; manifestação conclusiva de nota cancelada é recusada na tela/API (testes nas Tasks 4 e 6).
4. **Ciência automática repetida a cada hora** → a mesma chave nunca recebe a ciência duas vezes; 573 (duplicidade) é tratado como já feito (teste na Task 5).
5. **NFS-e do ADN em que a empresa é prestadora** → não entra no manifesto (teste na Task 7).

---

## Mapa de arquivos

- Create `backend/core/apps/fiscal/proprio/esquemas/nfe_dist_v1_01/*.xsd`, `…/esquemas/nfe_mde_v1_00/*.xsd` — XSDs oficiais copiados do wheel da nfelib 3.4.0.
- Create `backend/core/apps/fiscal/proprio/mtls.py` — sessão `requests` com TLS mútuo (extraída de `nfse_nacional.py`, que passa a usá-la).
- Create `backend/core/apps/fiscal/proprio/sefaz_soap.py` — envelope SOAP 1.2, envio e leitura do retorno.
- Create `backend/core/apps/fiscal/proprio/leitura_recebidas.py` — leitura pura de resNFe, procNFe (com ICMS/ST por item), resEvento/procEventoNFe e NFS-e/evento do ADN.
- Create `backend/core/apps/fiscal/proprio/distribuicao_nfe.py`, `distribuicao_nfse.py`, `manifestacao.py`, `manifesto.py` (persistência e orquestração).
- Modify `backend/core/apps/fiscal/proprio/assinatura.py` — parâmetro `c14n` (a NF-e usa a C14N inclusiva).
- Modify `backend/core/apps/fiscal/proprio/danfe.py`, `danfse.py` — parâmetro `logo: bool = True`.
- Modify `backend/core/apps/fiscal/models.py` — `NotaRecebida`, `EventoNotaRecebida`, `EstadoDistribuicao`; campos novos em `NFeEntrada`/`NFeEntradaItem`; migration.
- Modify `backend/core/apps/fiscal/views.py`, `urls.py`, `serializers.py`, `tasks.py`, `config/settings/base.py` (beat), `management/commands/manifesto_homologacao.py` (novo).
- Remove os stubs `NfeRecebida*View` (400 "ainda não disponível") e seus testes em `tests/proprio/test_nfe_nao_disponivel.py`.
- Modify `apps/dscar-web/src/app/(app)/fiscal/nfe-recebidas/page.tsx` (vira "Notas recebidas"), `src/hooks/useFiscal.ts`, `src/components/dock/nav-config.ts`, `src/app/(app)/estoque/nfe-recebida/[id]/page.tsx` (ST por item), `packages/types/src/fiscal.types.ts`.
- Tests em `backend/core/apps/fiscal/tests/proprio/` com XMLs de amostra em `tests/proprio/amostras/recebidas/`.

---

### Task 1: Transporte — XSDs, sessão mTLS, SOAP e C14N inclusiva

**Files:**
- Create: `proprio/esquemas/nfe_dist_v1_01/` (`distDFeInt_v1.01.xsd`, `retDistDFeInt_v1.01.xsd`, `resNFe_v1.01.xsd`, `resEvento_v1.01.xsd`, `tiposDistDFe_v1.01.xsd`, `xmldsig-core-schema_v1.01.xsd`) e `proprio/esquemas/nfe_mde_v1_00/` (todos os 11 de `nfelib/nfe_evento_mde/schemas/v1_0/`). Fonte: `pip download nfelib==3.4.0 --no-deps` num diretório temporário + `unzip`; copiar só os `.xsd`.
- Create: `proprio/mtls.py`, `proprio/sefaz_soap.py`
- Modify: `proprio/assinatura.py`, `proprio/nfse_nacional.py` (usa `SessaoMtls`)
- Test: `tests/proprio/test_sefaz_soap.py`, `tests/proprio/test_assinatura.py` (casos novos)

**Interfaces:**
- Produces:
  - `class SessaoMtls` (context manager): `SessaoMtls(cert: CertificadoCarregado)`; `.session: requests.Session` (com `cert=(pem_cert, pem_key)`, `verify=True`); `close()` idempotente apaga os PEM. `NfseNacionalEmissor._sessao_mtls`/`close` passam a delegar a ela (comportamento igual; testes atuais de NFS-e continuam verdes).
  - `assinar(xml, ref_id, cert, algoritmo="sha1", c14n: Literal["exclusiva", "inclusiva"] = "exclusiva") -> bytes`. Inclusiva = `http://www.w3.org/TR/2001/REC-xml-c14n-20010315` (CanonicalizationMethod **e** o segundo Transform), `etree.tostring(method="c14n", exclusive=False)`.
  - `NS_NFE = "http://www.portalfiscal.inf.br/nfe"`.
  - `validar_xsd(xml: bytes, xsd: Path) -> list[str]` em `sefaz_soap.py` (lista de erros; vazia = válido; cache do `XMLSchema` por caminho).
  - `XSD_DIST = …/nfe_dist_v1_01/distDFeInt_v1.01.xsd`, `XSD_ENV_EVENTO = …/nfe_mde_v1_00/envConfRecebto_v1.00.xsd`.
  - `class FalhaTransporte(Exception)` (timeout, conexão, HTTP ≠ 200, SOAP Fault, retorno ilegível; mensagem pronta para o usuário, sem `str(e)` de terceiros).
  - `chamar_soap(session: requests.Session, url: str, acao: str, wsdl_ns: str, corpo: bytes, *, envolver_em: str | None) -> etree._Element` — monta `<soap12:Envelope><soap12:Body>` com `<{wsdl_ns}{envolver_em}><{wsdl_ns}nfeDadosMsg>corpo</…>` quando `envolver_em` é dado (DF-e: `nfeDistDFeInteresse`) ou só `<{wsdl_ns}nfeDadosMsg>` quando `None` (RecepcaoEvento4); header `Content-Type: application/soap+xml; charset=utf-8; action="{wsdl_ns}/{acao}"`; timeout `(10, 60)`; devolve o primeiro filho elemento do `*Result`/`nfeResultMsg` (o `ret…` da SEFAZ). Parser sem entidades e sem rede.

- [ ] **Step 1: Testes que falham**
  - `test_c14n_inclusiva_marca_algoritmo(certificado_ativo)`: assinar `<evento xmlns="NS_NFE"><infEvento Id="ID1">…</infEvento></evento>` com `c14n="inclusiva"` → `CanonicalizationMethod/@Algorithm` e o 2º `Transform` = URL inclusiva; a assinatura confere com a chave pública (verificar com `cryptography` sobre o C14N inclusivo do `SignedInfo`).
  - `test_padrao_continua_exclusivo(...)`: sem `c14n` → URL exclusiva (regressão da NFS-e).
  - `test_soap_envelope_e_retorno()`: sessão falsa captura `data`/`headers`; corpo enviado tem `nfeDistDFeInteresse/nfeDadosMsg/distDFeInt`; header `action` exato; retorno com `retDistDFeInt` → elemento com `localname == "retDistDFeInt"`.
  - `test_soap_fault_vira_falha_transporte()`, `test_timeout_vira_falha_transporte()`, `test_http_500_vira_falha_transporte()`: `FalhaTransporte` com mensagem sem detalhes técnicos.
  - `test_xsd_dist_valida_e_recusa()`: `distDFeInt` válido → `[]`; com `<CNPJ>123</CNPJ>` → lista não vazia.
  - `test_sessao_mtls_apaga_pem(certificado_ativo)`: os dois caminhos existem com modo `0o600` dentro do `with` e não existem depois.
- [ ] **Step 2:** Rodar → falham por import.
- [ ] **Step 3:** Implementar; trocar o trecho de PEM de `NfseNacionalEmissor` por `SessaoMtls`.
- [ ] **Step 4:** `pytest apps/fiscal/tests/proprio -q` → tudo verde (inclusive NFS-e).
- [ ] **Step 5:** Commit `feat(fiscal): transporte SOAP da NF-e com mTLS e C14N inclusiva`.

### Task 2: Models do manifesto e dados fiscais do item de compra

**Files:**
- Modify: `apps/fiscal/models.py`, migration nova; `apps/fiscal/admin.py` (registro só leitura de `NotaRecebida`)
- Test: `tests/proprio/test_models_manifesto.py`

**Interfaces:**
- Produces:
  - `EstadoDistribuicao(PaddockBaseModel)`, `db_table="fiscal_estado_distribuicao"`: `cnpj` (14), `ambiente` (`homologacao|producao`), `servico` (`nfe|nfse`), `ult_nsu = CharField(15, default="000000000000000")`, `max_nsu = CharField(15, default="000000000000000")`, `proxima_consulta_em = DateTimeField(null=True)`, `ultima_consulta_em = DateTimeField(null=True)`, `ultimo_cstat = CharField(10, blank)`, `ultima_mensagem = CharField(255, blank)`. `UniqueConstraint(cnpj, ambiente, servico)`.
  - `NotaRecebida(PaddockBaseModel)`, `db_table="fiscal_nota_recebida"`:
    - `Tipo`: `nfe`, `nfse`. `Situacao`: `autorizada`, `denegada`, `cancelada`, `substituida`. `Manifestacao`: `sem` ("Sem manifestação"), `ciencia` ("Ciência da operação"), `confirmada` ("Operação confirmada"), `desconhecida` ("Operação desconhecida"), `nao_realizada` ("Operação não realizada").
    - Campos: `tipo`, `ambiente`, `empresa_cnpj` (14, destinatário/tomador do grupo), `chave` (50), `nsu` (15, blank), `emitente_cnpj` (14, blank), `emitente_nome` (200, blank), `emitente_ie` (20, blank), `numero` (20, blank), `serie` (5, blank), `data_emissao = DateTimeField(null=True)`, `data_autorizacao = DateTimeField(null=True)`, `valor_total = DecimalField(**MONEY_FIELD_KWARGS)`, `tipo_operacao` (1, blank; tpNF "0" entrada/"1" saída), `situacao` (default autorizada), `manifestacao` (default sem), `manifestacao_em = DateTimeField(null=True)`, `manifestacao_protocolo` (20, blank), `manifestacao_justificativa` (255, blank), `manifestacao_por = FK(GlobalUser, SET_NULL, null)`, `xml_completo = BooleanField(default=False)`, `caminho_xml` (500, blank), `nfe_entrada = OneToOneField(NFeEntrada, SET_NULL, null, related_name="nota_recebida")`.
    - `UniqueConstraint(chave, ambiente)`; índices `(empresa_cnpj, data_emissao)`, `manifestacao`.
    - Propriedade `prazo_manifestacao -> date | None` = data local de `data_autorizacao or data_emissao` + `PRAZO_MANIFESTACAO_DIAS` (constante no módulo, com o comentário da norma); `None` para NFS-e.
  - `EventoNotaRecebida(PaddockBaseModel)`, `db_table="fiscal_evento_nota_recebida"`: `nota = FK(NotaRecebida, CASCADE, null, related_name="eventos")`, `chave` (50), `ambiente`, `tp_evento` (6), `n_seq = PositiveSmallIntegerField(default=1)`, `descricao` (100), `dh_evento = DateTimeField(null=True)`, `protocolo` (20, blank), `cnpj_autor` (14, blank), `origem` (`distribuicao|manifestacao`), `caminho_xml` (500, blank). `UniqueConstraint(chave, ambiente, tp_evento, n_seq)`.
  - `NFeEntrada.destinatario_cnpj = CharField(14, blank, default="", db_index=True)`.
  - `NFeEntradaItem` (todos `blank`/default vazio ou 0): `cfop` (4), `orig` (1), `cst_icms` (2), `csosn` (3), `cest` (7), e `DecimalField(14,2, default=0)`: `v_bc_st`, `v_icms_st`, `v_bc_st_ret`, `v_icms_substituto`, `v_icms_st_ret`, `v_bc_fcp_st_ret`, `v_fcp_st_ret`; `DecimalField(7,4, default=0)`: `p_mva_st`, `p_icms_st`, `p_st`, `p_fcp_st_ret`.
- [ ] **Step 1: Testes que falham:** `test_chave_unica_por_ambiente` (mesma chave em homologação e produção → 2 linhas; repetir em homologação → `IntegrityError`); `test_prazo_90_dias_da_autorizacao` (`data_autorizacao=2026-12-01T10:00-04:00` → `date(2027, 3, 1)`); `test_prazo_nfse_none`; `test_evento_unico_por_seq`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Models + `makemigrations fiscal` + admin.
- [ ] **Step 4:** Rodar com `--create-db` → PASS; `pytest apps/fiscal -q` verde.
- [ ] **Step 5:** Commit `feat(fiscal): manifesto de notas recebidas e ST por item de compra (models)`.

### Task 3: Leitura dos documentos recebidos (pura)

**Files:**
- Create: `proprio/leitura_recebidas.py`, amostras em `tests/proprio/amostras/recebidas/` (`resNFe.xml`, `procNFe_st.xml` com 2 itens: item 1 ICMS60 com `vBCSTRet=100.00 pST=18.0000 vICMSSubstituto=5.00 vICMSSTRet=13.00` e CEST, item 2 ICMSSN102; `resEvento_cancelamento.xml`, `procEventoNFe_cancelamento.xml`, `nfse_tomador.xml`, `nfse_prestador.xml`, `evento_nfse_cancelamento.xml` — as de NFS-e a partir do formato real visto no spike: `NFSe versao="1.02"` em `http://www.sped.fazenda.gov.br/nfse`)
- Test: `tests/proprio/test_leitura_recebidas.py`

**Interfaces:**
- Produces (todas puras, sem banco; `Decimal` para valores; datas `datetime` com fuso):
  - `@dataclass ItemCompra`: `numero_item, codigo, descricao, ncm, cest, cfop, unidade, quantidade, valor_unitario, valor_total, orig, cst_icms, csosn, v_bc_st, p_mva_st, p_icms_st, v_icms_st, v_bc_st_ret, p_st, v_icms_substituto, v_icms_st_ret, v_bc_fcp_st_ret, p_fcp_st_ret, v_fcp_st_ret` (lidos do primeiro filho de `imposto/ICMS`, seja `ICMS00…ICMS90`, `ICMSSN…` ou `ICMSST`; ausente = 0/"").
  - `@dataclass DadosNFe`: `chave, completo: bool, emitente_cnpj, emitente_nome, emitente_ie, destinatario_cnpj, numero, serie, data_emissao, data_autorizacao, valor_total, tipo_operacao, situacao: str, itens: list[ItemCompra]`. `situacao` do resNFe: `cSitNFe` 1→autorizada, 2→denegada, 3→cancelada.
  - `@dataclass DadosEvento`: `chave, tp_evento, n_seq, descricao, dh_evento, protocolo, cnpj_autor`.
  - `@dataclass DadosNFSe`: `chave, numero, prestador_cnpj, prestador_nome, tomador_cnpj, data_emissao, valor_total` e `@dataclass DadosEventoNFSe(chave, tipo: Literal["cancelamento","substituicao","outro"], dh_evento)`.
  - `ler_doc_zip(schema: str, conteudo_b64: str) -> tuple[str, bytes]` (descompacta GZip+Base64; devolve `(tipo, xml)` com tipo em `resNFe|procNFe|resEvento|procEvento|desconhecido` pelo prefixo do atributo `schema`).
  - `ler_res_nfe(xml) -> DadosNFe`, `ler_proc_nfe(xml) -> DadosNFe` (`completo=True`, `data_autorizacao` = `protNFe/infProt/dhRecbto`, `situacao="autorizada"`), `ler_evento_nfe(xml) -> DadosEvento` (aceita `resEvento` e `procEventoNFe`), `ler_nfse(xml) -> DadosNFSe`, `ler_evento_nfse(xml) -> DadosEventoNFSe` (`tpEvento` 101101 cancelamento; 105102 substituição).
  - `class DocumentoIlegivel(ValueError)` para XML malformado ou sem o elemento raiz esperado.
- [ ] **Step 1: Testes que falham:** um por leitor com as amostras, incluindo `test_proc_nfe_st_por_item` (item 1: `cst_icms == "60"`, `v_icms_st_ret == Decimal("13.00")`, `p_st == Decimal("18.0000")`, `cest` preenchido; item 2: `csosn == "102"`, `v_icms_st_ret == 0`); `test_res_nfe_cancelada` (`cSitNFe=3` → `"cancelada"`); `test_xxe_nao_resolve` (XML com `<!ENTITY x SYSTEM "file:///etc/passwd">` → `DocumentoIlegivel` ou texto vazio, nunca o conteúdo do arquivo); `test_doc_zip_tipo_pelo_schema` (`"resNFe_v1.01.xsd"` → `"resNFe"`, `"procNFe_v4.00.xsd"` → `"procNFe"`).
- [ ] **Step 2–4:** falha → implementar (XPath por `local-name()`) → verde.
- [ ] **Step 5:** Commit `feat(fiscal): leitura de NF-e, NFS-e e eventos recebidos`.

### Task 4: Distribuição DF-e da NF-e e persistência do manifesto

**Files:**
- Create: `proprio/distribuicao_nfe.py`, `proprio/manifesto.py`
- Test: `tests/proprio/test_distribuicao_nfe.py`, `tests/proprio/test_manifesto.py`

**Interfaces:**
- Consumes: Tasks 1–3; `certificado_do_emissor`; `FiscalConfigModel` (`cnpj`, `environment`).
- Produces:
  - Em `distribuicao_nfe.py`: `URL_DIST = {"homologacao": "https://hom1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx", "producao": "https://www1.nfe.fazenda.gov.br/NFeDistribuicaoDFe/NFeDistribuicaoDFe.asmx"}`; `C_UF_AUTOR = "13"`; `ESPERA_SEM_DOCUMENTOS = timedelta(minutes=65)`; `MAX_PAGINAS = 20`.
  - `@dataclass ResultadoSincronizacao`: `cnpj: str, servico: str, novos: int, cstat: str, mensagem: str, proxima_consulta_em: datetime | None, pulado: bool` (pulado = não chamou a Receita: esperando ou em andamento).
  - `sincronizar_nfe(config: FiscalConfigModel, session: requests.Session | None = None) -> ResultadoSincronizacao`:
    1. Em `transaction.atomic()`, `EstadoDistribuicao` (get_or_create) com `select_for_update(nowait=True)`; `DatabaseError` de lock → `pulado=True`, mensagem "Sincronização em andamento.".
    2. `proxima_consulta_em > agora` → `pulado=True`, mensagem `f"Aguardando a Receita até {hh:mm}."` (sem chamada).
    3. Loop até `MAX_PAGINAS`: `distNSU/ultNSU = estado.ult_nsu`, valida XSD, `chamar_soap`; por `cStat`: **138** → para cada `docZip` chama `registrar_documento_nfe(...)`, grava `ult_nsu`/`max_nsu` do retorno; para quando `ultNSU >= maxNSU` (então `proxima = agora + ESPERA`); **137** → `proxima = agora + ESPERA`, para; **656** → `proxima = agora + ESPERA`, **não** mexe no `ult_nsu`, para; outro → guarda `ultimo_cstat`/`ultima_mensagem`, para sem mudar `proxima`.
    4. `FalhaTransporte` → resultado com a mensagem, estado salvo (sem mudar NSU nem `proxima`).
  - Em `manifesto.py`: `registrar_documento_nfe(empresa_cnpj: str, ambiente: str, nsu: str, tipo: str, xml: bytes) -> NotaRecebida | EventoNotaRecebida | None`:
    - `resNFe` → `update_or_create` por `(chave, ambiente)` só com os campos de resumo **se** `xml_completo` ainda é False; nunca rebaixa `situacao` cancelada; não mexe em `manifestacao`.
    - `procNFe` → idem com `xml_completo=True`, XML em `fiscal-proprio/recebidas/{ambiente}/{chave}-nfe.xml`, e `importar_entrada(nota, dados)`.
    - `resEvento`/`procEvento` → `EventoNotaRecebida` (get_or_create pela unique), XML do procEvento guardado; liga à nota se existir; `110111` → nota `cancelada`. Ao criar uma nota, eventos órfãos da mesma chave são ligados e aplicados (cancelamento que chegou antes).
    - `desconhecido` → só log com o NSU.
  - `importar_entrada(nota: NotaRecebida, dados: DadosNFe) -> NFeEntrada` — `NFeEntrada` existente com a mesma `chave_acesso` é ligada (e ganha `destinatario_cnpj`); senão cria com `auto_imported=True`, `status="importada"`, `destinatario_cnpj`, `xml_s3_key=nota.caminho_xml` e um `NFeEntradaItem` por item com todos os campos fiscais (`valor_unitario_com_tributos = valor_unitario`, `valor_total_com_tributos = valor_total`, como fazia o auto-import da Focus). Só para `tipo_operacao == "1"` (saída do emitente) e `destinatario_cnpj == nota.empresa_cnpj`; caso contrário não cria entrada.
- [ ] **Step 1: Testes que falham** (sessão falsa que devolve envelopes montados a partir das amostras):
  - `test_138_grava_notas_e_nsu`: 1 página com resNFe + procNFe + procEvento → 2 notas, 1 evento, `ult_nsu` do retorno, `proxima` = agora+65 min quando `ultNSU == maxNSU`.
  - `test_paginas_ate_alcancar_max`: 1ª página `ultNSU=5 maxNSU=9`, 2ª `ultNSU=9 maxNSU=9` → 2 chamadas, a 2ª com `<ultNSU>000000000000005</ultNSU>`.
  - `test_137_e_656_esperam_e_656_nao_zera_nsu`: estado com `ult_nsu="000000000000042"`; retorno 656 com `ultNSU` zerado → `ult_nsu` continua 42, `proxima` ≥ agora+65 min.
  - `test_espera_nao_chama_receita`: `proxima` no futuro → sessão falsa nunca chamada, `pulado=True`.
  - `test_lock_em_andamento` (Review Focus 2): segurar o lock do estado em outra conexão (`transaction.atomic` + `select_for_update` num thread com `connections.close_all` no fim) → `pulado=True` e mensagem "Sincronização em andamento.".
  - `test_resumo_depois_completo_uma_nota_uma_entrada` (Review Focus 1): resNFe, procNFe, procNFe de novo → 1 `NotaRecebida`, `xml_completo=True`, 1 `NFeEntrada` com 2 itens e `v_icms_st_ret` do item 1 = 13.00; manifestação `ciencia` gravada antes continua `ciencia`.
  - `test_cancelamento_antes_e_depois` (Review Focus 3): evento 110111 antes do resNFe → nota nasce `cancelada`; e resNFe autorizado depois de cancelada não volta a `autorizada`.
  - `test_entrada_existente_e_ligada`: `NFeEntrada` manual com a mesma chave → ligada, nenhuma nova.
  - `test_falha_transporte_nao_mexe_estado`.
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): distribuição DF-e da NF-e por CNPJ com a regra do consumo indevido`.

### Task 5: Manifestação do destinatário

**Files:**
- Create: `proprio/manifestacao.py`
- Test: `tests/proprio/test_manifestacao.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 4 (`manifesto.registrar_documento_nfe` não é usado aqui).
- Produces:
  - `URL_EVENTO = {"homologacao": "https://hom1.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx", "producao": "https://www.nfe.fazenda.gov.br/NFeRecepcaoEvento4/NFeRecepcaoEvento4.asmx"}`; `C_ORGAO_AN = "91"`; wsdl `http://www.portalfiscal.inf.br/nfe/wsdl/NFeRecepcaoEvento4`, ação `nfeRecepcaoEvento`.
  - `EVENTOS = {"ciencia": ("210210", "Ciencia da Operacao"), "confirmacao": ("210200", "Confirmacao da Operacao"), "desconhecimento": ("210220", "Desconhecimento da Operacao"), "nao_realizada": ("210240", "Operacao nao Realizada")}` e o mapa evento → `NotaRecebida.Manifestacao` (`ciencia→ciencia`, `confirmacao→confirmada`, `desconhecimento→desconhecida`, `nao_realizada→nao_realizada`).
  - `class ManifestacaoRecusada(FiscalValidationError)` (mensagem pronta).
  - `@dataclass ResultadoManifestacao`: `chave, evento, ok: bool, cstat, mensagem, protocolo`.
  - `manifestar(config: FiscalConfigModel, notas: list[NotaRecebida], evento: str, *, usuario: GlobalUser | None, justificativa: str = "", session: requests.Session | None = None) -> list[ResultadoManifestacao]`:
    - Recusas antes de qualquer rede (`ManifestacaoRecusada`): evento conclusivo com `usuario is None` ("Confirmação, desconhecimento e operação não realizada só podem ser feitos por uma pessoa."); `nao_realizada` com justificativa fora de 15–255 após `strip()`; nota de outro CNPJ ou outro ambiente que o `config`; nota NFS-e; nota `cancelada`/`denegada` com evento conclusivo; nota que já tem manifestação conclusiva; mais de 20 notas.
    - `envEvento versao="1.00"` com `idLote` numérico de 15 dígitos e um `evento` por nota: `infEvento Id="ID"+tpEvento+chave+"01"`, `cOrgao=91`, `tpAmb` (1 produção / 2 homologação), `CNPJ` do config, `chNFe`, `dhEvento` em America/Manaus (`AAAA-MM-DDThh:mm:ss-04:00`), `tpEvento`, `nSeqEvento=1`, `verEvento=1.00`, `detEvento versao="1.00"` com `descEvento` (+ `xJust` no 210240). Cada `infEvento` assinado (`c14n="inclusiva"`, sha1). XSD `envConfRecebto_v1.00.xsd` antes de enviar; falhou → `ManifestacaoRecusada("Evento inválido: …")` sem enviar.
    - Retorno `retEnvEvento` `cStat` 128 → por `retEvento/infEvento`: **135/136** → ok, grava em `NotaRecebida` (`manifestacao`, `manifestacao_em`, `manifestacao_protocolo` = `nProt`, `manifestacao_justificativa`, `manifestacao_por`) e cria `EventoNotaRecebida(origem="manifestacao")` com o `procEventoNFe` (evento enviado + `retEvento`) guardado em `fiscal-proprio/recebidas/{ambiente}/{chave}-{tpEvento}.xml`; **573** (duplicidade) → ok, marca a manifestação sem protocolo novo; outro → `ok=False` com `cStat`/`xMotivo` (CNPJ/CPF mascarados). Lote ≠ 128 → todos `ok=False` com o motivo do lote.
  - `ciencia_automatica(config: FiscalConfigModel, session=None) -> int` — notas NF-e do CNPJ/ambiente com `manifestacao="sem"`, `situacao="autorizada"`, `xml_completo=False`, em lotes de 20; devolve quantas ficaram ok.
- [ ] **Step 1: Testes que falham** (sessão falsa que captura o XML enviado e devolve `retEnvEvento`):
  - `test_ciencia_monta_evento_valido_e_assinado`: XML enviado passa no XSD, `Id` = `"ID210210"+chave+"01"`, `cOrgao` 91, `tpAmb` 2, assinatura com C14N inclusiva; com 135 → nota `ciencia`, protocolo gravado, evento criado.
  - `test_conclusivo_sem_usuario_recusa_sem_rede` (confirmação, desconhecimento e não realizada, parametrizado).
  - `test_nao_realizada_exige_justificativa` (14 caracteres → recusa; 15 → envia com `xJust`).
  - `test_nota_cancelada_nao_aceita_conclusiva`.
  - `test_573_e_tratado_como_feito` (Review Focus 4): retorno 573 → `ok=True`, nota `ciencia`.
  - `test_ciencia_automatica_nao_repete` (Review Focus 4): 2 notas sem manifestação → 1 envio com 2 eventos; segunda chamada → nenhum envio.
  - `test_rejeicao_mascara_cnpj`: `xMotivo` com CNPJ → `mensagem` com `***`.
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): manifestação do destinatário (ciência, confirmação, desconhecimento, não realizada)`.

### Task 6: API, sincronização completa, tarefa e DANFE/DANFSe sem logo

**Files:**
- Modify: `views.py`, `urls.py`, `serializers.py`, `tasks.py`, `config/settings/base.py` (beat), `proprio/danfe.py`, `proprio/danfse.py`, `proprio/manifesto.py`
- Remove: `NfeRecebida*View`, seus serializers de request e as URLs `nfe-recebidas/…`; partes de recebidas em `tests/proprio/test_nfe_nao_disponivel.py`
- Test: `tests/proprio/test_api_notas_recebidas.py`

**Interfaces:**
- Consumes: Tasks 4, 5, 7 (`sincronizar_nfse` — a Task 7 vem antes desta na execução; ver ordem no fim).
- Produces:
  - `sincronizar_empresas(cnpj: str | None = None) -> list[ResultadoSincronizacao]` em `manifesto.py`: para cada `FiscalConfigModel` ativo (filtrado por `cnpj` se dado) com certificado ativo (`CertificadoInvalido` → resultado com a mensagem, segue para o próximo): `sincronizar_nfe`, depois `ciencia_automatica` se `settings.FISCAL_CIENCIA_AUTOMATICA` (default `True`), depois `sincronizar_nfse`. Cada sessão mTLS aberta e fechada por empresa (`SessaoMtls`).
  - Tarefa `sincronizar_notas_recebidas(self, tenant_schema: str)` (`schema_context`) e `sincronizar_notas_recebidas_todos_tenants(self)`; beat `"fiscal-notas-recebidas": crontab(minute=20)`.
  - `gerar_danfe_pdf(xml, *, cancelada=False, logo=True)` e `gerar_danfse_pdf(xml, *, situacao="autorizada", logo=True)` — `logo=False` usa a classe da biblioteca sem a logo da DS Car.
  - API (prefixo `/api/v1/fiscal/`):
    - `GET notas-recebidas/` — CONSULTANT+. Filtros: `empresa_cnpj`, `de`, `ate` (data de emissão, `AAAA-MM-DD`), `tipo`, `manifestacao`, `situacao`, `busca` (nome/CNPJ do emitente ou número). Ordem `-data_emissao`. Paginado como o resto do DRF. Campos: `id, tipo, ambiente, empresa_cnpj, chave, numero, serie, emitente_cnpj, emitente_nome, data_emissao, data_autorizacao, valor_total, situacao, manifestacao, manifestacao_label, manifestacao_em, manifestacao_justificativa, prazo_manifestacao, xml_completo, nfe_entrada_id, eventos: [{tp_evento, descricao, dh_evento, protocolo}]`.
    - `GET notas-recebidas/estado/` — CONSULTANT+: lista `EstadoDistribuicao` (`cnpj, servico, ambiente, ultima_consulta_em, proxima_consulta_em, ultimo_cstat, ultima_mensagem`).
    - `POST notas-recebidas/sincronizar/` `{empresa_cnpj?}` — MANAGER+: roda `sincronizar_empresas` na hora e devolve a lista de `ResultadoSincronizacao` serializada.
    - `POST notas-recebidas/{id}/manifestar/` `{evento: ciencia|confirmacao|desconhecimento|nao_realizada, justificativa?}` — MANAGER+; sempre com `usuario=request.user`; `ManifestacaoRecusada` → 400 `{"detail": msg}`; resultado `ok=False` → 422 `{"detail": mensagem, "cstat": …}`; ok → 200 com a nota serializada.
    - `GET notas-recebidas/{id}/xml/` e `GET notas-recebidas/{id}/pdf/` — CONSULTANT+; sem `caminho_xml` → 404 `{"detail": "XML completo ainda não recebido."}`; PDF = DANFE (NF-e, `cancelada` conforme a situação) ou DANFSe (NFS-e, situação da nota), `logo=False`, gerado na hora; falha do gerador → 500 `{"detail": "Não foi possível gerar o PDF."}`. Caminho sempre validado com `_caminho_proprio_valido`.
- [ ] **Step 1: Testes que falham:** lista filtra por CNPJ e período; consultor não sincroniza nem manifesta (403); `manifestar` conclusivo usa `request.user` (patch de `manifestar` confere `usuario`); nota cancelada → 400 (Review Focus 3); `xml`/`pdf` 404 sem XML e 200 `application/pdf` com a amostra (procNFe e NFS-e); `test_pdf_sem_logo` (patch de `logo_dscar_png` não é chamado); `sincronizar_empresas` com 2 configs, uma sem certificado → 2 resultados, o 1º com a mensagem do certificado; `test_tarefa_recebe_schema`.
- [ ] **Step 2–4:** falha → implementar → verde. Rodar `pytest apps/fiscal -q`.
- [ ] **Step 5:** `make gen-api-types` (ou o comando equivalente do Makefile) para regerar `apps/dscar-web/src/types/api.d.ts`; commit `feat(fiscal): API e sincronização das notas recebidas`.

### Task 7: Distribuição das NFS-e de tomador (ADN)

**Files:**
- Create: `proprio/distribuicao_nfse.py`; Modify: `proprio/manifesto.py` (`registrar_documento_nfse`)
- Test: `tests/proprio/test_distribuicao_nfse.py`

**Interfaces:**
- Produces:
  - `URL_ADN_CONTRIBUINTES = {"homologacao": "https://adn.producaorestrita.nfse.gov.br/contribuintes", "producao": "https://adn.nfse.gov.br/contribuintes"}` (produção a confirmar na 1ª consulta real — comentário).
  - `sincronizar_nfse(config, session=None) -> ResultadoSincronizacao` — mesmo estado/lock/espera da Task 4 com `servico="nfse"`: `GET {base}/DFe/{int(ult_nsu)}?cnpjConsulta={cnpj}&lote=true`; percorre `LoteDFe` em ordem de `NSU`, só os com `NSU > ult_nsu`; grava `ult_nsu` = maior NSU (15 dígitos com zeros); repete até um lote sem NSU novo ou `MAX_PAGINAS`; `StatusProcessamento` `NENHUM_DOCUMENTO_LOCALIZADO` (ou lote sem novos) → `proxima = agora + ESPERA_SEM_DOCUMENTOS`; `Erros` não vazio → mensagem mascarada, sem mudar NSU; timeout/conexão → `FalhaTransporte` tratada como na Task 4.
  - `registrar_documento_nfse(empresa_cnpj, ambiente, nsu, tipo_documento: str, xml: bytes) -> NotaRecebida | EventoNotaRecebida | None`: `NFSE` com `tomador_cnpj == empresa_cnpj` → `NotaRecebida(tipo="nfse", xml_completo=True)` com XML em `fiscal-proprio/recebidas/{ambiente}/{chave}-nfse.xml`; tomador diferente (inclusive quando a empresa é a prestadora) → ignorado; `EVENTO` cancelamento/substituição → `EventoNotaRecebida` e nota `cancelada`/`substituida` se for de tomador nosso (evento de nota que não está no manifesto é ignorado).
- [ ] **Step 1: Testes que falham:** `test_nfse_de_tomador_entra_e_de_prestador_nao` (Review Focus 5) com as amostras; `test_cancelamento_marca_nota`; `test_nsu_avanca_e_ignora_repetidos` (lote com NSU 1..3, depois lote repetindo 3 + 4 → 4 registros, `ult_nsu="000000000000004"`); `test_nenhum_documento_espera`; `test_timeout_nao_mexe_estado`.
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): NFS-e de tomador pelo ADN no manifesto`.

### Task 8: Tela "Notas recebidas" e ST na entrada do estoque

**Files:**
- Modify: `apps/dscar-web/src/app/(app)/fiscal/nfe-recebidas/page.tsx` (reescrita), `src/hooks/useFiscal.ts` (remover os hooks mortos `useNfeRecebidas/Manifest/FileUrl` e criar os novos), `src/components/dock/nav-config.ts` (label "Notas recebidas"), `src/app/(app)/estoque/nfe-recebida/[id]/page.tsx`, `packages/types/src/fiscal.types.ts` se o tipo não vier de `ApiSchema`
- Test: `apps/dscar-web/src/hooks/__tests__/` (Vitest) para o utilitário de prazo

**Interfaces:**
- Consumes: API da Task 6 (tipos via `ApiSchema<"NotaRecebida">` se o gerador criou; senão `interface` manual + validação Zod no `queryFn`).
- Produces:
  - Hooks: `useNotasRecebidas(filtros)`, `useEstadoDistribuicao()`, `useSincronizarNotas()`, `useManifestarNota()` (`useMutation` inline: URL com id; invalida `["notas-recebidas"]`).
  - `diasParaPrazo(prazo: string | null, hoje: Date): number | null` em `src/lib/fiscal-prazo.ts` + teste (prazo hoje → 0; ontem → −1; null → null).
- Comportamento:
  - Cabeçalho: título "Notas recebidas", subtítulo "NF-e e NFS-e emitidas contra as empresas do grupo"; botão "Buscar na Receita" (MANAGER+) que chama `sincronizar` e mostra por empresa: novos documentos ou "Aguardando a Receita até HH:MM" / mensagem; linha discreta com a última consulta de cada CNPJ (`estado`).
  - Filtros (`flex flex-wrap gap-2`): empresa (lista de `Empresa` com CNPJ formatado), de/até (padrão: mês atual), tipo, manifestação, busca.
  - Tabela `hidden md:block` em `ScrollFade` + cards `md:hidden space-y-2` (padrão de financeiro/contas-pagar; card sem borda, faixa de status 3px, dados `font-mono tabular-nums`, rodapé em grid de colunas fixas). Colunas: emitente (nome + CNPJ), tipo + número/série, emissão, valor, situação da nota, manifestação + prazo ("faltam N dias" / "prazo vencido" em vermelho / "—" em NFS-e), ações.
  - Ações por nota: "XML" e "DANFE"/"DANFSe" (quando `xml_completo`), "Ver entrada no estoque" (link `/estoque/nfe-recebida/{nfe_entrada_id}`), menu "Manifestar" só para NF-e sem manifestação conclusiva e não cancelada: Ciência, Confirmar operação, Desconhecer operação, Operação não realizada (dialog com justificativa 15–255, contador de caracteres; `flex max-h-[90dvh] flex-col`). Confirmação/desconhecimento pedem confirmação no dialog ("Esta manifestação é definitiva na Receita."). Erros com `toast.error` (mensagem do backend), sucesso com `toast.success`.
  - Estoque `[id]`: tabela de itens ganha CFOP, CST/CSOSN e "ICMS-ST retido" (`v_icms_st_ret`, ou `v_icms_st` quando houver ST destacado) por item; cabeçalho mostra o CNPJ destinatário.
- [ ] **Step 1:** Teste Vitest de `diasParaPrazo` → falha.
- [ ] **Step 2:** Implementar util, hooks, página e ajustes; `pnpm --filter dscar-web lint` e `tsc --noEmit` (ou `make typecheck`) sem erro novo; Vitest verde.
- [ ] **Step 3:** Conferir no navegador (dev server) em 390 px e desktop com notas criadas pelo comando da Task 9 ou pela sincronização real: lista, filtros, dialog de não realizada, download de XML/PDF.
- [ ] **Step 4:** Commit `feat(dscar-web): tela Notas recebidas com manifestação e ST por item`.

### Task 9: Comando de homologação e teste real

**Files:**
- Create: `management/commands/manifesto_homologacao.py`
- Test: `tests/proprio/test_manifesto_homologacao_cmd.py`

**Interfaces:**
- Produces: `python manage.py manifesto_homologacao --cnpj 06637044000103 [--schema tenant_dscar] [--ciencia-chave CHAVE] [--so-nfse]` — só em homologação (`CommandError("Só roda em homologação.")`); roda `sincronizar_empresas(cnpj)` (ou só `sincronizar_nfse`) e imprime por serviço: novos, `cStat`/mensagem, próxima consulta, totais de `NotaRecebida` por tipo/manifestação; `--ciencia-chave` manda a ciência daquela chave (cria a `NotaRecebida` mínima se não existir, `tipo="nfe"`) e imprime `cStat`/`xMotivo`. Nunca imprime XML, certificado ou payload.
- [ ] **Step 1:** Testes: recusa produção; saída com os totais (serviços patchados).
- [ ] **Step 2–4:** falha → implementar → verde.
- [ ] **Step 5:** Commit `feat(fiscal): comando de homologação do manifesto`.
- [ ] **Step 6 (controlador, com o A1 real do dev):** `docker exec paddock_django python manage.py manifesto_homologacao --cnpj 06637044000103 --so-nfse` → NFS-e de homologação aparecem (as emitidas pelo próprio Simples são de prestador e **não** entram; as em que o Simples é tomador, se houver, entram). Depois da janela de 1 h do spike: sem `--so-nfse` → `cStat` 137/138 da DF-e. Ciência real: com chave de NF-e de homologação destinada ao CNPJ (se a distribuição trouxer) ou, sem nenhuma, com uma chave de formato válido → a SEFAZ precisa responder com `cStat` de negócio (ex.: 217/236/650), **não** erro de schema (215/225) nem de assinatura (297/298). Registrar no ledger.

---

## Ordem de execução

1 → 2 → 3 → 4 → 5 → 7 → 6 → 8 → 9 (a 7 vem antes da 6 porque `sincronizar_empresas` chama `sincronizar_nfse`).

## Fora deste plano

- Conta a pagar automática da NFS-e de tomador e da NF-e importada (o `gerar-estoque` já cria a conta como hoje).
- Eventos do tomador na NFS-e (confirmação/rejeição pelo tomador) — ninguém pediu.
- `consChNFe` (consulta pontual por chave, limitada a ~20/h): o XML completo chega pela própria distribuição na rodada seguinte à ciência.
- Uso do ST da compra na venda (plano 4).
