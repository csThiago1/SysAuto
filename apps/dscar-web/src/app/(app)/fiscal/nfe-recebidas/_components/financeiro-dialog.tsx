"use client"

import { useState } from "react"
import Link from "next/link"
import type { Route } from "next"
import { toast } from "sonner"

import { formatCurrency, formatDate } from "@paddock/utils"

import { CategorySelect, FormField } from "@/app/(app)/financeiro/contas-pagar/_components/form-parts"
import { Button } from "@/components/ui/button"
import { DateField } from "@/components/ui/date-field"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { useGerarFinanceiro, usePropostaFinanceira, type NotaRecebida } from "@/hooks/useFiscal"

interface FinanceiroDialogProps {
  nota: NotaRecebida
  onClose: () => void
}

/** Lança a nota no contas a pagar: parcelas do XML, com vencimento editável. */
export function FinanceiroDialog({ nota, onClose }: FinanceiroDialogProps) {
  const gerar = useGerarFinanceiro()
  // Ao gerar, a proposta deixa de valer: consultar de novo só devolveria "já tem conta".
  const { data: proposta, isLoading, error } = usePropostaFinanceira(
    nota.id,
    !gerar.isPending && !gerar.isSuccess,
  )
  const [editados, setEditados] = useState<Record<number, string>>({})
  const [categoria, setCategoria] = useState("")

  const parcelas = proposta?.parcelas ?? []
  const parecidas = proposta?.parecidas ?? []
  const vencimentos = parcelas.map((p, i) => editados[i] ?? p.vencimento ?? "")
  const semVencimento = parcelas.some((p) => !p.vencimento)

  async function enviar() {
    try {
      await gerar.mutateAsync({ id: nota.id, vencimentos, category_id: categoria || null })
      toast.success(
        parcelas.length === 1 ? "Conta a pagar gerada." : `${parcelas.length} contas a pagar geradas.`,
      )
      onClose()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Não foi possível gerar o financeiro.")
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[90dvh] flex-col">
        <DialogHeader>
          <DialogTitle>Gerar financeiro</DialogTitle>
          <DialogDescription>
            {nota.tipo === "nfe" ? "NF-e" : "NFS-e"} {nota.numero} · {nota.emitente_nome}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto py-3">
          {isLoading && <p className="text-xs text-muted-foreground">Lendo as parcelas da nota...</p>}
          {error && (
            <p role="alert" className="text-sm text-error-400">
              {error.message}
            </p>
          )}

          {parecidas.length > 0 && (
            <div role="alert" className="space-y-1.5 rounded-md bg-warning-500/10 px-3 py-2.5 text-xs">
              <p className="font-medium text-warning-400">
                Pode já estar lançada. Confira antes de gerar:
              </p>
              {parecidas.map((c) => (
                <Link
                  key={c.id}
                  href={`/financeiro/contas-pagar/${c.id}` as Route}
                  target="_blank"
                  className="grid grid-cols-[minmax(0,1fr)_96px] gap-x-2 text-foreground hover:underline"
                >
                  <span className="truncate">{c.fornecedor}</span>
                  <span className="text-right font-mono tabular-nums">{formatCurrency(c.amount)}</span>
                  <span className="truncate text-muted-foreground">
                    {[c.document_number, c.status_display].filter(Boolean).join(" · ")}
                  </span>
                  <span className="text-right font-mono tabular-nums text-muted-foreground">
                    {formatDate(c.due_date)}
                  </span>
                </Link>
              ))}
            </div>
          )}

          {proposta && (
            <>
              <div className="space-y-2">
                <p className="text-xs font-medium text-foreground/70">
                  {semVencimento ? "A nota não traz o vencimento: informe a data." : "Parcelas da nota"}
                </p>
                {parcelas.map((p, i) => (
                  <div
                    key={i}
                    className="grid grid-cols-[32px_minmax(0,1fr)_84px] items-center gap-2"
                  >
                    <span className="font-mono text-xs tabular-nums text-muted-foreground">
                      {i + 1}/{parcelas.length}
                    </span>
                    <DateField
                      value={vencimentos[i]}
                      onChange={(v) => setEditados((atual) => ({ ...atual, [i]: v }))}
                      placeholder="Vencimento"
                    />
                    <span className="text-right font-mono text-sm tabular-nums text-foreground">
                      {formatCurrency(p.valor)}
                    </span>
                  </div>
                ))}
              </div>
              <FormField label="Categoria">
                <CategorySelect value={categoria} onChange={setCategoria} />
              </FormField>
            </>
          )}
        </div>

        <DialogFooter className="flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={gerar.isPending}>
            Cancelar
          </Button>
          <Button
            type="button"
            onClick={enviar}
            disabled={!proposta || vencimentos.some((v) => !v) || gerar.isPending}
          >
            {gerar.isPending ? "Gerando..." : "Gerar financeiro"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
