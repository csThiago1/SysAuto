"use client";

/**
 * Contas a Receber — Lista de títulos com resumo e ações de recebimento.
 * Sprint 14
 */

import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { NativeSelect } from "@/components/ui/native-select";
import React from "react";
import Link from "next/link";
import type { Route } from "next";
import { PlusCircle, TrendingUp, AlertCircle, CheckCircle2, Clock, MoreHorizontal, SlidersHorizontal } from "lucide-react";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

import { useReceivableDocuments, useReceivableSummary, useRecordReceipt, useRecordReceiptsBatch, useCancelReceivable } from "@/hooks/useFinanceiro";
import { useDebounce } from "@/hooks/useDebounce";
import { useIsMobile } from "@/hooks/useIsMobile";
import { usePermission } from "@/hooks/usePermission";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { cn } from "@/lib/utils";
import {
  SummaryCard,
  FinanceiroStatusBadge,
  RecordPaymentDialog,
  ReceiveBatchDialog,
  CancelDialog,
  FinanceiroTableSkeleton,
  EmpresaSelect,
} from "@/components/financeiro";
import { type Selection, hasBalance, headerState, reconcile, toggle, toggleAll, total } from "./_lib/selection";
import { type OsState, groupByDayAndOS, monthOptions, monthRange, monthTotals } from "./_lib/month";
import type {
  ReceivableDocumentListItem,
  ReceivableStatus,
  ReceivableOrigin,
} from "@paddock/types";
import {
  RECEIVABLE_STATUS_LABELS,
  RECEIVABLE_STATUS_COLOR,
  RECEIVABLE_ORIGIN_LABELS,
} from "@paddock/types";
import { formatDate, todayISO } from "@paddock/utils";
import { DateField } from "@/components/ui/date-field"
import { PageHeader } from "@/components/ui/page-header"

// ── Formatting helpers ────────────────────────────────────────────────────────

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

function formatBRL(value: string | number): string {
  return brl.format(Number(value));
}

const STATUS_TEXT: Record<ReceivableStatus, string> = {
  open: "text-blue-400",
  partial: "text-warning-400",
  received: "text-success-400",
  overdue: "text-error-400",
  cancelled: "text-muted-foreground",
};

const STATUS_STRIPE: Record<ReceivableStatus, string> = {
  open: "bg-blue-500",
  partial: "bg-warning-500",
  received: "bg-success-500",
  overdue: "bg-error-500",
  cancelled: "bg-neutral-500",
};

function isOverdue(dueDate: string, status: ReceivableStatus): boolean {
  if (status === "received" || status === "cancelled") return false;
  return new Date(dueDate + "T00:00:00") < new Date(new Date().toDateString());
}

// Vencido é pela data, como no backend: aberto ou parcial com vencimento passado aparece "Vencido".
function displayStatus(doc: ReceivableDocumentListItem): ReceivableStatus {
  return isOverdue(doc.due_date, doc.status) ? "overdue" : doc.status;
}

function osLine(doc: ReceivableDocumentListItem): string {
  return [
    doc.os_number ? `OS ${doc.os_number}` : "",
    doc.plate,
    doc.vehicle,
    doc.insurer_name,
  ]
    .filter(Boolean)
    .join(" · ");
}

const OS_STATE: Record<OsState, { label: string; className: string }> = {
  received: { label: "RECEBIDO", className: "text-success-400" },
  partial: { label: "PARCIAL", className: "text-warning-400" },
  open: { label: "EM ABERTO", className: "text-muted-foreground" },
};

const PAYER_OPTIONS: [string, string][] = [
  ["insurer", "Seguradora"],
  ["customer", "Cliente"],
];

const CATEGORY_OPTIONS: [string, string][] = [
  ["services", "Serviços"],
  ["parts", "Peças"],
  ["deductible", "Franquia"],
  ["full", "Total da OS"],
];

// Limite de títulos por chamada da baixa em lote (contrato da API).
const BATCH_MAX = 200;

// ── Filter types ──────────────────────────────────────────────────────────────

type FilterStatus = ReceivableStatus | "";
type FilterOrigin = ReceivableOrigin | "";

const STATUS_OPTIONS: [ReceivableStatus, string][] = Object.entries(
  RECEIVABLE_STATUS_LABELS
) as [ReceivableStatus, string][];

const ORIGIN_OPTIONS: [ReceivableOrigin, string][] = Object.entries(
  RECEIVABLE_ORIGIN_LABELS
) as [ReceivableOrigin, string][];

// ── Page ──────────────────────────────────────────────────────────────────────

export default function ContasReceberPage(): React.ReactElement {
  const [search, setSearch] = React.useState("");
  const [status, setStatus] = React.useState<FilterStatus>("");
  const [origin, setOrigin] = React.useState<FilterOrigin>("");
  const [dueDateGte, setDueDateGte] = React.useState("");
  const [dueDateLte, setDueDateLte] = React.useState("");
  const today = todayISO();
  // mês da competência (faturamento); "" = todos os meses
  const [month, setMonth] = React.useState(today.slice(0, 7));
  const [payer, setPayer] = React.useState("");
  const [category, setCategory] = React.useState("");
  const [empresa, setEmpresa] = React.useState("");
  const [filtersOpen, setFiltersOpen] = React.useState(false);
  const isMobile = useIsMobile();
  const activeFilters = [status, origin, payer, category, empresa, dueDateGte || dueDateLte].filter(Boolean).length;

  const debouncedSearch = useDebounce(search, 300);

  const filters: Record<string, string> = {};
  if (debouncedSearch) filters.search = debouncedSearch;
  if (status) filters.status = status;
  if (origin) filters.origin = origin;
  if (dueDateGte) filters.due_date_gte = dueDateGte;
  if (dueDateLte) filters.due_date_lte = dueDateLte;
  if (payer) filters.payer_type = payer;
  if (category) filters.category = category;
  // o CNPJ vale também para os cartões do mês
  const monthFilters: Record<string, string> = empresa ? { empresa } : {};
  if (empresa) filters.empresa = empresa;
  if (month) {
    const range = monthRange(month);
    monthFilters.competence_date_gte = range.gte;
    monthFilters.competence_date_lte = range.lte;
    Object.assign(filters, monthFilters);
  }

  const { data, isLoading, isError } = useReceivableDocuments(filters);
  const isManager = usePermission("MANAGER");
  const recordReceipt = useRecordReceipt();
  const cancelReceivable = useCancelReceivable();

  const [receivingDoc, setReceivingDoc] =
    React.useState<ReceivableDocumentListItem | null>(null);
  const [cancellingDoc, setCancellingDoc] =
    React.useState<ReceivableDocumentListItem | null>(null);

  const documents = data?.results ?? [];

  // ── Seleção para baixa em lote: por id, sobrevive à troca de busca e filtro ──
  const receiveBatch = useRecordReceiptsBatch();
  const [selection, setSelection] = React.useState<Selection>({});
  const [batchOpen, setBatchOpen] = React.useState(false);

  // carga anterior e o filtro dela: sumir da lista sem trocar de filtro é baixa ou cancelamento
  const lastLoad = React.useRef<{ key: string; ids: string[] }>({ key: "", ids: [] });
  const filterKey = JSON.stringify(filters);
  React.useEffect(() => {
    if (!data) return;
    const ids = data.results.map((d) => d.id);
    const previous = lastLoad.current;
    const gone = previous.key === filterKey ? previous.ids.filter((id) => !ids.includes(id)) : [];
    lastLoad.current = { key: filterKey, ids };
    setSelection((current) => reconcile(current, data.results, gone));
  }, [data, filterKey]);

  const selectedCount = Object.keys(selection).length;
  const selectionSummary = `${selectedCount} título${selectedCount !== 1 ? "s" : ""} · ${brl.format(total(selection))}`;
  const selectionBarVisible = isManager && selectedCount > 0;

  // ── Summary computations ──────────────────────────────────────────────────
  const { data: summary, isLoading: isAllLoading } = useReceivableSummary();
  // cartões do mês: só o mês, sem os outros filtros (sem outro filtro é a mesma consulta da lista)
  const { data: monthData, isLoading: isMonthLoading } = useReceivableDocuments(
    monthFilters,
    Boolean(month)
  );
  const monthSum = monthData ? monthTotals(monthData.results, today) : null;
  const filteredSum = monthTotals(documents, today);

  const canCancel = (s: ReceivableStatus): boolean =>
    s === "open" || s === "partial" || s === "overdue";

  const rowMenu = (doc: ReceivableDocumentListItem): React.ReactElement => (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="icon-sm"
          type="button"
          title="Ações"
          data-tip-align="end"
          aria-label={`Ações do título de ${doc.customer_name}`}
        >
          <MoreHorizontal className="h-4 w-4" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuItem onSelect={() => setReceivingDoc(doc)}>Receber</DropdownMenuItem>
        <DropdownMenuItem className="text-error-400" onSelect={() => setCancellingDoc(doc)}>
          Cancelar
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );

  // Celular: cartão no padrão de Contas a Pagar (faixa de status, status em texto, valores em coluna fixa).
  const renderCard = (doc: ReceivableDocumentListItem, showOs: boolean): React.ReactElement => {
    const st = displayStatus(doc);
    const detalhe = [doc.description, showOs ? osLine(doc) : ""].filter(Boolean).join(" · ");
    return (
      <div key={doc.id} className="relative flex items-center gap-2 overflow-hidden rounded-[11px] bg-muted/50 py-2.5 pl-4 pr-3">
        <span className={cn("absolute inset-y-0 left-0 w-[3px]", STATUS_STRIPE[st])} />
        {isManager && hasBalance(doc) && (
          <label className="-my-1 -ml-2 flex h-11 w-9 shrink-0 cursor-pointer items-center justify-center">
            <Checkbox
              checked={doc.id in selection}
              onCheckedChange={() => setSelection((current) => toggle(current, doc))}
              aria-label={`Selecionar título de ${doc.customer_name}`}
            />
          </label>
        )}
        <div className="min-w-0 flex-1 space-y-0.5">
          <Link
            href={`/financeiro/contas-receber/${doc.id}` as Route}
            className="block truncate text-sm font-medium text-foreground"
          >
            {doc.customer_name}
          </Link>
          <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-2 text-xs">
            <span className="truncate text-muted-foreground">{detalhe || "—"}</span>
            <span className="text-right font-mono tabular-nums font-semibold text-foreground">
              {formatBRL(doc.amount)}
            </span>
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-2 text-xs">
            <span className="truncate">
              <span className={cn("font-medium", STATUS_TEXT[st])}>{RECEIVABLE_STATUS_LABELS[st]}</span>
              {doc.status === "partial" && (
                <span className="font-mono tabular-nums text-muted-foreground"> · resta {formatBRL(doc.amount_remaining)}</span>
              )}
            </span>
            <span className={cn("text-right font-mono tabular-nums", st === "overdue" ? "text-error-400" : "text-muted-foreground")}>
              {formatDate(doc.due_date)}
            </span>
          </div>
        </div>
        {isManager && canCancel(doc.status) && rowMenu(doc)}
      </div>
    );
  };

  const renderRow = (doc: ReceivableDocumentListItem, showOs: boolean): React.ReactElement =>
    isMobile ? renderCard(doc, showOs) : (
                <div
                  key={doc.id}
                  className="grid grid-cols-1 md:grid-cols-[2fr_3fr_1fr_1fr_1fr_1fr_1fr_2.25rem] gap-3 px-5 py-3.5 items-center text-sm hover:bg-muted/30 transition-colors"
                >
                  <div className="flex min-w-0 items-center gap-3">
                    {isManager &&
                      (hasBalance(doc) ? (
                        <label className="-mx-2.5 -my-3 flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center">
                          <Checkbox
                            checked={doc.id in selection}
                            onCheckedChange={() => setSelection((current) => toggle(current, doc))}
                            aria-label={`Selecionar título de ${doc.customer_name}`}
                          />
                        </label>
                      ) : (
                        <span className="w-6 shrink-0" />
                      ))}
                    <Link
                      href={`/financeiro/contas-receber/${doc.id}` as Route}
                      className="font-medium text-foreground truncate hover:underline"
                    >
                      {doc.customer_name}
                    </Link>
                  </div>
                  <div className="min-w-0">
                    <span className="block text-foreground/60 truncate">
                      {doc.description}
                      {doc.document_number && (
                        <span className="ml-1 text-xs text-muted-foreground">
                          #{doc.document_number}
                        </span>
                      )}
                      <span className="ml-1.5 text-xs text-muted-foreground/60">
                        {RECEIVABLE_ORIGIN_LABELS[doc.origin]}
                      </span>
                    </span>
                    {showOs && osLine(doc) && (
                      <span className="block truncate font-mono text-xs text-muted-foreground">
                        {osLine(doc)}
                      </span>
                    )}
                  </div>
                  <span
                    className={
                      isOverdue(doc.due_date, doc.status)
                        ? "text-xs text-error-400 font-medium"
                        : "text-xs text-foreground/60"
                    }
                  >
                    <span className="md:hidden text-muted-foreground">Vence </span>
                    {formatDate(doc.due_date)}
                  </span>
                  <span className="font-mono text-xs text-foreground md:text-right">
                    <span className="md:hidden font-sans text-muted-foreground">Valor </span>
                    {formatBRL(doc.amount)}
                  </span>
                  <span className="font-mono text-xs text-success-400 md:text-right">
                    <span className="md:hidden font-sans text-muted-foreground">Recebido </span>
                    {formatBRL(doc.amount_received)}
                  </span>
                  <span className="font-mono text-xs text-foreground font-semibold md:text-right">
                    <span className="md:hidden font-sans font-normal text-muted-foreground">Restante </span>
                    {formatBRL(doc.amount_remaining)}
                  </span>
                  <div>
                    <FinanceiroStatusBadge
                      status={displayStatus(doc)}
                      labels={RECEIVABLE_STATUS_LABELS}
                      colors={RECEIVABLE_STATUS_COLOR}
                    />
                  </div>
                  <div className="relative">
                    {/* Receber e Cancelar valem para os mesmos status e só para gerente: sem item, sem gatilho */}
                    {isManager && canCancel(doc.status) && rowMenu(doc)}
                  </div>
                </div>
  );

  return (
    <ErrorBoundary>
      {/* folga embaixo enquanto a barra de seleção existe: ela não cobre a última linha */}
      <div className={cn("space-y-5", selectionBarVisible && "pb-44 md:pb-20")}>
        {/* Header */}
        <PageHeader
          title="Contas a Receber"
          description={`${data?.count ?? "—"} título${(data?.count ?? 0) !== 1 ? "s" : ""}`}
          actions={
            <Button asChild>
              <Link href={"/financeiro/contas-receber/novo" as Route}>
                <PlusCircle className="h-4 w-4" />
                Novo título
              </Link>
            </Button>
          }
        />

        {/* Summary cards: do mês escolhido, ou os globais em "todos os meses" */}
        {month ? (
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <SummaryCard
              label="Faturado no Mês"
              value={monthSum ? formatBRL(monthSum.billed) : "—"}
              iconBg="bg-muted/50"
              icon={<TrendingUp className="h-5 w-5 text-foreground/70" />}
              isLoading={isMonthLoading}
            />
            <SummaryCard
              label="Recebido do Mês"
              value={monthSum ? formatBRL(monthSum.received) : "—"}
              iconBg="bg-success-500/10"
              icon={<CheckCircle2 className="h-5 w-5 text-success-400" />}
              isLoading={isMonthLoading}
            />
            <SummaryCard
              label="Em Aberto do Mês"
              value={monthSum ? formatBRL(monthSum.open) : "—"}
              iconBg="bg-warning-500/10"
              icon={<Clock className="h-5 w-5 text-warning-400" />}
              isLoading={isMonthLoading}
            />
            <SummaryCard
              label="Vencido do Mês"
              value={monthSum ? formatBRL(monthSum.overdue) : "—"}
              iconBg="bg-error-500/10"
              icon={<AlertCircle className="h-5 w-5 text-error-400" />}
              isLoading={isMonthLoading}
            />
          </div>
        ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <SummaryCard
            label="Total a Receber"
            value={summary ? formatBRL(summary.total_open) : "—"}
            iconBg="bg-muted/50"
            icon={<TrendingUp className="h-5 w-5 text-foreground/70" />}
            isLoading={isAllLoading}
          />
          <SummaryCard
            label="Total Vencido"
            value={summary ? formatBRL(summary.total_overdue) : "—"}
            iconBg="bg-error-500/10"
            icon={<AlertCircle className="h-5 w-5 text-error-400" />}
            isLoading={isAllLoading}
          />
          <SummaryCard
            label="Recebido no Mês"
            value={summary ? formatBRL(summary.settled_this_month) : "—"}
            iconBg="bg-success-500/10"
            icon={<CheckCircle2 className="h-5 w-5 text-success-400" />}
            isLoading={isAllLoading}
          />
          <SummaryCard
            label="A Vencer Hoje"
            value={summary ? formatBRL(summary.due_today) : "—"}
            iconBg="bg-warning-500/10"
            icon={<Clock className="h-5 w-5 text-warning-400" />}
            isLoading={isAllLoading}
          />
        </div>
        )}

        {/* Filters */}
        <div className="flex flex-wrap items-center gap-2">
          <NativeSelect
            value={month}
            onChange={(e) => setMonth(e.target.value)}
            className="w-auto"
            wrapperClassName="w-auto"
            aria-label="Mês de faturamento"
          >
            <option value="">Todos os meses</option>
            {monthOptions(today).map((m) => (
              <option key={m.value} value={m.value}>
                {m.label.charAt(0).toUpperCase() + m.label.slice(1)}
              </option>
            ))}
          </NativeSelect>
          <Button
            type="button"
            variant="outline"
            className={cn("md:hidden", activeFilters > 0 && "border-primary/40 bg-primary/10 text-primary")}
            aria-expanded={filtersOpen}
            aria-controls="filtros-contas-receber"
            onClick={() => setFiltersOpen((open) => !open)}
          >
            <SlidersHorizontal className="h-4 w-4" />
            Filtros
            {activeFilters > 0 && (
              <span className="rounded-full bg-primary px-1.5 text-[11px] font-semibold text-primary-foreground">
                {activeFilters}
              </span>
            )}
          </Button>
          <Input
            placeholder="Cliente, descrição, placa ou nº da OS"
            aria-label="Buscar título"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="min-w-0 max-md:basis-full md:min-w-[220px] md:flex-1"
          />
          {/* md:contents: no desktop os controles continuam na mesma linha dos demais */}
          <div
            id="filtros-contas-receber"
            className={cn("w-full flex-wrap items-center gap-2 md:contents", filtersOpen ? "flex" : "hidden")}
          >
          <NativeSelect
            value={status}
            onChange={(e) => setStatus(e.target.value as FilterStatus)}
            className="w-auto"
            wrapperClassName="w-auto"
          >
            <option value="">Todos os status</option>
            {STATUS_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect
            value={origin}
            onChange={(e) => setOrigin(e.target.value as FilterOrigin)}
            className="w-auto"
            wrapperClassName="w-auto"
          >
            <option value="">Todas as origens</option>
            {ORIGIN_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect
            value={payer}
            onChange={(e) => setPayer(e.target.value)}
            className="w-auto"
            wrapperClassName="w-auto"
          >
            <option value="">Todos os pagadores</option>
            {PAYER_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
          <NativeSelect
            value={category}
            onChange={(e) => setCategory(e.target.value)}
            className="w-auto"
            wrapperClassName="w-auto"
          >
            <option value="">Todas as categorias</option>
            {CATEGORY_OPTIONS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </NativeSelect>
          <EmpresaSelect value={empresa} onChange={setEmpresa} emptyLabel="Todos os CNPJs" />
          <div className="flex flex-wrap items-center gap-2">
            <span className="whitespace-nowrap text-xs text-muted-foreground">Venc. de</span>
            <DateField className="w-40" value={dueDateGte} onChange={setDueDateGte} />
            <span className="text-xs text-muted-foreground">até</span>
            <DateField className="w-40" value={dueDateLte} onChange={setDueDateLte} />
          </div>
          </div>
        </div>

        {/* Table */}
        <div className="md:overflow-hidden md:rounded-md md:bg-muted/50 md:shadow-card">
          {/* Table header */}
          <div
            className={cn(
              // celular: o cabeçalho aparece só para o gerente, e só com o "selecionar todos"
              isManager ? "flex max-md:[&>span]:hidden" : "hidden",
              "md:grid grid-cols-[2fr_3fr_1fr_1fr_1fr_1fr_1fr_2.25rem] gap-3 px-5 py-2.5 md:bg-muted/30 md:border-b border-border max-md:px-3 text-xs font-semibold text-muted-foreground uppercase tracking-wide"
            )}
          >
            {isManager ? (
              <div className="flex items-center gap-3">
                <label className="flex cursor-pointer items-center gap-3">
                  {/* área de toque de 44px sem aumentar a linha */}
                  <span className="-m-2.5 flex h-11 w-11 items-center justify-center md:-my-3.5">
                    <Checkbox
                      checked={headerState(selection, documents)}
                      onCheckedChange={() => setSelection((current) => toggleAll(current, documents))}
                      disabled={!documents.some(hasBalance)}
                      aria-label="Selecionar todos os títulos com saldo da lista"
                    />
                  </span>
                  <span className="md:hidden">Selecionar todos</span>
                </label>
                <span className="max-md:hidden">Cliente</span>
              </div>
            ) : (
              <span>Cliente</span>
            )}
            <span>Descrição</span>
            <span>Vencimento</span>
            <span className="text-right">Valor</span>
            <span className="text-right">Recebido</span>
            <span className="text-right">Restante</span>
            <span>Status</span>
            <span></span>
          </div>

          {isLoading ? (
            <FinanceiroTableSkeleton />
          ) : isError ? (
            <div className="py-16 text-center text-sm text-error-400">
              Erro ao carregar os títulos. Tente recarregar a página.
            </div>
          ) : documents.length === 0 ? (
            <div className="py-16 text-center text-sm text-muted-foreground">
              Nenhum título encontrado.
            </div>
          ) : (
            <div className="max-md:space-y-2 md:divide-y md:divide-white/5">
              {month
                ? groupByDayAndOS(documents, today).map((day) => (
                    <div key={day.day} className="max-md:space-y-2">
                      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1 px-1 pt-2 text-xs md:bg-muted/40 md:px-5 md:py-2">
                        <span className="font-semibold text-foreground">{formatDate(day.day)}</span>
                        <span className="font-mono tabular-nums text-muted-foreground">
                          faturado {formatBRL(day.totals.billed)} · recebido{" "}
                          {formatBRL(day.totals.received)} · em aberto {formatBRL(day.totals.open)}
                        </span>
                      </div>
                      {day.groups.map((group) => (
                        <div key={group.key} className="max-md:space-y-2 md:divide-y md:divide-white/5">
                          {group.label && (
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-xs md:px-5 md:pt-3">
                              <span className="min-w-0 truncate font-mono text-foreground/80">
                                {group.label}
                              </span>
                              <span className={cn("font-semibold", OS_STATE[group.state].className)}>
                                {OS_STATE[group.state].label}
                              </span>
                              <span className="ml-auto font-mono tabular-nums text-muted-foreground">
                                {formatBRL(group.totals.received)} de {formatBRL(group.totals.billed)}
                              </span>
                            </div>
                          )}
                          {group.docs.map((doc) => renderRow(doc, !group.label))}
                        </div>
                      ))}
                    </div>
                  ))
                : documents.map((doc) => renderRow(doc, true))}
            </div>
          )}
          {documents.length > 0 && (
            <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 py-3 font-mono text-xs tabular-nums text-muted-foreground max-md:mt-2 max-md:rounded-[11px] max-md:bg-muted/50 md:border-t md:border-border md:px-5">
              <span className="font-sans">
                {documents.length} título{documents.length !== 1 ? "s" : ""} no filtro
              </span>
              <span>valor {formatBRL(filteredSum.billed)}</span>
              <span className="text-success-400">recebido {formatBRL(filteredSum.received)}</span>
              <span className="text-foreground">restante {formatBRL(filteredSum.open)}</span>
            </div>
          )}
        </div>
      </div>

      {/* Barra de seleção: fixa, acima da barra de abas no celular e ao lado da navegação no desktop.
          No celular para 76px antes da borda direita: é onde fica o botão flutuante de Nova OS. */}
      {selectionBarVisible && (
        <div
          role="region"
          aria-label="Títulos selecionados"
          className="fixed bottom-[calc(4.5rem+env(safe-area-inset-bottom))] left-2 right-[76px] z-30 md:bottom-6 md:left-60 md:right-0 md:px-8"
        >
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-background/95 px-4 py-3 shadow-lg backdrop-blur">
            <p className="min-w-0 flex-1 font-mono text-sm font-semibold tabular-nums text-foreground">
              {selectionSummary}
              {selectedCount > BATCH_MAX && (
                <span className="block font-sans text-xs font-normal text-warning-400">
                  Máximo de {BATCH_MAX} títulos por baixa.
                </span>
              )}
            </p>
            <Button type="button" variant="ghost" onClick={() => setSelection({})}>
              Limpar
            </Button>
            <Button
              type="button"
              className="max-md:w-full"
              disabled={selectedCount > BATCH_MAX}
              onClick={() => setBatchOpen(true)}
            >
              Receber selecionados
            </Button>
          </div>
        </div>
      )}

      {/* Dialogs */}
      <ReceiveBatchDialog
        count={selectedCount}
        summary={selectionSummary}
        open={batchOpen}
        onOpenChange={(open) => {
          // com a baixa em andamento o diálogo não fecha: o resultado tem que aparecer
          if (receiveBatch.isPending) return;
          setBatchOpen(open);
          if (!open) receiveBatch.reset();
        }}
        onSubmit={(data) => {
          receiveBatch.mutate(
            { document_ids: Object.keys(selection), ...data },
            {
              onSuccess: (result) => {
                // o servidor baixa pelo saldo de agora, que pode não ser o que estava na tela
                if (Number(result.total) !== total(selection)) {
                  toast.warning(
                    `O saldo mudou desde a seleção: foram baixados ${brl.format(Number(result.total))}, e não ${brl.format(total(selection))}.`
                  );
                }
                setBatchOpen(false);
                setSelection({});
              },
            }
          );
        }}
        isPending={receiveBatch.isPending}
        isError={receiveBatch.isError}
        errorMessage={receiveBatch.error?.message}
      />
      <RecordPaymentDialog
        document={receivingDoc}
        open={receivingDoc !== null}
        onOpenChange={(open) => {
          if (!open) {
            setReceivingDoc(null);
            recordReceipt.reset();
          }
        }}
        onSubmit={(data) => {
          recordReceipt.mutate(
            {
              documentId: data.documentId,
              receipt_date: data.payment_date,
              amount: data.amount,
              payment_method: data.payment_method,
              bank_account: data.bank_account,
              notes: data.notes,
            },
            {
              onSuccess: () => {
                setReceivingDoc(null);
              },
            }
          );
        }}
        isPending={recordReceipt.isPending}
        isError={recordReceipt.isError}
        errorMessage={recordReceipt.error?.message}
        title="Registrar Recebimento"
        submitLabel="Registrar Recebimento"
        amountLabel="Valor a receber *"
        noun="recebimento"
      />
      <CancelDialog
        entityName={cancellingDoc?.customer_name ?? ""}
        amount={cancellingDoc?.amount ?? "0"}
        open={cancellingDoc !== null}
        onOpenChange={(open) => {
          if (!open) {
            setCancellingDoc(null);
            cancelReceivable.reset();
          }
        }}
        onSubmit={(reason) => {
          if (!cancellingDoc) return;
          cancelReceivable.mutate(
            { id: cancellingDoc.id, reason },
            { onSuccess: () => setCancellingDoc(null) }
          );
        }}
        isPending={cancelReceivable.isPending}
        isError={cancelReceivable.isError}
        errorMessage={cancelReceivable.error?.message}
      />
    </ErrorBoundary>
  );
}
