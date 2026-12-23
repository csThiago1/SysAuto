"use client"

import Link from "next/link"
import { usePlacar } from "@/components/dock/Placar"
import { cn } from "@/lib/utils"

const ROTULO = "font-cond font-semibold uppercase tracking-[0.08em] text-muted-foreground"

function Lateral({ valor, rotulo, alerta }: { valor?: number; rotulo: string; alerta?: boolean }) {
  return (
    <div className="py-3 first:pt-0 last:pb-0 md:py-0">
      <p className={cn("font-cond text-[52px] font-bold leading-[0.85] tabular-nums md:text-[64px]", alerta && "text-primary")}>
        {valor ?? "–"}
      </p>
      <p className={cn(ROTULO, "mt-1.5 text-sm")}>{rotulo}</p>
    </div>
  )
}

/**
 * O pátio agora, como painel de box: o total gigante, atrasadas e saídas de hoje ao lado
 * e, para quem recebe `porStatus` (gerente+), por que os carros estão parados.
 */
export function PatioAgora({ porStatus }: { porStatus?: Record<string, number> }) {
  const { patio, atrasadas, hoje } = usePlacar()
  const parados = porStatus && [
    { n: porStatus.waiting_auth ?? 0, rotulo: "aguardando autorização" },
    { n: porStatus.waiting_parts ?? 0, rotulo: "aguardando peças" },
    { n: porStatus.ready ?? 0, rotulo: "prontos p/ entrega", ok: true },
  ]

  return (
    <section aria-label="Pátio agora" className="grid gap-6 md:grid-cols-[auto_1fr] md:items-end md:gap-10">
      <Link
        href="/os"
        aria-label={`${patio ?? 0} no pátio, ${atrasadas ?? 0} atrasadas, ${hoje ?? 0} para entregar hoje`}
        className="grid grid-cols-[1fr_132px] items-end gap-4 md:flex md:gap-10"
      >
        <div>
          <p className="font-cond text-[148px] font-bold leading-[0.76] tracking-[-0.02em] tabular-nums">
            {patio ?? "–"}
          </p>
          <p className={cn(ROTULO, "mt-3 text-[17px]")}>carros no pátio</p>
        </div>
        <div className="divide-y divide-border border-l border-border pl-4 md:flex md:gap-8 md:divide-y-0 md:pl-8">
          <Lateral valor={atrasadas} rotulo="atrasadas" alerta={(atrasadas ?? 0) > 0} />
          <Lateral valor={hoje} rotulo="saem hoje" />
        </div>
      </Link>

      {parados && (
        <div className="grid grid-cols-3 gap-px bg-border md:justify-self-end">
          {parados.map((x) => (
            <Link key={x.rotulo} href="/os/kanban" className="bg-card px-3 py-2.5 transition-colors hover:bg-muted md:w-[150px] md:px-4 md:py-3">
              <p className={cn("font-cond text-[30px] font-bold leading-none tabular-nums", x.ok && x.n > 0 && "text-success-400")}>
                {x.n}
              </p>
              <p className="mt-1 text-xs leading-tight text-muted-foreground">{x.rotulo}</p>
            </Link>
          ))}
        </div>
      )}
    </section>
  )
}
