import type { PayableSeriesMode } from "@paddock/types"

/** Soma meses mantendo o dia; dia que não existe no mês vira o último (31/01 + 1 = 28/02). */
export function addMonths(iso: string, n: number): string {
  const [y, m, d] = iso.split("-").map(Number) as [number, number, number]
  const last = new Date(Date.UTC(y, m - 1 + n + 1, 0)).getUTCDate()
  const date = new Date(Date.UTC(y, m - 1 + n, Math.min(d, last)))
  return date.toISOString().slice(0, 10)
}

/** Prévia das parcelas, igual ao backend: no total, os centavos que sobram vão na última. */
export function seriesPreview(
  amount: number,
  count: number,
  dueDate: string,
  mode: PayableSeriesMode
): { n: number; valor: number; vencimento: string }[] {
  if (count < 2 || amount <= 0 || !dueDate) return []
  const totalCents = Math.round(amount * 100)
  const each = mode === "total" ? Math.round(totalCents / count) : totalCents
  return Array.from({ length: count }, (_, i) => ({
    n: i + 1,
    valor: (mode === "total" && i === count - 1 ? totalCents - each * (count - 1) : each) / 100,
    vencimento: addMonths(dueDate, i),
  }))
}
