"use client";

/**
 * Financeiro Dashboard — S6-T4 redesign com useFinancialDashboard.
 * KPIs, fluxo de caixa, aging e acesso rapido.
 */

import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import React, { useMemo, useState } from "react";
import Link from "next/link";
import type { Route } from "next";
import {
  TrendingDown, TrendingUp, Wallet, FileWarning, ArrowRight,
  PlusCircle, BookOpen, ReceiptText, FileText, AlertTriangle,
} from "lucide-react";
import { useFinancialDashboard } from "@/hooks/useAccounting";
import { SummaryCard } from "@/components/financeiro";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Skeleton } from "@/components/ui/skeleton";
import { Badge } from "@/components/ui/badge";
import { formatCurrency, formatDate } from "@paddock/utils";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";

type Preset = "month" | "quarter" | "year";
const PRESETS: Record<Preset, string> = { month: "Mês", quarter: "Trimestre", year: "Ano" };

function dateRange(p: Preset): { start: string; end: string } {
  const now = new Date(), y = now.getFullYear(), m = now.getMonth();
  const fmt = (d: Date) => d.toISOString().split("T")[0] ?? "";
  if (p === "quarter") {
    const q = Math.floor(m / 3) * 3;
    return { start: fmt(new Date(y, q, 1)), end: fmt(new Date(y, q + 3, 0)) };
  }
  if (p === "year") return { start: `${y}-01-01`, end: `${y}-12-31` };
  return { start: fmt(new Date(y, m, 1)), end: fmt(new Date(y, m + 1, 0)) };
}

export default function FinanceiroDashboardPage(): React.ReactElement {
  const [preset, setPreset] = useState<Preset>("month");
  const range = useMemo(() => dateRange(preset), [preset]);
  const { data, isLoading } = useFinancialDashboard(range.start, range.end);

  return (
    <ErrorBoundary>
      <div className="space-y-6">
        <PageHeader
          title="Financeiro"
          description={`${formatDate(range.start)} a ${formatDate(range.end)}`}
          actions={(Object.keys(PRESETS) as Preset[]).map((p) => (
            <Button key={p} type="button" aria-pressed={preset === p}
              variant={preset === p ? "secondary" : "ghost"} onClick={() => setPreset(p)}>
              {PRESETS[p]}
            </Button>
          ))}
        />

        {/* 4 KPI cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <SummaryCard label="Receita" value={formatCurrency(data?.receita_mes)}
            icon={<TrendingUp className="h-5 w-5 text-success-400" />} iconBg="bg-success-400/10" isLoading={isLoading} />
          <SummaryCard label="Despesa" value={formatCurrency(data?.despesa_mes)}
            icon={<TrendingDown className="h-5 w-5 text-error-400" />} iconBg="bg-error-400/10" isLoading={isLoading} />
          <SummaryCard label="Saldo" value={formatCurrency(data?.saldo)}
            icon={<Wallet className="h-5 w-5 text-primary" />} iconBg="bg-primary/10" isLoading={isLoading} />
          <SummaryCard label="NFs Pendentes" value={String(data?.notas_pendentes ?? 0)}
            icon={<FileWarning className="h-5 w-5 text-warning-400" />} iconBg="bg-warning-400/10" isLoading={isLoading} />
        </div>

        {/* Vencidos + Notas */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            { label: "A Receber Vencidos", count: data?.ar_vencidos.count, total: data?.ar_vencidos.total, tone: "bg-warning-500/10 text-warning-400 border border-warning-500/20" },
            { label: "A Pagar Vencidos", count: data?.ap_vencidos.count, total: data?.ap_vencidos.total, tone: "bg-error-500/10 text-error-400 border border-error-500/20" },
            { label: "Notas Emitidas", count: data?.notas_emitidas.total_count, total: data?.notas_emitidas.total_value, tone: "bg-primary/10 text-primary border border-primary/20" },
            { label: "Notas Recebidas", count: data?.notas_recebidas.count, total: data?.notas_recebidas.total, tone: "bg-primary/10 text-primary border border-primary/20" },
          ].map((c) => (
            <div key={c.label} className="rounded-md bg-muted/50 shadow-card p-4">
              <p className="text-xs text-muted-foreground font-medium">{c.label}</p>
              {isLoading ? <Skeleton className="h-6 w-20 mt-0.5" /> : (
                <>
                  <p className="text-xl font-bold text-foreground mt-0.5 tabular-nums">{formatCurrency(c.total)}</p>
                  {(c.count ?? 0) > 0 && (
                    <Badge variant="outline" className={`mt-2 ${c.tone}`}>{c.count} título{(c.count ?? 0) !== 1 ? "s" : ""}</Badge>
                  )}
                </>
              )}
            </div>
          ))}
        </div>

        {/* Cash flow 4 weeks */}
        <div className="rounded-md bg-muted/50 shadow-card p-3 md:p-5">
          <h2 className="text-sm font-semibold text-foreground mb-4">Fluxo de Caixa — 4 Semanas</h2>
          {isLoading ? (
            <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-8 w-full" />)}</div>
          ) : data?.fluxo_caixa_30d?.length ? (
            <>
            <div className="md:hidden space-y-2">
              {data.fluxo_caixa_30d.map((r) => (
                <div key={r.semana} className="rounded-[11px] bg-muted/50 px-3 py-2.5">
                  <p className="text-xs font-semibold text-foreground tabular-nums">
                    S{r.semana} · {formatDate(r.inicio)} a {formatDate(r.fim)}
                  </p>
                  <dl className="mt-1.5 grid grid-cols-3 gap-2">
                    {[
                      { label: "Entradas", value: r.entradas, color: "text-success-400" },
                      { label: "Saídas", value: r.saidas, color: "text-error-400" },
                      { label: "Saldo", value: r.saldo, color: "font-semibold text-foreground" },
                    ].map((v) => (
                      <div key={v.label} className="min-w-0">
                        <dt className="text-[11px] text-muted-foreground">{v.label}</dt>
                        <dd className={`font-mono text-xs tabular-nums ${v.color}`}>{formatCurrency(v.value)}</dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
            <div className="hidden md:block overflow-x-auto">
              <Table>
                <TableHeader><TableRow>
                  <TableHead>Semana</TableHead>
                  <TableHead>Período</TableHead>
                  <TableHead className="text-right">Entradas</TableHead>
                  <TableHead className="text-right">Saídas</TableHead>
                  <TableHead className="text-right">Saldo</TableHead>
                </TableRow></TableHeader>
                <TableBody>{data.fluxo_caixa_30d.map((r) => (
                  <TableRow key={r.semana}>
                    <TableCell className="font-medium text-foreground">S{r.semana}</TableCell>
                    <TableCell className="text-muted-foreground text-xs tabular-nums">{formatDate(r.inicio)} a {formatDate(r.fim)}</TableCell>
                    <TableCell className="text-right text-success-400 font-mono">{formatCurrency(r.entradas)}</TableCell>
                    <TableCell className="text-right text-error-400 font-mono">{formatCurrency(r.saidas)}</TableCell>
                    <TableCell className="text-right font-mono font-semibold text-foreground">{formatCurrency(r.saldo)}</TableCell>
                  </TableRow>
                ))}</TableBody>
              </Table>
            </div>
            </>
          ) : <p className="text-sm text-muted-foreground">Sem dados para o período.</p>}
        </div>

        {/* Aging AR + AP */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          {([
            { title: "Aging — Contas a Receber", rows: data?.aging_ar ?? [] },
            { title: "Aging — Contas a Pagar", rows: data?.aging_ap ?? [] },
          ] as const).map((sec) => (
            <div key={sec.title} className="rounded-md bg-muted/50 shadow-card p-5">
              <h2 className="text-sm font-semibold text-foreground mb-4">{sec.title}</h2>
              {isLoading ? (
                <div className="space-y-2">{Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-6 w-full" />)}</div>
              ) : sec.rows.length > 0 ? (
                <Table>
                  <TableHeader><TableRow>
                    <TableHead>Faixa</TableHead>
                    <TableHead className="text-right">Qtd</TableHead>
                    <TableHead className="text-right">Total</TableHead>
                  </TableRow></TableHeader>
                  <TableBody>{sec.rows.map((r) => (
                    <TableRow key={r.faixa}>
                      <TableCell className="text-foreground">{r.faixa}</TableCell>
                      <TableCell className="text-right text-muted-foreground font-mono">{r.count}</TableCell>
                      <TableCell className="text-right font-mono font-semibold text-foreground">{formatCurrency(r.total)}</TableCell>
                    </TableRow>
                  ))}</TableBody>
                </Table>
              ) : <p className="text-sm text-muted-foreground">Nenhum registro.</p>}
            </div>
          ))}
        </div>

        {/* Quick links */}
        <div className="rounded-md bg-muted/50 shadow-card p-5">
          <h2 className="text-sm font-semibold text-foreground mb-4">Acesso Rápido</h2>
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
            {QUICK_LINKS.map((l) => (
              <Link key={l.href} href={l.href as Route}
                className="flex items-center gap-3 rounded-md border border-border p-3 hover:border-primary/30 hover:bg-primary/5 transition-colors group">
                <div className={`flex h-8 w-8 items-center justify-center rounded-md shrink-0 ${l.bg}`}>
                  <l.Icon className={`h-4 w-4 ${l.color}`} />
                </div>
                <p className="flex-1 min-w-0 text-xs font-semibold text-foreground/90 group-hover:text-primary/80">{l.label}</p>
                <ArrowRight className="hidden h-3.5 w-3.5 text-muted-foreground group-hover:text-primary shrink-0 sm:block" />
              </Link>
            ))}
          </div>
        </div>
      </div>
    </ErrorBoundary>
  );
}

const QUICK_LINKS = [
  { href: "/financeiro/lancamentos/novo", label: "Novo lançamento", Icon: PlusCircle, bg: "bg-primary/10", color: "text-primary" },
  { href: "/financeiro/plano-contas", label: "Plano de Contas", Icon: BookOpen, bg: "bg-muted/50", color: "text-foreground/70" },
  { href: "/financeiro/contas-pagar", label: "Contas a Pagar", Icon: TrendingDown, bg: "bg-muted/50", color: "text-foreground/70" },
  { href: "/financeiro/contas-receber", label: "Contas a Receber", Icon: TrendingUp, bg: "bg-muted/50", color: "text-success-400" },
  { href: "/financeiro/billing-report", label: "Faturamento", Icon: ReceiptText, bg: "bg-muted/50", color: "text-foreground/70" },
  { href: "/financeiro/inadimplencia", label: "Inadimplência", Icon: AlertTriangle, bg: "bg-warning-400/10", color: "text-warning-400" },
  { href: "/financeiro/dre", label: "DRE", Icon: FileText, bg: "bg-muted/50", color: "text-foreground/70" },
  { href: "/financeiro/lancamentos", label: "Lançamentos", Icon: ReceiptText, bg: "bg-muted/50", color: "text-foreground/70" },
];
