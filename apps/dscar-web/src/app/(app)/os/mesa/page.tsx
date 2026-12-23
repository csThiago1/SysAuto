import { Suspense } from "react"
import { Mesa } from "./_components/Mesa"

export const metadata = { title: "Mesa de OS (teste) — DS Car" }

/** Teste da nova tela de OS: só Resumo e Peças. A tela atual segue em /os/[numero]. */
export default function MesaPage(): React.ReactElement {
  return (
    <Suspense fallback={null}>
      <Mesa />
    </Suspense>
  )
}
