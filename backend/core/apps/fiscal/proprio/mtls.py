"""Sessão HTTPS com TLS mútuo a partir do certificado A1 (PEM temporários 0600)."""
import os
import tempfile

import requests
from cryptography.hazmat.primitives import serialization

from apps.fiscal.proprio.certificado import CertificadoCarregado


class SessaoMtls:
    """Context manager que expõe ``session`` com ``cert=(pem_cert, pem_key)``.

    Os PEM temporários (0600) são apagados em ``close()`` (idempotente); nada é logado.
    """

    def __init__(self, cert: CertificadoCarregado) -> None:
        self._pem_paths: list[str] = []
        self.session: requests.Session | None = None
        cert_pem = cert.certificate.public_bytes(serialization.Encoding.PEM)
        key_pem = cert.private_key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
        try:
            for conteudo in (cert_pem, key_pem):
                with tempfile.NamedTemporaryFile(delete=False, suffix=".pem") as tmp:
                    self._pem_paths.append(tmp.name)
                    os.chmod(tmp.name, 0o600)
                    tmp.write(conteudo)
        except Exception:
            self.close()
            raise
        self.session = requests.Session()
        self.session.cert = (self._pem_paths[0], self._pem_paths[1])
        from apps.fiscal.proprio.sefaz_am import cadeia_ca  # tardio: sefaz_am usa o mtls

        self.session.verify = cadeia_ca()  # certifi + ICP-Brasil + ponte Root YR (AN)

    def close(self) -> None:
        """Fecha a sessão e apaga os PEM temporários (idempotente)."""
        sessao, self.session = self.session, None
        if sessao is not None:
            sessao.close()
        while self._pem_paths:
            try:
                os.remove(self._pem_paths.pop())
            except FileNotFoundError:
                pass

    def __enter__(self) -> "SessaoMtls":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
