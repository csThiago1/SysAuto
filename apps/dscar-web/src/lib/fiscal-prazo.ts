/** Dias do dia de `hoje` até o prazo (AAAA-MM-DD): 0 = vence hoje, negativo = vencido. */
export function diasParaPrazo(prazo: string | null, hoje: Date): number | null {
  if (!prazo) return null
  const [a, m, d] = prazo.split("-").map(Number)
  // UTC nos dois lados: a diferença é sempre múltiplo exato de 24h (sem efeito de horário de verão)
  const alvo = Date.UTC(a, m - 1, d)
  const base = Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())
  return Math.round((alvo - base) / 86_400_000)
}
