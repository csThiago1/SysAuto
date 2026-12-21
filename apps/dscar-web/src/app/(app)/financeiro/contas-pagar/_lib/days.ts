import type { PayableDocumentListItem } from "@paddock/types"

type Doc = Pick<PayableDocumentListItem, "id" | "status" | "amount" | "amount_paid" | "amount_remaining" | "due_date">

export interface PayableTotals {
  total: number
  paid: number
  open: number
}

export interface PayableDay<T extends Doc> {
  day: string
  totals: PayableTotals
  docs: T[]
}

const cents = (v: string): number => Math.round(Number(v) * 100)

/** Total, pago e em aberto, em reais; cancelados não entram (somado em centavos). */
export function payableTotals(docs: Doc[]): PayableTotals {
  let total = 0
  let paid = 0
  let open = 0
  for (const d of docs) {
    if (d.status === "cancelled") continue
    total += cents(d.amount)
    paid += cents(d.amount_paid)
    open += cents(d.amount_remaining)
  }
  return { total: total / 100, paid: paid / 100, open: open / 100 }
}

/** Agrupa por vencimento, em ordem crescente de dia, mantendo a ordem da lista dentro do dia. */
export function groupPayablesByDay<T extends Doc>(docs: T[]): PayableDay<T>[] {
  const byDay = new Map<string, T[]>()
  for (const d of docs) {
    const list = byDay.get(d.due_date)
    if (list) list.push(d)
    else byDay.set(d.due_date, [d])
  }
  return [...byDay.keys()]
    .sort()
    .map((day) => {
      const list = byDay.get(day) ?? []
      return { day, totals: payableTotals(list), docs: list }
    })
}
