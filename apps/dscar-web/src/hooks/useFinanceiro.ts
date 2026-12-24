/**
 * Hooks para Contas a Pagar e Contas a Receber — TanStack Query v5
 * Sprint 14
 */
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import { formatCurrency } from "@paddock/utils";
import { z } from "zod";
import type {
  PaginatedResponse,
  PayableDocumentListItem,
  PayableDocument,
  CreatePayableDocumentPayload,
  CreatePayableSeriesPayload,
  PayableCategory,
  PayBatchPayload,
  RecordPaymentPayload,
  Supplier,
  ReceivableDocumentListItem,
  CreateReceivablePayload,
  RecordReceiptPayload,
  RecordReceiptsBatchPayload,
} from "@paddock/types"
import { apiFetch, fetchList } from "@/lib/api";
import type { ApiSchema } from "@/types"

// Gerados dos serializers Django (match 1:1 verificado).
export type ReceivableDocument = ApiSchema<"ReceivableDocument">

const AP = "/api/proxy/accounts-payable";
const AR = "/api/proxy/accounts-receivable";

// ── Query keys ────────────────────────────────────────────────────────────────

export const financeiroKeys = {
  payable: {
    all: ["accounts-payable"] as const,
    allDocuments: () => ["accounts-payable", "documents"] as const,
    documents: (filters: Record<string, string>) =>
      ["accounts-payable", "documents", filters] as const,
    document: (id: string) =>
      ["accounts-payable", "documents", id] as const,
    suppliers: () => ["accounts-payable", "suppliers"] as const,
    categories: () => ["accounts-payable", "categories"] as const,
  },
  receivable: {
    all: ["accounts-receivable"] as const,
    allDocuments: () => ["accounts-receivable", "documents"] as const,
    documents: (filters: Record<string, string>) =>
      ["accounts-receivable", "documents", filters] as const,
    document: (id: string) =>
      ["accounts-receivable", "documents", id] as const,
  },
};

// ── Accounts Payable hooks ────────────────────────────────────────────────────

// carrega todos os títulos do filtro (a tela abre um mês, ~230 contas: passa de uma página)
export async function fetchAllPayables(
  filters: Record<string, string> = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<PayableDocumentListItem>> {
  const results: PayableDocumentListItem[] = [];
  for (let page = 1; ; page++) {
    signal?.throwIfAborted();
    const params = new URLSearchParams({
      // desempate por created_at: só due_date deixa título repetir ou sumir entre páginas
      ordering: "due_date,created_at",
      ...filters,
      page: String(page),
      page_size: "200",
    });
    const data = await apiFetch<PaginatedResponse<PayableDocumentListItem>>(
      `${AP}/documents/?${params}`
    );
    results.push(...data.results);
    if (!data.next || data.results.length === 0) {
      return { count: data.count, next: null, previous: null, results };
    }
  }
}

export function usePayableDocuments(
  filters: Record<string, string> = {}
): ReturnType<typeof useQuery<PaginatedResponse<PayableDocumentListItem>>> {
  return useQuery<PaginatedResponse<PayableDocumentListItem>>({
    queryKey: financeiroKeys.payable.documents(filters),
    queryFn: ({ signal }) => fetchAllPayables(filters, signal),
  });
}

export function usePayableDocument(
  id: string
): ReturnType<typeof useQuery<PayableDocument>> {
  return useQuery<PayableDocument>({
    queryKey: financeiroKeys.payable.document(id),
    queryFn: () => apiFetch<PayableDocument>(`${AP}/documents/${id}/`),
    enabled: Boolean(id),
  });
}

// Totais dos cartões das listas — somados no backend (não só a 1ª página).
const documentsSummarySchema = z.object({
  total_open: z.string(),
  total_overdue: z.string(),
  settled_this_month: z.string(),
  due_today: z.string(),
  overdue_count: z.string().optional(),
  due_today_count: z.string().optional(),
});
export type DocumentsSummary = z.infer<typeof documentsSummarySchema>;

export function usePayableSummary(): ReturnType<
  typeof useQuery<DocumentsSummary>
> {
  return useQuery<DocumentsSummary>({
    queryKey: [...financeiroKeys.payable.allDocuments(), "summary"],
    queryFn: async () =>
      documentsSummarySchema.parse(
        await apiFetch<unknown>(`${AP}/documents/summary/`)
      ),
  });
}

export function useCreatePayable(): ReturnType<
  typeof useMutation<PayableDocument, Error, CreatePayableDocumentPayload>
> {
  const qc = useQueryClient();
  return useMutation<PayableDocument, Error, CreatePayableDocumentPayload>({
    mutationFn: (payload) =>
      apiFetch<PayableDocument>(`${AP}/documents/`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.allDocuments(),
      });
      toast.success("Título a pagar criado com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao criar título a pagar.");
    },
  });
}

export function useRecordPayment(): ReturnType<
  typeof useMutation<
    PayableDocument,
    Error,
    { documentId: string } & RecordPaymentPayload
  >
> {
  const qc = useQueryClient();
  return useMutation<
    PayableDocument,
    Error,
    { documentId: string } & RecordPaymentPayload
  >({
    mutationFn: ({ documentId, ...payload }) =>
      apiFetch<PayableDocument>(`${AP}/documents/${documentId}/pay/`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: (_, { documentId }) => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.document(documentId),
      });
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.allDocuments(),
      });
      toast.success("Pagamento registrado com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao registrar pagamento.");
    },
  });
}

export function useCancelPayable(): ReturnType<
  typeof useMutation<PayableDocument, Error, { id: string; reason: string }>
> {
  const qc = useQueryClient();
  return useMutation<PayableDocument, Error, { id: string; reason: string }>({
    mutationFn: ({ id, reason }) =>
      apiFetch<PayableDocument>(`${AP}/documents/${id}/cancel/`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
    onSuccess: (_, { id }) => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.document(id),
      });
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.allDocuments(),
      });
      toast.success("Título cancelado.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao cancelar título.");
    },
  });
}

function useInvalidatePayables(): (id?: string) => void {
  const qc = useQueryClient();
  return (id?: string) => {
    if (id) void qc.invalidateQueries({ queryKey: financeiroKeys.payable.document(id) });
    void qc.invalidateQueries({ queryKey: financeiroKeys.payable.allDocuments() });
  };
}

export function useUpdatePayable(): ReturnType<
  typeof useMutation<
    PayableDocument,
    Error,
    { id: string } & Record<string, string | null | undefined>
  >
> {
  const invalidate = useInvalidatePayables();
  return useMutation<
    PayableDocument,
    Error,
    { id: string } & Record<string, string | null | undefined>
  >({
    mutationFn: ({ id, ...payload }) =>
      apiFetch<PayableDocument>(`${AP}/documents/${id}/`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      }),
    onSuccess: (_, { id }) => {
      invalidate(id);
      toast.success("Conta atualizada.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao salvar a conta.");
    },
  });
}

const batchResultSchema = z.object({ count: z.number(), total: z.string().optional() });

export function usePayBatch(): ReturnType<
  typeof useMutation<z.infer<typeof batchResultSchema>, Error, PayBatchPayload>
> {
  const invalidate = useInvalidatePayables();
  return useMutation<z.infer<typeof batchResultSchema>, Error, PayBatchPayload>({
    mutationFn: async (payload) =>
      batchResultSchema.parse(
        await apiFetch<unknown>(`${AP}/documents/pay-batch/`, {
          method: "POST",
          body: JSON.stringify(payload),
        })
      ),
    onSuccess: (r) => {
      invalidate();
      toast.success(`${r.count} conta(s) paga(s) — ${formatCurrency(Number(r.total ?? 0))}.`);
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao pagar as contas.");
    },
  });
}

export function useReopenBatch(): ReturnType<
  typeof useMutation<z.infer<typeof batchResultSchema>, Error, { document_ids: string[]; reason: string }>
> {
  const invalidate = useInvalidatePayables();
  return useMutation<
    z.infer<typeof batchResultSchema>,
    Error,
    { document_ids: string[]; reason: string }
  >({
    mutationFn: async (payload) =>
      batchResultSchema.parse(
        await apiFetch<unknown>(`${AP}/documents/reopen-batch/`, {
          method: "POST",
          body: JSON.stringify(payload),
        })
      ),
    onSuccess: (r) => {
      invalidate();
      toast.success(`${r.count} conta(s) reaberta(s).`);
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao reabrir as contas.");
    },
  });
}

export function useReversePayment(): ReturnType<
  typeof useMutation<PayableDocument, Error, { documentId: string; paymentId: string; reason: string }>
> {
  const invalidate = useInvalidatePayables();
  return useMutation<
    PayableDocument,
    Error,
    { documentId: string; paymentId: string; reason: string }
  >({
    mutationFn: ({ documentId, paymentId, reason }) =>
      apiFetch<PayableDocument>(
        `${AP}/documents/${documentId}/payments/${paymentId}/reverse/`,
        { method: "POST", body: JSON.stringify({ reason }) }
      ),
    onSuccess: (_, { documentId }) => {
      invalidate(documentId);
      toast.success("Pagamento estornado.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao estornar o pagamento.");
    },
  });
}

export function usePayableCategories(): ReturnType<typeof useQuery<PayableCategory[]>> {
  return useQuery<PayableCategory[]>({
    queryKey: financeiroKeys.payable.categories(),
    queryFn: () => apiFetch<PayableCategory[]>(`${AP}/categories/`),
    staleTime: 10 * 60_000,
  });
}

export function useCreatePayableCategory(): ReturnType<
  typeof useMutation<PayableCategory, Error, { name: string }>
> {
  const qc = useQueryClient();
  return useMutation<PayableCategory, Error, { name: string }>({
    mutationFn: (payload) =>
      apiFetch<PayableCategory>(`${AP}/categories/`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: financeiroKeys.payable.categories() });
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao criar a categoria.");
    },
  });
}

/**
 * @deprecated /accounts-payable/suppliers/ retorna 410.
 * Use usePersons({ role: 'SUPPLIER' }) ou esse alias que delega pra /persons.
 * Mantém o shape de Supplier (name/cnpj/email/phone) por retro-compat.
 */
export function useSuppliers(): ReturnType<
  typeof useQuery<PaginatedResponse<Supplier>>
> {
  return useQuery<PaginatedResponse<Supplier>>({
    queryKey: financeiroKeys.payable.suppliers(),
    queryFn: async () => {
      type PersonItem = {
        id: string;
        full_name: string;
        documents?: Array<{ doc_type: string; value: string }>;
        contacts?: Array<{ contact_type: string; value: string }>;
        is_active: boolean;
      };
      const raw = await apiFetch<PaginatedResponse<PersonItem>>(
        `/api/proxy/persons/?role=SUPPLIER&page_size=500`,
      );
      return {
        ...raw,
        results: raw.results.map((p) => ({
          id: p.id as unknown as Supplier["id"],
          name: p.full_name,
          cnpj: p.documents?.find((d) => d.doc_type === "CNPJ")?.value ?? "",
          cpf: p.documents?.find((d) => d.doc_type === "CPF")?.value ?? "",
          email: p.contacts?.find((c) => c.contact_type === "EMAIL")?.value ?? "",
          phone: p.contacts?.find((c) => c.contact_type === "CELULAR")?.value ?? "",
          contact_name: "",
          notes: "",
          is_active: p.is_active,
        })) as Supplier[],
      };
    },
    staleTime: 10 * 60_000,
  });
}

/**
 * @deprecated Use /cadastros pra criar Person+role=SUPPLIER.
 * Mantido como compat — cria Person via /persons (POST).
 */
export function useCreateSupplier(): ReturnType<
  typeof useMutation<
    Supplier,
    Error,
    Omit<Supplier, "id" | "is_active">
  >
> {
  const qc = useQueryClient();
  return useMutation<Supplier, Error, Omit<Supplier, "id" | "is_active">>({
    mutationFn: async (payload) => {
      const isPj = !!payload.cnpj;
      const personPayload = {
        person_kind: isPj ? "PJ" : "PF",
        full_name: payload.name,
        roles: [{ role: "SUPPLIER" }],
        documents: payload.cnpj
          ? [{ doc_type: "CNPJ", value: payload.cnpj, is_primary: true }]
          : payload.cpf
          ? [{ doc_type: "CPF", value: payload.cpf, is_primary: true }]
          : [],
        contacts: [
          ...(payload.email
            ? [{ contact_type: "EMAIL", value: payload.email, is_primary: true }]
            : []),
          ...(payload.phone
            ? [{ contact_type: "CELULAR", value: payload.phone, is_primary: true }]
            : []),
        ],
      };
      const person = await apiFetch<{ id: string; full_name: string }>(
        `/api/proxy/persons/`,
        { method: "POST", body: JSON.stringify(personPayload) },
      );
      return {
        id: person.id as unknown as Supplier["id"],
        name: person.full_name,
        cnpj: payload.cnpj ?? "",
        cpf: payload.cpf ?? "",
        email: payload.email ?? "",
        phone: payload.phone ?? "",
        contact_name: payload.contact_name ?? "",
        notes: payload.notes ?? "",
        is_active: true,
      } as Supplier;
    },
    onSuccess: () => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.payable.suppliers(),
      });
      toast.success("Fornecedor cadastrado com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao cadastrar fornecedor.");
    },
  });
}

// ── Accounts Receivable hooks ─────────────────────────────────────────────────

const receivableListPageSchema = z.object({
  count: z.number(),
  next: z.string().nullable(),
  results: z.array(
    z.object({
      id: z.string(),
      customer_name: z.string(),
      description: z.string(),
      document_number: z.string(),
      due_date: z.string(),
      // opcionais até o backend desta fatia estar publicado (o front sobe antes, pela Vercel)
      competence_date: z.string().optional(),
      amount: z.string(),
      amount_received: z.string(),
      amount_remaining: z.string(),
      status: z.enum(["open", "partial", "received", "overdue", "cancelled"]),
      origin: z.enum(["MAN", "OS", "NFE", "NFCE", "NFSE"]),
      service_order_id: z.string().nullable().optional(),
      // da OS do título; opcionais pelo mesmo motivo (web publica antes do backend)
      payer_type: z.enum(["insurer", "customer", ""]).optional(),
      category: z.enum(["services", "parts", "deductible", "full", ""]).optional(),
      os_number: z.number().nullable().optional(),
      plate: z.string().optional(),
      vehicle: z.string().optional(),
      insurer_name: z.string().optional(),
      empresa: z.string().nullable().optional(),
      empresa_nome: z.string().nullable().optional(),
      created_at: z.string(),
    })
  ),
});

// carrega todos os títulos do filtro; com a tela do mês o padrão é um mês de competência
export async function fetchAllReceivables(
  filters: Record<string, string> = {},
  signal?: AbortSignal
): Promise<PaginatedResponse<ReceivableDocumentListItem>> {
  const results: ReceivableDocumentListItem[] = [];
  for (let page = 1; ; page++) {
    // filtro mudou no meio: para de pedir as páginas da busca antiga
    signal?.throwIfAborted();
    const params = new URLSearchParams({
      // desempate por created_at: só due_date deixa título repetir ou sumir entre páginas
      ordering: "due_date,created_at",
      ...filters,
      page: String(page),
      page_size: "200",
    });
    const data = receivableListPageSchema.parse(
      await apiFetch<unknown>(`${AR}/documents/?${params}`)
    );
    results.push(...data.results);
    // "next" aponta para o backend, não para o proxy: serve só de sinal de que há mais
    if (!data.next || data.results.length === 0) {
      return { count: data.count, next: null, previous: null, results };
    }
  }
}

export function useReceivableDocuments(
  filters: Record<string, string> = {},
  enabled = true
): ReturnType<typeof useQuery<PaginatedResponse<ReceivableDocumentListItem>>> {
  return useQuery<PaginatedResponse<ReceivableDocumentListItem>>({
    queryKey: financeiroKeys.receivable.documents(filters),
    queryFn: ({ signal }) => fetchAllReceivables(filters, signal),
    enabled,
  });
}

export function useReceivableDocument(
  id: string
): ReturnType<typeof useQuery<ReceivableDocument>> {
  return useQuery<ReceivableDocument>({
    queryKey: financeiroKeys.receivable.document(id),
    queryFn: () => apiFetch<ReceivableDocument>(`${AR}/documents/${id}/`),
    enabled: Boolean(id),
  });
}

export function useReceivableSummary(): ReturnType<
  typeof useQuery<DocumentsSummary>
> {
  return useQuery<DocumentsSummary>({
    queryKey: [...financeiroKeys.receivable.allDocuments(), "summary"],
    queryFn: async () =>
      documentsSummarySchema.parse(
        await apiFetch<unknown>(`${AR}/documents/summary/`)
      ),
  });
}

export function useCreateReceivable(): ReturnType<
  typeof useMutation<ReceivableDocument, Error, CreateReceivablePayload>
> {
  const qc = useQueryClient();
  return useMutation<ReceivableDocument, Error, CreateReceivablePayload>({
    mutationFn: (payload) =>
      apiFetch<ReceivableDocument>(`${AR}/documents/`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.allDocuments(),
      });
      toast.success("Título a receber criado com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao criar título a receber.");
    },
  });
}

export function useRecordReceipt(): ReturnType<
  typeof useMutation<
    ReceivableDocument,
    Error,
    { documentId: string } & RecordReceiptPayload
  >
> {
  const qc = useQueryClient();
  return useMutation<
    ReceivableDocument,
    Error,
    { documentId: string } & RecordReceiptPayload
  >({
    mutationFn: ({ documentId, ...payload }) =>
      apiFetch<ReceivableDocument>(
        `${AR}/documents/${documentId}/receive/`,
        {
          method: "POST",
          body: JSON.stringify(payload),
        }
      ),
    onSuccess: (_, { documentId }) => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.document(documentId),
      });
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.allDocuments(),
      });
      toast.success("Recebimento registrado com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao registrar recebimento.");
    },
  });
}

const receiptsBatchSchema = z.object({
  count: z.number(),
  total: z.string(),
  without_journal_entry: z.number(),
});
export type ReceiptsBatchResult = z.infer<typeof receiptsBatchSchema>;

export function useRecordReceiptsBatch(): ReturnType<
  typeof useMutation<ReceiptsBatchResult, Error, RecordReceiptsBatchPayload>
> {
  const qc = useQueryClient();
  return useMutation<ReceiptsBatchResult, Error, RecordReceiptsBatchPayload>({
    mutationFn: async (payload) =>
      receiptsBatchSchema.parse(
        await apiFetch<unknown>(`${AR}/documents/receive-batch/`, {
          method: "POST",
          body: JSON.stringify(payload),
        })
      ),
    onSuccess: ({ count, total, without_journal_entry: unposted }) => {
      toast.success(
        `${count === 1 ? "1 título recebido" : `${count} títulos recebidos`} · ${formatCurrency(total)}`
      );
      if (unposted > 0) {
        toast.warning(
          unposted === 1
            ? "1 baixa ficou sem lançamento contábil."
            : `${unposted} baixas ficaram sem lançamento contábil.`
        );
      }
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao registrar os recebimentos.");
    },
    // Também no erro: a lista recarregada tira da seleção o título que já foi baixado.
    // A chave dos documentos é prefixo da lista, do detalhe e do resumo.
    onSettled: () => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.allDocuments(),
      });
    },
  });
}

export function useReverseReceipt(): ReturnType<
  typeof useMutation<
    unknown,
    Error,
    { documentId: string; receiptId: string; reason: string }
  >
> {
  const qc = useQueryClient();
  return useMutation<
    unknown,
    Error,
    { documentId: string; receiptId: string; reason: string }
  >({
    mutationFn: ({ documentId, receiptId, reason }) =>
      apiFetch<unknown>(
        `${AR}/documents/${documentId}/receipts/${receiptId}/reverse/`,
        {
          method: "POST",
          body: JSON.stringify({ reason }),
        }
      ),
    onSuccess: (_, { documentId }) => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.document(documentId),
      });
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.allDocuments(),
      });
      toast.success("Baixa estornada.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao estornar a baixa.");
    },
  });
}

export function useCancelReceivable(): ReturnType<
  typeof useMutation<ReceivableDocument, Error, { id: string; reason: string }>
> {
  const qc = useQueryClient();
  return useMutation<
    ReceivableDocument,
    Error,
    { id: string; reason: string }
  >({
    mutationFn: ({ id, reason }) =>
      apiFetch<ReceivableDocument>(`${AR}/documents/${id}/cancel/`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      }),
    onSuccess: (_, { id }) => {
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.document(id),
      });
      void qc.invalidateQueries({
        queryKey: financeiroKeys.receivable.allDocuments(),
      });
      toast.success("Título cancelado.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao cancelar título.");
    },
  });
}

/** Campos que a edição do título aceita (o backend ignora o resto). */
export interface UpdateReceivablePayload {
  due_date?: string;
  description?: string;
  document_number?: string;
  notes?: string;
  amount?: string;
}

export function useUpdateReceivable(): ReturnType<
  typeof useMutation<ReceivableDocument, Error, { id: string; data: UpdateReceivablePayload }>
> {
  const qc = useQueryClient();
  return useMutation<ReceivableDocument, Error, { id: string; data: UpdateReceivablePayload }>({
    mutationFn: ({ id, data }) =>
      apiFetch<ReceivableDocument>(`${AR}/documents/${id}/`, {
        method: "PATCH",
        body: JSON.stringify(data),
      }),
    onSuccess: (_, { id }) => {
      void qc.invalidateQueries({ queryKey: financeiroKeys.receivable.document(id) });
      void qc.invalidateQueries({ queryKey: financeiroKeys.receivable.allDocuments() });
      toast.success("Título atualizado.");
    },
  });
}

// ── Installments (Parcelamento) ───────────────────────────────────────────────

export function useCreateReceivableInstallments(): ReturnType<
  typeof useMutation<ReceivableDocumentListItem[], Error, Record<string, unknown>>
> {
  const qc = useQueryClient();
  return useMutation<ReceivableDocumentListItem[], Error, Record<string, unknown>>({
    mutationFn: async (data) =>
      fetchList<ReceivableDocumentListItem>(`${AR}/documents/installments/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: financeiroKeys.receivable.all });
      toast.success("Contas criadas com sucesso.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao criar parcelas.");
    },
  });
}

// parcelado e assinatura: parcelas mensais, mesmo dia do mês (o backend gera)
export function useCreatePayableInstallments(): ReturnType<
  typeof useMutation<PayableDocumentListItem[], Error, CreatePayableSeriesPayload>
> {
  const qc = useQueryClient();
  return useMutation<PayableDocumentListItem[], Error, CreatePayableSeriesPayload>({
    mutationFn: async (data) =>
      fetchList<PayableDocumentListItem>(`${AP}/documents/installments/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: financeiroKeys.payable.all });
      toast.success("Contas criadas.");
    },
    onError: (err) => {
      toast.error(err.message || "Erro ao criar parcelas.");
    },
  });
}
