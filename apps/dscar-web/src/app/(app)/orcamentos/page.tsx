"use client"

import { Button } from "@/components/ui/button"
import { PageHeader } from "@/components/ui/page-header"
import { NativeSelect } from "@/components/ui/native-select";
import { useState } from "react"
import { CheckCircle2, CircleDollarSign, FilePen, Plus, Send } from "lucide-react"
import { KpiStrip } from "@/components/ui/kpi-strip"
import Link from "next/link"
import type { Route } from "next"
import { useOrcamentos } from "@/hooks/useQuotes"
import { ORCAMENTO_STATUS_LABEL, ORCAMENTO_STATUS_BADGE } from "@paddock/utils"
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table"

const formatBRL = (v: string | number) =>
  parseFloat(String(v)).toLocaleString("pt-BR", { style: "currency", currency: "BRL" })

export default function OrcamentosPage() {
  const [statusFilter, setStatusFilter] = useState("")

  const { data: orcamentos = [], isLoading } = useOrcamentos(
    statusFilter ? { status: statusFilter } : undefined
  )

  const rascunhos  = orcamentos.filter((o) => o.status === "rascunho").length
  const enviados   = orcamentos.filter((o) => o.status === "enviado").length
  const aprovados  = orcamentos.filter((o) => ["aprovado", "aprovado_parc"].includes(o.status)).length
  const totalValue = orcamentos
    .filter((o) => o.status !== "recusado" && o.status !== "expirado")
    .reduce((acc, o) => acc + parseFloat(o.total), 0)

  return (
    <div className="space-y-6">
      <PageHeader
        title="Orçamentos"
        description={`${orcamentos.length} orçamento${orcamentos.length !== 1 ? "s" : ""}`}
        actions={
          <Button asChild>
            <Link href={"/orcamentos/novo" as Route}>
              <Plus className="h-4 w-4" />
              Novo Orçamento
            </Link>
          </Button>
        }
      />

      <KpiStrip
        items={[
          { label: "Rascunhos", value: String(rascunhos), icon: <FilePen className="h-3.5 w-3.5" />, iconClass: "bg-muted text-muted-foreground" },
          { label: "Enviados", value: String(enviados), icon: <Send className="h-3.5 w-3.5" />, iconClass: "bg-info-500/10 text-info-400" },
          { label: "Aprovados", value: String(aprovados), icon: <CheckCircle2 className="h-3.5 w-3.5" />, iconClass: "bg-success-500/10 text-success-400" },
          { label: "Volume", value: formatBRL(totalValue), icon: <CircleDollarSign className="h-3.5 w-3.5" />, iconClass: "bg-warning-500/10 text-warning-400" },
        ]}
      />

      {/* Filtros */}
      <div className="flex items-center gap-3">
        <NativeSelect
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
        >
          <option value="">Todos os status</option>
          {Object.entries(ORCAMENTO_STATUS_LABEL).map(([k, v]) => (
            <option key={k} value={k}>{v}</option>
          ))}
        </NativeSelect>
      </div>

      {/* Tabela */}
      {isLoading ? (
        <div className="text-muted-foreground text-sm">Carregando...</div>
      ) : orcamentos.length === 0 ? (
        <div className="rounded-lg border border-border bg-muted/50 p-8 text-center text-muted-foreground text-sm">
          Nenhum orçamento encontrado.
        </div>
      ) : (
        <div className="rounded-lg border border-border overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/50">
                <TableHead>Número</TableHead>
                <TableHead>Cliente</TableHead>
                <TableHead>Veículo</TableHead>
                <TableHead>Seguradora</TableHead>
                <TableHead className="text-right">Total</TableHead>
                <TableHead>Validade</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {orcamentos.map((orc) => (
                <TableRow
                  key={orc.id}
                  className="hover:bg-muted/50 cursor-pointer"
                  onClick={() => { window.location.href = `/orcamentos/${orc.id}` }}
                >
                  <TableCell className="text-foreground font-medium">
                    {orc.numero} <span className="text-muted-foreground text-xs">v{orc.versao}</span>
                  </TableCell>
                  <TableCell className="text-foreground/80">{orc.customer_nome}</TableCell>
                  <TableCell className="text-foreground/60">
                    {orc.veiculo_marca} {orc.veiculo_modelo} {orc.veiculo_ano}
                    {orc.veiculo_placa && (
                      <span className="ml-1 text-xs text-muted-foreground">{orc.veiculo_placa}</span>
                    )}
                  </TableCell>
                  <TableCell className="text-foreground/60">{orc.seguradora ?? "—"}</TableCell>
                  <TableCell className="text-right text-foreground/80">{formatBRL(orc.total)}</TableCell>
                  <TableCell className="text-foreground/60">
                    {new Date(orc.validade).toLocaleDateString("pt-BR")}
                  </TableCell>
                  <TableCell>
                    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${ORCAMENTO_STATUS_BADGE[orc.status]}`}>
                      {ORCAMENTO_STATUS_LABEL[orc.status]}
                    </span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}
