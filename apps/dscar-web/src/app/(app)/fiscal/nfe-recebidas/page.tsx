"use client"

/**
 * NF-e Recebidas — Lista de NF-e de entrada (dados locais)
 *
 * Mostra NFeEntrada do banco local. O download das NF-e recebidas pela Receita ainda
 * não está disponível (o backend responde 400 com o aviso mostrado na página).
 */

import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { NativeSelect } from "@/components/ui/native-select";
import { useState } from "react"
import { fetchList } from "@/lib/api"
import { useQuery } from "@tanstack/react-query"
import { formatDate, formatCurrency } from "@paddock/utils"
import { NFE_ENTRADA_STATUS_LABEL, NFE_ENTRADA_STATUS_BADGE } from "@paddock/utils"
import { cn } from "@/lib/utils"

const FISCAL = "/api/proxy/fiscal"

// ─── Types ───────────────────────────────────────────────────────────────────

interface NFeEntradaItem {
  id: string
  numero_item: number
  descricao_original: string
  quantidade: string
  valor_total_com_tributos: string
}

interface NFeEntradaLocal {
  id: string
  chave_acesso: string
  numero: string
  serie: string
  emitente_cnpj: string
  emitente_nome: string
  data_emissao: string | null
  valor_total: string
  status: string
  auto_imported: boolean
  estoque_gerado: boolean
  created_at: string
  itens?: NFeEntradaItem[]
}

// ─── Hooks ───────────────────────────────────────────────────────────────────

function useNfeEntradas(statusFilter = "") {
  const params = statusFilter ? `?status=${statusFilter}` : ""
  return useQuery({
    queryKey: ["nfe-entrada", statusFilter],
    queryFn: () => fetchList<NFeEntradaLocal>(`${FISCAL}/nfe-entrada/${params}`),
  })
}

// ─── Row ─────────────────────────────────────────────────────────────────────

function NfeEntradaRow({ nfe }: { nfe: NFeEntradaLocal }) {
  const cnpjFmt = (cnpj: string) =>
    cnpj.length === 14
      ? cnpj.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5")
      : cnpj

  return (
    <TableRow>
      <TableCell>
        <p className="text-xs text-foreground/80 font-medium">{nfe.emitente_nome || "—"}</p>
        <p className="text-xs text-muted-foreground font-mono mt-0.5">
          {nfe.emitente_cnpj ? cnpjFmt(nfe.emitente_cnpj) : "—"}
        </p>
      </TableCell>

      <TableCell className="text-xs text-foreground/60">
        {nfe.numero}/{nfe.serie}
      </TableCell>

      <TableCell
        className="text-xs font-mono text-muted-foreground max-w-[140px] truncate"
        title={nfe.chave_acesso}
      >
        {nfe.chave_acesso
          ? `${nfe.chave_acesso.slice(0, 10)}…${nfe.chave_acesso.slice(-6)}`
          : "—"}
      </TableCell>

      <TableCell className="text-xs text-foreground/80 text-right tabular-nums">
        {formatCurrency(nfe.valor_total)}
      </TableCell>

      <TableCell className="text-xs text-muted-foreground">
        {formatDate(nfe.data_emissao)}
      </TableCell>

      <TableCell>
        <span
          className={cn(
            "inline-flex items-center rounded-full border px-2 py-0.5 text-xs font-medium",
            NFE_ENTRADA_STATUS_BADGE[nfe.status] ?? ""
          )}
        >
          {NFE_ENTRADA_STATUS_LABEL[nfe.status] ?? nfe.status}
        </span>
        {nfe.auto_imported && (
          <span className="ml-1.5 text-xs text-info-400/60" title="Importada automaticamente">
            auto
          </span>
        )}
      </TableCell>

      <TableCell />
    </TableRow>
  )
}

// ─── Page ────────────────────────────────────────────────────────────────────

export default function NfeRecebidasPage() {
  const [statusFilter, setStatusFilter] = useState("")
  const { data: nfes = [], isLoading } = useNfeEntradas(statusFilter)

  return (
    <div className="px-0 py-3 md:p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div>
            <h1 className="page-title">NF-e Recebidas</h1>
            <p className="text-xs text-muted-foreground mt-0.5">
              NF-e de entrada (compras de pecas e insumos)
            </p>
          </div>
        </div>
      </div>

      <p className="rounded-md border border-border bg-muted/30 px-3 py-2 text-xs text-muted-foreground">
        Download de NF-e recebidas pela Receita ainda não disponível.
      </p>

      {/* Filters */}
      <div className="flex gap-3">
        <NativeSelect
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
        >
          <option value="">Todos os status</option>
          <option value="importada">Importada</option>
          <option value="validada">Validada</option>
          <option value="estoque_gerado">Estoque Gerado</option>
        </NativeSelect>
      </div>

      {/* Table */}
      <div className="rounded-md bg-muted/30 border border-white/[0.07] overflow-hidden">
        <Table>
          <TableHeader>
            <TableRow>
              {["Emitente", "Num/Serie", "Chave", "Valor", "Emissao", "Status", ""].map((h) => (
                <TableHead
                  key={h}
                  className={cn(
                    h === "Valor" && "text-right"
                  )}
                >
                  {h}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {isLoading ? (
              <TableRow>
                <TableCell colSpan={7} className="py-12 text-center text-xs text-muted-foreground">
                  Carregando...
                </TableCell>
              </TableRow>
            ) : nfes.length === 0 ? (
              <TableRow>
                <TableCell colSpan={7} className="py-12 text-center text-xs text-muted-foreground">
                  Nenhuma NF-e de entrada encontrada.
                </TableCell>
              </TableRow>
            ) : (
              nfes.map((nfe) => <NfeEntradaRow key={nfe.id} nfe={nfe} />)
            )}
          </TableBody>
        </Table>
      </div>

      {/* Footer */}
      <div className="text-xs text-muted-foreground">
        {nfes.length} NF-e de entrada
      </div>
    </div>
  )
}
