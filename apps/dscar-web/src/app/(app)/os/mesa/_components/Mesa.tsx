"use client"

import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import { ArrowLeft } from "lucide-react"
import { todayISO } from "@paddock/utils"
import { useServiceOrders } from "@/hooks/useServiceOrders"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { PlacaMercosul } from "@/components/vehicle/PlacaMercosul"
import { cn } from "@/lib/utils"
import { DocumentsDropdown } from "../../[numero]/_components/DocumentsDropdown"
import { useOSParts } from "../../[numero]/_hooks/useOSItems"
import { useServiceOrder } from "../../[numero]/_hooks/useServiceOrder"
import { Fila } from "./Fila"
import { MesaPecas } from "./MesaPecas"
import { MesaResumo } from "./MesaResumo"
import { textoPrazo } from "./mesa-dados"

const ABAS = [
  { id: "resumo", label: "Resumo" },
  { id: "pecas", label: "Peças" },
] as const
type Aba = (typeof ABAS)[number]["id"]

/** OS e aba vivem na URL (?os=412&aba=pecas): trocar de carro não recarrega a tela nem perde a aba. */
export function Mesa(): React.ReactElement {
  const router = useRouter()
  const params = useSearchParams()
  const escolhida = /^\d+$/.test(params.get("os") ?? "") ? Number(params.get("os")) : null
  const aba: Aba = params.get("aba") === "pecas" ? "pecas" : "resumo"

  const fila = useServiceOrders({ exclude_closed: "true", ordering: "estimated_delivery_date" }, 1, 200)
  const ordens = fila.data?.results ?? []
  // No computador abre a primeira da fila; no celular sem escolha a tela é a própria fila.
  const numero = escolhida ?? ordens[0]?.number ?? null
  const naFila = ordens.find((o) => o.number === numero)
  // UUID quando está na fila: é a chave que o painel de etapa atualiza.
  const chave = fila.isLoading || numero === null ? "" : (naFila?.id ?? String(numero))
  const { data: order, isError } = useServiceOrder(chave)
  const parts = useOSParts(order?.id)

  function ir(os: number | null, proxima: Aba): void {
    const q = new URLSearchParams()
    if (os !== null) q.set("os", String(os))
    if (proxima !== "resumo") q.set("aba", proxima)
    window.history.pushState(null, "", `/os/mesa${q.size ? `?${q}` : ""}`)
    // No celular a fila e a OS dividem a mesma rolagem: carro novo começa do topo.
    const main = document.getElementById("main-content")
    if (main && os !== escolhida) main.scrollTop = 0
  }

  function navegar(alvo: string): void {
    if (alvo === "parts") ir(numero, "pecas")
    else router.push(`/os/${numero}`) // as outras telas ainda são as atuais
  }

  const prazo = order ? textoPrazo(order, todayISO()) : null

  return (
    <div className="md:-mx-8 md:-my-8 md:grid md:h-[calc(100dvh-env(safe-area-inset-top))] md:grid-cols-[290px_minmax(0,1fr)]">
      <Fila
        ordens={ordens}
        total={fila.data?.count ?? 0}
        carregando={fila.isLoading}
        erro={fila.isError}
        atual={numero}
        onEscolher={(n) => ir(n, aba)}
        className={cn(escolhida !== null && "max-md:hidden")}
      />

      <section className={cn("min-w-0 bg-card md:overflow-y-auto", escolhida === null && "max-md:hidden")} aria-label="OS aberta">
        {isError ? (
          <p className="p-6 text-error-400">Não foi possível abrir a OS {numero}. Escolha outra na fila.</p>
        ) : !order || !prazo ? (
          numero === null && !fila.isLoading ? (
            <p className="p-6 text-muted-foreground">Nenhuma OS aberta.</p>
          ) : (
            <div className="space-y-4 p-6"><Skeleton className="h-10 w-64" /><Skeleton className="h-64 w-full" /></div>
          )
        ) : (
          <>
            <header className="space-y-4 border-b border-border px-3 pt-3 md:px-7 md:pt-6">
              <button type="button" onClick={() => ir(null, aba)} className="flex min-h-11 items-center gap-1 text-sm text-muted-foreground md:hidden">
                <ArrowLeft className="h-4 w-4" aria-hidden />
                Fila de OS
              </button>
              <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
                <div className="min-w-0">
                  <h1 className="text-2xl font-semibold leading-tight">{[order.make, order.model].filter(Boolean).join(" ") || "Veículo sem modelo"}</h1>
                  <p className="text-sm text-muted-foreground">
                    OS {order.number}, {order.customer_name || "sem cliente"},{" "}
                    <span className={cn(prazo.atrasada && "font-semibold text-error-400")}>{prazo.texto}</span>
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {order.plate && <PlacaMercosul plate={order.plate} />}
                  <DocumentsDropdown order={order} />
                  <Button asChild variant="outline"><Link href={`/os/${order.number}/checklist`}>Checklist</Link></Button>
                </div>
              </div>
              <nav className="flex gap-6" aria-label="Telas da OS">
                {ABAS.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    aria-current={aba === a.id ? "page" : undefined}
                    onClick={() => ir(order.number, a.id)}
                    className={cn("-mb-px min-h-11 border-b-2", aba === a.id ? "border-foreground font-semibold" : "border-transparent text-muted-foreground hover:text-foreground")}
                  >
                    {a.label}
                  </button>
                ))}
                <Link href={`/os/${order.number}`} className="ml-auto flex min-h-11 items-center text-sm text-muted-foreground hover:text-foreground">
                  Abrir tela atual
                </Link>
              </nav>
            </header>

            <div className="px-3 py-5 md:px-7 md:py-6">
              {parts.isError ? (
                <p className="text-error-400">Não foi possível carregar as peças. Recarregue a página.</p>
              ) : !parts.data ? (
                <Skeleton className="h-64 w-full" />
              ) : aba === "pecas" ? (
                <MesaPecas key={order.id} order={order} parts={parts.data} />
              ) : (
                <MesaResumo key={order.id} order={order} parts={parts.data} onNavigate={navegar} />
              )}
            </div>
          </>
        )}
      </section>
    </div>
  )
}
