"use client";

/**
 * Nova conta a pagar: única, parcelada ou assinatura mensal, opcionalmente já paga.
 * Fornecedor é digitado (nome novo vira cadastro) e o código do boleto preenche valor e vencimento.
 */

import { EmpresaSelect } from "@/components/financeiro";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import React from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import type { Route } from "next";
import { ChevronLeft } from "lucide-react";
import { z } from "zod";
import { useCreatePayable, useCreatePayableInstallments } from "@/hooks/useFinanceiro";
import { useExpenseAccounts } from "@/hooks/useAccounting";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import type { PayableSeriesMode } from "@paddock/types";
import { DateField } from "@/components/ui/date-field";
import { formatDate, todayISO } from "@paddock/utils";
import { seriesPreview } from "../_lib/series";
import {
  AccountSuggestionHint,
  BoletoInput,
  CategorySelect,
  FormField,
  SupplierInput,
} from "../_components/form-parts";
import { PageHeader } from "@/components/ui/page-header";

const brl = new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" });

const schema = z.object({
  supplier_name: z.string().trim().min(1, "Informe o fornecedor"),
  amount: z
    .string()
    .min(1, "Informe o valor")
    .refine((v) => Number(v) > 0, { message: "Valor deve ser maior que zero" }),
  due_date: z.string().min(1, "Informe o vencimento"),
});

type Kind = "single" | "installments" | "subscription";

const KINDS: [Kind, string][] = [
  ["single", "Única"],
  ["installments", "Parcelada"],
  ["subscription", "Assinatura mensal"],
];

export default function NovoContaPagarPage(): React.ReactElement {
  const router = useRouter();
  const createPayable = useCreatePayable();
  const createSeries = useCreatePayableInstallments();
  const { data: expenseAccounts } = useExpenseAccounts();
  const today = todayISO();

  const [supplierName, setSupplierName] = React.useState("");
  const [barcode, setBarcode] = React.useState("");
  const [description, setDescription] = React.useState("");
  const [categoryId, setCategoryId] = React.useState("");
  const [expenseAccountId, setExpenseAccountId] = React.useState("");
  const [documentNumber, setDocumentNumber] = React.useState("");
  const [empresaId, setEmpresaId] = React.useState("");
  const [amount, setAmount] = React.useState("");
  const [dueDate, setDueDate] = React.useState("");
  const [competence, setCompetence] = React.useState(today);
  const [competenceTouched, setCompetenceTouched] = React.useState(false);
  const [kind, setKind] = React.useState<Kind>("single");
  // texto livre enquanto digita; o número vale preso entre o mínimo e o máximo
  const [countText, setCountText] = React.useState("2");
  const [amountIsTotal, setAmountIsTotal] = React.useState(true);
  const [paid, setPaid] = React.useState(false);
  const [paidOn, setPaidOn] = React.useState(today);
  const [notes, setNotes] = React.useState("");
  const [errors, setErrors] = React.useState<Record<string, string>>({});

  const setDue = (v: string): void => {
    setDueDate(v);
    // competência acompanha o vencimento até o usuário mexer nela
    if (!competenceTouched && v) setCompetence(v);
    setErrors((p) => ({ ...p, due_date: "" }));
  };

  const maxCount = kind === "subscription" ? 120 : 360;
  const minCount = kind === "subscription" ? 1 : 2;
  const count = Math.max(minCount, Math.min(maxCount, parseInt(countText, 10) || minCount));
  const mode: PayableSeriesMode =
    kind === "subscription" ? "subscription" : amountIsTotal ? "total" : "per_installment";
  const preview = kind === "single" ? [] : seriesPreview(Number(amount) || 0, count, dueDate, mode);

  const isSaving = createPayable.isPending || createSeries.isPending;
  const saveError = createPayable.error?.message || createSeries.error?.message;

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();
    const parsed = schema.safeParse({ supplier_name: supplierName, amount, due_date: dueDate });
    if (!parsed.success) {
      const next: Record<string, string> = {};
      for (const issue of parsed.error.issues) next[String(issue.path[0])] = issue.message;
      setErrors(next);
      return;
    }
    if (paid && !paidOn) {
      setErrors({ paid_on: "Informe a data do pagamento" });
      return;
    }
    const payload = {
      supplier_name: parsed.data.supplier_name,
      description: description.trim() || undefined,
      amount: Number(amount).toFixed(2),
      due_date: dueDate,
      competence_date: competence || dueDate,
      document_number: documentNumber.trim() || undefined,
      category_id: categoryId || null,
      expense_account_id: expenseAccountId || null,
      barcode: barcode.replace(/\D/g, "") || undefined,
      paid_on: paid ? paidOn : null,
      notes: notes.trim() || undefined,
      empresa_id: empresaId || null,
    };
    const onSuccess = (): void => router.push("/financeiro/contas-pagar" as Route);
    if (kind === "single") createPayable.mutate(payload, { onSuccess });
    else createSeries.mutate({ ...payload, num_parcelas: count, mode }, { onSuccess });
  };

  return (
    <ErrorBoundary>
      <div className="max-w-2xl space-y-5 pb-24 md:pb-0">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Link href={"/financeiro" as Route} className="hover:text-primary transition-colors">
            Financeiro
          </Link>
          <span>/</span>
          <Link
            href={"/financeiro/contas-pagar" as Route}
            className="flex items-center gap-1 hover:text-primary transition-colors"
          >
            <ChevronLeft className="h-4 w-4" />
            Contas a Pagar
          </Link>
          <span>/</span>
          <span className="text-foreground">Nova conta</span>
        </div>

        <PageHeader title="Nova conta a pagar" />

        <form onSubmit={handleSubmit} className="space-y-5">
          <section className="space-y-4 rounded-md bg-muted/50 p-4 shadow-card md:p-5">
            <BoletoInput
              value={barcode}
              onChange={setBarcode}
              onRead={(valor, venc) => {
                if (valor !== null) setAmount(valor.toFixed(2));
                if (venc) setDue(venc);
              }}
              onBeneficiario={(nome) => setSupplierName((atual) => atual || nome)}
              onDocumento={(documento, parcela, parcelas) => {
                if (documento) setDocumentNumber((atual) => atual || documento);
                // o boleto diz o total: as que faltam viram parcelas, cada uma com este valor
                const faltam = parcela && parcelas ? parcelas - parcela + 1 : 0;
                if (faltam >= 2) {
                  setKind("installments");
                  setCountText(String(faltam));
                  setAmountIsTotal(false);
                } else if (parcelas) setKind("single");
              }}
            />
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <div className="md:col-span-2">
                <FormField label="Fornecedor *" error={errors.supplier_name}>
                  <SupplierInput
                    value={supplierName}
                    onChange={(v) => {
                      setSupplierName(v);
                      setErrors((p) => ({ ...p, supplier_name: "" }));
                    }}
                  />
                </FormField>
              </div>
              <FormField label="Valor *" error={errors.amount}>
                <Input
                  type="number"
                  step="0.01"
                  min="0.01"
                  inputMode="decimal"
                  value={amount}
                  onChange={(e) => {
                    setAmount(e.target.value);
                    setErrors((p) => ({ ...p, amount: "" }));
                  }}
                  placeholder="0,00"
                />
              </FormField>
              <FormField label="Vencimento *" error={errors.due_date}>
                <DateField value={dueDate} onChange={setDue} />
              </FormField>
              <FormField label="Categoria">
                <CategorySelect value={categoryId} onChange={setCategoryId} />
              </FormField>
              <EmpresaSelect label="CNPJ" value={empresaId} onChange={setEmpresaId} emptyLabel="Escolha o CNPJ" />
              <FormField label="Nº do documento">
                <Input
                  value={documentNumber}
                  onChange={(e) => setDocumentNumber(e.target.value)}
                  placeholder="Ex: NF 123456"
                />
              </FormField>
              <div className="md:col-span-2">
                <FormField label="Descrição">
                  <Input
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="Em branco, fica o nome do fornecedor"
                  />
                </FormField>
              </div>
            </div>
          </section>

          <section className="space-y-4 rounded-md bg-muted/50 p-4 shadow-card md:p-5">
            <div className="flex flex-wrap gap-2" role="radiogroup" aria-label="Tipo da conta">
              {KINDS.map(([value, label]) => (
                <Button
                  variant={kind === value ? "secondary" : "ghost"}
                  key={value}
                  type="button"
                  role="radio"
                  aria-checked={kind === value}
                  onClick={() => setKind(value)}
                >
                  {label}
                </Button>
              ))}
            </div>
            {kind !== "single" && (
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <FormField label={kind === "subscription" ? "Quantos meses" : "Parcelas"}>
                  <Input
                    type="number"
                    min={minCount}
                    max={maxCount}
                    value={countText}
                    onChange={(e) => setCountText(e.target.value)}
                    onBlur={() => setCountText(String(count))}
                  />
                </FormField>
                {kind === "installments" && (
                  <FormField label="O valor informado é">
                    <NativeSelect
                      value={amountIsTotal ? "total" : "each"}
                      onChange={(e) => setAmountIsTotal(e.target.value === "total")}
                    >
                      <option value="total">o total (divide nas parcelas)</option>
                      <option value="each">de cada parcela</option>
                    </NativeSelect>
                  </FormField>
                )}
              </div>
            )}
            {preview.length > 0 && (
              <div className="max-h-56 overflow-y-auto rounded-md bg-background/40 px-3 py-2 font-mono text-xs tabular-nums">
                {preview.map((p) => (
                  <div key={p.n} className="grid grid-cols-[48px_minmax(0,1fr)_96px] gap-2 py-0.5">
                    <span className="text-muted-foreground">
                      {p.n}/{count}
                    </span>
                    <span className="text-muted-foreground">{formatDate(p.vencimento)}</span>
                    <span className="text-right text-foreground">{brl.format(p.valor)}</span>
                  </div>
                ))}
              </div>
            )}
            <label className="flex cursor-pointer items-center gap-2 text-sm text-foreground">
              <Checkbox checked={paid} onCheckedChange={(v) => setPaid(v === true)} />
              Já está paga{kind !== "single" ? " (só a primeira)" : ""}
            </label>
            {paid && (
              <FormField label="Pago em *" error={errors.paid_on}>
                <DateField value={paidOn} onChange={setPaidOn} />
              </FormField>
            )}
          </section>

          <details className="rounded-md bg-muted/50 p-4 shadow-card md:p-5">
            <summary className="cursor-pointer text-sm font-medium text-foreground">
              Mais detalhes (competência, contabilidade, observações)
            </summary>
            <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-2">
              <FormField label="Competência">
                <DateField
                  value={competence}
                  onChange={(v) => {
                    setCompetence(v);
                    setCompetenceTouched(true);
                  }}
                />
              </FormField>
              <div className="md:col-span-2">
                <FormField label="Conta contábil">
                  <NativeSelect value={expenseAccountId} onChange={(e) => setExpenseAccountId(e.target.value)}>
                    <option value="">Da categoria, ou não classificar agora</option>
                    {(expenseAccounts ?? []).map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        {acc.code} — {acc.name}
                      </option>
                    ))}
                  </NativeSelect>
                </FormField>
                <AccountSuggestionHint
                  description={description || supplierName}
                  selectedId={expenseAccountId}
                  onApply={setExpenseAccountId}
                />
              </div>
              <div className="md:col-span-2">
                <FormField label="Observações">
                  <textarea
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    rows={3}
                    className="w-full resize-none rounded-md border border-border bg-muted/50 px-3 py-2 text-base md:text-sm focus:outline-none focus:ring-2 focus:ring-primary"
                  />
                </FormField>
              </div>
            </div>
          </details>

          {saveError && (
            <p role="alert" className="rounded-md bg-error-500/10 px-4 py-3 text-sm text-error-400">
              {saveError}
            </p>
          )}

          <div className="flex items-center justify-end gap-3">
            <Button asChild variant="ghost">
              <Link href={"/financeiro/contas-pagar" as Route}>
                Cancelar
              </Link>
            </Button>
            <Button type="submit" disabled={isSaving}>
              {isSaving
                ? "Salvando..."
                : kind === "single"
                  ? "Salvar conta"
                  : `Criar ${count} conta${count !== 1 ? "s" : ""}`}
            </Button>
          </div>
        </form>
      </div>
    </ErrorBoundary>
  );
}
