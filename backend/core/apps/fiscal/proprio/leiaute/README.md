# Bindings do leiaute da NFS-e nacional

Código gerado (não editar à mão) com xsdata 25.7 a partir dos XSD oficiais em
`../esquemas/v1_02` (gov.br, esquemas-xsd-v1.02-20261208). Para regerar, em `backend/core`
com `pip install "xsdata[cli]==25.7"` só no container (não vai para os requirements), apague
`v1_02/` e rode na ordem abaixo (com outra ordem o xsdata acusa dependência circular):

    for f in NFSe_v1.02.xsd DPS_v1.02.xsd pedRegEvento_v1.02.xsd; do xsdata generate apps/fiscal/proprio/esquemas/v1_02/$f -c apps/fiscal/proprio/leiaute/xsdata.xml; done
