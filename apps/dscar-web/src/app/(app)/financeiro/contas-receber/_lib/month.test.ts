import { describe, expect, it } from "vitest"

import { groupByDayAndOS, monthOptions, monthRange, monthTotals } from "./month"

type Status = "open" | "partial" | "received" | "overdue" | "cancelled"

const doc = (
  id: string,
  amount: string,
  received: string,
  status: Status,
  extra: Partial<{ competence_date: string; due_date: string; service_order_id: string | null; os_number: number; plate: string }> = {},
) => ({
  id,
  status,
  amount,
  amount_received: received,
  amount_remaining: (Number(amount) - Number(received)).toFixed(2),
  due_date: "2026-12-20",
  competence_date: "2026-12-10",
  service_order_id: null as string | null,
  ...extra,
})

describe("visão do mês do A Receber", () => {
  it("intervalo do mês, inclusive fevereiro", () => {
    expect(monthRange("2026-12")).toEqual({ gte: "2026-12-01", lte: "2026-12-31" })
    expect(monthRange("2028-02")).toEqual({ gte: "2028-02-01", lte: "2028-02-29" })
  })

  it("opções vão do mês seguinte para trás", () => {
    const opts = monthOptions("2026-12-14")
    expect(opts[0]?.value).toBe("2027-01")
    expect(opts[1]?.value).toBe("2026-12")
    expect(opts).toHaveLength(25)
  })

  it("totais: recebido em qualquer data, vencido pela data, cancelado fora", () => {
    const t = monthTotals(
      [
        doc("a", "1000.00", "400.00", "partial", { due_date: "2026-12-01" }),
        doc("b", "500.00", "500.00", "received"),
        doc("c", "300.00", "0.00", "open"),
        doc("d", "999.00", "0.00", "cancelled"),
      ],
      "2026-12-14",
    )
    expect(t).toEqual({ billed: 1800, received: 900, open: 900, overdue: 600 })
  })

  it("agrupa por dia (recente primeiro) e por OS, com estado do carro", () => {
    const days = groupByDayAndOS(
      [
        doc("a", "500.00", "500.00", "received", { service_order_id: "os1", os_number: 1, plate: "AAA1A11" }),
        doc("b", "1500.00", "0.00", "open", { service_order_id: "os1", os_number: 1, plate: "AAA1A11" }),
        doc("c", "200.00", "0.00", "open", { competence_date: "2026-12-11" }),
      ],
      "2026-12-14",
    )
    expect(days.map((d) => d.day)).toEqual(["2026-12-11", "2026-12-10"])
    const os = days[1]?.groups[0]
    expect(os?.label).toBe("OS 1 · AAA1A11")
    expect(os?.state).toBe("partial")
    expect(os?.docs).toHaveLength(2)
    expect(days[0]?.groups[0]?.state).toBe("open")
  })
})
