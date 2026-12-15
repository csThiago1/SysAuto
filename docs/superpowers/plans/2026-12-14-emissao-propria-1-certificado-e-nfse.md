# Emissão própria 1 — Certificado A1 e NFS-e nacional própria — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** O ERP emite, consulta, cancela e substitui NFS-e direto na API nacional, assinando com o A1 de cada CNPJ, sem passar pela Focus — ligado por emissor com `provedor_nfse = "proprio"`.

**Architecture:** Um pacote novo `apps/fiscal/proprio/` com quatro peças puras (certificado, assinatura, DPS, cliente) e um emissor `NfseNacionalEmissor` que tem os mesmos métodos de NFS-e do `FocusNFeClient` e devolve `FocusResponse` no mesmo formato de dados. Assim o `FiscalService` troca de provedor num ponto só (`_make_nfse_client`) e todo o resto (idempotência, `FiscalEvent`, faturamento, telas) continua igual. Decisão do plano: o provedor é por tipo de documento (`provedor_nfse`; o plano 2 acrescenta `provedor_nfe`), em vez de um `provedor` único no emissor (spec §7.2), para poder ligar a NFS-e própria antes da NF-e. O dicionário que o `ManausNfseBuilder` já monta é o "modelo interno" da nota neste plano (decisão do plano: ele já espelha os campos da DPS; renomear quando a Focus sair, plano 6).

**Tech Stack:** Django 5 + DRF, `nfelib==3.4.0` (só as classes da DPS/evento, sem extras), `lxml` + `cryptography` (assinatura e PKCS#12), `requests` (TLS mútuo), WeasyPrint (DANFSe), pytest.

**Spec:** `docs/superpowers/specs/2026-12-14-emissao-propria-e-agente-fiscal-design.md` (fatias 1 e 2; §7.1, §7.1.2, §7.2, §7.3, §7.4, §7.5).

## Planos desta série

Cada um entrega software que funciona sozinho; este é o 1.
1. **Este:** certificado A1 por empresa + NFS-e nacional própria (fatias 1–2). Inclui o spike (fatia 0) como a Task 9, com o A1 real.
2. NF-e própria na SEFAZ-AM (fatia 3) + regime por emissor com vigência (§7.1.1) + série nova (§7.1.2) para NF-e.
3. Distribuição DF-e por CNPJ + ST por item de compra + CNPJ destinatário na `NFeEntrada` (fatia 4, §7.7).
4. `ClassificacaoFiscal` + `RegraST` + ST na venda + IBS/CBS por item (fatia 5, §7.8).
5. Agente fiscal: núcleo determinístico, fila "Revisão fiscal", emissão automática das rotineiras, IA para itens novos, rejeições, CNPJ por sinistro, relatório ao contador, aviso do limite do Simples (fatias 6–7, §7.5.1, §7.5.2, §7.9).
6. NFC-e (fatia 8, se existir) e desligar a Focus (fatia 9).

## Global Constraints

- Nenhum serviço de terceiro no caminho da nota: o ERP fala direto com a API nacional (ADN/Sefin).
- Não instalar os extras `sign`, `nfse` nem `soap` da nfelib; não instalar `erpbrasil.assinatura` nem `signxml<4` (derrubam `cryptography` 51 / `pyOpenSSL` 26 usados pelo login e pelos campos criptografados).
- Certificado e senha: só criptografados no banco (`EncryptedTextField`/`EncryptedCharField`); nunca em log, em resposta de API, em `FiscalEvent.payload` nem em arquivo que sobreviva ao uso (arquivo temporário 0600, apagado no `finally`/`close()`).
- Upload de certificado: só ADMIN+ (`IsAdminOrAbove`); o CNPJ do certificado tem de ser o da empresa.
- XML validado contra o XSD antes de enviar; falhou → não envia.
- Retentativa usa o mesmo `Id` da DPS; antes de reenviar, consultar (anti-duplicata).
- XML autorizado guardado em `default_storage` (S3 em prod) com o protocolo; mínimo 5 anos.
- NFS-e de Manaus substituída em até 9 dias.
- Erros para o usuário nunca com `str(e)`; `logger = logging.getLogger(__name__)`; type hints e docstrings Google.
- Default `provedor_nfse = "focus"`: nada muda em dev nem em produção até alguém trocar o emissor.
- Testes: `docker exec -e COLUMNS=250 -e DJANGO_SETTINGS_MODULE=config.settings.test paddock_django timeout 900 pytest <paths> -q -p no:cacheprovider -o addopts="" --tb=short` (`--create-db` quando houver migration nova). Nunca dois pytest ao mesmo tempo.
- Commits: conventional em PT-BR, terminando com `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; push direto na main (`git push origin HEAD:main`); nunca commitar `apps/dscar-web/next-env.d.ts`.

## Review Focus

1. **Timeout depois que a Sefin já gerou a nota** → a retentativa não pode gerar uma segunda NFS-e: consulta pelo `Id` da DPS e adota a nota existente (teste na Task 5).
2. **Certificado vencido ou de outro CNPJ** → não assina, não envia; mensagem clara "Certificado do CNPJ … vencido em …" (testes nas Tasks 2 e 5).
3. **Dois emissores cadastrados** → consultar, cancelar e mandar e-mail usam o emissor do próprio documento, nunca `get_config()` sem CNPJ (testes nas Tasks 6 e 8).
4. **Chave da NFS-e nacional tem 50 dígitos** → não pode ser cortada nos 44 da NF-e (teste na Task 6).
5. **Senha errada no upload do PFX** → 400 "Senha do certificado incorreta.", nada gravado (teste na Task 2).

---

## Mapa de arquivos

- Create `backend/core/apps/fiscal/proprio/__init__.py` — vazio.
- Create `backend/core/apps/fiscal/proprio/certificado.py` — abrir PFX, conferir CNPJ e validade, achar o certificado do emissor.
- Create `backend/core/apps/fiscal/proprio/assinatura.py` — XMLDSig enveloped (C14N, RSA-SHA1 ou SHA-256).
- Create `backend/core/apps/fiscal/proprio/dps.py` — dicionário do `ManausNfseBuilder` → `Dps` da nfelib; `Id` da DPS; evento de cancelamento.
- Create `backend/core/apps/fiscal/proprio/nfse_nacional.py` — `NfseNacionalEmissor` (HTTP com TLS mútuo, guarda do XML, tradução da resposta).
- Create `backend/core/apps/fiscal/proprio/danfse.py` + template `backend/core/apps/fiscal/templates/fiscal/danfse.html`.
- Modify `backend/core/apps/fiscal/models.py` — `CertificadoDigital`; `FiscalConfigModel.provedor_nfse`; `FiscalDocument.key` 44→50.
- Modify `backend/core/apps/fiscal/services/fiscal_service.py` — `_make_nfse_client`, uso em emissão/consulta/cancelamento de NFS-e, `_apply_focus_data` lê `chave_nfse`.
- Modify `backend/core/apps/fiscal/views.py`, `urls.py`, `serializers.py` — upload/lista de certificados; proxy de arquivo e e-mail para o provedor próprio.
- Modify `backend/core/requirements/base.txt` — `nfelib==3.4.0`.
- Modify `apps/dscar-web/src/app/(app)/cadastros/empresas/page.tsx` + `apps/dscar-web/src/hooks/usePricingProfile.ts` — seção "Certificado digital".
- Tests em `backend/core/apps/fiscal/tests/proprio/` (novo pacote com `__init__.py` e `conftest.py`).

---

### Task 1: Dependência e fixture de certificado de teste

**Files:**
- Modify: `backend/core/requirements/base.txt:35` (`nfelib==2.5.1` → `nfelib==3.4.0`)
- Create: `backend/core/apps/fiscal/tests/proprio/__init__.py`, `backend/core/apps/fiscal/tests/proprio/conftest.py`

**Interfaces:**
- Produces: fixtures `pfx_teste` → `tuple[bytes, str]` (PFX DER, senha `"teste123"`) de um certificado autoassinado RSA-2048 com CN `"DS CAR TESTE:12345678000195"` (o mesmo CNPJ do `fiscal_config` em `apps/fiscal/tests/conftest.py`), válido de hoje−1 dia a hoje+365; `pfx_outro_cnpj` (CN `"OUTRA:11111111000111"`); `pfx_vencido` (válido até ontem). Fábrica `fazer_pfx(cn: str, dias_validade: int, senha: str = "teste123") -> bytes` no conftest.

- [ ] **Step 1:** Trocar a linha da nfelib e instalar no container: `docker exec paddock_django pip install nfelib==3.4.0`. Esperado: instala; `xsdata` cai para 25.x (só a nfelib usa xsdata — conferido com `pip show xsdata`).
- [ ] **Step 2:** Conferir que nada quebrou na criptografia: `docker exec paddock_django pip check` sem conflito novo e `docker exec paddock_django python -c "import cryptography, OpenSSL; from nfelib.nfse.bindings.v1_0.dps_v1_01 import Dps; from nfelib.nfse.bindings.v1_0.ped_reg_evento_v1_01 import PedRegEvento; print(cryptography.__version__)"` → `51.0.1`.
- [ ] **Step 3:** Escrever o conftest com `fazer_pfx` (usar `cryptography.x509.CertificateBuilder` + `pkcs12.serialize_key_and_certificates` com `BestAvailableEncryption`).
- [ ] **Step 4:** Rodar a suíte fiscal: `pytest apps/fiscal -q` → mesmo resultado de antes (nada usa nfelib ainda).
- [ ] **Step 5:** Commit `chore(fiscal): nfelib 3.4 sem extras e certificado de teste`.

### Task 2: Certificado A1 por empresa

**Files:**
- Create: `backend/core/apps/fiscal/proprio/certificado.py`
- Modify: `backend/core/apps/fiscal/models.py` (novo model), migration nova em `apps/fiscal/migrations/`
- Modify: `backend/core/apps/fiscal/serializers.py`, `views.py`, `urls.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_certificado.py`

**Interfaces:**
- Produces:
  - Model `CertificadoDigital(PaddockBaseModel)`, `db_table="fiscal_certificado"`: `empresa = FK("pricing_profile.Empresa", PROTECT, related_name="certificados")`, `pfx = EncryptedTextField()` (base64 do DER), `senha = EncryptedCharField(max_length=255)`, `titular_cnpj = CharField(14)`, `titular_nome = CharField(200)`, `valido_de = DateTimeField()`, `valido_ate = DateTimeField()`, `ativo = BooleanField(default=True)`. Um ativo por empresa: `UniqueConstraint(fields=["empresa"], condition=Q(ativo=True), name="fiscal_certificado_um_ativo_por_empresa")`.
  - `@dataclass(frozen=True) class CertificadoCarregado: private_key: RSAPrivateKey; certificate: x509.Certificate; cnpj: str; nome: str; valido_de: datetime; valido_ate: datetime`.
  - `class CertificadoInvalido(FiscalValidationError)` (mensagem já pronta para o usuário).
  - `carregar_pfx(pfx: bytes, senha: str) -> CertificadoCarregado` — senha errada → `CertificadoInvalido("Senha do certificado incorreta.")`; sem chave/certificado → `CertificadoInvalido("Arquivo não é um certificado A1 válido.")`. CNPJ: 14 dígitos depois do último `:` no CN (padrão ICP-Brasil e-CNPJ); se não houver, `CertificadoInvalido("Certificado sem CNPJ (não é e-CNPJ).")`.
  - `salvar_certificado(empresa: Empresa, pfx: bytes, senha: str) -> CertificadoDigital` — CNPJ diferente da empresa → `CertificadoInvalido(f"Este certificado é do CNPJ {x}, não da empresa {empresa.nome_fantasia}.")`; vencido → `CertificadoInvalido(f"Certificado vencido em {dd/mm/aaaa}.")`; desativa o ativo anterior na mesma transação.
  - `certificado_do_emissor(config: FiscalConfigModel) -> CertificadoCarregado` — busca o ativo com `empresa__cnpj=config.cnpj`; ausente → `CertificadoInvalido(f"Nenhum certificado digital ativo para o CNPJ {config.cnpj}.")`; vencido → `CertificadoInvalido(f"Certificado do CNPJ {config.cnpj} vencido em {dd/mm/aaaa}.")`.
  - API: `POST /api/v1/fiscal/certificados/` multipart (`empresa_id`, `arquivo`, `senha`) → 201 `{id, empresa_id, titular_cnpj, titular_nome, valido_de, valido_ate}`; `GET /api/v1/fiscal/certificados/` → lista dos ativos com os mesmos campos. Escrita `IsAdminOrAbove`, leitura `IsManagerOrAbove`. Serializer de saída nunca tem `pfx` nem `senha`. `CertificadoInvalido` → 400 `{"arquivo": [mensagem]}`.

- [ ] **Step 1: Testes que falham** em `test_certificado.py`:
  - `test_carregar_pfx_le_cnpj_e_validade(pfx_teste)`: `c.cnpj == "12345678000195"`, `c.valido_ate > timezone.now()`.
  - `test_senha_errada_vira_mensagem_clara(pfx_teste)`: `pytest.raises(CertificadoInvalido, match="Senha do certificado incorreta.")`.
  - `test_salvar_recusa_cnpj_de_outra_empresa(tenant, pfx_outro_cnpj)` com uma `Empresa(cnpj="12345678000195")`: `match="Este certificado é do CNPJ 11111111000111"`; `CertificadoDigital.objects.count() == 0`.
  - `test_salvar_recusa_vencido(tenant, pfx_vencido)`: `match="Certificado vencido em"`.
  - `test_novo_certificado_desativa_o_anterior(tenant, pfx_teste)`: salvar duas vezes → 1 ativo, 2 no total.
  - `test_certificado_do_emissor_sem_certificado(fiscal_config)`: `match="Nenhum certificado digital ativo para o CNPJ 12345678000195."`.
  - `test_upload_api_nao_devolve_segredo(admin_client, …)`: 201; `"pfx" not in resp.json()` e `"senha" not in resp.json()`.
  - `test_upload_api_exige_admin(manager_client, …)`: 403.
  - `test_upload_senha_errada_400(admin_client, …)`: 400, `resp.json()["arquivo"] == ["Senha do certificado incorreta."]`, nada gravado.
  Fixtures novas no `tests/proprio/conftest.py` para as próximas tasks: `empresa_teste` (`Empresa` com o CNPJ do `fiscal_config`), `certificado_ativo` (via `salvar_certificado(empresa_teste, *pfx_teste)`), `certificado_vencido_salvo` (criado direto no ORM com `pfx_vencido`, já que `salvar_certificado` recusa vencido).
  (Usar os clientes autenticados por papel que os testes de AR/AP já usam — ver `apps/accounts_receivable/tests/test_list_views.py`.)
- [ ] **Step 2:** Rodar `pytest apps/fiscal/tests/proprio/test_certificado.py -q` → falha por import.
- [ ] **Step 3:** Implementar `certificado.py`, o model + `makemigrations fiscal`, serializer, `CertificadoDigitalViewSet` (`PermissionsByActionMixin`, `write_permission = IsAdminOrAbove`, `read_permission = IsManagerOrAbove`, `http_method_names = ["get", "post"]`) e `router.register(r"certificados", …)`.
- [ ] **Step 4:** Rodar os testes com `--create-db` → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): certificado digital A1 por empresa`.

### Task 3: Assinatura XMLDSig

**Files:**
- Create: `backend/core/apps/fiscal/proprio/assinatura.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_assinatura.py`

**Interfaces:**
- Consumes: `CertificadoCarregado` (Task 2).
- Produces: `assinar(xml: bytes, ref_id: str, cert: CertificadoCarregado, algoritmo: Literal["sha1", "sha256"] = "sha1") -> bytes`. Assinatura enveloped como **último filho do elemento pai** do elemento cujo atributo `Id == ref_id` (na DPS: `<DPS><infDPS Id="…">…</infDPS><Signature/></DPS>`). `Reference URI="#{ref_id}"`; transforms `enveloped-signature` + C14N 1.0 (`http://www.w3.org/TR/2001/REC-xml-c14n-20010315`); `DigestMethod`/`SignatureMethod` SHA-1 (`xmldsig#sha1` / `xmldsig#rsa-sha1`) ou SHA-256 (`xmlenc#sha256` / `xmldsig-more#rsa-sha256`); `KeyInfo/X509Data/X509Certificate` com o certificado em base64 sem quebras. Sem `xml:id`, sem prefixo `ds:` (as amostras da nfelib usam namespace padrão). `id` ausente → `ValueError`.

- [ ] **Step 1: Testes que falham:**
  - `test_assinatura_sha1_confere(pfx_teste)`: assinar `<DPS xmlns="http://www.sped.fazenda.gov.br/nfse"><infDPS Id="DPS1"><x>1</x></infDPS></DPS>`; refazer o digest C14N do `infDPS` com `lxml.etree.tostring(method="c14n")` e conferir `DigestValue`; conferir `SignatureValue` com `public_key.verify(…, PKCS1v15(), SHA1())` sobre o C14N do `SignedInfo`.
  - `test_assinatura_sha256_usa_algoritmos_sha256(pfx_teste)`: `Algorithm` dos dois métodos são os de SHA-256 e a verificação passa com `SHA256()`.
  - `test_signature_e_irma_do_infdps(pfx_teste)`: `root[-1].tag.endswith("Signature")` e `root[0].tag.endswith("infDPS")`.
  - `test_id_inexistente(pfx_teste)`: `pytest.raises(ValueError)`.
  - `test_dps_amostra_nfelib_continua_valida_no_xsd(pfx_teste)`: assinar `nfelib/nfse/samples/v1_0/dps-simples.xml` sem a `Signature` original e validar com `Dps.schema_validation(xml)` → `[]`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar com `lxml` (C14N via `etree.tostring(el, method="c14n", exclusive=False, with_comments=False)`) e `cryptography` (`private_key.sign(data, PKCS1v15(), SHA1()|SHA256())`). O digest do `Reference` é calculado sobre o elemento referenciado já sem a `Signature` (enveloped).
- [ ] **Step 4:** Rodar → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): assinatura XMLDSig própria`.

### Task 4: DPS a partir do builder atual

**Files:**
- Create: `backend/core/apps/fiscal/proprio/dps.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_dps.py`

**Interfaces:**
- Consumes: dicionário de `ManausNfseBuilder.build(...)` / `build_manual(...)` (`apps/fiscal/services/manaus_nfse.py`) com as chaves `serie_dps, numero_dps, data_emissao, data_competencia, cnpj_prestador, inscricao_municipal_prestador, codigo_municipio_emissora, codigo_municipio_prestacao, codigo_opcao_simples_nacional, regime_especial_tributacao, razao_social_tomador, cpf_tomador|cnpj_tomador, logradouro_tomador, numero_tomador, complemento_tomador?, bairro_tomador, codigo_municipio_tomador, uf_tomador, cep_tomador, email_tomador?, telefone_tomador?, codigo_tributacao_nacional_iss, codigo_nbs, descricao_servico, valor_servico, tributacao_iss, tipo_retencao_iss` e, na substituição, `chave_nfse_substituida, codigo_justificativa_substituicao`.
- Produces:
  - `dps_id(cod_municipio: str, cnpj: str, serie: str, numero: str) -> str` = `"DPS" + cod_municipio(7) + "2" + cnpj(14) + serie.zfill(5) + numero.zfill(15)` (45 caracteres; `"2"` = inscrição por CNPJ; formato conferido na amostra `ConsultarNFSeEnvio-ped-sitnfse.xml` da nfelib).
  - `montar_dps(payload: dict[str, Any], ambiente: Literal["producao", "homologacao"]) -> Dps` — `tpAmb` `"1"`/`"2"`; `tpEmit="1"`; `verAplic="PaddockERP-1.0"`; `dCompet` de `data_competencia`; `dhEmi` de `data_emissao` (ISO com fuso de Manaus, sem microssegundos); `subst` preenchido quando há `chave_nfse_substituida` (`chSubstda`, `cMotivo` = `codigo_justificativa_substituicao`, `xMotivo` descritivo do código). Campos opcionais vazios ficam `None` (não geram tag vazia).
  - `montar_cancelamento(chave: str, cnpj: str, ambiente: str, justificativa: str, codigo: str = "1") -> PedRegEvento` — evento `e101101`, `nPedRegEvento="1"`, `cMotivo=codigo` (decisão do plano: `"1"` = erro na emissão), `xMotivo=justificativa`; `Id = "PRE" + chave + "101101" + "001"`.
  - IBS/CBS na DPS: **fora deste plano** (vai no plano 4 com o `cClassTrib`); a rejeição por falta do grupo não está valendo (spec §5).

- [ ] **Step 1: Testes que falham** (fixture nova `payload_particular` no `tests/proprio/conftest.py` = `ManausNfseBuilder.build(os_particular, fiscal_config, "ref-teste")`):
  - `test_dps_id_tem_45_caracteres_e_pedacos`: tamanho 45; `[3:10] == "1302603"`; `[10] == "2"`; `[11:25] == cnpj`; `[25:30] == "00001"`; `[30:] == "000000000000007"`.
  - `test_dps_particular_valida_no_xsd(fiscal_config, os_particular)`: payload de `ManausNfseBuilder.build(...)` (reaproveitar a fixture de OS usada em `tests/test_mvp_fiscal_flow.py`) → `montar_dps(...).validate_xml() == []`; `infDPS.Id == dps_id(...)`; `infDPS.tpAmb.value == "2"` em homologação.
  - `test_dps_tomador_cnpj(…)`: `toma.CNPJ` preenchido e `toma.CPF is None`.
  - `test_dps_substituicao_preenche_subst(…)`: `infDPS.subst.chSubstda == "<chave 50>"` e `cMotivo == "01"` quando o código vem `"01"`.
  - `test_cancelamento_valido_no_xsd`: `montar_cancelamento(...).validate_xml() == []`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar o mapeamento campo a campo para as classes de `nfelib.nfse.bindings.v1_0` (`Dps`, `TcinfDps`, `TcinfoPrestador`, `TcinfoPessoa`, `Tcserv`, `TcinfoValores`, `Tcsubstituicao`), lendo os nomes das tags nas amostras `nfelib/nfse/samples/v1_0/dps-simples.xml` e `dps-regime-normal.xml`. Regime: `codigo_opcao_simples_nacional` → `prest.regTrib.opSimpNac`.
- [ ] **Step 4:** Rodar → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): DPS da NFS-e nacional a partir do builder`.

### Task 5: Emissor NFS-e nacional próprio

**Files:**
- Create: `backend/core/apps/fiscal/proprio/nfse_nacional.py`
- Test: `backend/core/apps/fiscal/tests/proprio/test_nfse_nacional.py`

**Interfaces:**
- Consumes: `certificado_do_emissor`, `assinar`, `montar_dps`, `dps_id`, `montar_cancelamento`; `FocusResponse` de `apps/fiscal/clients/focus_nfe_client.py`.
- Produces: `class NfseNacionalEmissor` com `__init__(self, config: FiscalConfigModel, session: requests.Session | None = None)`, `emit_nfse(ref: str, payload: dict) -> FocusResponse`, `consult_nfse(ref: str) -> FocusResponse`, `cancel_nfse(ref: str, justificativa: str) -> FocusResponse`, `close()`, `__enter__`/`__exit__`. Constantes `URL_SEFIN = {"producao": "https://sefin.nfse.gov.br/SefinNacional", "homologacao": "https://sefin.producaorestrita.nfse.gov.br/SefinNacional"}` e `URL_ADN = {"producao": "https://adn.nfse.gov.br", "homologacao": "https://adn.producaorestrita.nfse.gov.br"}` — **confirmar na Task 9** (a nfelib usa `adn…/contribuinte` para emitir; o manual oficial cita a Sefin). `ALGORITMO_ASSINATURA = "sha1"` (confirmar na Task 9).
  - Envio: `POST {sefin}/nfse` JSON `{"dpsXmlGZipB64": b64(gzip(xml_assinado))}`; consulta da DPS `GET {sefin}/dps/{id}`; consulta da nota `GET {sefin}/nfse/{chave}`; cancelamento `POST {sefin}/nfse/{chave}/eventos` JSON `{"pedidoRegistroEventoXmlGZipB64": …}`. TLS mútuo: PEM do certificado e da chave em dois `NamedTemporaryFile(delete=False)` com `os.chmod(…, 0o600)`, apagados em `close()`.
  - Tradução para o formato que `FiscalService._apply_focus_data` já lê (o `data` do `FocusResponse`): autorizada → `{"status": "autorizado", "chave_nfse": chave, "numero_nfse": nNFSe, "caminho_xml_nota_fiscal": caminho, "caminho_pdf": caminho_pdf}`; rejeitada → `{"status": "erro_autorizacao", "erros": [{"codigo": cod, "mensagem": msg}]}` (lista `erros` da resposta da Sefin); cancelada → `{"status": "cancelado"}`. `status_code` repassado da Sefin (rejeição de negócio = 400 → o serviço levanta `FocusValidationError`, como hoje).
  - Guarda: XML da NFS-e (`nfseXmlGZipB64` da resposta) em `default_storage` em `fiscal-proprio/{cnpj}/nfse/{chave}.xml`; DANFSe da Task 7 em `…/{chave}.pdf` (até a Task 7, sem PDF).
  - Anti-duplicata: `requests.Timeout`/`ConnectionError` no envio → `consult` pelo `dps_id`; se a DPS já virou nota, devolve como autorizada; se não existe, devolve `FocusResponse(status_code=503, data={"erros": [{"codigo": "TIMEOUT", "mensagem": "Sem resposta da Sefin; tente de novo."}]})`. Resposta da Sefin "DPS já existe" (código de duplicidade, confirmar na Task 9) → mesmo caminho da consulta.
  - Validação XSD falhou → `FocusResponse(400, {"erros": [{"codigo": "XSD", "mensagem": <primeira mensagem>}]})` sem chamar a rede.
  - `consult_nfse(ref)` e `cancel_nfse(ref, …)` acham o documento por `FiscalDocument.objects.get(ref=ref)` para obter `payload_enviado` (Id) e `key` (chave).
  - `FiscalEvent` continua sendo gravado pelo `FiscalService`; o emissor não grava eventos nem loga XML/certificado.

- [ ] **Step 1: Testes que falham** (sessão `requests` falsa injetada em `session=`):
  - `test_emite_e_guarda_xml(fiscal_config, certificado_ativo, payload_particular)`: sessão devolve 201 com `chaveAcesso` de 50 dígitos e `nfseXmlGZipB64` → `resp.data["status"] == "autorizado"`, `default_storage.exists(resp.data["caminho_xml_nota_fiscal"])`, corpo enviado tem `dpsXmlGZipB64` cujo XML descompactado contém `<Signature`.
  - `test_rejeicao_vira_erros(…)`: 400 com `{"erros": [{"Codigo": "E0312", "Descricao": "…"}]}` → `data == {"status": "erro_autorizacao", "erros": [{"codigo": "E0312", "mensagem": "…"}]}`.
  - `test_timeout_consulta_e_adota_nota_existente(…)`: POST levanta `requests.Timeout`, GET `/dps/{id}` devolve a chave → `data["status"] == "autorizado"` e **um** POST só.
  - `test_timeout_sem_nota_devolve_503(…)`: GET `/dps/{id}` 404 → `status_code == 503`.
  - `test_xsd_invalido_nao_chama_rede(…)`: payload sem `cnpj_prestador` → 400 `XSD`, sessão sem chamadas.
  - `test_certificado_vencido_nao_envia(fiscal_config, certificado_vencido_salvo)`: `pytest.raises(CertificadoInvalido, match="vencido em")`, sessão sem chamadas.
  - `test_close_apaga_pem(…)`: depois de `close()`, os dois caminhos temporários não existem.
  - `test_cancelamento_envia_evento(…)`: POST em `/nfse/{chave}/eventos`; 201 → `data == {"status": "cancelado"}`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Rodar → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): emissor NFS-e nacional próprio`.

### Task 6: Ligar o provedor no `FiscalService`

**Files:**
- Modify: `backend/core/apps/fiscal/models.py` (`FiscalConfigModel.provedor_nfse`, `FiscalDocument.key` → `max_length=50`), migration nova
- Modify: `backend/core/apps/fiscal/services/fiscal_service.py` (`_make_client` vizinhança, `emit_nfse` :92, `emit_manual_nfse` :230, `consult` :337, `cancel` :391, `_apply_focus_data` :952)
- Modify: `backend/core/apps/fiscal/admin.py` (campo `provedor_nfse` visível no admin do emissor)
- Test: `backend/core/apps/fiscal/tests/proprio/test_provedor.py`

**Interfaces:**
- Consumes: `NfseNacionalEmissor` (Task 5).
- Produces:
  - `FiscalConfigModel.provedor_nfse = CharField(max_length=10, choices=[("focus", "Focus NF-e"), ("proprio", "Emissão própria")], default="focus")`.
  - `FiscalService._make_nfse_client(config) -> FocusNFeClient | NfseNacionalEmissor` — `"proprio"` → `NfseNacionalEmissor(config)`; senão `_make_client(config)`. Usado nos 4 pontos de NFS-e; NF-e e NFC-e continuam em `_make_client`.
  - `consult` e `cancel`: `config = doc.config` (sem fallback para `get_config()` quando `doc.config` existe — já é assim; manter).
  - `_apply_focus_data`: `doc.key = data.get("chave_nfse") or <regra atual>`; `chave_nfse` não é cortada.

- [ ] **Step 1: Testes que falham:**
  - `test_padrao_continua_focus(fiscal_config)`: `isinstance(FiscalService._make_nfse_client(fiscal_config), FocusNFeClient)`.
  - `test_proprio_usa_emissor_nacional(fiscal_config, certificado_ativo)`: com `provedor_nfse="proprio"` → `NfseNacionalEmissor`.
  - `test_emit_nfse_proprio_autoriza_e_guarda_chave_50(…)`: monkeypatch de `NfseNacionalEmissor.emit_nfse` devolvendo autorizada com chave de 50 dígitos → `doc.status == "authorized"`, `len(doc.key) == 50`, dois `FiscalEvent` (EMIT_REQUEST/EMIT_RESPONSE), nenhum `poll_fiscal_document` agendado.
  - `test_consulta_usa_emissor_do_documento(…)`: dois `FiscalConfigModel` ativos (CNPJs diferentes), doc do segundo → o emissor criado recebe o config do segundo (sem `MultipleObjectsReturned`).
  - `test_nfe_continua_na_focus(fiscal_config)` com `provedor_nfse="proprio"`: `emit_nfe` ainda chama `FocusNFeClient` (monkeypatch confirma).
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar + `makemigrations fiscal`.
- [ ] **Step 4:** Rodar os testes novos e `pytest apps/fiscal apps/service_orders -q --create-db` → PASS, sem regressão.
- [ ] **Step 5:** Commit `feat(fiscal): provedor de NFS-e por emissor (Focus ou próprio)`.

### Task 7: DANFSe próprio

**Files:**
- Create: `backend/core/apps/fiscal/proprio/danfse.py`, `backend/core/apps/fiscal/templates/fiscal/danfse.html`
- Modify: `backend/core/apps/fiscal/proprio/nfse_nacional.py` (gerar e guardar o PDF na autorização)
- Test: `backend/core/apps/fiscal/tests/proprio/test_danfse.py`

**Interfaces:**
- Produces: `gerar_danfse_pdf(nfse_xml: bytes) -> bytes` — lê o XML da NFS-e com `nfelib.nfse.bindings.v1_0.nfse_v1_01.Nfse.from_xml`, renderiza o template com prestador, tomador, número, chave de acesso (em grupos de 4), data, código de serviço, descrição, valores (serviço, ISS, alíquota, líquido) e o link de consulta pública `https://www.nfse.gov.br/consultapublica`, e gera PDF com WeasyPrint (mesmo jeito de `apps/documents/pdf_service.py:28`).

- [ ] **Step 1: Testes que falham:**
  - `test_danfse_gera_pdf`: com `nfelib/nfse/samples/v1_0/nfse-ibscbs.xml` → bytes começam com `b"%PDF"`.
  - `test_danfse_mostra_chave_e_valor`: o HTML renderizado (função interna `_contexto_danfse(nfse_xml) -> dict`) tem a chave da amostra e o valor do serviço formatado `R$ …`.
  - `test_emissor_guarda_pdf_na_autorizacao`: no fluxo da Task 5, `resp.data["caminho_pdf"]` existe em `default_storage`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Rodar → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): DANFSe gerado pelo ERP`.

### Task 8: Arquivos, e-mail e tela do certificado

**Files:**
- Modify: `backend/core/apps/fiscal/views.py` (`FiscalFileProxyView` ~:1056, `send_email` ~:728)
- Modify: `apps/dscar-web/src/hooks/usePricingProfile.ts`, `apps/dscar-web/src/app/(app)/cadastros/empresas/page.tsx`
- Test: `backend/core/apps/fiscal/tests/proprio/test_arquivos_email.py`, `apps/dscar-web/src/app/(app)/cadastros/empresas/page.test.tsx` (novo)

**Interfaces:**
- Consumes: caminhos `fiscal-proprio/…` gravados pela Task 5/7; API de certificados da Task 2.
- Produces:
  - Proxy: caminho que começa com `fiscal-proprio/` → serve de `default_storage` (`application/xml` ou `application/pdf`); senão, Focus como hoje.
  - E-mail: `doc.config.provedor_nfse == "proprio"` e `document_type == "nfse"` → `EmailMessage(subject=f"NFS-e {doc.number} — {doc.config.razao_social}", to=emails)` com o XML e o PDF anexados (`settings.DEFAULT_FROM_EMAIL`); grava `email_sent_at` e um `FiscalEvent` como hoje. Trocar `FiscalService.get_config()` por `doc.config` (corrige dois emissores e o `config.focus_base_url` que não existe no model).
  - Web: hook `useCertificados()` (GET `/api/proxy/fiscal/certificados/`, zod `{id, empresa_id, titular_cnpj, titular_nome, valido_de, valido_ate}`) e `useUploadCertificado()` (`useMutation` inline com `FormData` — caso previsto no CLAUDE.md). Na tela de Empresas, por empresa: "Certificado digital: válido até dd/mm/aaaa" (em vermelho e "vence em N dias" quando faltarem ≤ 30 dias; "vencido" se passou), botão "Enviar certificado (.pfx)" só para ADMIN+, campo de senha `type="password"`, toast com a mensagem do 400. Decisão do plano: o aviso de vencimento fica nessa tela (sem push); a tarefa diária fica para o plano 5 junto com os avisos do agente.

- [ ] **Step 1: Testes que falham:**
  - `test_proxy_serve_xml_proprio(…)`: doc com `caminho_xml="fiscal-proprio/…/x.xml"` gravado em `default_storage` → 200 e o conteúdo.
  - `test_email_proprio_anexa_xml_e_pdf(…)`: `mail.outbox[0].attachments` tem 2 itens; `doc.email_sent_at` preenchido; nenhuma chamada à Focus.
  - `test_email_usa_emissor_do_documento_com_dois_emissores(…)`: dois configs ativos → 200 (antes: erro).
  - Web `page.test.tsx`: certificado com `valido_ate` daqui a 10 dias mostra "vence em 10 dias"; sem certificado mostra "Sem certificado".
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar.
- [ ] **Step 4:** Backend `pytest apps/fiscal -q` → PASS; web `cd apps/dscar-web && npx tsc --noEmit && npx vitest run` → PASS; conferir a tela em 390 px no navegador.
- [ ] **Step 5:** Commit `feat(fiscal): arquivos, e-mail e certificado na tela de empresas`.

### Task 10: Regras tributárias da DS Car na DPS (executar antes da Task 9)

Fonte das regras: a skill `dscar-nfse-emissao` (guia de emissão da DS Car, seções 3, 6, 7, 9 e 10). A regra é escolhida pela **data de competência**, nunca pela data de emissão. Alíquotas, CST e cClassTrib ficam numa tabela por competência e regime, nunca fixos no código.

**Files:**
- Create: `backend/core/apps/fiscal/proprio/regras_nfse.py`, `backend/core/apps/fiscal/tests/proprio/test_regras_nfse.py`
- Modify: `backend/core/apps/fiscal/services/manaus_nfse.py` (NBS, alíquota, payload com os grupos novos), `backend/core/apps/fiscal/proprio/dps.py` (grupos `tribFed`, `totTrib` com valores, `IBSCBS`)

**Interfaces:**
- Produces: `tributos_nfse(valor: Decimal, competencia: date, regime: int, iss_retido: bool) -> TributosNfse` (dataclass): `aliquota_iss`, `valor_iss`, `pis`, `cofins`, `aliquota_pis`, `aliquota_cofins`, `cst_pis_cofins`, `ibscbs` (`None` ou dict com `cst`, `cclasstrib`, `cind_op`, `base`, `cbs`, `ibs_uf`, `ibs_mun`), `trib_aprox_fed`, `trib_aprox_est`, `trib_aprox_mun`, `valor_liquido`. Cada valor arredondado a 2 casas (`ROUND_HALF_UP`).
- Payload do builder ganha as chaves desses valores; `montar_dps` as escreve nos grupos da DPS.

Valores (competência 2026):
- Regime normal (`regime_tributario` 3, Lucro Presumido): ISS 5%; PIS/COFINS situação `01`, BC = valor, PIS 0,65%, COFINS 3,00%, não retidos; IBS/CBS informado: `cIndOp="050101"`, CST `000`, cClassTrib `000001`, base = valor − ISS − PIS − COFINS, CBS = base × 0,9%, IBS UF = base × 0,1%, IBS mun = 0; tributos aproximados: federal = PIS + COFINS, estadual = 0, municipal = ISS.
- Simples (`regime_tributario` 1): sem PIS/COFINS, sem grupo IBS/CBS; ISS não destacado (pago no DAS); tributos aproximados pela alíquota efetiva da 1ª faixa do Anexo III: municipal = valor × 2,01%, federal = valor × 3,99%.
- Competência ≥ 2027 no regime normal: lançar `NotImplementedError("Regras de 2027 ainda não confirmadas com a contabilidade.")`, porque a skill lista pendências para a contabilidade (Suframa, CST/cClassTrib da ZFM).
- Código NBS: `120013110` (a skill; hoje o builder usa `120013100`, errado). Código de tributação nacional: `141201`.

- [ ] **Step 1: Testes que falham:**
  - `test_regime_normal_2026_valor_1000`: ISS 50,00; PIS 6,50; COFINS 30,00; base IBS/CBS 913,50; CBS 8,22; IBS UF 0,91; aproximado federal 36,50, municipal 50,00; líquido 1000,00.
  - `test_regime_normal_iss_retido`: líquido = valor − ISS.
  - `test_simples_2026`: sem PIS/COFINS, `ibscbs is None`, municipal = 20,10 e federal = 39,90 para R$ 1.000.
  - `test_competencia_2027_regime_normal_nao_emite`: `NotImplementedError`.
  - `test_regra_pela_competencia_nao_pela_emissao`: competência 31/12/2026 emitida em 2027 usa a regra de 2026.
  - `test_dps_regime_normal_tem_tribfed_e_ibscbs`: a DPS montada do payload passa no XSD (`validate_xml() == []`) e contém `cIndOp` 050101, CST 000, PIS e COFINS.
  - `test_dps_simples_sem_ibscbs`: passa no XSD, sem grupo `IBSCBS`.
  - `test_builder_usa_nbs_120013110`.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar. Os nomes dos elementos vêm da amostra `nfelib/nfse/samples/v1_0/nfse-ibscbs.xml` e do XSD 1.01.
- [ ] **Step 4:** Rodar `pytest apps/fiscal` → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): tributos da NFS-e pela competência e pelo regime`.

### Task 11: Descrição, sinistro e retenção do ISS (executar antes da Task 9)

Fonte: skill `dscar-nfse-emissao`, seções 4, 5 e 9.

**Files:**
- Create: `backend/core/apps/fiscal/proprio/retencao_iss.py`, `backend/core/apps/fiscal/tests/proprio/test_retencao_iss.py`, `backend/core/apps/fiscal/tests/proprio/test_descricao_nfse.py`
- Modify: `backend/core/apps/fiscal/services/manaus_nfse.py` (`_format_discriminacao`, campo do pedido, retenção)

**Interfaces:**
- Produces: `descricao_nfse(tipo: Literal["seguradora","franquia","complemento","particular"], os, nome_cliente: str, seguradora: str | None) -> str` com os quatro modelos da skill, em maiúsculas como no modelo: `O.S. NR. {os} VEÍCULO: {placa} - {marca} - {modelo} SINISTRO: {sinistro} CLIENTE: {nome}` e os de franquia, complemento particular e particular.
- Produces: `exige_sinistro(tipo) -> bool` e `sinistro_valido(valor: str | None) -> bool`. É inválido quando vazio, "XX", "[Nº]" ou qualquer marcador entre colchetes, ou quando só tem X. Nota de seguradora ou de franquia com sinistro inválido → `FiscalValidationError("Informe o número do sinistro antes de emitir a nota.")`. O sinistro vem de `ServiceOrder.casualty_number`; placa, marca e modelo de `plate`, `make`, `model`. O sinistro também vai no campo do número do pedido da DPS.
- Produces: `iss_retido(tomador_doc: str, municipio_ibge: str, competencia: date, consultar: Callable[[str, date], set[str]]) -> bool`. Esta é a árvore da seção 5:
  - CPF → `False`;
  - PJ com município ≠ `1302603` → `False`;
  - PJ em Manaus → `True` só quando o CNPJ está no conjunto devolvido por `consultar("1302603", competencia)`;
  - se `consultar` falhar → `FiscalValidationError("Não foi possível confirmar a retenção de ISS do tomador; confirme antes de emitir.")`.
- `consultar` real: `GET /parametrizacao/{codigoMunicipio}/{competencia}/retencoes` na API nacional com o mTLS do emissor, guardado em cache (Django cache) por município e competência. O formato da resposta fica a confirmar na Task 9.

- [ ] **Step 1: Testes que falham:** um teste por modelo de descrição; sinistro inválido ("", "XX", "[Nº]", "XXXX") bloqueia seguradora e franquia, mas não bloqueia particular; as quatro saídas da árvore de retenção (CPF, PJ fora de Manaus, PJ em Manaus na lista, PJ em Manaus fora da lista); falha da consulta bloqueia a emissão; cache: duas chamadas na mesma competência consultam uma vez só.
- [ ] **Step 2:** Rodar → falha.
- [ ] **Step 3:** Implementar e ligar no `ManausNfseBuilder`: `tipo_retencao_iss` 2 (retido pelo tomador) quando retido; descrição pelo modelo. Escolha do tipo: OS com seguradora, título da seguradora → "seguradora"; título do segurado em OS com seguradora → "franquia"; OS sem seguradora → "particular".
- [ ] **Step 4:** Rodar `pytest apps/fiscal apps/service_orders` → PASS.
- [ ] **Step 5:** Commit `feat(fiscal): descrição, sinistro e retenção de ISS pelas regras da DS Car`.

### Task 9: Homologação com o A1 real (spike da fatia 0 + aceite)

Precisa do Thiago: o arquivo `.pfx` e a senha de uma das empresas, enviados pela tela da Task 8 (nunca pelo chat).

**Files:**
- Create: `backend/core/apps/fiscal/management/commands/nfse_homologacao.py`
- Modify: constantes em `proprio/nfse_nacional.py` conforme o que a homologação mostrar

**Interfaces:**
- Produces: `python manage.py nfse_homologacao --cnpj <14 dígitos> [--cancelar]` — exige `environment="homologacao"` no emissor (senão aborta com "Só roda em homologação."); emite uma NFS-e de R$ 1,00 para o próprio CNPJ como tomador, imprime status, chave e caminho do XML (nunca o certificado); com `--cancelar`, cancela em seguida.

- [ ] **Step 1:** Cadastrar o emissor de homologação no admin (`environment=homologacao`, `provedor_nfse=proprio`) e subir o A1 pela tela.
- [ ] **Step 2:** Rodar o comando. Confirmar e, se preciso, corrigir em `nfse_nacional.py`: URL base (Sefin × `adn…/contribuinte`), algoritmo da assinatura (`sha1` × `sha256`), formato do corpo e dos erros, código de duplicidade, leiaute 1.01. Cada correção ganha o teste correspondente na Task 5.
- [ ] **Step 3:** Rodar com `--cancelar` e conferir o cancelamento.
- [ ] **Step 4:** Emitir uma substituição pela tela atual (`/fiscal/emitir-nfse` → substituir) e conferir `subst` aceito.
- [ ] **Step 5:** Suíte inteira `pytest -q --create-db` → 0 falhas; commit `feat(fiscal): NFS-e própria validada em homologação`; push na main; deploy do backend (`infra/oracle/deploy.sh`).
- [ ] **Step 6:** Produção só depois de o Thiago conferir as notas de homologação: trocar `provedor_nfse` do emissor de produção para `proprio` no admin. (Lembrete do spec §7.1.2: as empresas já emitem por outro sistema — usar série nova na DPS, ex. `serie_rps="2"`, até o antigo parar.)
