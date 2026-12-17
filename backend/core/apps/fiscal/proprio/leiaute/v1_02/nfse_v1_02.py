from __future__ import annotations

from dataclasses import dataclass

from apps.fiscal.proprio.leiaute.v1_02.tipos_complexos_v1_02 import Tcnfse

__NAMESPACE__ = "http://www.sped.fazenda.gov.br/nfse"


@dataclass
class Nfse(Tcnfse):
    """Schema XML da Nota Fiscal de Serviços Eletrônica - NFS-e"""

    class Meta:
        name = "NFSe"
        namespace = "http://www.sped.fazenda.gov.br/nfse"
