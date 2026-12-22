"use client";

/**
 * Contas a Pagar — lista do mês agrupada por vencimento (como o findscar), com totais por
 * dia e do filtro, pagamento em lote e reabertura de contas pagas.
 */

import { Button } from "@/components/ui/button";
import { toast } from "sonner";
import { NativeSelect } from "@/components/ui/native-select";
import React from "react";
import Link from "next/link";
import type { Route } from "next";
import { PlusCircle, TrendingDown, AlertCircle, CheckCircle2, Clock, SlidersHorizontal } from "lucide-react";
import {
  usePayableDocuments,
  usePayableSummary,
  useRecordPayment,
  useCancelPayable,
  usePayBatch,
  useReopenBatch,
  usePayableCategories,
} from "@/hooks/useFinanceiro";
import { useDebounce } from "@/hooks/useDebounce";
import { usePermission } from "@/hooks/usePermission";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { ScrollFade } from "@/components/ui/scroll-fade";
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
import {
  type Selection,
  hasBalance,
  headerState,
  reconcile,
  toggle,
  toggleAll,
  total,
} from "../contas-receber/_lib/selection";
import { monthOptions, monthRange } from "../contas-receber/_lib/month";
import { groupPayablesByDay, payableTotals } from "./_lib/days";
import type { PayableDocumentListItem, PayableStatus, PayableOrigin } from "@paddock/types";
import {
  PAYABLE_STATUS_LABELS,
  PAYABLE_STATUS_COLOR,
  PAYABLE_ORIGIN_LABELS,
} from "@paddock/types";
import { formatDate, todayISO } from "@paddock/utils";
import { DateField } from "@/components/ui/date-field";
import { PageHeader } from "@/components/ui/page-header";

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

function formatBRL(value: string | number): string {
  return brl.format(Number(value));
}

// vencido é pela data, como no backend
function displayStatus(doc: PayableDocumentListItem, today: string): PayableStatus {
  const live = doc.status === "open" || doc.status === "partial";
  return live && doc.due_date < today ? "overdue" : doc.status;
}

const STATUS_TEXT: Record<PayableStatus, string> = {
  open: "text-blue-400",
  partial: "text-warning-400",
  paid: "text-success-400",
  overdue: "text-error-400",
  cancelled: "text-muted-foreground",
};

const STATUS_STRIPE: Record<PayableStatus, string> = {
  open: "bg-blue-500",
  partial: "bg-warning-500",
  paid: "bg-success-500",
  overdue: "bg-error-500",
  cancelled: "bg-neutral-500",
};

// limite de títulos por chamada do lote (contrato da API)
const BATCH_MAX = 500;

type FilterStatus = PayableStatus | "";
type FilterOrigin = PayableOrigin | "";

const STATUS_OPTIONS = Object.entries(PAYABLE_STATUS_LABELS) as [PayableStatus, string][];
const ORIGIN_OPTIONS = Object.entries(PAYABLE_ORIGIN_LABELS) as [PayableOrigin, string][];

export default function ContasPagarPage(): React.ReactElement {
  const today = todayISO();
  const [search, setSearch] = React.useState("");
  const [status, setStatus] = React.useState<FilterStatus>("");
  const [origin, setOrigin] = React.useState<FilterOrigin>("");
  const [category, setCategory] = React.useState("");
  const [review, setReview] = React.useState(false);
  // mês do vencimento; "" = todos os meses. Escolher De/Até tira o mês, e vice-versa.
  const [month, setMonth] = React.useState(today.slice(0, 7));
  const [dueDateGte, setDueDateGte] = React.useState("");
  const [dueDateLte, setDueDateLte] = React.useState("");
  const [empresa, setEmpresa] = React.useState("");
  // celular: os filtros secundários ficam recolhidos
  const [filtersOpen, setFiltersOpen] = React.useState(false);
  const activeFilters = [status, category, origin, empresa, review, !month && (dueDateGte || dueDateLte)]
    .filter(Boolean).length;

  const debouncedSearch = useDebounce(search, 300);

  const filters: Record<string, string> = {};
  if (debouncedSearch) filters.search = debouncedSearch;
  if (status) filters.status = status;
  if (origin) filters.origin = origin;
  if (category) filters.category = category;
  if (review) filters.needs_review = "true";
  if (empresa) filters.empresa = empresa;
  if (month) {
    const range = monthRange(month);
    filters.due_date_gte = range.gte;
    filters.due_date_lte = range.lte;
  } else {
    if (dueDateGte) filters.due_date_gte = dueDateGte;
    if (dueDateLte) filters.due_date_lte = dueDateLte;
  }

  const { data, isLoading, isError } = usePayableDocuments(filters);
  const { data: summary, isLoading: isSummaryLoading } = usePayableSummary();
  const { data: categories } = usePayableCategories();
  const isManager = usePermission("MANAGER");
  const recordPayment = useRecordPayment();
  const cancelPayable = useCancelPayable();
  const payBatch = usePayBatch();
  const reopenBatch = useReopenBatch();

  const [payingDoc, setPayingDoc] = React.useState<PayableDocumentListItem | null>(null);
  const [cancellingDoc, setCancellingDoc] = React.useState<PayableDocumentListItem | null>(null);
  const [openMenu, setOpenMenu] = React.useState<string | null>(null);
  const [batchOpen, setBatchOpen] = React.useState(false);
  const [reopenOpen, setReopenOpen] = React.useState(false);

  const documents = React.useMemo(() => data?.results ?? [], [data]);

  // ── Seleção: em aberto (para pagar, guarda o saldo) e pagas (para reabrir) ──
  const [selection, setSelection] = React.useState<Selection>({});
  const [paidSel, setPaidSel] = React.useState<Record<string, string>>({});

  const lastLoad = React.useRef<{ key: string; ids: string[] }>({ key: "", ids: [] });
  const filterKey = JSON.stringify(filters);
  React.useEffect(() => {
    if (!data) return;
    const ids = data.results.map((d) => d.id);
    const previous = lastLoad.current;
    const gone = previous.key === filterKey ? previous.ids.filter((id) => !ids.includes(id)) : [];
    lastLoad.current = { key: filterKey, ids };
    setSelection((current) => reconcile(current, data.results, gone));
    setPaidSel((current) => {
      const next = { ...current };
      for (const d of data.results) if (d.id in next && d.status !== "paid") delete next[d.id];
      for (const id of gone) delete next[id];
      return next;
    });
  }, [data, filterKey]);

  const openCount = Object.keys(selection).length;
  const paidCount = Object.keys(paidSel).length;
  const openSummary = `${openCount} conta${openCount !== 1 ? "s" : ""} · ${brl.format(total(selection))}`;
  const paidSummary = `${paidCount} paga${paidCount !== 1 ? "s" : ""} · ${brl.format(total(paidSel))}`;
  const barVisible = isManager && openCount + paidCount > 0;

  const togglePaid = (doc: PayableDocumentListItem): void =>
    setPaidSel((current) => {
      const next = { ...current };
      if (doc.id in next) delete next[doc.id];
      else next[doc.id] = doc.amount_paid;
      return next;
    });

  const filteredSum = payableTotals(documents);
  const canCancel = (s: PayableStatus): boolean => s === "open" || s === "partial" || s === "overdue";

  const selectBox = (doc: PayableDocumentListItem): React.ReactElement | null => {
    if (!isManager) return null;
    const payable = hasBalance(doc);
    if (!payable && doc.status !== "paid") return <span className="w-6 shrink-0" />;
    return (
      <label className="-mx-2.5 -my-3 flex h-11 w-11 shrink-0 cursor-pointer items-center justify-center">
        <Checkbox
          checked={payable ? doc.id in selection : doc.id in paidSel}
          onCheckedChange={() =>
            payable ? setSelection((current) => toggle(current, doc)) : togglePaid(doc)
          }
          aria-label={`Selecionar conta de ${doc.supplier_name}`}
        />
      </label>
    );
  };

  const rowMenu = (doc: PayableDocumentListItem): React.ReactElement => (
    <div className="relative">
      <Button
        variant="ghost"
        size="icon-sm"
        type="button"
        aria-label={`Ações da conta de ${doc.supplier_name}`}
        onClick={() => setOpenMenu(openMenu === doc.id ? null : doc.id)}
      >
        &middot;&middot;&middot;
      </Button>
      {openMenu === doc.id && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpenMenu(null)} />
          <div className="absolute right-0 top-full mt-1 z-50 min-w-[140px] rounded-lg bg-popover border border-border shadow-lg py-1">
            {isManager && canCancel(doc.status) && (
              <button
                type="button"
                onClick={() => { setPayingDoc(doc); setOpenMenu(null); }}
                className="w-full text-left px-3 py-1.5 text-xs text-foreground/70 hover:bg-muted/50 transition-colors"
              >
                Pagar
              </button>
            )}
            {doc.status !== "cancelled" && (
              <Link
                href={`/financeiro/contas-pagar/${doc.id}/editar` as Route}
                className="block px-3 py-1.5 text-xs text-foreground/70 hover:bg-muted/50 transition-colors"
              >
                Editar
              </Link>
            )}
            {isManager && canCancel(doc.status) && (
              <button
                type="button"
                onClick={() => { setCancellingDoc(doc); setOpenMenu(null); }}
                className="w-full text-left px-3 py-1.5 text-xs text-error-400/80 hover:bg-muted/50 transition-colors"
              >
                Cancelar
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );

  const detailLine = (doc: PayableDocumentListItem): string =>
    [
      doc.description !== doc.supplier_name ? doc.description : "",
      doc.document_number ? `#${doc.document_number}` : "",
      doc.category_name ?? "",
      doc.origin !== "MAN" && doc.origin !== "IMP" ? PAYABLE_ORIGIN_LABELS[doc.origin] : "",
    ]
      .filter(Boolean)
      .join(" · ");

  const reviewTag = (doc: PayableDocumentListItem): React.ReactElement | null =>
    doc.needs_review ? (
      <span className="ml-2 shrink-0 text-[10px] font-semibold uppercase text-warning-400">
        conferir
      </span>
    ) : null;

  const renderRow = (doc: PayableDocumentListItem): React.ReactElement => {
    const st = displayStatus(doc, today);
    return (
      <div
        key={doc.id}
        className="grid grid-cols-[3fr_3fr_1fr_1fr_1fr_1fr_2.25rem] gap-3 px-5 py-3 items-center text-sm hover:bg-muted/30 transition-colors"
      >
        <div className="flex min-w-0 items-center gap-3">
          {selectBox(doc)}
          <Link
            href={`/financeiro/contas-pagar/${doc.id}` as Route}
            className="font-medium text-foreground truncate hover:underline"
          >
            {doc.supplier_name}
          </Link>
          {reviewTag(doc)}
        </div>
        <span className="min-w-0 truncate text-xs text-foreground/60">{detailLine(doc)}</span>
        <span className="text-right font-mono text-xs tabular-nums text-foreground">
          {formatBRL(doc.amount)}
        </span>
        <span className="text-right font-mono text-xs tabular-nums text-success-400">
          {formatBRL(doc.amount_paid)}
        </span>
        <span className="text-right font-mono text-xs tabular-nums font-semibold text-foreground">
          {formatBRL(doc.amount_remaining)}
        </span>
        <div>
          <FinanceiroStatusBadge status={st} labels={PAYABLE_STATUS_LABELS} colors={PAYABLE_STATUS_COLOR} />
        </div>
        {rowMenu(doc)}
      </div>
    );
  };

  const renderCard = (doc: PayableDocumentListItem): React.ReactElement => {
    const st = displayStatus(doc, today);
    return (
      <div key={doc.id} className="relative flex items-center gap-2 overflow-hidden rounded-[11px] bg-muted/50 py-2.5 pl-4 pr-3">
        <span className={cn("absolute inset-y-0 left-0 w-[3px]", STATUS_STRIPE[st])} />
        {selectBox(doc)}
        <div className="min-w-0 flex-1 space-y-0.5">
          <div className="flex min-w-0 items-center">
            <Link
              href={`/financeiro/contas-pagar/${doc.id}` as Route}
              className="truncate text-sm font-medium text-foreground"
            >
              {doc.supplier_name}
            </Link>
            {reviewTag(doc)}
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-2 text-xs">
            <span className="truncate text-muted-foreground">{detailLine(doc) || "—"}</span>
            <span className="text-right font-mono tabular-nums font-semibold text-foreground">
              {formatBRL(doc.amount)}
            </span>
          </div>
          <div className="grid grid-cols-[minmax(0,1fr)_96px] gap-2 text-xs">
            <span className={cn("font-medium", STATUS_TEXT[st])}>{PAYABLE_STATUS_LABELS[st]}</span>
            <span className="text-right font-mono tabular-nums text-muted-foreground">
              {doc.status === "partial" ? `resta ${formatBRL(doc.amount_remaining)}` : ""}
            </span>
          </div>
        </div>
        {rowMenu(doc)}
      </div>
    );
  };

  const days = groupPayablesByDay(documents);

  const dayHeader = (day: (typeof days)[number], mobile: boolean): React.ReactElement => {
    const payable = day.docs.filter(hasBalance);
    return (
      <div
        className={cn(
          "flex flex-wrap items-center gap-x-4 gap-y-1 text-xs",
          mobile ? "px-1 pt-2" : "bg-muted/40 px-5 py-2"
        )}
      >
        {isManager && payable.length > 0 && (
          <label className="-m-2.5 flex h-11 w-11 cursor-pointer items-center justify-center md:-my-3.5">
            <Checkbox
              checked={headerState(selection, day.docs)}
              onCheckedChange={() => setSelection((current) => toggleAll(current, day.docs))}
              aria-label={`Selecionar as contas em aberto de ${formatDate(day.day)}`}
            />
          </label>
        )}
        <span className={cn("font-semibold", day.day < today && day.totals.open > 0 ? "text-error-400" : "text-foreground")}>
          {formatDate(day.day)}
        </span>
        <span className="font-mono tabular-nums text-muted-foreground">
          total {formatBRL(day.totals.total)} · pago {formatBRL(day.totals.paid)} · aberto{" "}
          {formatBRL(day.totals.open)}
        </span>
      </div>
    );
  };

  const empty = isLoading ? null : isError ? (
    <div className="py-16 text-center text-sm text-error-400">
      Erro ao carregar as contas. Tente recarregar a página.
    </div>
  ) : documents.length === 0 ? (
    <div className="py-16 text-center text-sm text-muted-foreground">Nenhuma conta encontrada.</div>
  ) : null;

  return (
    <ErrorBoundary>
      {/* folga embaixo enquanto a barra de seleção existe: ela não cobre a última linha */}
      <div className={cn("space-y-5", barVisible && "pb-44 md:pb-20")}>
        <PageHeader
          title="Contas a Pagar"
          description={`${data?.count ?? "—"} conta${(data?.count ?? 0) !== 1 ? "s" : ""}`}
          actions={
            <Button asChild>
              <Link href={"/financeiro/contas-pagar/novo" as Route}>
                <PlusCircle className="h-4 w-4" />
                Nova conta
              </Link>
            </Button>
          }
        />

        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <SummaryCard
            label="Total em Aberto"
            value={summary ? formatBRL(summary.total_open) : "—"}
            iconBg="bg-muted/50"
            icon={<TrendingDown className="h-5 w-5 text-foreground/70" />}
            isLoading={isSummaryLoading}
          />
          <SummaryCard
            label="Total Vencido"
            value={summary ? formatBRL(summary.total_overdue) : "—"}
            iconBg="bg-error-500/10"
            icon={<AlertCircle className="h-5 w-5 text-error-400" />}
            isLoading={isSummaryLoading}
          />
          <SummaryCard
            label="Pago no Mês"
            value={summary ? formatBRL(summary.settled_this_month) : "—"}
            iconBg="bg-success-500/10"
            icon={<CheckCircle2 className="h-5 w-5 text-success-400" />}
            isLoading={isSummaryLoading}
          />
          <SummaryCard
            label="Vence Hoje"
            value={summary ? formatBRL(summary.due_today) : "—"}
            iconBg="bg-warning-500/10"
            icon={<Clock className="h-5 w-5 text-warning-400" />}
            isLoading={isSummaryLoading}
          />
        </div>

        <div className="flex flex-wrap gap-2">
          <NativeSelect
            value={month}
            onChange={(e) => {
              setMonth(e.target.value);
              setDueDateGte("");
              setDueDateLte("");
            }}
            className="w-auto"
            wrapperClassName="w-auto"
            aria-label="Mês do vencimento"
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
            aria-controls="filtros-contas-pagar"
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
            placeholder="Buscar fornecedor, descrição ou nº..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            className="w-60 max-md:min-w-0 max-md:basis-full"
          />
          {/* md:contents: no desktop os controles continuam na mesma linha dos demais */}
          <div
            id="filtros-contas-pagar"
            className={cn("w-full flex-wrap gap-2 md:contents", filtersOpen ? "flex" : "hidden")}
          >
            <NativeSelect
              value={status}
              onChange={(e) => setStatus(e.target.value as FilterStatus)}
              className="w-auto"
              wrapperClassName="w-auto"
              aria-label="Status"
            >
              <option value="">Todos os status</option>
              {STATUS_OPTIONS.map(([value, label]) => (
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
              aria-label="Categoria"
            >
              <option value="">Todas as categorias</option>
              {(categories ?? []).filter((c) => c.is_active).map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </NativeSelect>
            <NativeSelect
              value={origin}
              onChange={(e) => setOrigin(e.target.value as FilterOrigin)}
              className="w-auto"
              wrapperClassName="w-auto"
              aria-label="Origem"
            >
              <option value="">Todas as origens</option>
              {ORIGIN_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </NativeSelect>
            <EmpresaSelect value={empresa} onChange={setEmpresa} emptyLabel="Todos os CNPJs" />
            <label className="flex cursor-pointer items-center gap-2 px-1 text-xs text-muted-foreground">
              <Checkbox checked={review} onCheckedChange={(v) => setReview(v === true)} />
              Só para conferir
            </label>
            <div className="flex flex-wrap items-center gap-2">
              <span className="whitespace-nowrap text-xs text-muted-foreground">Venc. de</span>
              <DateField
                className="w-40"
                value={dueDateGte}
                onChange={(v) => {
                  setDueDateGte(v);
                  if (v) setMonth("");
                }}
              />
              <span className="whitespace-nowrap text-xs text-muted-foreground">até</span>
              <DateField
                className="w-40"
                value={dueDateLte}
                onChange={(v) => {
                  setDueDateLte(v);
                  if (v) setMonth("");
                }}
              />
            </div>
          </div>
        </div>

        {/* Celular: cards por dia */}
        <div className="md:hidden space-y-2">
          {isLoading && <FinanceiroTableSkeleton />}
          {empty}
          {!isLoading &&
            !isError &&
            days.map((day) => (
              <div key={day.day} className="space-y-2">
                {dayHeader(day, true)}
                {day.docs.map(renderCard)}
              </div>
            ))}
        </div>

        {/* Desktop: tabela por dia */}
        <ScrollFade className="hidden md:block rounded-md bg-muted/50 shadow-card">
          <div className="min-w-[880px]">
            <div className="grid grid-cols-[3fr_3fr_1fr_1fr_1fr_1fr_2.25rem] gap-3 px-5 py-2.5 bg-muted/30 border-b border-border text-xs font-semibold text-muted-foreground uppercase tracking-wide">
              <div className="flex items-center gap-3">
                {isManager && (
                  <span className="-m-2.5 flex h-11 w-11 items-center justify-center md:-my-3.5">
                    <Checkbox
                      checked={headerState(selection, documents)}
                      onCheckedChange={() => setSelection((current) => toggleAll(current, documents))}
                      disabled={!documents.some(hasBalance)}
                      aria-label="Selecionar todas as contas em aberto da lista"
                    />
                  </span>
                )}
                <span>Fornecedor</span>
              </div>
              <span>Descrição</span>
              <span className="text-right">Valor</span>
              <span className="text-right">Pago</span>
              <span className="text-right">Restante</span>
              <span>Status</span>
              <span></span>
            </div>
            {isLoading && <FinanceiroTableSkeleton />}
            {empty}
            {!isLoading && !isError && documents.length > 0 && (
              <div className="divide-y divide-white/5">
                {days.map((day) => (
                  <div key={day.day} className="divide-y divide-white/5">
                    {dayHeader(day, false)}
                    {day.docs.map(renderRow)}
                  </div>
                ))}
              </div>
            )}
          </div>
        </ScrollFade>

        {documents.length > 0 && (
          <div className="flex flex-wrap gap-x-4 gap-y-1 rounded-md bg-muted/50 px-5 py-3 font-mono text-xs tabular-nums text-muted-foreground">
            <span className="font-sans">
              {documents.length} conta{documents.length !== 1 ? "s" : ""} no filtro
            </span>
            <span>total {formatBRL(filteredSum.total)}</span>
            <span className="text-success-400">pago {formatBRL(filteredSum.paid)}</span>
            <span className="text-foreground">aberto {formatBRL(filteredSum.open)}</span>
          </div>
        )}
      </div>

      {/* Barra de seleção: fixa, acima da barra de abas no celular; deixa livre o botão flutuante */}
      {barVisible && (
        <div
          role="region"
          aria-label="Contas selecionadas"
          className="fixed bottom-[calc(4.5rem+env(safe-area-inset-bottom))] left-2 right-[76px] z-30 md:bottom-6 md:left-60 md:right-0 md:px-8"
        >
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-background/95 px-4 py-3 shadow-lg backdrop-blur">
            <p className="min-w-0 flex-1 font-mono text-sm font-semibold tabular-nums text-foreground">
              {openCount > 0 && <span className="block">{openSummary}</span>}
              {paidCount > 0 && <span className="block text-muted-foreground">{paidSummary}</span>}
              {openCount > BATCH_MAX && (
                <span className="block font-sans text-xs font-normal text-warning-400">
                  Máximo de {BATCH_MAX} contas por vez.
                </span>
              )}
            </p>
            <Button
              type="button"
              variant="ghost"
              onClick={() => {
                setSelection({});
                setPaidSel({});
              }}
            >
              Limpar
            </Button>
            {paidCount > 0 && (
              <Button type="button" variant="outline" onClick={() => setReopenOpen(true)}>
                Reabrir
              </Button>
            )}
            {openCount > 0 && (
              <Button
                type="button"
                className="max-md:w-full"
                disabled={openCount > BATCH_MAX}
                onClick={() => setBatchOpen(true)}
              >
                Pagar selecionadas
              </Button>
            )}
          </div>
        </div>
      )}

      <ReceiveBatchDialog
        verb="Pagar"
        noun="pagamento"
        count={openCount}
        summary={openSummary}
        open={batchOpen}
        onOpenChange={(open) => {
          if (payBatch.isPending) return;
          setBatchOpen(open);
          if (!open) payBatch.reset();
        }}
        onSubmit={(d) => {
          payBatch.mutate(
            {
              document_ids: Object.keys(selection),
              payment_date: d.receipt_date,
              payment_method: d.payment_method,
              bank_account: d.bank_account,
              notes: d.notes,
            },
            {
              onSuccess: (result) => {
                // o servidor paga pelo saldo de agora, que pode não ser o da tela
                if (Number(result.total) !== total(selection)) {
                  toast.warning(
                    `O saldo mudou desde a seleção: foram pagos ${brl.format(Number(result.total))}.`
                  );
                }
                setBatchOpen(false);
                setSelection({});
              },
            }
          );
        }}
        isPending={payBatch.isPending}
        isError={payBatch.isError}
        errorMessage={payBatch.error?.message}
      />
      <CancelDialog
        entityName={`${paidCount} conta${paidCount !== 1 ? "s" : ""} paga${paidCount !== 1 ? "s" : ""}`}
        amount={String(total(paidSel))}
        open={reopenOpen}
        onOpenChange={(open) => {
          if (reopenBatch.isPending) return;
          setReopenOpen(open);
          if (!open) reopenBatch.reset();
        }}
        onSubmit={(reason) => {
          reopenBatch.mutate(
            { document_ids: Object.keys(paidSel), reason },
            {
              onSuccess: () => {
                setReopenOpen(false);
                setPaidSel({});
              },
            }
          );
        }}
        isPending={reopenBatch.isPending}
        isError={reopenBatch.isError}
        errorMessage={reopenBatch.error?.message}
        title="Reabrir contas pagas"
        reasonLabel="Motivo *"
        submitLabel="Reabrir"
        pendingLabel="Reabrindo..."
      />
      <RecordPaymentDialog
        document={payingDoc}
        open={payingDoc !== null}
        onOpenChange={(open) => {
          if (!open) {
            setPayingDoc(null);
            recordPayment.reset();
          }
        }}
        onSubmit={(d) => {
          recordPayment.mutate(d, { onSuccess: () => setPayingDoc(null) });
        }}
        isPending={recordPayment.isPending}
        isError={recordPayment.isError}
        errorMessage={recordPayment.error?.message}
        title="Registrar Pagamento"
        submitLabel="Registrar Pagamento"
        amountLabel="Valor a pagar *"
      />
      <CancelDialog
        entityName={cancellingDoc?.supplier_name ?? ""}
        amount={cancellingDoc?.amount ?? "0"}
        open={cancellingDoc !== null}
        onOpenChange={(open) => {
          if (!open) {
            setCancellingDoc(null);
            cancelPayable.reset();
          }
        }}
        onSubmit={(reason) => {
          if (!cancellingDoc) return;
          cancelPayable.mutate(
            { id: cancellingDoc.id, reason },
            { onSuccess: () => setCancellingDoc(null) }
          );
        }}
        isPending={cancelPayable.isPending}
        isError={cancelPayable.isError}
        errorMessage={cancelPayable.error?.message}
      />
    </ErrorBoundary>
  );
}
