"use client"
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table"

import { use } from "react"
import { ArrowLeft, CheckCircle, AlertCircle, Package, Layers } from "lucide-react"
import Link from "next/link"
import { toast } from "sonner"
import { useNFeEntrada, useGerarEstoque, useReconciliarItem } from "@/hooks/useInventory"
import type { NFeEntradaItem, StatusReconciliacao } from "@paddock/types"
import { NativeSelect } from "@/components/ui/native-select"
import { Button } from "@/components/ui/button"
import { ScrollFade } from "@/components/ui/scroll-fade"
import { formatCNPJ } from "@paddock/utils"

const RECONCILIACAO_LABELS: Record<StatusReconciliacao, string> = {
  pendente: "Pendente",
  peca: "Peça",
  insumo: "Insumo",
  ignorado: "Ignorado",
}

const RECONCILIACAO_COLORS: Record<StatusReconciliacao, string> = {
  pendente: "text-warning-400 bg-warning-400/10",
  peca: "text-success-400 bg-success-400/10",
  insumo: "text-info-400 bg-info-400/10",
  ignorado: "text-muted-foreground bg-muted/50",
}

function ReconciliacaoSelect({
  nfeId,
  item,
  disabled,
}: {
  nfeId: string
  item: NFeEntradaItem
  disabled: boolean
}) {
  const reconciliarMutation = useReconciliarItem(nfeId, item.id)

  async function handleReconciliar(tipo: string) {
    try {
      await reconciliarMutation.mutateAsync({
        status_reconciliacao: tipo as StatusReconciliacao,
      })
      toast.success("Item reconciliado.")
    } catch {
      toast.error("Erro ao reconciliar item.")
    }
  }

  return (
    <NativeSelect
      value={item.status_reconciliacao}
      onChange={(e) => handleReconciliar(e.target.value)}
      disabled={disabled || reconciliarMutation.isPending}
      wrapperClassName="w-auto"
      className={`w-auto text-xs ${RECONCILIACAO_COLORS[item.status_reconciliacao]}`}
    >
      <option value="pendente" className="bg-card text-foreground">Pendente</option>
      <option value="peca" className="bg-card text-foreground">Peça</option>
      <option value="insumo" className="bg-card text-foreground">Insumo</option>
      <option value="ignorado" className="bg-card text-foreground">Ignorado</option>
    </NativeSelect>
  )
}

export default function NFeEntradaDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params)
  const { data: nfe, isLoading } = useNFeEntrada(id)
  const gerarEstoqueMutation = useGerarEstoque(id)

  const pendentes = nfe?.itens.filter((i) => i.status_reconciliacao === "pendente").length ?? 0

  async function handleGerarEstoque() {
    try {
      const result = await gerarEstoqueMutation.mutateAsync()
      toast.success(
        `Estoque gerado: ${result.unidades_criadas} unidades, ${result.lotes_criados} lotes. ` +
        `${result.pendentes_reconciliacao} itens pendentes.`
      )
    } catch {
      toast.error("Erro ao gerar estoque. Verifique se todos os itens estão reconciliados.")
    }
  }

  if (isLoading) {
    return <div className="px-0 py-3 md:p-6 text-muted-foreground text-sm">Carregando...</div>
  }

  if (!nfe) {
    return <div className="px-0 py-3 md:p-6 text-muted-foreground text-sm">NF-e não encontrada.</div>
  }

  return (
    <div className="px-0 py-3 md:p-6 space-y-6">
      {/* Header */}
      <div className="flex items-start justify-between">
        <div className="flex items-center gap-3">
          <Link href="/estoque/nfe-recebida" className="text-muted-foreground hover:text-foreground transition-colors">
            <ArrowLeft className="h-5 w-5" />
          </Link>
          <div>
            <h1 className="page-title">
              NF-e {nfe.numero || nfe.id.slice(0, 8)}
              {nfe.serie ? ` / ${nfe.serie}` : ""}
            </h1>
            <p className="text-xs text-muted-foreground mt-0.5">{nfe.emitente_nome}</p>
          </div>
        </div>

        {!nfe.estoque_gerado && (
          <Button
            onClick={handleGerarEstoque}
            disabled={gerarEstoqueMutation.isPending || pendentes > 0}
          >
            <Package className="h-4 w-4" />
            {gerarEstoqueMutation.isPending ? "Gerando..." : "Gerar Estoque"}
          </Button>
        )}

        {nfe.estoque_gerado && (
          <div className="flex items-center gap-2 text-success-400 text-sm">
            <CheckCircle className="h-4 w-4" />
            Estoque gerado
          </div>
        )}
      </div>

      {/* Info Card */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-4">
        {[
          { label: "Valor Total", value: parseFloat(nfe.valor_total).toLocaleString("pt-BR", { style: "currency", currency: "BRL" }) },
          { label: "Data Emissão", value: nfe.data_emissao ? new Date(nfe.data_emissao).toLocaleDateString("pt-BR") : "—" },
          { label: "CNPJ Emitente", value: nfe.emitente_cnpj || "—" },
          { label: "CNPJ Destinatário", value: nfe.destinatario_cnpj ? formatCNPJ(nfe.destinatario_cnpj) : "—" },
          { label: "Total de Itens", value: String(nfe.itens.length) },
        ].map(({ label, value }) => (
          <div key={label} className="rounded-lg border border-border bg-muted/50 p-4">
            <p className="text-xs text-muted-foreground mb-1">{label}</p>
            <p className="text-sm font-semibold text-foreground">{value}</p>
          </div>
        ))}
      </div>

      {pendentes > 0 && !nfe.estoque_gerado && (
        <div className="flex items-center gap-2 text-warning-400 bg-warning-400/10 border border-warning-400/20 rounded-lg px-4 py-3 text-sm">
          <AlertCircle className="h-4 w-4 flex-shrink-0" />
          {pendentes} item{pendentes !== 1 ? "s" : ""} pendente{pendentes !== 1 ? "s" : ""} de reconciliação. Reconcilie todos antes de gerar estoque.
        </div>
      )}

      {/* Itens */}
      <div className="space-y-2">
        <h2 className="text-sm font-semibold text-foreground/70">Itens da NF-e</h2>
        <ScrollFade className="rounded-lg border border-border">
          <Table>
            <TableHeader>
              <TableRow className="border-border bg-muted/50 text-muted-foreground text-xs">
                <TableHead className="py-3 w-8">#</TableHead>
                <TableHead className="py-3">Descrição</TableHead>
                <TableHead className="py-3 text-right">Qtd</TableHead>
                <TableHead className="py-3 text-right">Vl. Unit. c/ Trib.</TableHead>
                <TableHead className="py-3 text-right">Total</TableHead>
                <TableHead className="py-3">CFOP</TableHead>
                <TableHead className="py-3">CST/CSOSN</TableHead>
                <TableHead className="py-3 text-right">ICMS-ST retido</TableHead>
                <TableHead className="py-3">Reconciliação</TableHead>
                <TableHead className="py-3">Mapeado</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {nfe.itens.map((item) => (
                <TableRow key={item.id} className="border-white/5">
                  <TableCell className="text-muted-foreground text-xs">{item.numero_item}</TableCell>
                  <TableCell>
                    <p className="text-foreground text-sm">{item.descricao_original}</p>
                    {item.ncm && <p className="text-muted-foreground text-xs mt-0.5">NCM: {item.ncm}</p>}
                  </TableCell>
                  <TableCell className="text-right text-foreground/80">
                    {item.quantidade} {item.unidade_compra}
                  </TableCell>
                  <TableCell className="text-right text-foreground/80">
                    R$ {parseFloat(item.valor_unitario_com_tributos).toFixed(4)}
                  </TableCell>
                  <TableCell className="text-right text-foreground/80">
                    {parseFloat(item.valor_total_com_tributos).toLocaleString("pt-BR", {
                      style: "currency",
                      currency: "BRL",
                    })}
                  </TableCell>
                  <TableCell className="font-mono text-xs tabular-nums text-foreground/80">
                    {item.cfop || "—"}
                  </TableCell>
                  <TableCell className="font-mono text-xs tabular-nums text-foreground/80">
                    {item.cst_icms || item.csosn || "—"}
                  </TableCell>
                  <TableCell className="text-right font-mono text-xs tabular-nums text-foreground/80">
                    {/* retido (CST 60/CSOSN 500) ou, sem retenção, o ST destacado na nota */}
                    {(() => {
                      const v = Number(item.v_icms_st_ret) || Number(item.v_icms_st)
                      return v
                        ? v.toLocaleString("pt-BR", { style: "currency", currency: "BRL" })
                        : "—"
                    })()}
                  </TableCell>
                  <TableCell>
                    <ReconciliacaoSelect
                      nfeId={id}
                      item={item}
                      disabled={nfe.estoque_gerado}
                    />
                  </TableCell>
                  <TableCell className="text-foreground/60 text-xs">
                    {item.peca_nome && (
                      <span className="flex items-center gap-1">
                        <Package className="h-3 w-3" /> {item.peca_nome}
                      </span>
                    )}
                    {item.material_nome && (
                      <span className="flex items-center gap-1">
                        <Layers className="h-3 w-3" /> {item.material_nome}
                      </span>
                    )}
                    {!item.peca_nome && !item.material_nome && "—"}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollFade>
      </div>

      {nfe.chave_acesso && (
        <p className="text-xs text-muted-foreground font-mono break-all">
          Chave: {nfe.chave_acesso}
        </p>
      )}
    </div>
  )
}
