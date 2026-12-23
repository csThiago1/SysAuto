"use client"

import { useRef, useState } from "react"
import { toast } from "sonner"
import { cn } from "@/lib/utils"

interface CampoDiretoProps {
  label: string
  value: string
  /** Devolve o valor pronto para a API ou null quando o texto não serve. */
  parse: (texto: string) => string | null
  onSave: (valor: string) => Promise<unknown>
  disabled?: boolean
  inputMode?: "text" | "decimal" | "numeric"
  placeholder?: string
  /** Texto comprido quebra em linhas em vez de cortar. */
  quebra?: boolean
  className?: string
}

/** Texto que vira campo ao clicar. Enter ou sair salva; Esc desiste; erro volta ao valor anterior. */
export function CampoDireto({ label, value, parse, onSave, disabled, inputMode = "text", placeholder, quebra, className }: CampoDiretoProps): React.ReactElement {
  const [rascunho, setRascunho] = useState<string | null>(null)
  const [salvando, setSalvando] = useState(false)
  const desistiu = useRef(false)
  const invalido = rascunho !== null && parse(rascunho) === null

  async function sair(): Promise<void> {
    const texto = rascunho
    if (desistiu.current || texto === null || texto === value) {
      desistiu.current = false
      setRascunho(null)
      return
    }
    const valor = parse(texto)
    if (valor === null) {
      // fica aberto e marcado até corrigir ou apertar Esc
      toast.error(`${label}: valor inválido, nada foi salvo. Corrija ou aperte Esc.`)
      return
    }
    setSalvando(true)
    try {
      await onSave(valor)
    } catch {
      // o aviso de erro é de quem salva; aqui só volta ao valor anterior
    } finally {
      setSalvando(false)
      setRascunho(null)
    }
  }

  const Campo = quebra ? "textarea" : "input"
  return (
    <Campo
      rows={quebra ? 1 : undefined}
      aria-label={label}
      aria-invalid={invalido || undefined}
      title={invalido ? "Valor inválido. Esc desfaz." : undefined}
      value={rascunho ?? value}
      inputMode={inputMode}
      placeholder={placeholder}
      disabled={disabled || salvando}
      onChange={(e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setRascunho(e.target.value)}
      onBlur={() => void sair()}
      onKeyDown={(e: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
        if (e.key === "Enter") {
          e.preventDefault()
          e.currentTarget.blur()
        }
        if (e.key === "Escape") {
          desistiu.current = true
          e.currentTarget.blur()
        }
      }}
      className={cn(
        "h-11 w-full min-w-0 rounded-sm border border-transparent bg-transparent px-2 text-base text-foreground outline-none transition-colors md:h-9 md:text-sm",
        "enabled:hover:border-border enabled:focus:border-foreground enabled:focus:bg-background aria-[invalid]:!border-error-400",
        quebra && "block h-auto min-h-11 resize-none py-2.5 [field-sizing:content] md:h-auto md:min-h-9 md:py-2",
        className,
      )}
    />
  )
}
