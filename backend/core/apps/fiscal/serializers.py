"""
Paddock Solutions — Fiscal — Serializers DRF
Motor de Orçamentos (MO) — Sprint MO-5: NF-e Entrada
Ciclo 06C: ManualNfseInputSerializer, FiscalDocumentSerializer

Serializers para NFeEntrada, NFeEntradaItem, FiscalDocument e emissão manual NFS-e.
"""

from datetime import timedelta
from uuid import UUID

from django.utils import timezone
from rest_framework import serializers

from apps.fiscal.models import (
    CertificadoDigital,
    EstadoDistribuicao,
    EventoNotaRecebida,
    FiscalDocument,
    NFeEntrada,
    NFeEntradaItem,
    NotaRecebida,
)


class NFeEntradaItemSerializer(serializers.ModelSerializer):
    peca_nome = serializers.CharField(source="peca_canonica.nome", read_only=True, default=None)
    material_nome = serializers.CharField(
        source="material_canonico.nome", read_only=True, default=None
    )

    class Meta:
        model = NFeEntradaItem
        fields = [
            "id",
            "numero_item",
            "descricao_original",
            "codigo_produto_nf",
            "ncm",
            "unidade_compra",
            "quantidade",
            "valor_unitario_bruto",
            "valor_unitario_com_tributos",
            "valor_total_com_tributos",
            "fator_conversao",
            "peca_canonica_id",
            "peca_nome",
            "material_canonico_id",
            "material_nome",
            "codigo_fornecedor_id",
            "status_reconciliacao",
            "cfop",
            "cst_icms",
            "csosn",
            "v_icms_st",
            "v_icms_st_ret",
        ]
        read_only_fields = fields


class NFeEntradaItemReconciliarSerializer(serializers.Serializer):
    """Input para reconciliar um item com peça ou material canônico."""

    peca_canonica_id = serializers.UUIDField(required=False, allow_null=True)
    material_canonico_id = serializers.UUIDField(required=False, allow_null=True)
    codigo_fornecedor_id = serializers.UUIDField(required=False, allow_null=True)
    status_reconciliacao = serializers.ChoiceField(
        choices=NFeEntradaItem.StatusReconciliacao.choices
    )

    def validate(self, data: dict) -> dict:
        status = data.get("status_reconciliacao")
        if status == NFeEntradaItem.StatusReconciliacao.PECA and not data.get("peca_canonica_id"):
            raise serializers.ValidationError("peca_canonica_id obrigatório para status PECA.")
        if status == NFeEntradaItem.StatusReconciliacao.INSUMO and not data.get(
            "material_canonico_id"
        ):
            raise serializers.ValidationError(
                "material_canonico_id obrigatório para status INSUMO."
            )
        return data


class NFeEntradaListSerializer(serializers.ModelSerializer):
    total_itens = serializers.SerializerMethodField()

    class Meta:
        model = NFeEntrada
        fields = [
            "id",
            "chave_acesso",
            "numero",
            "serie",
            "emitente_cnpj",
            "emitente_nome",
            "data_emissao",
            "valor_total",
            "status",
            "estoque_gerado",
            "auto_imported",
            "total_itens",
            "created_at",
        ]
        read_only_fields = fields

    def get_total_itens(self, obj: NFeEntrada) -> int:
        return obj.itens.count()


class NFeEntradaDetailSerializer(serializers.ModelSerializer):
    itens = NFeEntradaItemSerializer(many=True, read_only=True)

    class Meta:
        model = NFeEntrada
        fields = [
            "id",
            "chave_acesso",
            "numero",
            "serie",
            "emitente_cnpj",
            "emitente_nome",
            "destinatario_cnpj",
            "data_emissao",
            "valor_total",
            "status",
            "estoque_gerado",
            "xml_s3_key",
            "observacoes",
            "itens",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields


class NFeEntradaCreateSerializer(serializers.ModelSerializer):
    """Criação manual de NF-e de entrada (sem XML — para importação simplificada)."""

    class Meta:
        model = NFeEntrada
        fields = [
            "chave_acesso",
            "numero",
            "serie",
            "emitente_cnpj",
            "emitente_nome",
            "data_emissao",
            "valor_total",
            "observacoes",
        ]

    def validate_chave_acesso(self, value: str) -> str:
        if value and len(value) not in (0, 44):
            raise serializers.ValidationError("Chave de acesso deve ter 44 dígitos.")
        if value and NFeEntrada.objects.filter(chave_acesso=value, is_active=True).exists():
            raise serializers.ValidationError("Já existe entrada para esta chave.")
        return value


# ── Ciclo 06C: emissão manual NFS-e ──────────────────────────────────────────


class ManualItemInputSerializer(serializers.Serializer):
    """Item individual de uma NFS-e manual."""

    descricao = serializers.CharField(min_length=3, max_length=500)
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=4, default=1)
    valor_unitario = serializers.DecimalField(max_digits=14, decimal_places=4)
    valor_desconto = serializers.DecimalField(max_digits=14, decimal_places=2, default=0)


class ManualNfseInputSerializer(serializers.Serializer):
    """Entrada de emissão NFS-e manual (sem OS vinculada).

    Requer permissão ADMIN+ (fiscal_admin / OWNER).
    manual_reason é obrigatório — justificativa auditável.
    """

    destinatario_id = serializers.IntegerField()
    itens = ManualItemInputSerializer(many=True, min_length=1)
    discriminacao = serializers.CharField(max_length=2000)
    codigo_servico_lc116 = serializers.CharField(default="14.01", max_length=10)
    aliquota_iss = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True
    )
    iss_retido = serializers.BooleanField(default=False)
    data_emissao = serializers.DateTimeField(
        required=False,
        allow_null=True,
        help_text="None = agora. Se informada, deve ser ≤ 30 dias no passado.",
    )
    observacoes_contribuinte = serializers.CharField(
        default="", max_length=2000, required=False, allow_blank=True
    )
    manual_reason = serializers.CharField(min_length=5, max_length=255)

    def validate_destinatario_id(self, value: object) -> object:
        from apps.persons.models import Person

        try:
            person = Person.objects.prefetch_related("documents", "addresses").get(pk=value)
        except Person.DoesNotExist:
            raise serializers.ValidationError(f"Person pk={value} não encontrada.")

        has_doc = person.documents.filter(
            doc_type__in=["CPF", "CNPJ"]
        ).exists()
        if not has_doc:
            raise serializers.ValidationError(
                f"Person pk={value} não tem CPF ou CNPJ cadastrado."
            )

        has_address = person.addresses.filter(municipio_ibge__gt="").exists()
        if not has_address:
            raise serializers.ValidationError(
                f"Person pk={value} não tem endereço com municipio_ibge preenchido."
            )

        return value

    def validate_data_emissao(self, value):
        if value is None:
            return value
        now = timezone.now()
        if value > now:
            raise serializers.ValidationError("data_emissao não pode ser no futuro.")
        if value < now - timedelta(days=30):
            raise serializers.ValidationError(
                "data_emissao não pode ser mais de 30 dias no passado (spec §8.5)."
            )
        return value


# ── NF-e de Produto (Ciclo 07A) ──────────────────────────────────────────────


class ManualNfeItemInputSerializer(serializers.Serializer):
    """Item de NF-e de produto para emissão manual."""

    codigo_produto = serializers.CharField(max_length=60, required=False, default="")
    descricao = serializers.CharField(min_length=2, max_length=120)
    ncm = serializers.CharField(min_length=8, max_length=10)
    unidade = serializers.CharField(max_length=6, default="UN")
    quantidade = serializers.DecimalField(max_digits=12, decimal_places=4)
    valor_unitario = serializers.DecimalField(max_digits=14, decimal_places=4)
    valor_desconto = serializers.DecimalField(
        max_digits=14, decimal_places=2, default=0, required=False
    )

    def validate_ncm(self, value: str) -> str:
        digits = value.replace(".", "").strip()
        if len(digits) < 8:
            raise serializers.ValidationError(
                "NCM deve ter 8 dígitos numéricos. Ex: 87089990."
            )
        return digits


class ManualNfeInputSerializer(serializers.Serializer):
    """Payload de emissão manual de NF-e de produto (ADMIN+)."""

    destinatario_id = serializers.IntegerField()
    itens = ManualNfeItemInputSerializer(many=True, allow_empty=False)
    forma_pagamento = serializers.ChoiceField(
        choices=["01", "03", "04", "99"], default="01",
        help_text="01=dinheiro, 03=crédito, 04=débito, 99=outros.",
    )
    observacoes = serializers.CharField(
        max_length=2000, default="", required=False, allow_blank=True
    )
    manual_reason = serializers.CharField(min_length=5, max_length=255)
    # Override opcional de alíquotas (se não informado, usa defaults do FiscalConfigModel)
    cst_icms = serializers.CharField(max_length=3, required=False, default="")
    icms_aliquota = serializers.DecimalField(
        max_digits=5, decimal_places=2, required=False, allow_null=True, default=None
    )

    def validate_destinatario_id(self, value: object) -> object:
        from apps.persons.models import Person, PersonDocument

        try:
            person = Person.objects.prefetch_related("addresses").get(pk=value)
        except Person.DoesNotExist:
            raise serializers.ValidationError(f"Person pk={value} não encontrada.")

        has_doc = PersonDocument.objects.filter(
            person=person, is_primary=True, doc_type__in=["CPF", "CNPJ"]
        ).exists()
        if not has_doc:
            raise serializers.ValidationError(
                f"Person pk={value} sem CPF ou CNPJ primário."
            )

        has_address = person.addresses.filter(is_primary=True).exists()
        if not has_address:
            raise serializers.ValidationError(
                f"Person pk={value} sem endereço primário."
            )

        return value


# ── Ciclo 06C: FiscalDocument output serializers ─────────────────────────────


class FiscalDocumentListSerializer(serializers.ModelSerializer):
    """Serializer enxuto para listagem de documentos fiscais."""

    amount = serializers.DecimalField(source="total_value", max_digits=12, decimal_places=2, read_only=True)
    numero = serializers.CharField(source="number", read_only=True)
    # allow_null: NFS-e/NF-e manual não tem OS vinculada
    service_order_id = serializers.UUIDField(read_only=True, allow_null=True)
    destinatario_nome = serializers.SerializerMethodField()
    pdf_url = serializers.SerializerMethodField()
    xml_url = serializers.SerializerMethodField()

    class Meta:
        model = FiscalDocument
        fields = [
            "id",
            "document_type",
            "status",
            "ref",
            "environment",
            "service_order_id",
            "destinatario_nome",
            "importada",
            "amount",
            "valor_impostos",
            "key",
            "numero",
            "caminho_xml",
            "caminho_pdf",
            "pdf_url",
            "xml_url",
            "mensagem_sefaz",
            "natureza_rejeicao",
            "cce_count",
            "created_at",
            "authorized_at",
            "cancelled_at",
        ]
        read_only_fields = fields

    def get_destinatario_nome(self, obj: FiscalDocument) -> str:
        return obj.destinatario.full_name if obj.destinatario else obj.destinatario_nome

    def get_pdf_url(self, obj: FiscalDocument) -> str:
        if not (obj.caminho_pdf or obj.importada):
            return ""
        return f"/api/v1/fiscal/documents/{obj.pk}/file/pdf/"

    def get_xml_url(self, obj: FiscalDocument) -> str:
        if not obj.caminho_xml:
            return ""
        return f"/api/v1/fiscal/documents/{obj.pk}/file/xml/"


class TotaisDocumentosSerializer(serializers.Serializer):
    """Totais dos documentos emitidos no filtro atual."""

    pending = serializers.IntegerField()
    authorized = serializers.IntegerField()
    rejected = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    valor_autorizado = serializers.DecimalField(max_digits=14, decimal_places=2)


class FiscalDocumentSerializer(serializers.ModelSerializer):
    """Serializer completo para detalhe de documento fiscal."""

    pdf_url = serializers.SerializerMethodField()
    xml_url = serializers.SerializerMethodField()

    class Meta:
        model = FiscalDocument
        fields = [
            "id",
            "document_type",
            "status",
            "ref",
            "service_order",
            "destinatario",
            "total_value",
            "valor_impostos",
            "key",
            "number",
            "caminho_xml",
            "caminho_pdf",
            "pdf_url",
            "xml_url",
            "manual_reason",
            "created_at",
            "authorized_at",
            "cancelled_at",
            "mensagem_sefaz",
            "natureza_rejeicao",
            "cce_count",
        ]
        read_only_fields = fields

    def get_pdf_url(self, obj: FiscalDocument) -> str:
        if not (obj.caminho_pdf or obj.importada):
            return ""
        return f"/api/v1/fiscal/documents/{obj.pk}/file/pdf/"

    def get_xml_url(self, obj: FiscalDocument) -> str:
        if not obj.caminho_xml:
            return ""
        return f"/api/v1/fiscal/documents/{obj.pk}/file/xml/"


# ── Serializers de documentação OpenAPI (emit endpoints não têm body model) ──


class NfseEmitRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/nfse/emit/ — emite NFS-e a partir de uma OS."""

    service_order_id = serializers.UUIDField()


class NfeEmitRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/nfe/emit/ — emite NF-e de produto a partir de uma OS."""

    service_order_id = serializers.UUIDField()
    forma_pagamento = serializers.CharField(
        required=False, default="01",
        help_text="Código forma pagamento SEFAZ (01=dinheiro, 03=cartão etc)"
    )


class NfceEmitRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/nfce/emit/ — emite NFC-e (cupom fiscal)."""

    service_order_id = serializers.UUIDField()
    forma_pagamento = serializers.CharField(required=False, default="01")


class NfseSubstituirRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/nfse/substituir/ — substitui NFS-e autorizada."""

    chave_nfse_substituida = serializers.CharField()
    service_order_id = serializers.UUIDField(required=False)
    codigo_justificativa = serializers.CharField(required=False)


class NfeInutilizacaoRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/nfe/inutilizacao/ — inutiliza faixa de numeração."""

    serie = serializers.IntegerField(min_value=0, max_value=999)
    numero_inicial = serializers.IntegerField(min_value=1)
    numero_final = serializers.IntegerField(min_value=1)
    justificativa = serializers.CharField(min_length=15, max_length=255)
    modelo = serializers.ChoiceField(choices=["55", "65"], default="55")


class NfeInutilizacaoResponseSerializer(serializers.Serializer):
    """Registro de inutilização retornado por list/create."""

    id = serializers.UUIDField()
    payload = serializers.DictField()
    response_data = serializers.DictField()
    created_at = serializers.DateTimeField()


class EventoNotaRecebidaSerializer(serializers.ModelSerializer):
    """Evento (ciência, cancelamento...) de uma nota recebida."""

    class Meta:
        model = EventoNotaRecebida
        fields = ["tp_evento", "descricao", "dh_evento", "protocolo"]
        read_only_fields = fields


class NotaRecebidaSerializer(serializers.ModelSerializer):
    """Nota emitida contra um CNPJ do grupo (somente leitura)."""

    manifestacao_label = serializers.CharField(source="get_manifestacao_display", read_only=True)
    prazo_manifestacao = serializers.DateField(read_only=True)
    nfe_entrada_id = serializers.UUIDField(read_only=True, allow_null=True)
    eventos = EventoNotaRecebidaSerializer(many=True, read_only=True)
    conta_a_pagar_id = serializers.SerializerMethodField()

    class Meta:
        model = NotaRecebida
        fields = [
            "id", "tipo", "ambiente", "empresa_cnpj", "chave", "numero", "serie",
            "emitente_cnpj", "emitente_nome", "data_emissao", "data_autorizacao",
            "valor_total", "situacao", "manifestacao", "manifestacao_label",
            "manifestacao_em", "manifestacao_justificativa", "prazo_manifestacao",
            "xml_completo", "nfe_entrada_id", "eventos", "conta_a_pagar_id",
        ]
        read_only_fields = fields

    def get_conta_a_pagar_id(self, obj: NotaRecebida) -> UUID | None:
        """Primeira conta a pagar não cancelada desta nota."""
        # .all() em Python: usa o prefetch da lista
        contas = [c for c in obj.contas_a_pagar.all() if c.is_active and c.status != "cancelled"]
        return min(contas, key=lambda c: c.due_date).pk if contas else None


class ParcelaNotaSerializer(serializers.Serializer):
    """Parcela proposta para o contas a pagar (``vencimento`` nulo: a nota não traz)."""

    numero = serializers.CharField(allow_blank=True)
    vencimento = serializers.DateField(allow_null=True)
    valor = serializers.DecimalField(max_digits=14, decimal_places=2)


class ContaParecidaSerializer(serializers.Serializer):
    """Conta já lançada que pode ser da mesma nota."""

    id = serializers.UUIDField()
    fornecedor = serializers.CharField(source="supplier.full_name")
    document_number = serializers.CharField()
    amount = serializers.DecimalField(max_digits=18, decimal_places=2)
    due_date = serializers.DateField()
    status_display = serializers.CharField(source="get_status_display")


class PropostaFinanceiraSerializer(serializers.Serializer):
    """Resposta de GET /fiscal/notas-recebidas/{id}/financeiro/."""

    parcelas = ParcelaNotaSerializer(many=True)
    parecidas = ContaParecidaSerializer(many=True)


class GerarFinanceiroRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/notas-recebidas/{id}/financeiro/."""

    vencimentos = serializers.ListField(child=serializers.DateField(), min_length=1, max_length=120)
    category_id = serializers.UUIDField(required=False, allow_null=True)


class EstadoDistribuicaoSerializer(serializers.ModelSerializer):
    """Controle de consulta (ultNSU e espera) por CNPJ/serviço."""

    class Meta:
        model = EstadoDistribuicao
        fields = [
            "cnpj", "servico", "ambiente", "ultima_consulta_em", "proxima_consulta_em",
            "ultimo_cstat", "ultima_mensagem",
        ]
        read_only_fields = fields


class SincronizarNotasRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/notas-recebidas/sincronizar/."""

    empresa_cnpj = serializers.RegexField(r"^\d{14}$", required=False)


class ResultadoSincronizacaoSerializer(serializers.Serializer):
    """Um ``ResultadoSincronizacao`` (dataclass) serializado."""

    cnpj = serializers.CharField()
    servico = serializers.CharField()
    novos = serializers.IntegerField()
    cstat = serializers.CharField(allow_blank=True)
    mensagem = serializers.CharField(allow_blank=True)
    proxima_consulta_em = serializers.DateTimeField(allow_null=True)
    pulado = serializers.BooleanField()


class ManifestarNotaRequestSerializer(serializers.Serializer):
    """Body de POST /fiscal/notas-recebidas/{id}/manifestar/."""

    evento = serializers.ChoiceField(
        choices=["ciencia", "confirmacao", "desconhecimento", "nao_realizada"]
    )
    justificativa = serializers.CharField(required=False, allow_blank=True, max_length=255)


class ResumoFiscalResponseSerializer(serializers.Serializer):
    """Resposta de /fiscal/resumo/{year}/{month}/."""

    year = serializers.IntegerField()
    month = serializers.IntegerField()
    nfse_authorized = serializers.IntegerField()
    nfe_authorized = serializers.IntegerField()
    nfce_authorized = serializers.IntegerField()
    total_emitido = serializers.DecimalField(max_digits=14, decimal_places=2)


class DetailResponseSerializer(serializers.Serializer):
    """Resposta genérica {"detail": "mensagem"}."""

    detail = serializers.CharField()


class BillingValidationPartSerializer(serializers.Serializer):
    """Documentação OpenAPI — peça com NCM inválido no preflight."""

    part_id = serializers.CharField()
    description = serializers.CharField()
    ncm = serializers.CharField(allow_blank=True)


class BillingValidationIssueSerializer(serializers.Serializer):
    """Documentação OpenAPI — issue do preflight de faturamento."""

    code = serializers.CharField()
    severity = serializers.ChoiceField(choices=["error", "warning"])
    message = serializers.CharField()
    person_id = serializers.IntegerField(required=False)
    parts = BillingValidationPartSerializer(many=True, required=False)


class BillingValidationResponseSerializer(serializers.Serializer):
    """Resposta de GET /service-orders/{id}/billing/validate/."""

    ready = serializers.BooleanField()
    issues = BillingValidationIssueSerializer(many=True)


class CertificadoDigitalSerializer(serializers.ModelSerializer):
    """Saída do certificado A1: nunca inclui ``pfx`` nem ``senha``."""

    empresa_id = serializers.UUIDField(read_only=True)

    class Meta:
        model = CertificadoDigital
        fields = ["id", "empresa_id", "titular_cnpj", "titular_nome", "valido_de", "valido_ate"]
        read_only_fields = fields


class CertificadoUploadSerializer(serializers.Serializer):
    """Entrada do upload do A1 (multipart)."""

    empresa_id = serializers.UUIDField()
    arquivo = serializers.FileField()
    senha = serializers.CharField(write_only=True, trim_whitespace=False)
