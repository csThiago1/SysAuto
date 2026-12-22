"use client";

/** Editar conta a pagar. Salvar tira a marca de "conferir" da conta criada pela nota. */

import React from "react";
import { useParams, useRouter } from "next/navigation";
import Link from "next/link";
import type { Route } from "next";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { Skeleton } from "@/components/ui/skeleton";
import { DateField } from "@/components/ui/date-field";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { usePayableDocument, useUpdatePayable } from "@/hooks/useFinanceiro";
import { useExpenseAccounts } from "@/hooks/useAccounting";
import type { PayableDocument } from "@paddock/types";
import { BoletoInput, CategorySelect, FormField, SupplierInput } from "../../_components/form-parts";
import { PageHeader } from "@/components/ui/page-header";

function EditForm({ doc }: { doc: PayableDocument }): React.ReactElement {
  const router = useRouter();
  const update = useUpdatePayable();
  const { data: expenseAccounts } = useExpenseAccounts();
  const [f, setF] = React.useState({
    supplier: doc.supplier_name,
    barcode: doc.barcode,
    amount: doc.amount,
    due_date: doc.due_date,
    competence_date: doc.competence_date,
    category: doc.category ?? "",
    document_number: doc.document_number,
    description: doc.description,
    expense_account: doc.expense_account ?? "",
    notes: doc.notes,
  });
  const set = (k: keyof typeof f) => (v: string) => setF((p) => ({ ...p, [k]: v }));
  const back = `/financeiro/contas-pagar/${doc.id}` as Route;

  const invalid = !f.supplier.trim() || !(Number(f.amount) > 0) || !f.due_date;

  const submit = (e: React.FormEvent): void => {
    e.preventDefault();
    if (invalid) return;
    update.mutate(
      {
        id: doc.id,
        ...(f.supplier.trim() !== doc.supplier_name ? { new_supplier_name: f.supplier.trim() } : {}),
        barcode: f.barcode.replace(/\D/g, ""),
        amount: Number(f.amount).toFixed(2),
        due_date: f.due_date,
        competence_date: f.competence_date || f.due_date,
        category: f.category || null,
        document_number: f.document_number,
        description: f.description.trim() || f.supplier.trim(),
        expense_account: f.expense_account || null,
        notes: f.notes,
      },
      { onSuccess: () => router.push(back) }
    );
  };

  return (
    <form onSubmit={submit} className="space-y-5">
      <section className="space-y-4 rounded-md bg-muted/50 p-4 shadow-card md:p-5">
        <BoletoInput
          value={f.barcode}
          onChange={set("barcode")}
          docId={doc.id}
          onRead={(valor, venc) => {
            if (valor !== null) set("amount")(valor.toFixed(2));
            if (venc) set("due_date")(venc);
          }}
        />
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          <div className="md:col-span-2">
            <FormField label="Fornecedor *">
              <SupplierInput value={f.supplier} onChange={set("supplier")} />
            </FormField>
          </div>
          <FormField label="Valor *">
            <Input
              type="number"
              step="0.01"
              min="0.01"
              inputMode="decimal"
              value={f.amount}
              onChange={(e) => set("amount")(e.target.value)}
            />
          </FormField>
          <FormField label="Vencimento *">
            <DateField value={f.due_date} onChange={set("due_date")} />
          </FormField>
          <FormField label="Categoria">
            <CategorySelect value={f.category} onChange={set("category")} />
          </FormField>
          <FormField label="Nº do documento">
            <Input value={f.document_number} onChange={(e) => set("document_number")(e.target.value)} />
          </FormField>
          <div className="md:col-span-2">
            <FormField label="Descrição">
              <Input value={f.description} onChange={(e) => set("description")(e.target.value)} />
            </FormField>
          </div>
          <FormField label="Competência">
            <DateField value={f.competence_date} onChange={set("competence_date")} />
          </FormField>
          <FormField label="Conta contábil">
            <NativeSelect value={f.expense_account} onChange={(e) => set("expense_account")(e.target.value)}>
              <option value="">Não classificada</option>
              {(expenseAccounts ?? []).map((acc) => (
                <option key={acc.id} value={acc.id}>
                  {acc.code} — {acc.name}
                </option>
              ))}
            </NativeSelect>
          </FormField>
          <div className="md:col-span-2">
            <FormField label="Observações">
              <textarea
                value={f.notes}
                onChange={(e) => set("notes")(e.target.value)}
                rows={3}
                className="w-full resize-none rounded-md border border-border bg-muted/50 px-3 py-2 text-base md:text-sm focus:outline-none focus:ring-2 focus:ring-primary"
              />
            </FormField>
          </div>
        </div>
      </section>
      {update.error && (
        <p role="alert" className="rounded-md bg-error-500/10 px-4 py-3 text-sm text-error-400">
          {update.error.message}
        </p>
      )}
      <div className="flex items-center justify-end gap-3">
        <Button asChild variant="ghost">
          <Link href={back}>
            Cancelar
          </Link>
        </Button>
        <Button type="submit" disabled={update.isPending || invalid}>
          {update.isPending ? "Salvando..." : "Salvar"}
        </Button>
      </div>
    </form>
  );
}

export default function EditarContaPagarPage(): React.ReactElement {
  const params = useParams();
  const id = typeof params.id === "string" ? params.id : "";
  const { data: doc, isLoading, isError } = usePayableDocument(id);

  return (
    <ErrorBoundary>
      <div className="max-w-2xl space-y-5 pb-24 md:pb-0">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Link href={"/financeiro/contas-pagar" as Route} className="hover:text-primary transition-colors">
            Contas a Pagar
          </Link>
          <span>/</span>
          <span className="text-foreground">Editar conta</span>
        </div>
        <PageHeader title="Editar conta a pagar" />
        {isLoading ? (
          <Skeleton className="h-96 rounded-md" />
        ) : isError || !doc ? (
          <p className="rounded-md bg-error-500/10 px-4 py-3 text-sm text-error-400">
            Não foi possível carregar a conta.
          </p>
        ) : (
          <EditForm doc={doc} />
        )}
      </div>
    </ErrorBoundary>
  );
}
