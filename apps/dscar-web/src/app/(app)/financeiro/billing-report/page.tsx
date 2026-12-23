"use client";

/**
 * Relatorio de Faturamento — S6-T4
 * Agrupamento por cliente, origem ou mes com totais.
 */

import { Table, TableHeader, TableBody, TableFooter, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { NativeSelect } from "@/components/ui/native-select";
import React, { useMemo, useState } from "react";
import { ReceiptText } from "lucide-react";
import { useFaturamento } from "@/hooks/useAccounting";
import { SummaryCard } from "@/components/financeiro";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Skeleton } from "@/components/ui/skeleton";
import { ScrollFade } from "@/components/ui/scroll-fade";
import { formatCurrency, formatDate } from "@paddock/utils";

// O relatório devolve as chaves do backend; aqui viram os nomes de coluna.
const COLUNAS: Record<string, string> = {
  customer_name: "Cliente",
  origin: "Origem",
  month: "Mês",
  total: "Faturado",
  count: "Títulos",
  received: "Recebido",
};
const coluna = (key: string): string => COLUNAS[key] ?? key.replace(/_/g, " ");
const numerica = (key: string): boolean => key === "total" || key === "count" || key === "received";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";

const isMoney = (val: unknown): val is string =>
  typeof val === "string" && /^\d+\.\d{2}$/.test(val);

// ── Period helpers ────────────────────────────────────────────────────────────

type Preset = "month" | "quarter" | "year";

function getDateRange(preset: Preset): { start: string; end: string } {
  const now = new Date();
  const y = now.getFullYear();
  const m = now.getMonth();

  if (preset === "quarter") {
    const qStart = Math.floor(m / 3) * 3;
    const start = new Date(y, qStart, 1);
    const end = new Date(y, qStart + 3, 0);
    return { start: fmt(start), end: fmt(end) };
  }
  if (preset === "year") {
    return { start: `${y}-01-01`, end: `${y}-12-31` };
  }
  const start = new Date(y, m, 1);
  const end = new Date(y, m + 1, 0);
  return { start: fmt(start), end: fmt(end) };
}

function fmt(d: Date): string {
  return d.toISOString().split("T")[0] ?? "";
}

const PRESET_LABELS: Record<Preset, string> = {
  month: "Mês",
  quarter: "Trimestre",
  year: "Ano",
};

const GROUP_OPTIONS = [
  { value: "customer", label: "Cliente" },
  { value: "origin", label: "Origem" },
  { value: "month", label: "Mês" },
] as const;

// ── Page ──────────────────────────────────────────────────────────────────────

export default function FaturamentoPage(): React.ReactElement {
  const [preset, setPreset] = useState<Preset>("month");
  const [groupBy, setGroupBy] = useState("customer");
  const range = useMemo(() => getDateRange(preset), [preset]);

  const { data, isLoading } = useFaturamento(range.start, range.end, groupBy);

  return (
    <ErrorBoundary>
      <div className="space-y-6">
        {/* Header */}
        <PageHeader
          title="Relatório de Faturamento"
          description={`${formatDate(range.start)} a ${formatDate(range.end)}`}
          actions={
            <>
              {(Object.keys(PRESET_LABELS) as Preset[]).map((p) => (
                <Button
                  variant={preset === p ? "secondary" : "ghost"}
                  aria-pressed={preset === p}
                  key={p}
                  type="button"
                  onClick={() => setPreset(p)}
                >
                  {PRESET_LABELS[p]}
                </Button>
              ))}
              <NativeSelect
                value={groupBy}
                onChange={(e) => setGroupBy(e.target.value)}
                className="w-auto text-xs font-medium"
                wrapperClassName="w-auto"
              >
                {GROUP_OPTIONS.map((opt) => (
                  <option key={opt.value} value={opt.value}>
                    Agrupar: {opt.label}
                  </option>
                ))}
              </NativeSelect>
            </>
          }
        />

        {/* Totals */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <SummaryCard
            label="Total Faturado"
            value={formatCurrency(data?.totals.total)}
            icon={<ReceiptText className="h-5 w-5 text-primary" />}
            iconBg="bg-primary/10"
            isLoading={isLoading}
          />
          <SummaryCard
            label="Total Recebido"
            value={formatCurrency(data?.totals.received)}
            icon={<ReceiptText className="h-5 w-5 text-success-400" />}
            iconBg="bg-success-400/10"
            isLoading={isLoading}
          />
        </div>

        {/* Table */}
        <div className="rounded-md bg-muted/50 shadow-card p-5">
          <h2 className="text-sm font-semibold text-foreground mb-4">Detalhamento</h2>
          {isLoading ? (
            <div className="space-y-2">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-8 w-full" />
              ))}
            </div>
          ) : data?.items && data.items.length > 0 ? (
            <>
            {/* Mobile cards */}
            <div className="md:hidden space-y-3">
              {data.items.map((item, idx) => {
                const entries = Object.entries(item);
                const [labelKey, labelVal] = entries[0] ?? ["", ""];
                return (
                  <div key={idx} className="rounded-lg border border-border bg-background/40 p-4 space-y-2">
                    <span className="text-sm font-medium text-foreground truncate block" title={labelKey}>
                      {isMoney(labelVal) ? formatCurrency(labelVal) : String(labelVal ?? "—")}
                    </span>
                    <div className="grid grid-cols-2 gap-2 text-xs">
                      {entries.slice(1).map(([key, val]) => (
                        <div key={key}>
                          <p className="text-muted-foreground">{coluna(key)}</p>
                          <p className={`text-foreground ${isMoney(val) ? "font-mono tabular-nums" : ""}`}>
                            {isMoney(val) ? formatCurrency(val) : String(val ?? "—")}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
            {/* Desktop table */}
            <ScrollFade className="hidden md:block">
              <Table>
                <TableHeader>
                  <TableRow>
                    {Object.keys(data.items[0] ?? {}).map((key) => (
                      <TableHead key={key} className={numerica(key) ? "text-right" : undefined}>
                        {coluna(key)}
                      </TableHead>
                    ))}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.items.map((item, idx) => (
                    <TableRow key={idx}>
                      {Object.entries(item).map(([key, val], ci) => (
                        <TableCell
                          key={ci}
                          className={`text-foreground ${
                            numerica(key) ? "text-right font-mono tabular-nums" : ""
                          }`}
                        >
                          {typeof val === "string" && /^\d+\.\d{2}$/.test(val)
                            ? formatCurrency(val)
                            : String(val ?? "—")}
                        </TableCell>
                      ))}
                    </TableRow>
                  ))}
                </TableBody>
                <TableFooter>
                  <TableRow className="border-t-2 font-semibold">
                    <TableCell className="text-foreground">Total</TableCell>
                    <TableCell className="text-right font-mono tabular-nums text-foreground">
                      {formatCurrency(data.totals.total)}
                    </TableCell>
                  </TableRow>
                </TableFooter>
              </Table>
            </ScrollFade>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">Nenhum registro para o período.</p>
          )}
        </div>
      </div>
    </ErrorBoundary>
  );
}
