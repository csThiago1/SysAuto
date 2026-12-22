"""Settings de produção na Oracle Free Tier — herda tudo do railway.py.

Só amplia ALLOWED_HOSTS: o host de borda é o sslip.io (até o DNS real)
e o IP público da VM.
"""
from decouple import config

from .railway import *  # noqa: F401,F403
from .railway import ALLOWED_HOSTS as _RAILWAY_HOSTS

ALLOWED_HOSTS = [
    *_RAILWAY_HOSTS,
    ".sslip.io",
    "147.15.19.48",
]

# Produção: as notas recebidas são as reais (Distribuição DF-e, ADN e manifestação)
FISCAL_AMBIENTE_PADRAO = config("FISCAL_AMBIENTE_PADRAO", default="producao")
assert FISCAL_AMBIENTE_PADRAO in ("homologacao", "producao"), FISCAL_AMBIENTE_PADRAO
