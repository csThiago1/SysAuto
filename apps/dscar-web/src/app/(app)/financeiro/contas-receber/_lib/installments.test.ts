import { describe, expect, it } from "vitest"

import { computeInstallments } from "./installments"

describe("prévia do parcelamento", () => {
  it("arredonda como o backend e põe a diferença na última", () => {
    const parcelas = computeInstallments(200, 3, "2026-01-10", 30)
    expect(parcelas.map((p) => p.valor)).toEqual(["66.67", "66.67", "66.66"])
    expect(parcelas.map((p) => p.vencimento)).toEqual(["2026-01-10", "2026-02-09", "2026-03-11"])
  })

  it("sem parcelar não mostra prévia", () => {
    expect(computeInstallments(200, 1, "2026-01-10", 30)).toEqual([])
  })
})
