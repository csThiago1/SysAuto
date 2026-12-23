import type { ServiceOrder, ServiceOrderPart } from "@paddock/types"

const NA_OFICINA = ["recebida", "bloqueada"]
const FECHADAS = ["ready", "delivered", "cancelled"]

export function pecasFaltando(parts: ServiceOrderPart[]): ServiceOrderPart[] {
  return parts.filter((p) => !NA_OFICINA.includes(p.status_peca))
}

/** Mesma trava do backend: OS pronta, entregue ou cancelada não muda peça. */
export function podeEditar(status: string): boolean {
  return !FECHADAS.includes(status)
}

/** Dias corridos entre a previsão e hoje (positivo = atrasada). Datas em YYYY-MM-DD. */
export function diasDeAtraso(previsao: string | null, hoje: string): number | null {
  if (!previsao) return null
  return Math.round((Date.parse(hoje) - Date.parse(previsao.slice(0, 10))) / 86_400_000)
}

export function textoPrazo(os: Pick<ServiceOrder, "status" | "estimated_delivery_date">, hoje: string): { texto: string; atrasada: boolean } {
  if (os.status === "delivered") return { texto: "entregue", atrasada: false }
  if (os.status === "cancelled") return { texto: "cancelada", atrasada: false }
  const dias = diasDeAtraso(os.estimated_delivery_date, hoje)
  if (dias === null) return { texto: "sem previsão", atrasada: false }
  if (dias > 0) return { texto: `${dias} ${dias === 1 ? "dia" : "dias"} de atraso`, atrasada: true }
  if (dias === 0) return { texto: "entrega hoje", atrasada: false }
  return { texto: `faltam ${-dias} ${dias === -1 ? "dia" : "dias"}`, atrasada: false }
}

/** Só entre a autorização e o reparo a peça é o que segura a OS; antes disso falta foto, orçamento ou aprovação. */
export function pecasMandam(status: string): boolean {
  return status === "authorized" || status === "waiting_parts"
}

export function manchete(status: string, statusLabel: string, faltando: number): string {
  if (!pecasMandam(status) || faltando === 0) return statusLabel
  return faltando === 1 ? "Falta 1 peça" : `Faltam ${faltando} peças`
}

interface SituacaoPeca {
  texto: string
  tom: string
  acao?: { label: string; href: string }
}

/** Situação da peça em palavras e, quando existe, a tela onde ela anda. */
export function situacaoPeca(part: ServiceOrderPart, orderId: string): SituacaoPeca {
  const espera = "text-warning-400"
  const cotacao = `/compras/cotacao/${orderId}`
  switch (part.status_peca) {
    case "recebida":
      return { texto: "Chegou", tom: "text-success-400" }
    case "bloqueada":
      return { texto: "Reservada no estoque", tom: "text-success-400" }
    case "aguardando_cotacao":
      return { texto: "Falta cotar", tom: espera, acao: { label: "Cotar", href: cotacao } }
    case "em_cotacao":
      return { texto: "Em cotação", tom: espera, acao: { label: "Ver cotação", href: cotacao } }
    case "aguardando_aprovacao":
      return { texto: "Esperando aprovação", tom: espera, acao: { label: "Ver compra", href: cotacao } }
    case "comprada":
      return { texto: "Comprada, falta chegar", tom: espera, acao: { label: "Receber", href: "/compras/ordens" } }
    case "aguardando_seguradora":
      return { texto: "Esperando a seguradora mandar", tom: espera }
    default:
      return { texto: "Lançada à mão, sem compra", tom: "text-muted-foreground" }
  }
}

/** "1.234,56", "1234,56" ou "1234.56" → "1234.56"; null se não for valor válido. */
export function lerValor(texto: string): string | null {
  const t = texto.trim()
  const n = t.includes(",") ? t.replace(/\./g, "").replace(",", ".") : t
  return /^\d{1,10}(\.\d{1,2})?$/.test(n) ? n : null
}

export function totaisPecas(parts: ServiceOrderPart[]): { venda: number; custo: number; margem: number | null } {
  let venda = 0
  let custo = 0
  let vendaComCusto = 0
  for (const p of parts) {
    venda += Number(p.total)
    if (p.custo_real !== null) {
      custo += Number(p.custo_real) * Number(p.quantity)
      vendaComCusto += Number(p.total)
    }
  }
  // Margem só das peças com custo conhecido: peça ainda não recebida não é lucro.
  return { venda, custo, margem: vendaComCusto > 0 ? ((vendaComCusto - custo) / vendaComCusto) * 100 : null }
}
