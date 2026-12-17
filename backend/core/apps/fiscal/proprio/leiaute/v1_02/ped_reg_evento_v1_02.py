from __future__ import annotations

from dataclasses import dataclass

from apps.fiscal.proprio.leiaute.v1_02.tipos_eventos_v1_02 import TcpedRegEvt

__NAMESPACE__ = "http://www.sped.fazenda.gov.br/nfse"


@dataclass
class PedRegEvento(TcpedRegEvt):
    """
    Schema XML do Pedido de Registro de Eventos.
    """

    class Meta:
        name = "pedRegEvento"
        namespace = "http://www.sped.fazenda.gov.br/nfse"
