/** Prévia do parcelamento, com os mesmos valores que o backend grava. */
export function computeInstallments(
  total: number,
  numParcelas: number,
  dueDate: string,
  intervalDays: number
): Array<{ parcela: number; valor: string; vencimento: string }> {
  if (numParcelas < 2 || total <= 0 || !dueDate) return [];
  // igual ao backend: parcela arredondada ao centavo, a diferença fica na última
  const totalCents = Math.round(total * 100);
  const parcelaCents = Math.round(totalCents / numParcelas);
  const valorParcela = parcelaCents / 100;
  const valorUltima = (totalCents - parcelaCents * (numParcelas - 1)) / 100;

  const baseDate = new Date(dueDate + "T12:00:00");
  return Array.from({ length: numParcelas }, (_, i) => {
    const d = new Date(baseDate);
    d.setDate(d.getDate() + i * intervalDays);
    return {
      parcela: i + 1,
      valor: (i === numParcelas - 1 ? valorUltima : valorParcela).toFixed(2),
      vencimento: d.toISOString().split("T")[0] ?? "",
    };
  });
}
