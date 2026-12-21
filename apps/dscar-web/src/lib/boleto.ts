/**
 * Leitura do código de boleto colado ou digitado (regras do findscar, aprovadas pelo financeiro).
 *
 * Aceita a linha digitável (47 dígitos) ou o código de barras (44). Boleto bancário traz valor
 * e vencimento; conta de consumo/tributo (começa com 8) só é guardada, sem leitura.
 */

export interface BoletoLido {
  /** o que vai para o campo do título: linha digitável de 47, ou os dígitos da arrecadação */
  codigo: string
  valor: number | null
  /** ISO yyyy-mm-dd */
  vencimento: string | null
  arrecadacao: boolean
}

function mod10(campo: string): number {
  let soma = 0
  let peso = 2
  for (let i = campo.length - 1; i >= 0; i--) {
    const p = Number(campo[i]) * peso
    soma += p > 9 ? p - 9 : p
    peso = peso === 2 ? 1 : 2
  }
  return (10 - (soma % 10)) % 10
}

function dvBarras(barras: string): number {
  const semDv = barras.slice(0, 4) + barras.slice(5)
  let soma = 0
  let peso = 2
  for (let i = semDv.length - 1; i >= 0; i--) {
    soma += Number(semDv[i]) * peso
    peso = peso === 9 ? 2 : peso + 1
  }
  const dv = 11 - (soma % 11)
  return dv === 0 || dv === 10 || dv === 11 ? 1 : dv
}

const valido = (barras: string): boolean => dvBarras(barras) === Number(barras[4])

export function linhaParaBarras(linha: string): string {
  return (
    linha.slice(0, 4) + linha[32] + linha.slice(33, 47) + linha.slice(4, 9) + linha.slice(10, 20) + linha.slice(21, 31)
  )
}

export function barrasParaLinha(barras: string): string {
  const c1 = barras.slice(0, 4) + barras.slice(19, 24)
  const c2 = barras.slice(24, 34)
  const c3 = barras.slice(34, 44)
  return `${c1}${mod10(c1)}${c2}${mod10(c2)}${c3}${mod10(c3)}${barras[4]}${barras.slice(5, 19)}`
}

/** Vencimento pelo fator (base 22/02/2025 = 1000, regra FEBRABAN desde a virada do fator). */
function vencimentoDoFator(fator: number): string | null {
  if (fator < 1000) return null
  const d = new Date(Date.UTC(2025, 1, 22) + (fator - 1000) * 86_400_000)
  return d.toISOString().slice(0, 10)
}

/** null = não é um código de boleto válido (tamanho errado ou dígito verificador não bate). */
export function lerBoleto(texto: string): BoletoLido | null {
  const digitos = texto.replace(/\D/g, "")
  if (digitos.startsWith("8") && (digitos.length === 44 || digitos.length === 48)) {
    return { codigo: digitos, valor: null, vencimento: null, arrecadacao: true }
  }
  let barras: string
  if (digitos.length === 47) barras = linhaParaBarras(digitos)
  else if (digitos.length === 44) barras = digitos
  else return null
  if (!valido(barras)) {
    // leitor que pegou o código de trás para frente
    const invertido = [...barras].reverse().join("")
    if (!valido(invertido)) return null
    barras = invertido
  }
  const centavos = Number(barras.slice(9, 19))
  return {
    codigo: barrasParaLinha(barras),
    valor: centavos > 0 ? centavos / 100 : null,
    vencimento: vencimentoDoFator(Number(barras.slice(5, 9))),
    arrecadacao: false,
  }
}
