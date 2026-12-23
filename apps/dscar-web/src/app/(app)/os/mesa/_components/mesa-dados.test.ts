import { describe, expect, it } from "vitest"
import type { ServiceOrderPart } from "@paddock/types"
import { diasDeAtraso, lerValor, manchete, pecasFaltando, situacaoPeca, textoPrazo, totaisPecas } from "./mesa-dados"

const peca = (p: Partial<ServiceOrderPart>): ServiceOrderPart =>
  ({ status_peca: "manual", quantity: "1", total: 100, custo_real: null, ...p }) as ServiceOrderPart

describe("mesa", () => {
  it("conta o atraso em dias corridos", () => {
    expect(diasDeAtraso("2026-06-12", "2026-12-23")).toBe(194)
    expect(textoPrazo({ status: "repair", estimated_delivery_date: "2026-12-22" }, "2026-12-23")).toEqual({ texto: "1 dia de atraso", atrasada: true })
    expect(textoPrazo({ status: "repair", estimated_delivery_date: "2026-12-23" }, "2026-12-23").texto).toBe("entrega hoje")
    expect(textoPrazo({ status: "delivered", estimated_delivery_date: "2026-01-01" }, "2026-12-23").atrasada).toBe(false)
    expect(textoPrazo({ status: "repair", estimated_delivery_date: null }, "2026-12-23").texto).toBe("sem previsão")
  })

  it("só recebida e reservada contam como na oficina", () => {
    const faltam = pecasFaltando([peca({ status_peca: "recebida" }), peca({ status_peca: "bloqueada" }), peca({ status_peca: "comprada" })])
    expect(faltam).toHaveLength(1)
    expect(manchete("waiting_parts", "Aguardando Peças", 1)).toBe("Falta 1 peça")
    expect(manchete("initial_survey", "Vistoria Inicial", 1)).toBe("Vistoria Inicial")
    expect(manchete("delivered", "Entregue", 1)).toBe("Entregue")
  })

  it("peça da seguradora não oferece ação que o sistema não tem", () => {
    expect(situacaoPeca(peca({ status_peca: "aguardando_seguradora" }), "x").acao).toBeUndefined()
    expect(situacaoPeca(peca({ status_peca: "aguardando_cotacao" }), "x").acao?.href).toBe("/compras/cotacao/x")
  })

  it("lê valor em português e recusa o resto", () => {
    expect(lerValor("1.234,56")).toBe("1234.56")
    expect(lerValor("1234.56")).toBe("1234.56")
    expect(lerValor("1.140")).toBeNull()
    expect(lerValor("-5")).toBeNull()
    expect(lerValor("")).toBeNull()
  })

  it("margem ignora peça sem custo", () => {
    expect(totaisPecas([peca({ total: 200, custo_real: "150" }), peca({ total: 500 })])).toEqual({ venda: 700, custo: 150, margem: 25 })
    expect(totaisPecas([peca({})]).margem).toBeNull()
  })
})
