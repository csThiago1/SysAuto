"""Testes dos models do manifesto de notas recebidas."""
from datetime import date, datetime, timedelta, timezone as dt_tz

import pytest
from django.db import IntegrityError, transaction

from apps.fiscal.models import EventoNotaRecebida, NotaRecebida

CHAVE = "1" * 44 + "000001"
TZ_AM = dt_tz(timedelta(hours=-4))


def _nota(**kw) -> NotaRecebida:
    base = dict(tipo="nfe", ambiente="homologacao", empresa_cnpj="06637044000103", chave=CHAVE)
    base.update(kw)
    return NotaRecebida.objects.create(**base)


def test_chave_unica_por_ambiente(tenant):
    _nota()
    _nota(ambiente="producao")
    assert NotaRecebida.objects.count() == 2
    with pytest.raises(IntegrityError), transaction.atomic():
        _nota()


def test_prazo_90_dias_da_autorizacao(tenant):
    n = _nota(data_autorizacao=datetime(2026, 12, 1, 10, 0, tzinfo=TZ_AM))
    assert n.prazo_manifestacao == date(2027, 3, 1)


def test_prazo_nfse_none(tenant):
    n = _nota(tipo="nfse", data_emissao=datetime(2026, 12, 1, 10, 0, tzinfo=TZ_AM))
    assert n.prazo_manifestacao is None


def test_evento_unico_por_seq(tenant):
    kw = dict(chave=CHAVE, ambiente="homologacao", tp_evento="210210", n_seq=1, descricao="Ciencia")
    EventoNotaRecebida.objects.create(**kw)
    with pytest.raises(IntegrityError), transaction.atomic():
        EventoNotaRecebida.objects.create(**kw)
    EventoNotaRecebida.objects.create(**{**kw, "n_seq": 2})
