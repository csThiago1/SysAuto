import { describe, expect, it } from "vitest"
import { groupPayablesByDay, payableTotals } from "./days"

const doc = (id: string, due_date: string, amount: string, paid: string, status = "open") => ({
  id,
  due_date,
  amount,
  amount_paid: paid,
  amount_remaining: (Number(amount) - Number(paid)).toFixed(2),
  status: status as "open",
})

describe("groupPayablesByDay", () => {
  it("agrupa por vencimento em ordem e soma o dia", () => {
    const days = groupPayablesByDay([
      doc("a", "2026-12-10", "100.10", "0"),
      doc("b", "2026-12-05", "50.00", "50.00", "paid"),
      doc("c", "2026-12-10", "0.20", "0"),
    ])
    expect(days.map((d) => d.day)).toEqual(["2026-12-05", "2026-12-10"])
    expect(days[1]?.docs.map((d) => d.id)).toEqual(["a", "c"])
    expect(days[1]?.totals).toEqual({ total: 100.3, paid: 0, open: 100.3 })
    expect(days[0]?.totals).toEqual({ total: 50, paid: 50, open: 0 })
  })

  it("cancelado aparece na lista mas não soma", () => {
    expect(payableTotals([doc("a", "2026-12-01", "10", "0", "cancelled")])).toEqual({
      total: 0,
      paid: 0,
      open: 0,
    })
  })
})
