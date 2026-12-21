import { describe, expect, it } from "vitest"
import { barrasParaLinha, lerBoleto, linhaParaBarras } from "./boleto"

// banco 237, moeda 9, fator 1667, R$ 1.234,56, campo livre qualquer; DV calculado pelo módulo 11
function montar(fator: string, valor: string, livre = "3381286008267713966000063"): string {
  const semDv = `2379${fator}${valor}${livre}`
  let soma = 0
  let peso = 2
  for (let i = semDv.length - 1; i >= 0; i--) {
    soma += Number(semDv[i]) * peso
    peso = peso === 9 ? 2 : peso + 1
  }
  const r = 11 - (soma % 11)
  const dv = r === 0 || r === 10 || r === 11 ? 1 : r
  return `2379${dv}${fator}${valor}${livre}`
}

describe("lerBoleto", () => {
  const barras = montar("1667", "0000123456")

  it("lê valor e vencimento do código de barras", () => {
    const b = lerBoleto(barras)
    expect(b).toEqual({
      codigo: barrasParaLinha(barras),
      valor: 1234.56,
      vencimento: "2026-12-21",
      arrecadacao: false,
    })
    expect(b?.codigo).toHaveLength(47)
  })

  it("aceita a linha digitável com pontos e espaços", () => {
    const linha = barrasParaLinha(barras)
    expect(linhaParaBarras(linha)).toBe(barras)
    const formatada = `${linha.slice(0, 5)}.${linha.slice(5, 10)} ${linha.slice(10)}`
    expect(lerBoleto(formatada)?.valor).toBe(1234.56)
  })

  it("fator 1000 é 22/02/2025", () => {
    expect(lerBoleto(montar("1000", "0000000100"))?.vencimento).toBe("2025-02-22")
  })

  it("recusa dígito verificador errado e tamanho errado", () => {
    const errado = barras.slice(0, 20) + ((Number(barras[20]) + 1) % 10) + barras.slice(21)
    expect(lerBoleto(errado)).toBeNull()
    expect(lerBoleto("123")).toBeNull()
  })

  it("lê o código invertido", () => {
    expect(lerBoleto([...barras].reverse().join(""))?.valor).toBe(1234.56)
  })

  it("arrecadação é guardada sem leitura", () => {
    const conta = "8".padEnd(48, "1")
    expect(lerBoleto(conta)).toEqual({ codigo: conta, valor: null, vencimento: null, arrecadacao: true })
  })
})
