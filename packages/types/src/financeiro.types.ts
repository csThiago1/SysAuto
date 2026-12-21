/**
 * @paddock/types — Módulo Financeiro (Contas a Pagar / Contas a Receber)
 * Sprint 14
 */

// ── Shared enums ─────────────────────────────────────────────────────────────

export type PaymentMethod =
  | "bank_transfer"
  | "pix"
  | "boleto"
  | "check"
  | "cash"
  | "credit_card"
  | "debit_card";

export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  bank_transfer: "Transferência Bancária",
  pix: "PIX",
  boleto: "Boleto",
  check: "Cheque",
  cash: "Dinheiro",
  credit_card: "Cartão de Crédito",
  debit_card: "Cartão de Débito",
};

// ── Accounts Payable ──────────────────────────────────────────────────────────

export type PayableOrigin = "MAN" | "FOLHA" | "NFE_E" | "AUTO" | "IMP";
export type PayableStatus = "open" | "partial" | "paid" | "overdue" | "cancelled";

export const PAYABLE_ORIGIN_LABELS: Record<PayableOrigin, string> = {
  MAN: "Manual",
  FOLHA: "Folha de Pagamento",
  NFE_E: "NF-e de Entrada",
  AUTO: "Automático",
  IMP: "Importado do findscar",
};

export const PAYABLE_STATUS_LABELS: Record<PayableStatus, string> = {
  open: "Em Aberto",
  partial: "Parcialmente Pago",
  paid: "Pago",
  overdue: "Vencido",
  cancelled: "Cancelado",
};

export const PAYABLE_STATUS_COLOR: Record<PayableStatus, string> = {
  open: "bg-blue-500/10 text-blue-400 border-blue-500/20",
  partial: "bg-amber-500/10 text-amber-400 border-amber-500/20",
  paid: "bg-success-500/10 text-success-400 border-success-500/20",
  overdue: "bg-error-500/10 text-error-400 border-error-500/20",
  cancelled: "bg-neutral-500/10 text-neutral-400 border-neutral-500/20",
};

export interface Supplier {
  id: string;
  name: string;
  cnpj: string;
  cpf: string;
  email: string;
  phone: string;
  contact_name: string;
  notes: string;
  is_active: boolean;
}

export interface PayablePayment {
  id: string;
  payment_date: string;
  amount: string;
  /** "other" = não informada (importada do findscar ou criada já paga) */
  payment_method: PaymentMethod | "other";
  bank_account: string;
  notes: string;
  journal_entry_id: string | null;
  is_active: boolean;
  imported: boolean;
  reversed_at: string | null;
  reverse_reason: string;
  created_at: string;
}

export interface PayableCategory {
  id: string;
  name: string;
  default_expense_account: string | null;
  is_active: boolean;
}

export interface PayableDocument {
  id: string;
  supplier: Supplier;
  supplier_name: string;
  category: string | null;
  category_name: string | null;
  barcode: string;
  needs_review: boolean;
  external_ref: string;
  nota_recebida: string | null;
  empresa?: string | null;
  empresa_nome?: string | null;
  expense_account?: string | null;
  description: string;
  document_number: string;
  document_date: string | null;
  amount: string;
  amount_paid: string;
  amount_remaining: string;
  due_date: string;
  competence_date: string;
  status: PayableStatus;
  origin: PayableOrigin;
  cost_center: string | null;
  notes: string;
  cancelled_at: string | null;
  cancel_reason: string;
  payments: PayablePayment[];
  created_at: string;
  updated_at: string;
}

export interface PayableDocumentListItem {
  id: string;
  supplier: number;
  supplier_name: string;
  category: string | null;
  category_name: string | null;
  barcode: string;
  needs_review: boolean;
  notes: string;
  description: string;
  document_number: string;
  due_date: string;
  amount: string;
  amount_paid: string;
  amount_remaining: string;
  status: PayableStatus;
  origin: PayableOrigin;
  empresa?: string | null;
  empresa_nome?: string | null;
  created_at: string;
}

export interface CreatePayableDocumentPayload {
  supplier_id?: string;
  /** fornecedor digitado: casa pelo nome ou cria */
  supplier_name?: string;
  /** vazia: o backend usa o nome do fornecedor */
  description?: string;
  category_id?: string | null;
  barcode?: string;
  /** cria já pago nesta data */
  paid_on?: string | null;
  amount: string;
  due_date: string;
  competence_date: string;
  document_number?: string;
  origin?: PayableOrigin;
  cost_center_id?: string | null;
  expense_account_id?: string | null;
  notes?: string;
  empresa_id?: string | null;
}

export type PayableSeriesMode = "total" | "per_installment" | "subscription";

export interface CreatePayableSeriesPayload extends CreatePayableDocumentPayload {
  num_parcelas: number;
  mode: PayableSeriesMode;
}

export interface PayBatchPayload {
  document_ids: string[];
  payment_date: string;
  payment_method: PaymentMethod;
  bank_account?: string;
  notes?: string;
}

export interface RecordPaymentPayload {
  payment_date: string;
  amount: string;
  payment_method: PaymentMethod;
  bank_account?: string;
  notes?: string;
}

// ── Accounts Receivable ───────────────────────────────────────────────────────

export type ReceivableOrigin = "MAN" | "OS" | "NFE" | "NFCE" | "NFSE";
export type ReceivableStatus = "open" | "partial" | "received" | "overdue" | "cancelled";

export const RECEIVABLE_ORIGIN_LABELS: Record<ReceivableOrigin, string> = {
  MAN: "Manual",
  OS: "Ordem de Serviço",
  NFE: "NF-e Emitida",
  NFCE: "NFC-e Emitida",
  NFSE: "NFS-e Emitida",
};

export const RECEIVABLE_STATUS_LABELS: Record<ReceivableStatus, string> = {
  open: "Em Aberto",
  partial: "Parcialmente Recebido",
  received: "Recebido",
  overdue: "Vencido",
  cancelled: "Cancelado",
};

export const RECEIVABLE_STATUS_COLOR: Record<ReceivableStatus, string> = {
  open: "bg-blue-500/10 text-blue-400 border-blue-500/20",
  partial: "bg-amber-500/10 text-amber-400 border-amber-500/20",
  received: "bg-success-500/10 text-success-400 border-success-500/20",
  overdue: "bg-error-500/10 text-error-400 border-error-500/20",
  cancelled: "bg-neutral-500/10 text-neutral-400 border-neutral-500/20",
};

export interface ReceivableReceipt {
  id: string;
  receipt_date: string;
  amount: string;
  payment_method: PaymentMethod;
  bank_account: string;
  notes: string;
  journal_entry_id: string | null;
  created_at: string;
  /** false = baixa estornada (nunca é apagada) */
  is_active: boolean;
  reversed_at: string | null;
  reversed_by_name: string | null;
  reverse_reason: string;
}

export interface ReceivableDocument {
  id: string;
  customer_id: string;
  customer_name: string;
  description: string;
  document_number: string;
  document_date: string | null;
  amount: string;
  amount_received: string;
  amount_remaining: string;
  due_date: string;
  competence_date: string;
  status: ReceivableStatus;
  origin: ReceivableOrigin;
  service_order_id: string | null;
  cost_center: string | null;
  notes: string;
  cancelled_at: string | null;
  cancel_reason: string;
  receipts: ReceivableReceipt[];
  created_at: string;
  updated_at: string;
}

export interface ReceivableDocumentListItem {
  id: string;
  customer_name: string;
  description: string;
  document_number: string;
  due_date: string;
  competence_date?: string;
  amount: string;
  amount_received: string;
  amount_remaining: string;
  status: ReceivableStatus;
  origin: ReceivableOrigin;
  service_order_id?: string | null;
  /** Quem paga e o que cobra, gravados pelo faturamento; vazios no título manual. */
  payer_type?: "insurer" | "customer" | "";
  category?: "services" | "parts" | "deductible" | "full" | "";
  /** Da OS do título (null/vazio sem OS). */
  os_number?: number | null;
  plate?: string;
  vehicle?: string;
  insurer_name?: string;
  /** CNPJ do grupo que fatura o título (null sem empresa). */
  empresa?: string | null;
  empresa_nome?: string | null;
  created_at: string;
}

export interface CreateReceivablePayload {
  customer_id: string;
  customer_name: string;
  description: string;
  amount: string;
  due_date: string;
  competence_date: string;
  origin?: ReceivableOrigin;
  service_order_id?: string | null;
  document_number?: string;
  notes?: string;
  empresa_id?: string | null;
}

export interface RecordReceiptPayload {
  receipt_date: string;
  amount: string;
  payment_method: PaymentMethod;
  bank_account?: string;
  notes?: string;
}

/** Baixa em lote: cada título é baixado pelo saldo, com a mesma data, forma e conta. */
export interface RecordReceiptsBatchPayload {
  document_ids: string[];
  receipt_date: string;
  payment_method: PaymentMethod;
  bank_account?: string;
  notes?: string;
}
