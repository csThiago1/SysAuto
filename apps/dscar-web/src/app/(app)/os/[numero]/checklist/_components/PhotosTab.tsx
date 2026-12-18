"use client"

import type { ReactElement } from "react"
import { Camera, Loader2 } from "lucide-react"
import { toast } from "sonner"

import { cn } from "@/lib/utils"

import { useChecklistPhotos, useUploadChecklistPhoto } from "../_hooks/useChecklistPhotos"

/** Fotos fixas da entrada. O nome vai como legenda e sai assim no PDF do checklist. */
export const FIXED_SHOTS = [
  { slot: "painel_km", label: "Painel / KM" },
  { slot: "chave", label: "Chave" },
  { slot: "documento", label: "Documento (CRLV)" },
  { slot: "frente", label: "Frente" },
  { slot: "traseira", label: "Traseira" },
  { slot: "lateral_esquerda", label: "Lateral esquerda" },
  { slot: "lateral_direita", label: "Lateral direita" },
  { slot: "interior", label: "Interior" },
] as const

export function PhotosTab({ osId, locked }: { osId: string; locked: boolean }): ReactElement {
  const photos = useChecklistPhotos(osId)
  const upload = useUploadChecklistPhoto(osId)

  async function take(file: File | undefined, slot: string, caption: string): Promise<void> {
    if (!file) return
    try {
      await upload.mutateAsync({ file, slot, caption })
    } catch {
      toast.error("Não deu para enviar a foto. Tente de novo.")
    }
  }

  return (
    <div className="space-y-2">
      <p className="text-xs text-muted-foreground">
        Toque no item e tire a foto: o nome já sai no PDF. Foto de avaria se tira no próprio dano.
      </p>
      <div className="grid grid-cols-2 gap-2">
        {FIXED_SHOTS.map(({ slot, label }) => {
          const taken = (photos.data ?? []).filter((p) => p.slot === slot)
          const last = taken.at(-1)
          return (
            <label
              key={slot}
              className={cn(
                "relative flex aspect-[4/3] flex-col justify-end overflow-hidden rounded-[11px] bg-muted",
                locked ? "cursor-default" : "cursor-pointer",
              )}
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              {last?.url && <img src={last.url} alt="" className="absolute inset-0 h-full w-full object-cover" loading="lazy" />}
              {!last && (
                <span className="absolute inset-0 flex items-center justify-center text-muted-foreground">
                  <Camera className="h-5 w-5" />
                </span>
              )}
              <span className="relative flex items-center justify-between gap-2 bg-black/60 px-2 py-1 text-xs font-medium text-white">
                <span className="min-w-0 truncate">{label}</span>
                {taken.length > 1 && <span className="tabular-nums">{taken.length}</span>}
              </span>
              <input
                type="file"
                accept="image/*"
                capture="environment"
                className="sr-only"
                aria-label={last ? `Tirar outra foto: ${label}` : `Tirar foto: ${label}`}
                disabled={locked || upload.isPending}
                onChange={(e) => {
                  void take(e.target.files?.[0], slot, label)
                  e.target.value = ""
                }}
              />
            </label>
          )
        })}
      </div>
      {upload.isPending && (
        <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
          <Loader2 className="h-3.5 w-3.5 animate-spin" /> Enviando foto…
        </p>
      )}
    </div>
  )
}
