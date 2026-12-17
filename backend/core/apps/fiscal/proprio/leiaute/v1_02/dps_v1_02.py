from __future__ import annotations

from dataclasses import dataclass

from apps.fiscal.proprio.leiaute.v1_02.tipos_complexos_v1_02 import Tcdps

__NAMESPACE__ = "http://www.sped.fazenda.gov.br/nfse"


@dataclass
class Dps(Tcdps):
    """Schema XML da Declaração de Prestação de Serviços - DPS"""

    class Meta:
        name = "DPS"
        namespace = "http://www.sped.fazenda.gov.br/nfse"
