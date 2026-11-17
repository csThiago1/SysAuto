"use client"

import type { Route } from "next"
import Link from "next/link"
import { createContext, useContext } from "react"
import { Button } from "@/components/ui/button"
import { FallbackResolver } from "./FallbackResolver"
import type { ResolverProps } from "./index"

type GoTo = (target: string) => void

const OSNavigationContext = createContext<GoTo | null>(null)

export function OSNavigationProvider({
  goTo,
  children,
}: {
  goTo: GoTo
  children: React.ReactNode
}) {
  return <OSNavigationContext.Provider value={goTo}>{children}</OSNavigationContext.Provider>
}

type Destination = { label: string } & ({ section: string } | { route: (osNumber: number) => string })

const checklist = (n: number) => `/os/${n}/checklist`
const vistoria = (n: number) => `/os/${n}/vistoria`
const apontamento = () => "/apontamento"
const compras = () => "/compras"

export const NAV_DESTINATIONS: Record<string, Destination> = {
  ENTRY_CHECKLIST: { label: "Fazer checklist de entrada", route: checklist },
  BELONGINGS_NOT_RETURNED: { label: "Devolver pertences", route: checklist },
  EXIT_CHECKLIST: { label: "Preencher checklist de saída", route: vistoria },
  CLIENT_SIGNATURE: { label: "Coletar assinatura de entrega", route: vistoria },
  BUDGET_ITEMS_PRIVATE: { label: "Adicionar peça ou serviço", section: "services" },
  PARTS_OR_LABOR_EXIST: { label: "Adicionar peça ou serviço", section: "services" },
  PARTS_EXIST: { label: "Adicionar peça", section: "parts" },
  PARTS_SOURCED: { label: "Pedir compra das peças", section: "parts" },
  SIGNATURE_APPROVAL: { label: "Coletar assinatura de aprovação", section: "closing" },
  INVOICE_ISSUED: { label: "Faturar OS", section: "closing" },
  RECEIVABLE_CREATED: { label: "Faturar OS", section: "closing" },
  VEHICLE_NEEDS_REVIEW: { label: "Escolher a versão do veículo", section: "dados" },
  VERSION_AUTHORIZED: { label: "Reimportar orçamento autorizado", section: "importar" },
  TIMESHEET_CLOSED: { label: "Registrar e encerrar apontamento", route: apontamento },
  ALL_TIMESHEETS_CLOSED: { label: "Registrar e encerrar apontamento", route: apontamento },
  PARTS_PURCHASED: { label: "Ver compras", route: compras },
  PARTS_INCOMPLETE: { label: "Ver compras", route: compras },
  PARTS_PENDING: { label: "Ver compras", route: compras },
  ALL_PARTS_RECEIVED: { label: "Ver compras", route: compras },
}

export function NavigateResolver(props: ResolverProps) {
  const { block, order } = props
  const goTo = useContext(OSNavigationContext)
  const dest = NAV_DESTINATIONS[block.code]

  // Nota já emitida e ainda bloqueado: lacuna do spec, sem tela própria.
  const invoiceGap =
    (block.code === "INVOICE_ISSUED" || block.code === "RECEIVABLE_CREATED") && order.invoice_issued
  if (!dest || invoiceGap) return <FallbackResolver {...props} />

  if ("route" in dest) {
    return (
      <Button asChild size="sm" className="mt-2">
        <Link href={dest.route(order.number) as Route}>{dest.label}</Link>
      </Button>
    )
  }
  if (goTo) {
    return (
      <Button size="sm" className="mt-2" onClick={() => goTo(dest.section)}>
        {dest.label}
      </Button>
    )
  }
  return (
    <Button asChild size="sm" className="mt-2">
      <Link href={`/os/${order.number}` as Route}>Abrir a OS</Link>
    </Button>
  )
}
