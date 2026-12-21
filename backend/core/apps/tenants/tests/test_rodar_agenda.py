"""Comando ``rodar_agenda``: roda as entradas vencidas do beat no próprio processo."""
from datetime import timedelta
from io import StringIO

import pytest
from celery.schedules import crontab
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.utils import timezone

from config.celery import app

CHAMADAS: list[int] = []


@app.task(name="teste.agenda.ok")
def _ok(x: int = 0) -> None:
    CHAMADAS.append(x)


@app.task(name="teste.agenda.leque")
def _leque() -> None:
    _ok.delay(7)  # como as tarefas "todos os tenants": a filha tem de rodar aqui, não no Redis


@app.task(name="teste.agenda.erro")
def _erro() -> None:
    raise RuntimeError("falha de propósito")


@pytest.fixture(autouse=True)
def agenda(settings):
    settings.CELERY_BEAT_SCHEDULE = {
        "ok": {"task": "teste.agenda.ok", "schedule": crontab(minute="*/10"), "kwargs": {"x": 1}},
        "erro": {"task": "teste.agenda.erro", "schedule": crontab(minute="*/10")},
        "leque": {"task": "teste.agenda.leque", "schedule": crontab(minute="*/10")},
    }
    antes = {
        "CELERY_TASK_ALWAYS_EAGER": app.conf.task_always_eager,
        "CELERY_TASK_EAGER_PROPAGATES": app.conf.task_eager_propagates,
    }
    app.conf.update(CELERY_TASK_ALWAYS_EAGER=False, CELERY_TASK_EAGER_PROPAGATES=False)
    cache.clear()
    CHAMADAS.clear()
    yield
    app.conf.update(**antes)


def _roda(*args: str) -> str:
    out = StringIO()
    call_command("rodar_agenda", *args, stdout=out)
    return out.getvalue()


def test_primeira_passada_so_marca():
    assert _roda() == ""
    assert CHAMADAS == []
    assert cache.get("agenda:ultima:ok") is not None


def test_roda_o_que_venceu_e_segue_depois_de_falha():
    uma_hora = timezone.now() - timedelta(hours=1)
    cache.set("agenda:ultima:ok", uma_hora, None)
    cache.set("agenda:ultima:erro", uma_hora, None)
    saida = _roda()
    assert "ok: ok" in saida and "erro: falhou" in saida
    assert CHAMADAS == [1]
    assert _roda() == ""  # acabou de rodar: só vence de novo no próximo múltiplo de 10 min


def test_agora_ignora_o_horario():
    assert _roda("--agora", "ok") == "ok: ok\n"
    assert CHAMADAS == [1]


def test_entrada_inexistente():
    with pytest.raises(CommandError):
        _roda("--agora", "nada")


def test_tarefa_filha_roda_no_mesmo_processo():
    assert _roda("--agora", "leque") == "leque: ok\n"
    assert CHAMADAS == [7]
