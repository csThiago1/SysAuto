"use client";

/**
 * Folha de Pagamento — Detalhe do mês.
 * Tabela: colaborador × base × bônus × vales × descontos × líquido.
 * Botão "Fechar Folha" (ADMIN+) com confirmação — torna imutável.
 */

import React from "react";
import { Lock, AlertTriangle } from "lucide-react";
import { usePayslips, useClosePayslip } from "@/hooks";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Skeleton } from "@/components/ui";
import type { Payslip } from "@paddock/types";
import { Table, TableHeader, TableBody, TableFooter, TableRow, TableHead, TableCell } from "@/components/ui/table"
import { PageHeader } from "@/components/ui/page-header"
import { Button } from "@/components/ui/button"

const fmt = new Intl.NumberFormat("pt-BR", {
  style: "currency",
  currency: "BRL",
});

function PayslipRow({ payslip }: { payslip: Payslip }): React.ReactElement {
  const close = useClosePayslip();

  return (
    <TableRow>
      <TableCell className="text-sm text-foreground font-medium">
        {payslip.employee_name}
      </TableCell>
      <TableCell className="text-sm text-foreground/70 text-right tabular-nums">
        {fmt.format(parseFloat(payslip.base_salary))}
      </TableCell>
      <TableCell className="text-sm text-foreground/70 text-right tabular-nums">
        {fmt.format(parseFloat(payslip.total_bonuses))}
      </TableCell>
      <TableCell className="text-sm text-foreground/70 text-right tabular-nums">
        {fmt.format(parseFloat(payslip.total_allowances))}
      </TableCell>
      <TableCell className="text-sm text-error-400 text-right tabular-nums">
        -{fmt.format(parseFloat(payslip.total_deductions))}
      </TableCell>
      <TableCell className="text-sm font-bold text-foreground text-right tabular-nums">
        {fmt.format(parseFloat(payslip.net_pay))}
      </TableCell>
      <TableCell className="text-right">
        {payslip.is_closed ? (
          <span className="inline-flex items-center gap-1 text-xs text-success-400 font-medium">
            <Lock className="h-3 w-3" />
            Fechado
          </span>
        ) : (
          <Button
            onClick={() => close.mutate(payslip.id)}
            disabled={close.isPending}
            variant="ghost"
            size="sm"
          >
            Fechar
          </Button>
        )}
      </TableCell>
    </TableRow>
  );
}

export default function FolhaMonthPage({
  params,
}: {
  params: Promise<{ month: string }>;
}): React.ReactElement {
  const { month } = React.use(params);

  const { data, isLoading } = usePayslips({ reference_month: month });
  const payslips = data?.results ?? [];
  const closeAll = useClosePayslip();

  const [confirmClose, setConfirmClose] = React.useState(false);

  const allClosed = payslips.length > 0 && payslips.every((p) => p.is_closed);
  const closedCount = payslips.filter((p) => p.is_closed).length;

  const totals = React.useMemo(() => {
    return payslips.reduce(
      (acc, p) => ({
        base: acc.base + parseFloat(p.base_salary),
        bonuses: acc.bonuses + parseFloat(p.total_bonuses),
        allowances: acc.allowances + parseFloat(p.total_allowances),
        deductions: acc.deductions + parseFloat(p.total_deductions),
        net: acc.net + parseFloat(p.net_pay),
      }),
      { base: 0, bonuses: 0, allowances: 0, deductions: 0, net: 0 }
    );
  }, [payslips]);

  const monthDisplay = new Date(month + "T12:00").toLocaleDateString("pt-BR", {
    month: "long",
    year: "numeric",
  });

  const handleCloseAll = (): void => {
    const open = payslips.filter((p) => !p.is_closed);
    open.forEach((p) => closeAll.mutate(p.id));
    setConfirmClose(false);
  };

  return (
    <ErrorBoundary>
      <div className="space-y-5">
        {/* Header */}
        <PageHeader
          title={monthDisplay}
          backHref="/rh/folha"
          description={`${closedCount}/${payslips.length} contracheques fechados`}
          actions={
            <>
              {!allClosed && payslips.length > 0 && (
                <div className="flex items-center gap-2">
                  {confirmClose ? (
                    <>
                      <span className="flex items-center gap-1 text-sm text-warning-400">
                        <AlertTriangle className="h-4 w-4" />
                        Fechar folha é irreversível.
                      </span>
                      <Button
                        onClick={() => setConfirmClose(false)}
                        variant="ghost"
                      >
                        Cancelar
                      </Button>
                      <Button
                        onClick={handleCloseAll}
                        disabled={closeAll.isPending}
                        variant="destructive"
                      >
                        {closeAll.isPending ? "Fechando..." : "Confirmar fechamento"}
                      </Button>
                    </>
                  ) : (
                    <Button
                      onClick={() => setConfirmClose(true)}
                      variant="outline"
                    >
                      <Lock className="h-4 w-4" />
                      Fechar Folha
                    </Button>
                  )}
                </div>
              )}

              {allClosed && (
                <span className="flex items-center gap-1.5 text-sm font-medium text-success-400">
                  <Lock className="h-4 w-4" />
                  Folha fechada
                </span>
              )}
            </>
          }
        />

        {/* Summary cards */}
        {!isLoading && payslips.length > 0 && (
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
            {[
              { label: "Salário base", value: totals.base, color: "text-foreground" },
              { label: "Bônus", value: totals.bonuses, color: "text-success-400" },
              { label: "Vales", value: totals.allowances, color: "text-info-400" },
              { label: "Descontos", value: totals.deductions, color: "text-error-400" },
              { label: "Total líquido", value: totals.net, color: "text-primary/80" },
            ].map((c) => (
              <div
                key={c.label}
                className="rounded-md bg-muted/50 shadow-card p-3"
              >
                <p className="text-xs text-muted-foreground">{c.label}</p>
                <p className={`text-sm font-bold mt-0.5 tabular-nums ${c.color}`}>
                  {fmt.format(c.value)}
                </p>
              </div>
            ))}
          </div>
        )}

        {/* Table */}
        <div className="rounded-md bg-muted/50 shadow-card overflow-hidden">
          {isLoading ? (
            <div className="p-4 space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-10 w-full" />
              ))}
            </div>
          ) : payslips.length === 0 ? (
            <div className="py-10 text-center text-sm text-muted-foreground">
              Nenhum contracheque para este mês.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow className="bg-muted/30">
                    <TableHead className="font-semibold">
                      Colaborador
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Salário base
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Bônus
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Vales
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Descontos
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Líquido
                    </TableHead>
                    <TableHead className="text-right font-semibold">
                      Status
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {payslips.map((p) => (
                    <PayslipRow key={p.id} payslip={p} />
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow className="border-t-2 bg-muted/30">
                    <TableCell className="py-2.5 text-xs font-semibold text-foreground/70">
                      Total ({payslips.length})
                    </TableCell>
                    <TableCell className="py-2.5 text-sm font-semibold text-foreground text-right tabular-nums">
                      {fmt.format(totals.base)}
                    </TableCell>
                    <TableCell className="py-2.5 text-sm font-semibold text-foreground text-right tabular-nums">
                      {fmt.format(totals.bonuses)}
                    </TableCell>
                    <TableCell className="py-2.5 text-sm font-semibold text-foreground text-right tabular-nums">
                      {fmt.format(totals.allowances)}
                    </TableCell>
                    <TableCell className="py-2.5 text-sm font-semibold text-error-400 text-right tabular-nums">
                      -{fmt.format(totals.deductions)}
                    </TableCell>
                    <TableCell className="py-2.5 text-sm font-bold text-primary/90 text-right tabular-nums">
                      {fmt.format(totals.net)}
                    </TableCell>
                    <TableCell />
                  </TableRow>
                </TableFooter>
              </Table>
            </div>
          )}
        </div>
      </div>
    </ErrorBoundary>
  );
}
