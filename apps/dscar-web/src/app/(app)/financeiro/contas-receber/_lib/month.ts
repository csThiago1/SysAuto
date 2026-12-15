import type { ReceivableDocumentListItem } from "@paddock/types"

/**
 * Visão do mês do A Receber (opção A, decisão do dono em 14/12/2026): o mês é o da
 * competência (faturamento) e "Recebido" é quanto do faturado no mês já entrou, em qualquer data.
 */

type Doc = Pick<
  ReceivableDocumentListItem,
  | "id"
  | "status"
  | "amount"
  | "amount_received"
  | "amount_remaining"
  | "due_date"
  | "competence_date"
  | "service_order_id"
  | "os_number"
  | "plate"
  | "vehicle"
  | "insurer_name"
>

export interface MonthTotals {
  billed: number
  received: number
  open: number
  overdue: number
}

export type OsState = "received" | "partial" | "open"

export interface OsGroup<T extends Doc> {
  key: string
  label: string
  state: OsState
  totals: MonthTotals
  docs: T[]
}

export interface DayGroup<T extends Doc> {
  day: string
  totals: MonthTotals
  groups: OsGroup<T>[]
}

/** "2026-12" → primeiro e último dia do mês. */
export function monthRange(month: string): { gte: string; lte: string } {
  const [y, m] = month.split("-").map(Number) as [number, number]
  const last = new Date(Date.UTC(y, m, 0)).getUTCDate()
  return { gte: `${month}-01`, lte: `${month}-${String(last).padStart(2, "0")}` }
}

/** Do mês seguinte ao atual até 23 meses atrás, mais recente primeiro. */
export function monthOptions(today: string): { value: string; label: string }[] {
  const [y, m] = today.split("-").map(Number) as [number, number]
  const fmt = new Intl.DateTimeFormat("pt-BR", { month: "long", year: "numeric", timeZone: "UTC" })
  return Array.from({ length: 25 }, (_, i) => {
    const d = new Date(Date.UTC(y, m - i, 1)) // i=0 → mês seguinte
    const value = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`
    return { value, label: fmt.format(d) }
  })
}

const cents = (v: string): number => Math.round(Number(v) * 100)

/** Somas em reais; título cancelado não entra. Vencido é pela data, como no backend. */
export function monthTotals(docs: Doc[], today: string): MonthTotals {
  let billed = 0
  let received = 0
  let open = 0
  let overdue = 0
  for (const d of docs) {
    if (d.status === "cancelled") continue
    billed += cents(d.amount)
    received += cents(d.amount_received)
    if (d.status !== "received") {
      open += cents(d.amount_remaining)
      if (d.due_date < today) overdue += cents(d.amount_remaining)
    }
  }
  return { billed: billed / 100, received: received / 100, open: open / 100, overdue: overdue / 100 }
}

function osState(totals: MonthTotals): OsState {
  if (totals.billed > 0 && totals.open === 0) return "received"
  return totals.received > 0 ? "partial" : "open"
}

/** Dia da competência (mais recente primeiro) → OS do dia; título sem OS fica sozinho. */
export function groupByDayAndOS<T extends Doc>(docs: T[], today: string): DayGroup<T>[] {
  const days = new Map<string, Map<string, T[]>>()
  for (const d of docs) {
    const day = d.competence_date ?? d.due_date
    const key = d.service_order_id ?? `doc:${d.id}`
    const byOs = days.get(day) ?? new Map<string, T[]>()
    byOs.set(key, [...(byOs.get(key) ?? []), d])
    days.set(day, byOs)
  }
  return [...days.entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([day, byOs]) => {
      const groups = [...byOs.entries()].map(([key, items]) => {
        const first = items[0] as T
        const totals = monthTotals(items, today)
        const label = [first.os_number ? `OS ${first.os_number}` : "", first.plate, first.vehicle, first.insurer_name]
          .filter(Boolean)
          .join(" · ")
        return { key, label, state: osState(totals), totals, docs: items }
      })
      return { day, totals: monthTotals(groups.flatMap((g) => g.docs), today), groups }
    })
}
