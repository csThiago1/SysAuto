import { describe, expect, it } from "vitest"
import { valorLegivel } from "./HistoryTab"

describe("valorLegivel", () => {
  it("formata data e data com hora ISO, e deixa o resto como veio", () => {
    expect(valorLegivel("2026-11-16")).toBe("16/11/2026")
    expect(valorLegivel("2026-11-16T09:05:00Z")).toBe("16/11/2026 09:05")
    expect(valorLegivel("Branca")).toBe("Branca")
    expect(valorLegivel(12)).toBe("12")
  })
})
