"use client"

/**
 * NativeSelect — <select> nativo com visual do design system.
 *
 * Drop-in pros forms RHF: aceita {...register("campo")} via forwardRef.
 * appearance-none + chevron próprio tira a cara de controle do SO;
 * a lista aberta continua nativa (acessível e sem JS extra).
 */

import * as React from "react"
import { ChevronDown } from "lucide-react"
import { FORM_SELECT } from "@paddock/utils"
import { cn } from "@/lib/utils"

export const NativeSelect = React.forwardRef<
  HTMLSelectElement,
  React.SelectHTMLAttributes<HTMLSelectElement> & { wrapperClassName?: string }
>(function NativeSelect({ className, wrapperClassName, children, ...props }, ref) {
  return (
    <div className={cn("relative w-full min-w-0", wrapperClassName)}>
      {/* max-w-full: com w-auto o select tomava a largura da opção mais longa e
          vazava por cima do campo vizinho quando o wrapper tinha largura máxima. */}
      <select ref={ref} className={cn(FORM_SELECT, "max-w-full truncate", className)} {...props}>
        {children}
      </select>
      <ChevronDown className="pointer-events-none absolute right-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
    </div>
  )
})
