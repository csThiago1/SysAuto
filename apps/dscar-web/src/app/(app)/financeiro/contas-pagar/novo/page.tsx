"use client";

/**
 * Novo Título a Pagar — Formulário de criação.
 * Sprint 14
 */

import { EmpresaSelect } from "@/components/financeiro";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { NativeSelect } from "@/components/ui/native-select";
import React from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import type { Route } from "next";
import { ChevronLeft } from "lucide-react";
import { z } from "zod";
import { useCreatePayable, useCreatePayableInstallments, useSuppliers } from "@/hooks/useFinanceiro";
import { useAccountSuggestion, useExpenseAccounts } from "@/hooks/useAccounting";
import { useDebounce } from "@/hooks/useDebounce";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import type { PayableOrigin } from "@paddock/types";
import { PAYABLE_ORIGIN_LABELS } from "@paddock/types";
import { DateField } from "@/components/ui/date-field"
import { todayISO } from "@paddock/utils";

// ── Zod schema ────────────────────────────────────────────────────────────────

const PAYABLE_ORIGINS = ["MAN", "FOLHA", "NFE_E", "AUTO"] as const;

const payableSchema = z.object({
  supplier_id: z.string().min(1, "Fornecedor obrigatório"),
  description: z.string().min(1, "Descrição obrigatória"),
  amount: z
    .string()
    .min(1, "Valor obrigatório")
    .refine((v) => parseFloat(v) > 0, { message: "Valor deve ser maior que zero" }),
  due_date: z.string().min(1, "Data de vencimento obrigatória"),
  competence_date: z.string().min(1, "Data de competência obrigatória"),
  document_number: z.string().optional(),
  origin: z.enum(PAYABLE_ORIGINS).optional(),
  expense_account_id: z.string().optional(),
  notes: z.string().optional(),
});

type FormDraft = {
  supplier_id: string;
  description: string;
  amount: string;
  due_date: string;
  competence_date: string;
  document_number: string;
  origin: string;
  expense_account_id: string;
  notes: string;
};

type FormErrors = Partial<Record<keyof FormDraft, string>>;

// ── FormField helper ──────────────────────────────────────────────────────────

interface FormFieldProps {
  label: string;
  error?: string;
  children: React.ReactNode;
}

function FormField({ label, error, children }: FormFieldProps): React.ReactElement {
  return (
    <div className="flex flex-col gap-1.5">
      <Label className="text-xs font-medium text-foreground/70">{label}</Label>
      {children}
      {error && <p className="text-xs text-error-400">{error}</p>}
    </div>
  );
}

// ── Installment preview helper ────────────────────────────────────────────────

function computeInstallments(
  total: number,
  numParcelas: number,
  dueDate: string,
  intervalDays: number
): Array<{ parcela: number; valor: string; vencimento: string }> {
  if (numParcelas < 2 || total <= 0 || !dueDate) return [];
  const valorParcela = Math.floor((total / numParcelas) * 100) / 100;
  const valorUltima = Math.round((total - valorParcela * (numParcelas - 1)) * 100) / 100;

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

// ── Page ──────────────────────────────────────────────────────────────────────

const ORIGIN_OPTIONS = Object.entries(PAYABLE_ORIGIN_LABELS) as [
  PayableOrigin,
  string,
][];

/**
 * Sugestão de conta contábil a partir da descrição.
 *
 * Nunca preenche sozinha: mostra a sugestão e espera o clique. Some quando a
 * conta já está escolhida ou quando não há sugestão — sem estado de erro,
 * porque LLM fora do ar é ausência de sugestão, não falha do formulário.
 */
function AccountSuggestionHint({
  description,
  selectedId,
  onApply,
}: {
  description: string;
  selectedId: string;
  onApply: (accountId: string) => void;
}): React.ReactElement | null {
  const debounced = useDebounce(description, 600);
  const { data: suggestion } = useAccountSuggestion(debounced);

  if (!suggestion || suggestion.account_id === selectedId) return null;

  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
      <span className="text-muted-foreground">Sugestão:</span>
      <span className="font-medium text-foreground">
        {suggestion.code} — {suggestion.name}
      </span>
      <button
        type="button"
        onClick={() => onApply(suggestion.account_id)}
        className="rounded-md border border-primary px-2 py-0.5 font-medium text-primary transition-colors hover:bg-primary/10"
      >
        Aplicar
      </button>
    </div>
  );
}

export default function NovoContaPagarPage(): React.ReactElement {
  const router = useRouter();
  const createPayable = useCreatePayable();
  const createInstallments = useCreatePayableInstallments();
  const { data: suppliersData, isLoading: loadingSuppliers } = useSuppliers();
  const { data: expenseAccounts } = useExpenseAccounts();

  const todayStr = todayISO();

  const [form, setForm] = React.useState<FormDraft>({
    supplier_id: "",
    description: "",
    amount: "",
    due_date: "",
    competence_date: todayStr,
    document_number: "",
    origin: "MAN",
    expense_account_id: "",
    notes: "",
  });

  // Installment state
  const [numParcelas, setNumParcelas] = React.useState(1);
  const [empresaId, setEmpresaId] = React.useState("");
  const [intervalDays, setIntervalDays] = React.useState(30);

  const [errors, setErrors] = React.useState<FormErrors>({});

  const setField = <K extends keyof FormDraft>(key: K, value: string): void => {
    setForm((p) => {
      const updated = { ...p, [key]: value };
      // sync competence_date to due_date if user hasn't changed it manually
      if (key === "due_date" && p.competence_date === p.due_date) {
        updated.competence_date = value;
      }
      return updated;
    });
    setErrors((p) => ({ ...p, [key]: undefined }));
  };

  const installmentPreview = React.useMemo(
    () => computeInstallments(parseFloat(form.amount) || 0, numParcelas, form.due_date, intervalDays),
    [form.amount, numParcelas, form.due_date, intervalDays]
  );

  const isSaving = createPayable.isPending || createInstallments.isPending;
  const saveError = createPayable.isError || createInstallments.isError;
  const saveErrorMessage = createPayable.error?.message || createInstallments.error?.message;

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();

    const parseInput = {
      supplier_id: form.supplier_id,
      description: form.description,
      amount: form.amount,
      due_date: form.due_date,
      competence_date: form.competence_date,
      document_number: form.document_number || undefined,
      origin: (form.origin as PayableOrigin) || undefined,
      expense_account_id: form.expense_account_id || undefined,
      notes: form.notes || undefined,
    };

    const result = payableSchema.safeParse(parseInput);
    if (!result.success) {
      const newErrors: FormErrors = {};
      for (const issue of result.error.issues) {
        const key = issue.path[0];
        if (typeof key === "string") {
          newErrors[key as keyof FormDraft] = issue.message;
        }
      }
      setErrors(newErrors);
      return;
    }

    const payload = {
      supplier_id: result.data.supplier_id,
      description: result.data.description,
      amount: parseFloat(result.data.amount).toFixed(2),
      due_date: result.data.due_date,
      competence_date: result.data.competence_date,
      document_number: result.data.document_number,
      origin: result.data.origin,
      expense_account_id: result.data.expense_account_id ?? null,
      notes: result.data.notes,
      empresa_id: empresaId || null,
    };

    const onSuccess = (): void => {
      void router.push("/financeiro/contas-pagar" as Route);
    };

    if (numParcelas > 1) {
      createInstallments.mutate(
        { ...payload, num_parcelas: numParcelas, interval_days: intervalDays },
        { onSuccess }
      );
    } else {
      createPayable.mutate(payload, { onSuccess });
    }
  };

  const suppliers = suppliersData?.results ?? [];

  return (
    <ErrorBoundary>
      <div className="space-y-5 max-w-2xl">
        {/* Breadcrumb */}
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <Link
            href={"/financeiro" as Route}
            className="hover:text-primary transition-colors"
          >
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
          <span className="text-foreground">Novo Título</span>
        </div>

        <div>
          <h1 className="page-title">Novo Título a Pagar</h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Cadastre um novo título de contas a pagar.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-6">
          {/* Fornecedor */}
          <section className="rounded-md bg-muted/50 shadow-card p-5 space-y-4">
            <h2 className="text-sm font-semibold text-foreground border-b border-border pb-2">
              Fornecedor
            </h2>
            <FormField label="Fornecedor *" error={errors.supplier_id}>
              {loadingSuppliers ? (
                <Skeleton className="h-9 w-full" />
              ) : (
                <NativeSelect
                  value={form.supplier_id}
                  onChange={(e) => setField("supplier_id", e.target.value)}
                >
                  <option value="">Selecione o fornecedor...</option>
                  {suppliers.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.name}
                    </option>
                  ))}
                </NativeSelect>
              )}
            </FormField>
            <p className="text-xs text-muted-foreground">
              Fornecedor não cadastrado?{" "}
              <span className="text-primary cursor-not-allowed opacity-60">
                Cadastrar fornecedor (em breve)
              </span>
            </p>
          </section>

          {/* Documento */}
          <section className="rounded-md bg-muted/50 shadow-card p-5 space-y-4">
            <h2 className="text-sm font-semibold text-foreground border-b border-border pb-2">
              Documento
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="md:col-span-2">
                <FormField label="Descrição *" error={errors.description}>
                  <Input
                    value={form.description}
                    onChange={(e) => setField("description", e.target.value)}
                    placeholder="Ex: Pagamento fatura energia maio/2026"
                    autoFocus
                  />
                </FormField>
              </div>
              <div className="md:col-span-2">
                <FormField label="Conta contábil" error={errors.expense_account_id}>
                  <NativeSelect
                    value={form.expense_account_id}
                    onChange={(e) => setField("expense_account_id", e.target.value)}
                  >
                    <option value="">Não classificar agora</option>
                    {(expenseAccounts ?? []).map((acc) => (
                      <option key={acc.id} value={acc.id}>
                        {acc.code} — {acc.name}
                      </option>
                    ))}
                  </NativeSelect>
                </FormField>
                <AccountSuggestionHint
                  description={form.description}
                  selectedId={form.expense_account_id}
                  onApply={(id) => setField("expense_account_id", id)}
                />
              </div>
              <FormField label="Número do documento" error={errors.document_number}>
                <Input
                  value={form.document_number}
                  onChange={(e) => setField("document_number", e.target.value)}
                  placeholder="Ex: NF-123456"
                />
              </FormField>
              <EmpresaSelect
                label="CNPJ"
                value={empresaId}
                onChange={setEmpresaId}
                emptyLabel="Escolha o CNPJ"
              />
              <FormField label="Valor *" error={errors.amount}>
                <Input
                  type="number"
                  step="0.01"
                  min="0.01"
                  value={form.amount}
                  onChange={(e) => setField("amount", e.target.value)}
                  placeholder="0,00"
                />
              </FormField>
              <FormField label="Data de vencimento *" error={errors.due_date}>
                <DateField value={form.due_date} onChange={(v) => setField("due_date", v)} />
              </FormField>
              <FormField
                label="Data de competência *"
                error={errors.competence_date}
              >
                <DateField value={form.competence_date} onChange={(v) => setField("competence_date", v)} />
              </FormField>
              <FormField label="Origem" error={errors.origin}>
                <NativeSelect
                  value={form.origin}
                  onChange={(e) => setField("origin", e.target.value)}
                >
                  {ORIGIN_OPTIONS.map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </NativeSelect>
              </FormField>
            </div>
          </section>

          {/* Parcelamento */}
          <section className="rounded-md bg-muted/50 shadow-card p-5 space-y-4">
            <h2 className="text-sm font-semibold text-foreground border-b border-border pb-2">
              Parcelamento
            </h2>
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <FormField label="Parcelas">
                <Input
                  type="number"
                  min={1}
                  max={12}
                  value={numParcelas}
                  onChange={(e) => {
                    const v = Math.max(1, Math.min(12, parseInt(e.target.value, 10) || 1));
                    setNumParcelas(v);
                  }}
                />
              </FormField>
              {numParcelas > 1 && (
                <FormField label="Intervalo (dias)">
                  <Input
                    type="number"
                    min={1}
                    max={365}
                    value={intervalDays}
                    onChange={(e) => {
                      const v = Math.max(1, Math.min(365, parseInt(e.target.value, 10) || 30));
                      setIntervalDays(v);
                    }}
                  />
                </FormField>
              )}
            </div>
            {installmentPreview.length > 0 && (
              <div className="mt-3 rounded-md border border-border overflow-hidden">
                <Table>
                  <TableHeader className="bg-muted/70">
                    <TableRow>
                      <TableHead>Parcela</TableHead>
                      <TableHead className="text-right">Valor (R$)</TableHead>
                      <TableHead className="text-right">Vencimento</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {installmentPreview.map((p) => (
                      <TableRow key={p.parcela} className="border-t">
                        <TableCell className="text-foreground">{p.parcela}/{numParcelas}</TableCell>
                        <TableCell className="text-right text-foreground">{p.valor}</TableCell>
                        <TableCell className="text-right text-muted-foreground">{p.vencimento}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              </div>
            )}
          </section>

          {/* Observações */}
          <section className="rounded-md bg-muted/50 shadow-card p-5 space-y-4">
            <h2 className="text-sm font-semibold text-foreground border-b border-border pb-2">
              Observações
            </h2>
            <FormField label="Observações" error={errors.notes}>
              <textarea
                value={form.notes}
                onChange={(e) => setField("notes", e.target.value)}
                rows={3}
                className="w-full rounded-md border border-border bg-muted/50 px-3 py-2 text-sm resize-none focus:outline-none focus:ring-2 focus:ring-primary"
                placeholder="Informações adicionais sobre este título..."
              />
            </FormField>
          </section>

          {/* API error */}
          {saveError && (
            <p className="text-sm text-error-400 bg-error-500/10 rounded-md px-4 py-3">
              {saveErrorMessage || "Erro ao criar título. Tente novamente."}
            </p>
          )}

          {/* Actions */}
          <div className="flex items-center gap-3 justify-end">
            <Link
              href={"/financeiro/contas-pagar" as Route}
              className="text-sm text-muted-foreground hover:underline"
            >
              Cancelar
            </Link>
            <Button
              type="submit"
              disabled={isSaving}
            >
              {isSaving
                ? "Salvando..."
                : numParcelas > 1
                  ? `Criar ${numParcelas} Parcelas`
                  : "Salvar Título"}
            </Button>
          </div>
        </form>
      </div>
    </ErrorBoundary>
  );
}
