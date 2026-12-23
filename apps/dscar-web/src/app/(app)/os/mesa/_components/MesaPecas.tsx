"use client"

import { useState } from "react"
import Link from "next/link"
import type { Route } from "next"
import { useQueryClient } from "@tanstack/react-query"
import { ChevronDown, Trash2 } from "lucide-react"
import { toast } from "sonner"
import type { CreatePartPayload, ServiceOrder, ServiceOrderPart } from "@paddock/types"
import { formatCurrency } from "@paddock/utils"
import { usePermission } from "@/hooks/usePermission"
import { Button } from "@/components/ui/button"
import { ConfirmDialog } from "@/components/ui/ConfirmDialog"
import { ScrollFade } from "@/components/ui/scroll-fade"
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu"
import { useDeletePart, useUpdatePart } from "../../[numero]/_hooks/useOSItems"
import { PartAddModals, type CompraPrefill, type PartAddMode } from "../../[numero]/_components/tabs/PartsTab/PartAddModals"
import { CampoDireto } from "./CampoDireto"
import { lerValor, podeEditar, situacaoPeca, totaisPecas } from "./mesa-dados"

const moeda = (v: string | number): string =>
  Number(v).toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const quantidade = (v: string): string => Number(v).toLocaleString("pt-BR", { maximumFractionDigits: 2, useGrouping: false })
const positivo = (t: string): string | null => {
  const v = lerValor(t)
  return v !== null && Number(v) > 0 ? v : null
}

interface MesaPecasProps {
  order: ServiceOrder
  parts: ServiceOrderPart[]
}

export function MesaPecas({ order, parts }: MesaPecasProps): React.ReactElement {
  const qc = useQueryClient()
  const verCusto = usePermission("MANAGER")
  const update = useUpdatePart(order.id)
  const remove = useDeletePart(order.id)
  const [addMode, setAddMode] = useState<PartAddMode>(null)
  const [prefill, setPrefill] = useState<CompraPrefill | undefined>()
  const [remover, setRemover] = useState<ServiceOrderPart | null>(null)

  const editavel = podeEditar(order.status)
  const totais = totaisPecas(parts)
  // O total da OS e as pendências da etapa dependem das peças.
  const atualizarOS = (): void => void qc.invalidateQueries({ queryKey: ["service-orders"] })

  async function salvar(id: string, data: Partial<CreatePartPayload>): Promise<void> {
    try {
      await update.mutateAsync({ id, data })
      atualizarOS()
    } catch (e) {
      toast.error("Erro ao salvar a peça. Tente de novo.")
      throw e
    }
  }

  async function confirmarRemocao(part: ServiceOrderPart): Promise<void> {
    try {
      await remove.mutateAsync(part.id)
      atualizarOS()
    } catch {
      toast.error("Erro ao remover a peça. Tente de novo.")
    }
  }

  function campo(p: ServiceOrderPart, qual: "nome" | "qtd" | "preco" | "desconto"): React.ReactElement {
    const nome = p.description
    const bruto = Number(p.quantity) * Number(p.unit_price)
    const comum = { disabled: !editavel }
    if (qual === "nome")
      return (
        <CampoDireto
          {...comum}
          quebra
          label={`Nome da peça ${nome}`}
          value={nome}
          parse={(t) => (t.trim() && t.trim().length <= 300 ? t.trim() : null)}
          onSave={(v) => salvar(p.id, { description: v })}
          className="-ml-2 font-medium"
        />
      )
    if (qual === "qtd")
      return (
        <CampoDireto
          {...comum}
          label={`Quantidade de ${nome}`}
          value={quantidade(p.quantity)}
          inputMode="decimal"
          parse={positivo}
          onSave={(v) => salvar(p.id, { quantity: Number(v) })}
          className="text-right tabular-nums max-md:px-0"
        />
      )
    if (qual === "preco")
      return (
        <CampoDireto
          {...comum}
          label={`Preço de ${nome}`}
          value={moeda(p.unit_price)}
          inputMode="decimal"
          parse={lerValor}
          onSave={(v) => salvar(p.id, { unit_price: Number(v) })}
          className="text-right tabular-nums max-md:px-0"
        />
      )
    return (
      <CampoDireto
        {...comum}
        label={`Desconto de ${nome}`}
        value={moeda(p.discount)}
        inputMode="decimal"
        parse={(t) => {
          const v = lerValor(t)
          return v !== null && Number(v) <= bruto ? v : null
        }}
        onSave={(v) => salvar(p.id, { discount: Number(v) })}
        className="text-right tabular-nums max-md:px-0"
      />
    )
  }

  const margem = (p: ServiceOrderPart): string => {
    const m = totaisPecas([p]).margem
    return m === null ? "—" : `${m.toFixed(0)}%`
  }
  const acaoRemover = (p: ServiceOrderPart): React.ReactElement | null =>
    editavel ? (
      <Button type="button" variant="ghost" size="icon-sm" aria-label={`Remover ${p.description}`} onClick={() => setRemover(p)}>
        <Trash2 className="h-4 w-4" />
      </Button>
    ) : null

  const th = "px-2 pb-2 text-left font-normal text-muted-foreground"
  const thNum = "px-2 pb-2 text-right font-normal text-muted-foreground"

  return (
    <div className="space-y-5">
      {parts.length === 0 ? (
        <p className="border-y border-border py-8 text-muted-foreground">Nenhuma peça nesta OS ainda.</p>
      ) : (
        <>
          <ScrollFade className="hidden md:block">
            <table className="w-full min-w-[860px] text-sm">
              <thead>
                <tr className="border-b border-border">
                  <th className={`${th} pl-0`}>Peça</th>
                  <th className={th}>Quem paga</th>
                  <th className={th}>Situação</th>
                  <th className={thNum}>Qtd.</th>
                  <th className={thNum}>Preço</th>
                  <th className={thNum}>Desconto</th>
                  <th className={thNum}>Venda</th>
                  {verCusto && <th className={thNum}>Custo</th>}
                  {verCusto && <th className={thNum}>Margem</th>}
                  <th><span className="sr-only">Ações</span></th>
                </tr>
              </thead>
              <tbody>
                {parts.map((p) => {
                  const s = situacaoPeca(p, order.id)
                  return (
                    <tr key={p.id} className="border-b border-border">
                      <td className="min-w-[190px] py-1.5 pr-2">{campo(p, "nome")}</td>
                      <td className="px-2">{p.payer_display}</td>
                      <td className="px-2">
                        <span className={s.tom}>{s.texto}</span>
                        {s.acao && (
                          <Link href={s.acao.href as Route} className="block font-medium underline underline-offset-4">
                            {s.acao.label}
                          </Link>
                        )}
                      </td>
                      <td className="w-16">{campo(p, "qtd")}</td>
                      <td className="w-24">{campo(p, "preco")}</td>
                      <td className="w-24">{campo(p, "desconto")}</td>
                      <td className="px-2 text-right font-medium tabular-nums">{moeda(p.total)}</td>
                      {verCusto && <td className="px-2 text-right tabular-nums">{p.custo_real === null ? "—" : moeda(Number(p.custo_real) * Number(p.quantity))}</td>}
                      {verCusto && <td className="px-2 text-right tabular-nums">{margem(p)}</td>}
                      <td className="w-10 text-right">{acaoRemover(p)}</td>
                    </tr>
                  )
                })}
              </tbody>
              <tfoot>
                <tr className="border-t-2 border-foreground font-semibold">
                  <td className="py-3" colSpan={6}>Total</td>
                  <td className="px-2 text-right tabular-nums">{moeda(totais.venda)}</td>
                  {verCusto && <td className="px-2 text-right tabular-nums">{totais.margem === null ? "—" : moeda(totais.custo)}</td>}
                  {verCusto && <td className="px-2 text-right tabular-nums">{totais.margem === null ? "—" : `${totais.margem.toFixed(0)}%`}</td>}
                  <td />
                </tr>
              </tfoot>
            </table>
          </ScrollFade>

          <ul className="border-t border-border md:hidden">
            {parts.map((p) => {
              const s = situacaoPeca(p, order.id)
              return (
                <li key={p.id} className="space-y-2 border-b border-border py-3">
                  <div className="grid grid-cols-[minmax(0,1fr)_44px] items-center">
                    {campo(p, "nome")}
                    {acaoRemover(p)}
                  </div>
                  <p className="text-sm">
                    <span className={s.tom}>{s.texto}</span>
                    <span className="text-muted-foreground">. Paga: {p.payer_display}</span>
                  </p>
                  <div className="grid grid-cols-[56px_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)] gap-1 text-right text-sm">
                    <label className="text-muted-foreground">Qtd.{campo(p, "qtd")}</label>
                    <label className="text-muted-foreground">Preço{campo(p, "preco")}</label>
                    <label className="text-muted-foreground">Desc.{campo(p, "desconto")}</label>
                    <div className="text-muted-foreground">
                      Venda
                      <p className="flex h-11 items-center justify-end text-base font-semibold tabular-nums text-foreground">{moeda(p.total)}</p>
                    </div>
                  </div>
                  {verCusto && p.custo_real !== null && (
                    <p className="text-right text-sm tabular-nums text-muted-foreground">
                      Custo {moeda(Number(p.custo_real) * Number(p.quantity))}, margem {margem(p)}
                    </p>
                  )}
                  {s.acao && (
                    <Button asChild className="h-14 w-full text-base">
                      <Link href={s.acao.href as Route}>{s.acao.label}</Link>
                    </Button>
                  )}
                </li>
              )
            })}
            <li className="flex justify-between border-t-2 border-foreground py-3 font-semibold">
              <span>Total</span>
              <span className="tabular-nums">{formatCurrency(totais.venda)}</span>
            </li>
          </ul>
        </>
      )}

      {editavel ? (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" variant="outline" className="h-14 w-full text-base md:h-10 md:w-auto md:text-sm">
              Adicionar peça
              <ChevronDown className="h-4 w-4" aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            <DropdownMenuItem onClick={() => setAddMode("estoque")}>Do estoque</DropdownMenuItem>
            <DropdownMenuItem onClick={() => setAddMode("compra")}>Comprar</DropdownMenuItem>
            <DropdownMenuItem onClick={() => setAddMode("seguradora")}>Seguradora fornece</DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        <p className="text-sm text-muted-foreground">OS pronta, entregue ou cancelada: as peças não mudam mais.</p>
      )}

      <PartAddModals
        orderId={order.id}
        mode={addMode}
        compraPrefill={prefill}
        onModeChange={(mode, p) => {
          setAddMode(mode)
          setPrefill(p)
          if (mode === null) atualizarOS()
        }}
      />
      <ConfirmDialog
        open={remover !== null}
        onOpenChange={(open) => !open && setRemover(null)}
        title="Remover peça"
        description={`Remover “${remover?.description ?? ""}” da OS? Se veio do estoque, a unidade volta a ficar livre.`}
        confirmLabel="Remover"
        variant="destructive"
        onConfirm={() => {
          if (remover) void confirmarRemocao(remover)
          setRemover(null)
        }}
      />
    </div>
  )
}
