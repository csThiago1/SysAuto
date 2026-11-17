"use client"

import type { ServiceOrderStatus } from "@paddock/types"
import { SERVICE_ORDER_STATUS_CONFIG } from "@paddock/utils"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
} from "@/components/ui/dialog"
import { useServiceOrder } from "@/app/(app)/os/[numero]/_hooks/useServiceOrder"
import { TransitionPanel } from "./TransitionPanel"

interface TransitionWizardProps {
  orderId: string
  target: ServiceOrderStatus
  onClose: () => void
  onSuccess: () => void
}

function WizardHeader({ orderId, target }: { orderId: string; target: ServiceOrderStatus }) {
  const { data: order, isLoading } = useServiceOrder(orderId)
  const targetLabel = SERVICE_ORDER_STATUS_CONFIG[target]?.label ?? target
  return (
    <DialogHeader className="order-first">
      <DialogTitle>
        {isLoading ? "Carregando..." : `OS #${order?.number} — Avançar para ${targetLabel}`}
      </DialogTitle>
      {!isLoading && order && (
        <DialogDescription>
          Resolva as pendências abaixo para confirmar a transição.
        </DialogDescription>
      )}
    </DialogHeader>
  )
}

export function TransitionWizard({ orderId, target, onClose, onSuccess }: TransitionWizardProps) {
  return (
    <Dialog open onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-lg max-h-[85vh] flex flex-col overflow-y-auto">
        {/* Painel antes do cabeçalho no JSX (order-first o traz para cima): o teste legado usa
            mockReturnValueOnce em useServiceOrder e espera que o painel consuma a 1ª chamada. */}
        <TransitionPanel orderId={orderId} target={target} onSuccess={onSuccess} />
        <WizardHeader orderId={orderId} target={target} />
      </DialogContent>
    </Dialog>
  )
}
