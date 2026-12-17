"""
Paddock Solutions — Fiscal — Hierarquia de exceções do emissor
Ciclo 06B: Fiscal Foundation
"""


class EmissorError(Exception):
    """Erro base do emissor fiscal — os erros mapeados de HTTP herdam daqui."""


class EmissorAuthError(EmissorError):
    """Erro de autenticação — 401/403."""


class EmissorValidationError(EmissorError):
    """Payload inválido — 400/415/422. Não faz retry."""


class EmissorNotFoundError(EmissorError):
    """Recurso não encontrado — 404."""


class EmissorRateLimitError(EmissorError):
    """Limite de requisições excedido — 429. Faz retry com backoff."""


class EmissorServerError(EmissorError):
    """Erro interno do emissor/Sefin — 5xx. Faz retry com backoff."""


class EmissorConflict(EmissorError):
    """Conflito de ref — 409."""


# ── Ciclo 06C: exceções de domínio (não HTTP) ────────────────────────────────


class NfseBuilderError(Exception):
    """Dados insuficientes para montar payload NFS-e (Person sem documento, sem endereço, etc.)."""


class FiscalDocumentAlreadyAuthorized(Exception):
    """Tentativa de reemissão de documento já autorizado pela SEFAZ."""


class FiscalInvalidStatus(Exception):
    """Operação inválida para o status atual do documento fiscal."""


class FiscalValidationError(Exception):
    """Erro de validação de entrada antes de chamar o emissor (ex: manual_reason vazio)."""


class NfeBuilderError(Exception):
    """Dados insuficientes para montar payload NF-e (NCM ausente, sem endereço, etc.)."""


class NfceBuilderError(Exception):
    """Dados insuficientes para montar payload NFC-e (NCM ausente, config incompleta, etc.)."""
