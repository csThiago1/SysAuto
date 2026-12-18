import { describe, expect, it } from "vitest"

import { diasParaPrazo } from "./fiscal-prazo"

const hoje = new Date(2026, 11, 18, 15, 30)

describe("diasParaPrazo", () => {
  it("prazo hoje vale 0", () => expect(diasParaPrazo("2026-12-18", hoje)).toBe(0))
  it("prazo ontem vale -1", () => expect(diasParaPrazo("2026-12-17", hoje)).toBe(-1))
  it("prazo daqui a 10 dias, atravessando o mês", () =>
    expect(diasParaPrazo("2026-12-28", hoje)).toBe(10))
  it("sem prazo devolve null", () => expect(diasParaPrazo(null, hoje)).toBeNull())
})
