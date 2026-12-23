/**
 * Paddock Solutions — dscar-web
 * Ciclo 06C/07A: NFS-e + NF-e de Produto — hooks TanStack Query v5
 *
 * Hooks:
 *   useFiscalDocuments   — lista de documentos fiscais (com filtros)
 *   useFiscalDocument    — detalhe de um documento
 *   useEmitNfse          — emite NFS-e a partir de uma OS (CONSULTANT+)
 *   useEmitManualNfse    — emite NFS-e manual ad-hoc (ADMIN+)
 *   useEmitNfe           — emite NF-e de produto a partir de uma OS (CONSULTANT+)
 *   useEmitManualNfe     — emite NF-e de produto manual ad-hoc (ADMIN+)
 *   useCancelFiscalDoc   — cancela documento fiscal (MANAGER+)
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import type {
  FiscalDocumentParams,
  NfeEmitFromOsInput,
} from "@paddock/types"

import { apiFetch, fetchList } from "@/lib/api"
import { useCreate } from "@/lib/crud-mutations"
import type { ApiSchema } from "@/types"

// Gerados dos serializers Django — sempre em sync com a API.
// FiscalDocumentParams fica manual (query params helper, sem serializer no backend).
// Inputs usam as variantes *Request (COMPONENT_SPLIT_REQUEST): campos com
// default são opcionais no envio.
export type FiscalDocument = ApiSchema<"FiscalDocument">
export type FiscalDocumentList = ApiSchema<"FiscalDocumentList">
export type ManualNfeInput = ApiSchema<"ManualNfeInputRequest">
export type ManualNfseInput = ApiSchema<"ManualNfseInputRequest">

const FISCAL = "/api/proxy/fiscal"

// ─── Query Keys ───────────────────────────────────────────────────────────────

export const fiscalKeys = {
  all: ["fiscal"] as const,
  documents: (params = "") => ["fiscal", "documents", params] as const,
  document: (id: string) => ["fiscal", "documents", id] as const,
}

// ─── Hooks — leitura ─────────────────────────────────────────────────────────

export interface DocumentosFiltros extends FiscalDocumentParams {
  de?: string
  ate?: string
  busca?: string
}

function documentosQs(filtros: DocumentosFiltros & { page?: number }): string {
  const params = new URLSearchParams()
  Object.entries(filtros).forEach(([k, v]) => {
    if (v) params.set(k, String(v))
  })
  return params.toString()
}

export function useFiscalDocuments(filtros: DocumentosFiltros & { page: number }) {
  const qs = documentosQs(filtros)
  return useQuery({
    queryKey: fiscalKeys.documents(qs),
    queryFn: () => apiFetch<Paginada<FiscalDocumentList>>(`${FISCAL}/documents/?${qs}`),
  })
}

/** Quantidade por status e valor autorizado do filtro inteiro, não só da página. */
export function useTotaisDocumentos(filtros: DocumentosFiltros) {
  const qs = documentosQs(filtros)
  return useQuery({
    queryKey: ["fiscal", "documents", "totais", qs],
    queryFn: () => apiFetch<ApiSchema<"TotaisDocumentos">>(`${FISCAL}/documents/totais/?${qs}`),
  })
}

export function useFiscalDocument(id: string) {
  return useQuery({
    queryKey: fiscalKeys.document(id),
    queryFn: () => apiFetch<FiscalDocument>(`${FISCAL}/documents/${id}/`),
    enabled: Boolean(id),
  })
}

// ─── Hooks — mutações ────────────────────────────────────────────────────────

/** Emite NFS-e a partir de uma OS (CONSULTANT+). */
export function useEmitNfse() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (serviceOrderId: string) =>
      apiFetch<FiscalDocument>(`${FISCAL}/nfse/emit/`, {
        method: "POST",
        body: JSON.stringify({ service_order_id: serviceOrderId }),
      }),
    onSuccess: (doc) => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
      if (doc.service_order) {
        // Invalida a OS para refletir o novo documento fiscal
        qc.invalidateQueries({ queryKey: ["service-orders", doc.service_order] })
      }
    },
  })
}

/** Emite NFS-e manual ad-hoc sem OS vinculada (ADMIN+). */
export const useEmitManualNfse = () =>
  useCreate<FiscalDocument, ManualNfseInput>("fiscal/nfse/emit-manual", {
    invalidateKey: fiscalKeys.all,
  })

// ─── Hooks NF-e de Produto (07A) ─────────────────────────────────────────────

/** Emite NF-e de produto a partir de uma OS (CONSULTANT+). */
export function useEmitNfe() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ service_order_id, forma_pagamento = "01" }: NfeEmitFromOsInput) =>
      apiFetch<FiscalDocument>(`${FISCAL}/nfe/emit/`, {
        method: "POST",
        body: JSON.stringify({ service_order_id, forma_pagamento }),
      }),
    onSuccess: (doc) => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
      if (doc.service_order) {
        qc.invalidateQueries({ queryKey: ["service-orders", doc.service_order] })
      }
    },
  })
}

/** Emite NF-e de produto manual ad-hoc sem OS vinculada (ADMIN+). */
export const useEmitManualNfe = () =>
  useCreate<FiscalDocument, ManualNfeInput>("fiscal/nfe/emit-manual", {
    invalidateKey: fiscalKeys.all,
  })

/** Envia documento fiscal autorizado por email (CONSULTANT+). */
export function useSendFiscalEmail() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      documentId,
      emails,
    }: {
      documentId: string
      emails: string[]
    }) => {
      return apiFetch(`${FISCAL}/documents/${documentId}/send-email/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ emails }),
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
    },
  })
}

/** Emite Carta de Correção Eletrônica para NF-e autorizada (MANAGER+). */
export function useCCe() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({ documentId, correcao }: { documentId: string; correcao: string }) => {
      return apiFetch(`${FISCAL}/documents/${documentId}/cce/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ correcao }),
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
    },
  })
}

/** Substitui NFS-e autorizada emitindo nova em seu lugar (ADMIN+). */
export const useSubstituirNfse = () =>
  useCreate<
    { status: string; nova_ref: string },
    {
      chave_nfse_substituida: string
      service_order_id?: string
      codigo_justificativa?: string
    }
  >("fiscal/nfse/substituir", { invalidateKey: fiscalKeys.all })

/** Cancela documento fiscal autorizado (MANAGER+). */
export function useCancelFiscalDoc() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({ id, justificativa }: { id: string; justificativa: string }) =>
      apiFetch<FiscalDocument>(`${FISCAL}/documents/${id}/`, {
        method: "DELETE",
        body: JSON.stringify({ justificativa }),
      }),
    onSuccess: (_doc, { id }) => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
      qc.invalidateQueries({ queryKey: fiscalKeys.document(id) })
    },
  })
}

// ─── S3-T3: Inutilização de Numeração NF-e ──────────────────────────────────

export const useInutilizacao = () =>
  useCreate<
    unknown,
    {
      serie: number
      numero_inicial: number
      numero_final: number
      justificativa: string
    }
  >("fiscal/nfe/inutilizacao", { invalidateKey: ["inutilizacoes"] })

export function useInutilizacoes() {
  return useQuery({
    queryKey: ["inutilizacoes"],
    queryFn: () => apiFetch<Array<{
      id: string;
      payload: Record<string, unknown>;
      response_data: Record<string, unknown>;
      created_at: string;
    }>>(`${FISCAL}/nfe/inutilizacoes/`),
  })
}

// ─── Resumo Fiscal Mensal ────────────────────────────────────────────────────

export function useResumoFiscal(year: number, month: number) {
  return useQuery({
    queryKey: [...fiscalKeys.all, "resumo", year, month],
    queryFn: () => apiFetch<{
      year: number; month: number;
      nfse: { count: number; total: string };
      nfe: { count: number; total: string };
      impostos: { iss: string; icms: string; pis: string; cofins: string };
      total_emitidas: number; total_canceladas: number;
    }>(`${FISCAL}/resumo-mensal/?year=${year}&month=${month}`),
    enabled: Boolean(year && month),
  })
}

// ─── NFC-e (Cupom Fiscal Eletrônico) ─────────────────────────────────────────

/** Emite NFC-e ao consumidor (CONSULTANT+). */
export function useEmitNfce() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (data: {
      itens: Array<{
        codigo_produto?: string;
        descricao: string;
        ncm: string;
        unidade?: string;
        quantidade: number;
        valor_unitario: string;
        valor_desconto?: string;
      }>;
      forma_pagamento?: string;
      cpf_destinatario?: string;
      nome_destinatario?: string;
      observacoes?: string;
    }) => {
      return apiFetch(`${FISCAL}/nfce/emit/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: fiscalKeys.all })
    },
  })
}

// ─── S4-T4: NF-e Entrada — match e link com Pedido de Compra ─────────────────

export interface PurchaseOrderMatch {
  id: string
  number: string
  supplier_name: string
  total: string
  status: string
  created_at: string
}

export function useNfeEntradaMatchPO(nfeEntradaId: string) {
  return useQuery({
    queryKey: ["nfe-entrada", nfeEntradaId, "match-po"],
    queryFn: () =>
      fetchList<PurchaseOrderMatch>(`${FISCAL}/nfe-entrada/${nfeEntradaId}/match-po/`),
    enabled: Boolean(nfeEntradaId),
  })
}

export function useLinkPO() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async ({
      nfeEntradaId,
      purchaseOrderId,
    }: {
      nfeEntradaId: string
      purchaseOrderId: string
    }) => {
      return apiFetch(`${FISCAL}/nfe-entrada/${nfeEntradaId}/link-po/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ purchase_order_id: purchaseOrderId }),
      })
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["nfe-entrada"] })
    },
  })
}

// ─── Notas recebidas (NF-e e NFS-e emitidas contra o grupo) ──────────────────

export type NotaRecebida = ApiSchema<"NotaRecebida">
export type EstadoDistribuicao = ApiSchema<"EstadoDistribuicao">
export type EventoManifestacao = ApiSchema<"EventoEnum">

export interface NotasRecebidasFiltros {
  empresa_cnpj?: string
  de?: string
  ate?: string
  tipo?: string
  manifestacao?: string
  busca?: string
  page?: number
}

interface Paginada<T> {
  count: number
  results: T[]
}

export function useNotasRecebidas(filtros: NotasRecebidasFiltros) {
  const params = new URLSearchParams()
  Object.entries(filtros).forEach(([k, v]) => {
    if (v) params.set(k, String(v))
  })
  return useQuery({
    queryKey: ["notas-recebidas", "lista", params.toString()],
    queryFn: () =>
      apiFetch<Paginada<NotaRecebida>>(`${FISCAL}/notas-recebidas/?${params.toString()}`),
  })
}

/** Última consulta de cada CNPJ à Receita (lista simples, sem paginação). */
export function useEstadoDistribuicao() {
  return useQuery({
    queryKey: ["notas-recebidas", "estado"],
    queryFn: () => apiFetch<EstadoDistribuicao[]>(`${FISCAL}/notas-recebidas/estado/`),
  })
}

const ESTADO_KEY = ["notas-recebidas", "estado"]
const ultimaConsulta = (e?: EstadoDistribuicao[]) =>
  (e ?? []).map((x) => x.ultima_consulta_em ?? "").sort().at(-1) ?? ""

/**
 * Pede a consulta à Receita (MANAGER+); o servidor responde 202 e consulta em segundo plano.
 * Depois relê o estado e a lista a cada 5 s, por até 60 s ou até a última consulta mudar.
 * Sem `empresa_cnpj`, consulta todas as empresas.
 */
export function useSincronizarNotas() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (empresa_cnpj?: string) =>
      apiFetch<{ detail: string }>(`${FISCAL}/notas-recebidas/sincronizar/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(empresa_cnpj ? { empresa_cnpj } : {}),
      }),
    onSuccess: () => {
      const antes = ultimaConsulta(qc.getQueryData<EstadoDistribuicao[]>(ESTADO_KEY))
      void (async () => {
        for (let i = 0; i < 12; i++) {
          await new Promise((r) => setTimeout(r, 5000))
          await qc.invalidateQueries({ queryKey: ["notas-recebidas"] })
          if (ultimaConsulta(qc.getQueryData<EstadoDistribuicao[]>(ESTADO_KEY)) !== antes) break
        }
      })()
    },
  })
}

/** Manifesta a NF-e na Receita (MANAGER+). */
export function useManifestarNota() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      id,
      evento,
      justificativa,
    }: {
      id: string
      evento: EventoManifestacao
      justificativa?: string
    }) =>
      apiFetch<NotaRecebida>(`${FISCAL}/notas-recebidas/${id}/manifestar/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ evento, ...(justificativa ? { justificativa } : {}) }),
        offline: false,
      }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["notas-recebidas"] }),
  })
}

export type PropostaFinanceira = ApiSchema<"PropostaFinanceira">

/** Parcelas que a nota geraria no contas a pagar e contas já lançadas parecidas com ela. */
export function usePropostaFinanceira(id: string, enabled: boolean) {
  return useQuery({
    enabled,
    queryKey: ["notas-recebidas", "financeiro", id],
    queryFn: () => apiFetch<PropostaFinanceira>(`${FISCAL}/notas-recebidas/${id}/financeiro/`),
    retry: false,
    // sempre a situação de agora: a conta pode ter sido lançada ou cancelada em outra tela
    gcTime: 0,
  })
}

/** Gera as contas a pagar da nota, uma por parcela (um vencimento para cada). */
export function useGerarFinanceiro() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: ({
      id,
      ...payload
    }: { id: string } & ApiSchema<"GerarFinanceiroRequestRequest">) =>
      apiFetch<NotaRecebida>(`${FISCAL}/notas-recebidas/${id}/financeiro/`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
        offline: false,
      }),
    // no sucesso o query-client já atualiza tudo; "já tem conta" quer dizer lista velha na tela
    onError: () => void qc.invalidateQueries({ queryKey: ["notas-recebidas", "lista"] }),
  })
}
