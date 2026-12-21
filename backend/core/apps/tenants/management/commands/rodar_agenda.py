"""Roda as tarefas do CELERY_BEAT_SCHEDULE que venceram, sem worker nem beat do Celery.

Uso (timer paddock-agenda na VM, a cada 5 min):
    python manage.py rodar_agenda              # o que venceu desde a última passada
    python manage.py rodar_agenda --agora X Y  # estas entradas já, sem olhar horário

O worker do Celery não cabe na VM de produção; este comando executa as mesmas tarefas no
próprio processo. A última execução de cada entrada fica no cache (Redis).
"""
import logging
from typing import Any

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.utils import timezone

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """Executa no próprio processo as entradas vencidas do agendamento do Celery."""

    help = "Roda as tarefas agendadas (CELERY_BEAT_SCHEDULE) que venceram, sem Celery."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--agora", nargs="+", metavar="ENTRADA", help="Roda já estas entradas.")

    def handle(self, *args: Any, **opts: Any) -> None:
        from config.celery import app

        agenda: dict[str, dict[str, Any]] = settings.CELERY_BEAT_SCHEDULE
        forcadas: list[str] | None = opts.get("agora")
        desconhecidas = set(forcadas or ()) - set(agenda)
        if desconhecidas:
            raise CommandError(f"Entradas inexistentes: {', '.join(sorted(desconhecidas))}")

        app.loader.import_default_modules()
        # Chaves com o prefixo CELERY_ (namespace do app); sem ele o conf ignora a mudança.
        # Eager: o .delay() das tarefas "todos os tenants" roda aqui mesmo, não vai pro Redis.
        # Propagates: o erro sobe até o try abaixo, que registra e segue para a próxima.
        app.conf.update(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=True)
        agora = timezone.now()
        for nome, entrada in agenda.items():
            chave = f"agenda:ultima:{nome}"
            if forcadas is not None:
                if nome not in forcadas:
                    continue
            else:
                ultima = cache.get(chave)
                if ultima is None:  # primeira passada: só marca, para não disparar tudo de uma vez
                    cache.set(chave, agora, None)
                    continue
                if not entrada["schedule"].is_due(ultima).is_due:
                    continue
            cache.set(chave, agora, None)
            try:
                app.tasks[entrada["task"]].apply(
                    args=entrada.get("args", ()), kwargs=entrada.get("kwargs", {})
                )
            except Exception:  # noqa: BLE001 - uma tarefa não derruba as outras
                logger.exception("[Agenda] %s falhou", nome)
                self.stdout.write(f"{nome}: falhou")
            else:
                logger.info("[Agenda] %s ok", nome)
                self.stdout.write(f"{nome}: ok")
