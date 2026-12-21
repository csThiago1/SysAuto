import { describe, expect, it } from "vitest"
import { addMonths, seriesPreview } from "./series"

describe("series", () => {
  it("mantém o dia e prende no fim do mês", () => {
    expect(addMonths("2026-01-31", 1)).toBe("2026-02-28")
    expect(addMonths("2026-11-15", 2)).toBe("2027-01-15")
  })

  it("total divide com os centavos na última", () => {
    expect(seriesPreview(100, 3, "2026-12-10", "total").map((p) => p.valor)).toEqual([33.33, 33.33, 33.34])
  })

  it("por parcela e assinatura repetem o valor", () => {
    const p = seriesPreview(50, 2, "2026-12-10", "subscription")
    expect(p).toEqual([
      { n: 1, valor: 50, vencimento: "2026-12-10" },
      { n: 2, valor: 50, vencimento: "2027-01-10" },
    ])
  })
})
