"use client";

/**
 * Novo Título a Receber — Formulário de criação.
 * Sprint 14
 */

import { EmpresaSelect } from "@/components/financeiro";
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import React from "react";
import { useRouter } from "next/navigation";
import Link from "next/link";
import type { Route } from "next";
import { ChevronLeft, Search, X } from "lucide-react";
import { z } from "zod";
import { useCreateReceivable, useCreateReceivableInstallments } from "@/hooks/useFinanceiro";
import { useCustomers } from "@/hooks/useCustomers";
import { usePermission } from "@/hooks/usePermission";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { DateField } from "@/components/ui/date-field"
import { todayISO } from "@paddock/utils";
import { computeInstallments } from "../_lib/installments";

// ── Zod schema ────────────────────────────────────────────────────────────────

const receivableSchema = z.object({
  description: z.string().min(1, "Descrição obrigatória"),
  customer_name: z.string().min(1, "Nome do cliente obrigatório"),
  customer_id: z.string().min(1, "Selecione um cliente"),
  amount: z
    .string()
    .min(1, "Valor obrigatório")
    .refine((v) => parseFloat(v) > 0, {
      message: "Valor deve ser maior que zero",
    }),
  due_date: z.string().min(1, "Data de vencimento obrigatória"),
  competence_date: z.string().min(1, "Data de competência obrigatória"),
  document_number: z.string().optional(),
  notes: z.string().optional(),
});

type FormDraft = {
  description: string;
  customer_name: string;
  customer_id: string;
  amount: string;
  due_date: string;
  competence_date: string;
  document_number: string;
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

// ── Page ──────────────────────────────────────────────────────────────────────

export default function NovoContaReceberPage(): React.ReactElement {
  const router = useRouter();
  const createReceivable = useCreateReceivable();
  const createInstallments = useCreateReceivableInstallments();
  const isManager = usePermission("MANAGER");

  const todayStr = todayISO();

  const [form, setForm] = React.useState<FormDraft>({
    description: "",
    customer_name: "",
    customer_id: "",
    amount: "",
    due_date: "",
    competence_date: todayStr,
    document_number: "",
    notes: "",
  });

  // Installment state
  const [numParcelas, setNumParcelas] = React.useState(1);
  const [empresaId, setEmpresaId] = React.useState("");
  const [intervalDays, setIntervalDays] = React.useState(30);

  // Customer search
  const [clienteSearch, setClienteSearch] = React.useState("");
  const [clienteSelecionado, setClienteSelecionado] = React.useState<{ id: string; name: string; cpf_masked?: string | null } | null>(null);
  const { data: clientesData } = useCustomers(clienteSearch);
  const clientes = clientesData?.results ?? [];

  const [errors, setErrors] = React.useState<FormErrors>({});
  const competenceTouched = React.useRef(false);

  const setField = <K extends keyof FormDraft>(key: K, value: string): void => {
    setForm((p) => {
      const updated = { ...p, [key]: value };
      // competência acompanha o vencimento até o usuário mexer nela
      if (key === "due_date" && !competenceTouched.current) {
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

  const isSaving = createReceivable.isPending || createInstallments.isPending;
  const saveError = createReceivable.isError || createInstallments.isError;
  const saveErrorMessage = createReceivable.error?.message || createInstallments.error?.message;

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();

    const parseInput = {
      description: form.description,
      customer_name: form.customer_name,
      customer_id: form.customer_id,
      amount: form.amount,
      due_date: form.due_date,
      competence_date: form.competence_date,
      document_number: form.document_number || undefined,
      notes: form.notes || undefined,
    };

    const result = receivableSchema.safeParse(parseInput);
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
      description: result.data.description,
      customer_name: result.data.customer_name,
      customer_id: result.data.customer_id,
      amount: parseFloat(result.data.amount).toFixed(2),
      due_date: result.data.due_date,
      competence_date: result.data.competence_date,
      document_number: result.data.document_number,
      // título manual: OS e nota nascem do faturamento, nunca deste formulário
      origin: "MAN" as const,
      notes: result.data.notes,
      empresa_id: empresaId || null,
    };

    const onSuccess = (): void => {
      void router.push("/financeiro/contas-receber" as Route);
    };

    if (numParcelas > 1) {
      createInstallments.mutate(
        { ...payload, num_parcelas: numParcelas, interval_days: intervalDays },
        { onSuccess }
      );
    } else {
      createReceivable.mutate(payload, { onSuccess });
    }
  };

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
            href={"/financeiro/contas-receber" as Route}
            className="flex items-center gap-1 hover:text-primary transition-colors"
          >
            <ChevronLeft className="h-4 w-4" />
            Contas a Receber
          </Link>
          <span>/</span>
          <span className="text-foreground">Novo Título</span>
        </div>

        <div>
          <h1 className="page-title">
            Novo Título a Receber
          </h1>
          <p className="mt-0.5 text-sm text-muted-foreground">
            Cadastre um novo título de contas a receber.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="space-y-6">
          {/* Cliente */}
          <section className="rounded-md bg-muted/50 shadow-card p-5 space-y-4">
            <h2 className="text-sm font-semibold text-foreground border-b border-border pb-2">
              Cliente
            </h2>
            <div className="flex flex-col gap-1.5">
              <Label className="text-xs font-medium text-foreground/70">Cliente *</Label>
              {errors.customer_id && <p className="text-xs text-error-400">{errors.customer_id}</p>}
              {clienteSelecionado ? (
                <div className="flex items-center justify-between rounded-md border border-border bg-muted/30 px-3 py-2">
                  <div>
                    <p className="text-sm font-medium text-foreground">{clienteSelecionado.name}</p>
                    <p className="text-xs text-muted-foreground">{clienteSelecionado.cpf_masked}</p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setClienteSelecionado(null);
                      setClienteSearch("");
                      setField("customer_id", "");
                      setField("customer_name", "");
                    }}
                    className="text-muted-foreground hover:text-foreground/70"
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>
              ) : (
                <div className="space-y-2">
                  <div className="relative">
                    <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-muted-foreground" />
                    <Input
                      className="pl-8"
                      placeholder="Buscar pelo nome..."
                      value={clienteSearch}
                      onChange={(e) => setClienteSearch(e.target.value)}
                      autoFocus
                    />
                  </div>
                  {clientes.length > 0 && (
                    <div className="rounded-md border border-border overflow-hidden">
                      {clientes.slice(0, 5).map((c) => (
                        <button
                          key={c.id}
                          type="button"
                          onClick={() => {
                            setClienteSelecionado(c);
                            setClienteSearch("");
                            setField("customer_id", c.id);
                            setField("customer_name", c.name);
                          }}
                          className="w-full flex items-center justify-between px-3 py-2.5 text-left hover:bg-muted/30 border-b border-border last:border-0 transition-colors"
                        >
                          <span className="text-sm text-foreground">{c.name}</span>
                          <span className="text-xs text-muted-foreground">{c.cpf_masked}</span>
                        </button>
                      ))}
                    </div>
                  )}
                  {clienteSearch.length >= 2 && clientes.length === 0 && (
                    <p className="text-xs text-muted-foreground text-center py-2">Nenhum cliente encontrado.</p>
                  )}
                </div>
              )}
            </div>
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
                    placeholder="Ex: Recebimento OS #1234 — revisão geral"
                  />
                </FormField>
              </div>
              <FormField label="Número do documento" error={errors.document_number}>
                <Input
                  value={form.document_number}
                  onChange={(e) => setField("document_number", e.target.value)}
                  placeholder="Ex: NFS-e 98765"
                />
              </FormField>
              <EmpresaSelect
                label="CNPJ"
                value={empresaId}
                onChange={setEmpresaId}
                emptyLabel="CNPJ padrão (particular)"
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
                <DateField
                  value={form.competence_date}
                  onChange={(v) => {
                    competenceTouched.current = true;
                    setField("competence_date", v);
                  }}
                />
              </FormField>
            </div>
          </section>

          {/* Parcelamento — o backend só aceita parcelar de gerente para cima */}
          {isManager && (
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
          )}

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
              href={"/financeiro/contas-receber" as Route}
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
