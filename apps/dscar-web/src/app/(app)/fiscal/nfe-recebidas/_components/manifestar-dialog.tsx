"use client"

import { useState } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { Textarea } from "@/components/ui/textarea"
import { useManifestarNota, type EventoManifestacao, type NotaRecebida } from "@/hooks/useFiscal"

export const EVENTOS_COM_DIALOG: Record<Exclude<EventoManifestacao, "ciencia">, string> = {
  confirmacao: "Confirmar operação",
  desconhecimento: "Desconhecer operação",
  nao_realizada: "Operação não realizada",
}

const MIN = 15
const MAX = 255

interface ManifestarDialogProps {
  nota: NotaRecebida
  evento: Exclude<EventoManifestacao, "ciencia">
  onClose: () => void
}

/** Confirmação das manifestações definitivas; "não realizada" exige justificativa (15–255). */
export function ManifestarDialog({ nota, evento, onClose }: ManifestarDialogProps) {
  const [justificativa, setJustificativa] = useState("")
  const manifestar = useManifestarNota()
  const exigeJustificativa = evento === "nao_realizada"
  const tamanho = justificativa.trim().length
  const invalida = exigeJustificativa && (tamanho < MIN || tamanho > MAX)

  async function enviar() {
    try {
      await manifestar.mutateAsync({
        id: nota.id,
        evento,
        justificativa: exigeJustificativa ? justificativa.trim() : undefined,
      })
      toast.success(`${EVENTOS_COM_DIALOG[evento]}: registrado na Receita.`)
      onClose()
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Não foi possível manifestar a nota.")
    }
  }

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="flex max-h-[90dvh] flex-col">
        <DialogHeader>
          <DialogTitle>{EVENTOS_COM_DIALOG[evento]}</DialogTitle>
          <DialogDescription>
            NF-e {nota.numero}/{nota.serie} · {nota.emitente_nome}
          </DialogDescription>
        </DialogHeader>
        <div className="min-h-0 flex-1 space-y-2 py-3">
          {exigeJustificativa && (
            <>
              <Textarea
                value={justificativa}
                onChange={(e) => setJustificativa(e.target.value)}
                maxLength={MAX}
                rows={4}
                placeholder="Explique por que a operação não se realizou"
                aria-label="Justificativa"
              />
              <p
                className={`text-right text-xs tabular-nums ${
                  tamanho > 0 && tamanho < MIN ? "text-error-400" : "text-muted-foreground"
                }`}
              >
                {tamanho}/{MAX} (mínimo {MIN})
              </p>
            </>
          )}
          <p className="text-xs text-muted-foreground">Esta manifestação é definitiva na Receita.</p>
        </div>
        <DialogFooter className="flex-wrap gap-2">
          <Button type="button" variant="outline" onClick={onClose} disabled={manifestar.isPending}>
            Cancelar
          </Button>
          <Button type="button" onClick={enviar} disabled={invalida || manifestar.isPending}>
            {manifestar.isPending ? "Enviando..." : "Manifestar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
