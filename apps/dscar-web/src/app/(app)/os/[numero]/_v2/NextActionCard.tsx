"use client"

/**
 * Quadro "Próxima ação" no topo da OS: de quem é a vez, a etapa seguinte
 * e as pendências dela, com o mesmo painel do assistente do Kanban.
 */

import { useState } from "react"
import { useRouter } from "next/navigation"
import { ArrowRightCircle, ChevronDown } from "lucide-react"
import type { ServiceOrder, ServiceOrderStatus } from "@paddock/types"
import { NEXT_ACTION_OWNER, SERVICE_ORDER_STATUS_CONFIG, nextActionTargets } from "@paddock/utils"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { OSNavigationProvider, TransitionPanel } from "@/components/transition-wizard"

interface NextActionCardProps {
  order: ServiceOrder
  onNavigate: (target: string) => void
  /** Fora da Visão Geral o quadro vira uma linha que abre sob demanda: nas outras abas ele empurrava o conteúdo ~200px para baixo. */
  compact?: boolean
}

export function NextActionCard({ order, onNavigate, compact = false }: NextActionCardProps): React.ReactElement | null {
  const router = useRouter()
  const [choice, setChoice] = useState<ServiceOrderStatus | null>(null)
  const [aberto, setAberto] = useState(false)

  const status = order.status as ServiceOrderStatus
  const targets = nextActionTargets(order)
  if (targets.length === 0) return null

  // Escolha antiga que o servidor não permite mais (a OS mudou de etapa) é descartada.
  const target = targets.length === 1 ? targets[0] : choice && targets.includes(choice) ? choice : null
  const owner = NEXT_ACTION_OWNER[status]
  const currentLabel = SERVICE_ORDER_STATUS_CONFIG[status].label
  const expandido = !compact || aberto

  return (
    <section className="mb-4 rounded-md border border-border bg-card shadow-card">
      <div className={cn("flex items-center gap-x-3 gap-y-1 px-3 md:px-4", !compact && "flex-wrap", expandido ? "border-b border-border py-3" : "py-1.5")}>
        <ArrowRightCircle className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <h2 className="shrink-0 text-sm font-medium text-foreground">Próxima ação</h2>
        {owner && <span className={cn("shrink-0 text-xs text-muted-foreground", compact && "max-md:hidden")}>Vez de: {owner}</span>}
        {target && (
          <span className={cn("min-w-0 text-xs text-muted-foreground", compact && "truncate")}>
            {currentLabel} → {SERVICE_ORDER_STATUS_CONFIG[target].label}
          </span>
        )}
        {compact && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            className="ml-auto shrink-0"
            aria-expanded={aberto}
            onClick={() => setAberto((v) => !v)}
          >
            <span className="max-md:sr-only">{aberto ? "Recolher" : "Pendências"}</span>
            <ChevronDown className={cn("h-3.5 w-3.5 transition-transform", aberto && "rotate-180")} />
          </Button>
        )}
      </div>
      {expandido && (
      <div className="space-y-3 p-4">
        {targets.length > 1 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs text-muted-foreground">Mandar para:</span>
            {targets.map((t) => (
              <Button
                key={t}
                type="button"
                size="sm"
                variant={t === target ? "secondary" : "ghost"}
                aria-pressed={t === target}
                onClick={() => setChoice(t)}
              >
                {SERVICE_ORDER_STATUS_CONFIG[t].label}
              </Button>
            ))}
          </div>
        )}
        {target && (
          <OSNavigationProvider goTo={onNavigate}>
            <TransitionPanel orderId={order.id} target={target} onSuccess={() => router.refresh()} />
          </OSNavigationProvider>
        )}
      </div>
      )}
    </section>
  )
}
