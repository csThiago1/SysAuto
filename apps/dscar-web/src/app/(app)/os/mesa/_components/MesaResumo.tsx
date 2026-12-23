"use client"

import Link from "next/link"
import type { Route } from "next"
import type { ServiceOrder, ServiceOrderPart } from "@paddock/types"
import { SERVICE_ORDER_STATUS_CONFIG, formatCurrency, formatDate } from "@paddock/utils"
import { NextActionCard } from "../../[numero]/_v2/NextActionCard"
import { useServiceOrderUpdate } from "../../[numero]/_hooks/useServiceOrder"
import { Button } from "@/components/ui/button"
import { CampoDireto } from "./CampoDireto"
import { manchete, pecasFaltando, pecasMandam, podeEditar, situacaoPeca } from "./mesa-dados"

interface MesaResumoProps {
  order: ServiceOrder
  parts: ServiceOrderPart[]
  onNavigate: (target: string) => void
}

export function MesaResumo({ order, parts, onNavigate }: MesaResumoProps): React.ReactElement {
  const update = useServiceOrderUpdate(order.id)
  const faltando = podeEditar(order.status) ? pecasFaltando(parts) : []

  const dados: [string, React.ReactNode][] = [
    ["Consultor", order.consultant_name || "Sem consultor"],
    ["Entrada", formatDate(order.entry_date)],
    [
      "Dias de reparo",
      <CampoDireto
        key={order.id}
        label="Dias de reparo"
        value={order.repair_days ? String(order.repair_days) : ""}
        inputMode="numeric"
        placeholder="Preencher"
        disabled={!podeEditar(order.status)}
        parse={(t) => (/^[1-9]\d{0,2}$/.test(t.trim()) ? t.trim() : null)}
        onSave={(v) => update.mutateAsync({ repair_days: Number(v) })}
        className="-ml-2 border-border md:w-24"
      />,
    ],
    ["Previsão", formatDate(order.estimated_delivery_date)],
    ["Seguradora", order.insurer_detail?.name ?? "Particular"],
    ["Total da OS", <strong key="t" className="tabular-nums">{formatCurrency(order.total)}</strong>],
  ]

  return (
    <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_300px]">
      <div className="min-w-0">
        <h2 className="text-[26px] font-semibold leading-tight md:text-[32px]">
          {manchete(order.status, SERVICE_ORDER_STATUS_CONFIG[order.status]?.label ?? order.status, faltando.length)}
        </h2>

        <div className="mt-4 flex flex-col gap-4">
        {faltando.length > 0 && (
          <div className={pecasMandam(order.status) ? undefined : "order-last"}>
          {!pecasMandam(order.status) && <h3 className="mb-2 font-semibold">Peças que faltam</h3>}
          <ul className="border-t border-border">
            {faltando.map((p) => {
              const s = situacaoPeca(p, order.id)
              return (
                <li key={p.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border py-3">
                  <div className="min-w-0 flex-1 basis-52">
                    <p className="font-medium">{p.description}</p>
                    <p className={`text-sm ${s.tom}`}>{s.texto}</p>
                  </div>
                  {s.acao && (
                    <Button asChild variant="outline" className="h-14 w-full text-base md:h-9 md:w-auto md:text-sm">
                      <Link href={s.acao.href as Route}>{s.acao.label}</Link>
                    </Button>
                  )}
                </li>
              )
            })}
          </ul>
          </div>
        )}
        <NextActionCard key={order.id} order={order} onNavigate={onNavigate} />
        </div>
      </div>

      <dl className="self-start border-t border-border">
        {dados.map(([rotulo, valor]) => (
          <div key={rotulo} className="grid min-h-11 grid-cols-[130px_minmax(0,1fr)] items-center gap-3 border-b border-border py-1 text-sm">
            <dt className="text-muted-foreground">{rotulo}</dt>
            <dd className="min-w-0">{valor}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
