"use client";

/**
 * Detalhe de Titulo a Pagar — historico de pagamentos e acoes.
 * Sprint 14 — refatorado S2-T3 para usar componentes compartilhados.
 */

import { Button } from "@/components/ui/button";
import React from "react";
import { useParams } from "next/navigation";
import Link from "next/link";
import type { Route } from "next";
import { FileText, User, Calendar, DollarSign } from "lucide-react";
import { Breadcrumb } from "@/components/ui/breadcrumb";
import {
  usePayableDocument,
  useRecordPayment,
  useCancelPayable,
  useReversePayment,
} from "@/hooks/useFinanceiro";
import { usePermission } from "@/hooks/usePermission";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Skeleton } from "@/components/ui/skeleton";
import {
  RecordPaymentDialog,
  CancelDialog,
  FinanceiroStatusBadge,
} from "@/components/financeiro";
import type { PaymentMethod } from "@paddock/types";
import {
  PAYABLE_STATUS_LABELS,
  PAYABLE_STATUS_COLOR,
  PAYABLE_ORIGIN_LABELS,
  PAYMENT_METHOD_LABELS,
} from "@paddock/types";
import { formatDate, formatDateTime } from "@paddock/utils";

// ── Formatting helpers ────────────────────────────────────────────────────────

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

function formatBRL(value: string): string {
  return brl.format(Number(value));
}

// ── Summary card ─────────────────────────────────────────────────────────────

interface ValueCardProps {
  label: string;
  value: string;
  icon: React.ReactNode;
  iconBg: string;
  highlight?: boolean;
}

function ValueCard({
  label,
  value,
  icon,
  iconBg,
  highlight = false,
}: ValueCardProps): React.ReactElement {
  return (
    <div className="rounded-md bg-muted/50 shadow-card p-4 flex items-start gap-3">
      <div
        className={`flex h-9 w-9 items-center justify-center rounded-md shrink-0 ${iconBg}`}
      >
        {icon}
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-xs text-muted-foreground font-medium">{label}</p>
        <p
          className={`text-lg font-bold mt-0.5 ${
            highlight ? "text-primary/80" : "text-foreground"
          }`}
        >
          {value}
        </p>
      </div>
    </div>
  );
}

// ── Page skeleton ──────────────────────────────────────────────────────────────

function PageSkeleton(): React.ReactElement {
  return (
    <div className="space-y-5">
      <Skeleton className="h-5 w-64" />
      <div className="rounded-md bg-muted/50 shadow-card p-5 space-y-3">
        <Skeleton className="h-7 w-72" />
        <Skeleton className="h-4 w-48" />
      </div>
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-20 rounded-md" />
        ))}
      </div>
      <Skeleton className="h-48 rounded-md" />
    </div>
  );
}

// ── Page ──────────────────────────────────────────────────────────────────────

export default function ContaPagarDetailPage(): React.ReactElement {
  const params = useParams();
  const id = typeof params.id === "string" ? params.id : "";

  const { data: doc, isLoading, isError, error } = usePayableDocument(id);
  const isManager = usePermission("MANAGER");
  const recordPayment = useRecordPayment();
  const cancelPayable = useCancelPayable();
  const reversePayment = useReversePayment();
  const [reversingId, setReversingId] = React.useState<string | null>(null);

  const [payDialogOpen, setPayDialogOpen] = React.useState(false);
  const [cancelDialogOpen, setCancelDialogOpen] = React.useState(false);

  const canPay =
    isManager &&
    doc !== undefined &&
    doc.status !== "paid" &&
    doc.status !== "cancelled";

  const canCancel =
    doc !== undefined &&
    (doc.status === "open" || doc.status === "partial" || doc.status === "overdue");

  if (isLoading) return <PageSkeleton />;

  if (isError || doc === undefined) {
    return (
      <div className="rounded-md bg-error-500/10 border border-error-500/20 px-5 py-4 text-sm text-error-400">
        {error?.message ?? "Nao foi possivel carregar o titulo."}
      </div>
    );
  }

  const paymentMethods = Object.entries(PAYMENT_METHOD_LABELS) as [
    PaymentMethod,
    string,
  ][];

  return (
    <ErrorBoundary>
      <div className="space-y-5">
        {/* Breadcrumb */}
        <Breadcrumb
          items={[
            { label: "Financeiro", href: "/financeiro" },
            { label: "Contas a Pagar", href: "/financeiro/contas-pagar" },
            { label: `Titulo #${doc.document_number || id}` },
          ]}
        />

        {/* Header card */}
        <div className="rounded-md bg-muted/50 shadow-card p-5">
          <div className="flex flex-col md:flex-row md:items-start md:justify-between gap-4">
            <div className="space-y-1 min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h1 className="page-title truncate">
                  {doc.description}
                </h1>
                <FinanceiroStatusBadge
                  status={doc.status}
                  labels={PAYABLE_STATUS_LABELS}
                  colors={PAYABLE_STATUS_COLOR}
                />
              </div>
              <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted-foreground">
                {doc.document_number && (
                  <span className="flex items-center gap-1">
                    <FileText className="h-3.5 w-3.5" />
                    {doc.document_number}
                  </span>
                )}
                <span className="flex items-center gap-1">
                  <User className="h-3.5 w-3.5" />
                  {doc.supplier_name}
                </span>
                <span className="flex items-center gap-1">
                  <Calendar className="h-3.5 w-3.5" />
                  Vence em {formatDate(doc.due_date)}
                </span>
                <span className="text-xs text-muted-foreground">
                  {PAYABLE_ORIGIN_LABELS[doc.origin]}
                </span>
              </div>
              {(doc.category_name || doc.empresa_nome) && (
                <p className="text-xs text-muted-foreground">
                  {[doc.category_name, doc.empresa_nome].filter(Boolean).join(" · ")}
                </p>
              )}
              {doc.barcode && (
                <p className="break-all font-mono text-xs text-foreground/70">{doc.barcode}</p>
              )}
              {doc.notes && (
                <p className="text-xs text-muted-foreground pt-1">{doc.notes}</p>
              )}
            </div>

            {/* Actions */}
            <div className="flex flex-wrap items-center gap-2 shrink-0">
              {doc.status !== "cancelled" && (
                <Button asChild variant="outline">
                  <Link href={`/financeiro/contas-pagar/${doc.id}/editar` as Route}>Editar</Link>
                </Button>
              )}
              {canPay && (
                <Button
                  type="button"
                  onClick={() => setPayDialogOpen(true)}
                >
                  Registrar Pagamento
                </Button>
              )}
              {canCancel && isManager && (
                <button
                  type="button"
                  onClick={() => setCancelDialogOpen(true)}
                  className="rounded-md border border-error-500/20 bg-error-500/10 px-4 py-2 text-sm font-medium text-error-400 hover:bg-error-500/20 transition-colors"
                >
                  Cancelar Titulo
                </button>
              )}
            </div>
          </div>

          {doc.needs_review && (
            <div className="mt-3 rounded-md bg-warning-500/10 px-4 py-2.5 text-xs text-warning-400">
              Conta criada pela nota recebida sem vencimento definido: confira valor e vencimento e
              salve em Editar.
            </div>
          )}
          {doc.cancelled_at && (
            <div className="mt-3 rounded-md bg-muted/30 border border-border px-4 py-2.5 text-xs text-foreground/60">
              <span className="font-medium">Cancelado em</span>{" "}
              {formatDateTime(doc.cancelled_at)}
              {doc.cancel_reason && (
                <> — <span className="italic">{doc.cancel_reason}</span></>
              )}
            </div>
          )}
        </div>

        {/* Summary cards */}
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <ValueCard
            label="Valor Original"
            value={formatBRL(doc.amount)}
            iconBg="bg-muted/50"
            icon={<DollarSign className="h-4 w-4 text-foreground/70" />}
          />
          <ValueCard
            label="Valor Pago"
            value={formatBRL(doc.amount_paid)}
            iconBg="bg-success-500/10"
            icon={<DollarSign className="h-4 w-4 text-success-400" />}
          />
          <ValueCard
            label="Saldo Restante"
            value={formatBRL(doc.amount_remaining)}
            iconBg="bg-warning-500/10"
            icon={<DollarSign className="h-4 w-4 text-warning-400" />}
            highlight={parseFloat(doc.amount_remaining) > 0}
          />
          <ValueCard
            label="Vencimento"
            value={formatDate(doc.due_date)}
            iconBg="bg-muted/50"
            icon={<Calendar className="h-4 w-4 text-muted-foreground" />}
          />
        </div>

        {/* Payment history */}
        <div className="rounded-md bg-muted/50 shadow-card overflow-hidden">
          <div className="px-5 py-3.5 border-b border-border">
            <h2 className="text-sm font-semibold text-foreground">
              Historico de Pagamentos
            </h2>
          </div>

          {doc.payments.length === 0 ? (
            <div className="py-12 text-center text-sm text-muted-foreground">
              Nenhum pagamento registrado ainda.
            </div>
          ) : (
            <>
              {/* Table header */}
              <div className="hidden md:grid grid-cols-[1fr_1fr_1.5fr_2fr_6rem] gap-4 px-5 py-2.5 bg-muted/30 border-b border-border text-xs font-semibold text-muted-foreground uppercase tracking-wide">
                <span>Data</span>
                <span className="text-right">Valor</span>
                <span>Forma</span>
                <span>Observacoes</span>
                <span></span>
              </div>
              <div className="divide-y divide-white/5">
                {doc.payments.map((payment) => {
                  const methodLabel =
                    paymentMethods.find(([v]) => v === payment.payment_method)?.[1] ??
                    (payment.payment_method === "other" ? "Não informada" : payment.payment_method);
                  return (
                    <div
                      key={payment.id}
                      className={`grid grid-cols-1 md:grid-cols-[1fr_1fr_1.5fr_2fr_6rem] gap-4 px-5 py-3.5 items-center text-sm ${
                        payment.is_active ? "" : "opacity-50"
                      }`}
                    >
                      <span className="text-foreground/70">
                        {formatDate(payment.payment_date)}
                      </span>
                      <span className="text-right font-mono font-semibold text-foreground">
                        {formatBRL(payment.amount)}
                      </span>
                      <span className="text-foreground/60">{methodLabel}</span>
                      <span className="text-muted-foreground truncate">
                        {payment.is_active
                          ? payment.notes || (payment.imported ? "Importado do findscar" : "—")
                          : `Estornado${payment.reverse_reason ? `: ${payment.reverse_reason}` : ""}`}
                      </span>
                      <span className="md:text-right">
                        {isManager && payment.is_active && (
                          <button
                            type="button"
                            onClick={() => setReversingId(payment.id)}
                            className="text-xs text-error-400/80 hover:underline"
                          >
                            Estornar
                          </button>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            </>
          )}
        </div>
      </div>

      {/* Dialogs */}
      {canPay && (
        <RecordPaymentDialog
          document={{
            id: doc.id,
            amount_remaining: doc.amount_remaining,
            supplier_name: doc.supplier_name,
            description: doc.description,
          }}
          open={payDialogOpen}
          onOpenChange={setPayDialogOpen}
          onSubmit={(data) => {
            recordPayment.mutate(data, {
              onSuccess: () => setPayDialogOpen(false),
            });
          }}
          isPending={recordPayment.isPending}
          isError={recordPayment.isError}
          errorMessage={recordPayment.error?.message}
        />
      )}
      <CancelDialog
        entityName={doc.supplier_name}
        amount={doc.payments.find((p) => p.id === reversingId)?.amount ?? "0"}
        open={reversingId !== null}
        onOpenChange={(open) => {
          if (!open) {
            setReversingId(null);
            reversePayment.reset();
          }
        }}
        onSubmit={(reason) => {
          if (!reversingId) return;
          reversePayment.mutate(
            { documentId: doc.id, paymentId: reversingId, reason },
            { onSuccess: () => setReversingId(null) }
          );
        }}
        isPending={reversePayment.isPending}
        isError={reversePayment.isError}
        errorMessage={reversePayment.error?.message}
        title="Estornar pagamento"
        reasonLabel="Motivo do estorno *"
        submitLabel="Estornar"
        pendingLabel="Estornando..."
      />
      {canCancel && isManager && (
        <CancelDialog
          entityName={doc.supplier_name}
          amount={doc.amount}
          open={cancelDialogOpen}
          onOpenChange={setCancelDialogOpen}
          onSubmit={(reason) => {
            cancelPayable.mutate(
              { id: doc.id, reason },
              { onSuccess: () => setCancelDialogOpen(false) }
            );
          }}
          isPending={cancelPayable.isPending}
          isError={cancelPayable.isError}
          errorMessage={cancelPayable.error?.message}
        />
      )}
    </ErrorBoundary>
  );
}
