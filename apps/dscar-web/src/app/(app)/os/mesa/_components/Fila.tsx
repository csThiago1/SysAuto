"use client"

import { useEffect, useRef, useState } from "react"
import Link from "next/link"
import { ArrowLeft } from "lucide-react"
import type { ServiceOrder } from "@paddock/types"
import { SERVICE_ORDER_STATUS_CONFIG, todayISO } from "@paddock/utils"
import { Input } from "@/components/ui/input"
import { Skeleton } from "@/components/ui/skeleton"
import { cn } from "@/lib/utils"
import { diasDeAtraso, textoPrazo } from "./mesa-dados"

interface FilaProps {
  ordens: ServiceOrder[]
  total: number
  carregando: boolean
  erro: boolean
  atual: number | null
  onEscolher: (numero: number) => void
  className?: string
}

export function Fila({ ordens, total, carregando, erro, atual, onEscolher, className }: FilaProps): React.ReactElement {
  const [busca, setBusca] = useState("")
  const [soAtrasadas, setSoAtrasadas] = useState(false)
  const ativo = useRef<HTMLButtonElement>(null)
  const hoje = todayISO()

  const temAtual = ordens.some((o) => o.number === atual)
  useEffect(() => {
    if (temAtual) ativo.current?.scrollIntoView({ block: "nearest" })
  }, [atual, temAtual])

  const atrasadas = ordens.filter((o) => (diasDeAtraso(o.estimated_delivery_date, hoje) ?? 0) > 0)
  const termo = busca.trim().toLowerCase()
  const visiveis = (soAtrasadas ? atrasadas : ordens).filter(
    (o) => !termo || [o.number, o.plate, o.model, o.customer_name].join(" ").toLowerCase().includes(termo),
  )

  return (
    <aside className={cn("flex min-h-0 flex-col border-border bg-muted/40 md:border-r", className)} aria-label="Fila de OS">
      <div className="space-y-3 border-b border-border p-3 md:p-4">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Ordens de serviço</h2>
          <Link href="/os" className="flex min-h-11 items-center gap-1 text-sm text-muted-foreground hover:text-foreground md:min-h-0">
            <ArrowLeft className="h-4 w-4" aria-hidden />
            Sair
          </Link>
        </div>
        <Input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Placa, cliente ou número" aria-label="Buscar na fila" />
        <div className="flex gap-4 text-sm">
          {[
            { label: `Todas ${total}`, on: !soAtrasadas, set: false },
            { label: `Atrasadas ${atrasadas.length}`, on: soAtrasadas, set: true },
          ].map((f) => (
            <button
              key={String(f.set)}
              type="button"
              aria-pressed={f.on}
              onClick={() => setSoAtrasadas(f.set)}
              className={cn("min-h-11 md:min-h-0", f.on ? "font-semibold text-foreground" : "text-muted-foreground hover:text-foreground")}
            >
              {f.label}
            </button>
          ))}
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {carregando && <div className="space-y-2 p-3">{[0, 1, 2, 3, 4].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>}
        {erro && <p className="p-4 text-sm text-error-400">Não foi possível carregar a fila. Recarregue a página.</p>}
        {!carregando && !erro && visiveis.length === 0 && <p className="p-4 text-sm text-muted-foreground">Nenhuma OS encontrada.</p>}
        <ul>
          {visiveis.map((o) => {
            const prazo = textoPrazo(o, hoje)
            const on = o.number === atual
            return (
              <li key={o.id} className="border-b border-border">
                <button
                  ref={on ? ativo : undefined}
                  type="button"
                  aria-current={on ? "true" : undefined}
                  onClick={() => onEscolher(o.number)}
                  className={cn(
                    "grid w-full grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-0.5 px-3 py-2.5 text-left text-sm focus-visible:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring md:px-4",
                    on ? "md:bg-card md:ring-2 md:ring-inset md:ring-foreground" : "hover:bg-muted",
                  )}
                >
                  <span className="truncate font-semibold">{o.model || "Sem modelo"}</span>
                  <span className="text-right tabular-nums text-muted-foreground">{o.plate || `OS ${o.number}`}</span>
                  <span className="truncate text-muted-foreground">{SERVICE_ORDER_STATUS_CONFIG[o.status]?.label ?? o.status}</span>
                  <span className={cn("text-right", prazo.atrasada ? "font-semibold text-error-400" : "text-muted-foreground")}>{prazo.texto}</span>
                </button>
              </li>
            )
          })}
        </ul>
        {/* shortcut: a fila mostra até 200 OS (teto do backend); paginar quando houver mais abertas */}
        {total > ordens.length && ordens.length > 0 && (
          <p className="p-4 text-sm text-muted-foreground">Mostrando {ordens.length} de {total}.</p>
        )}
      </div>
    </aside>
  )
}
