"use client"

import { useEffect, useRef, useState } from "react"
import { useQueryClient } from "@tanstack/react-query"
import { toast } from "sonner"
import { Loader2 } from "lucide-react"
import type { ServiceOrderStatus } from "@paddock/types"
import { SERVICE_ORDER_STATUS_CONFIG } from "@paddock/utils"
import { ApiError } from "@/lib/api"
import { useServiceOrder } from "@/app/(app)/os/[numero]/_hooks/useServiceOrder"
import {
  useTransitionWithValidation,
  useRequestOverride,
} from "@/hooks/useTransitionValidation"
import { useWizard } from "./useWizard"
import { WizardChecklist } from "./WizardChecklist"
import { WizardFooter } from "./WizardFooter"
import { OverrideRequestModal } from "./OverrideRequestModal"
import { ManagerCredentialsModal } from "./ManagerCredentialsModal"
import { JustificationProvider } from "./JustificationContext"

interface TransitionPanelProps {
  orderId: string
  target: ServiceOrderStatus
  onSuccess: () => void
}

// AUTH_DATE_SET fica por último: depende de outros dados da autorização já preenchidos.
function authDateLast<T extends { code: string }>(blocks: T[]): T[] {
  return [...blocks.filter((b) => b.code !== "AUTH_DATE_SET"), ...blocks.filter((b) => b.code === "AUTH_DATE_SET")]
}

export function TransitionPanel({ orderId, target, onSuccess }: TransitionPanelProps) {
  const queryClient = useQueryClient()
  const { data: order, isLoading } = useServiceOrder(orderId)
  const transitionMutation = useTransitionWithValidation(orderId)
  const overrideMutation = useRequestOverride(orderId)
  const { resolvedCodes, markResolved, reset, isAllBlockingResolved } = useWizard()

  const [overrideModalOpen, setOverrideModalOpen] = useState(false)
  const [managerModalOpen, setManagerModalOpen] = useState(false)
  const [overrideReason, setOverrideReason] = useState("")
  const [managerEmail, setManagerEmail] = useState("")
  const [managerPassword, setManagerPassword] = useState("")
  const [justification, setJustification] = useState("")

  const validation = order?.transition_requirements?.[target]
  const hardBlocks = authDateLast(validation?.hard_blocks ?? [])
  const softBlocks = authDateLast(validation?.soft_blocks ?? [])
  const warnings = validation?.warnings ?? []

  // Resolvers de navegação nunca chamam onResolved: ao voltar para a OS, o servidor manda a lista nova.
  const updatedAt = order?.updated_at
  const lastUpdatedAt = useRef(updatedAt)
  useEffect(() => {
    if (lastUpdatedAt.current === updatedAt) return
    lastUpdatedAt.current = updatedAt
    reset()
  }, [updatedAt, reset])

  function handleResolved(code: string): void {
    markResolved(code)
    void queryClient.invalidateQueries({ queryKey: ["service-orders", orderId] })
  }

  const allBlockingResolved = isAllBlockingResolved(hardBlocks, softBlocks)
  const targetLabel = SERVICE_ORDER_STATUS_CONFIG[target]?.label ?? target

  async function handleAdvance(): Promise<void> {
    // Guard: cancelamento exige justificativa de ≥10 chars (espelha o validator client-side
    // do CancelJustificationResolver). Evita que markResolved (monotônico) deixe o user
    // avançar após apagar o texto resolvido.
    if (target === "cancelled" && justification.trim().length < 10) {
      toast.error("Justificativa do cancelamento deve ter pelo menos 10 caracteres")
      return
    }
    try {
      const payload: { new_status: ServiceOrderStatus; justification?: string } = { new_status: target }
      if (target === "cancelled") {
        payload.justification = justification.trim()
      }
      await transitionMutation.mutateAsync(payload)
      toast.success(`Status atualizado para "${targetLabel}"`)
      reset()
      setJustification("")
      onSuccess()
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Erro ao avançar status — tente novamente")
    }
  }

  async function handleForceWithCredentials(): Promise<void> {
    try {
      await transitionMutation.mutateAsync({
        new_status: target,
        force: true,
        manager_email: managerEmail,
        manager_password: managerPassword,
        justification: overrideReason,
      })
      toast.success(`Status atualizado para "${targetLabel}" (liberado pelo gerente)`)
      setManagerModalOpen(false)
      setOverrideModalOpen(false)
      reset()
      onSuccess()
      setManagerEmail("")
      setManagerPassword("")
      setOverrideReason("")
    } catch (err) {
      toast.error(err instanceof ApiError ? err.message : "Credenciais inválidas ou permissão insuficiente")
    }
  }

  async function handleRequestRemoteOverride(): Promise<void> {
    if (!overrideReason.trim()) return
    try {
      await overrideMutation.mutateAsync({ target_status: target, reason: overrideReason })
      setOverrideModalOpen(false)
      setOverrideReason("")
    } catch {
      // handled by hook
    }
  }

  return (
    <JustificationProvider value={{ justification, setJustification }}>
      <div className="space-y-4 py-2">
        {isLoading && (
          <div className="flex items-center justify-center py-8">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        )}

        {!isLoading && order && (
          <>
            <WizardChecklist
              hardBlocks={hardBlocks}
              softBlocks={softBlocks}
              warnings={warnings}
              resolvedCodes={resolvedCodes}
              order={order}
              onResolved={handleResolved}
            />

            <WizardFooter
              targetLabel={targetLabel}
              allBlockingResolved={allBlockingResolved}
              hasSoftBlocks={
                !hardBlocks.some((b) => b.code === "VEHICLE_NEEDS_REVIEW") &&
                (softBlocks.length > 0 || hardBlocks.length > 0)
              }
              isAdvancing={transitionMutation.isPending}
              onAdvance={() => void handleAdvance()}
              onRequestOverride={() => setOverrideModalOpen(true)}
            />
          </>
        )}
      </div>

      <OverrideRequestModal
        open={overrideModalOpen}
        onOpenChange={setOverrideModalOpen}
        orderNumber={String(order?.number ?? "")}
        currentStatusLabel={
          order?.status
            ? (SERVICE_ORDER_STATUS_CONFIG[order.status as ServiceOrderStatus]?.label ?? order.status)
            : ""
        }
        targetStatusLabel={targetLabel}
        softBlocks={[...hardBlocks, ...softBlocks]}
        reason={overrideReason}
        onReasonChange={setOverrideReason}
        isSubmittingRemote={overrideMutation.isPending}
        onManagerPresentClick={() => {
          if (!overrideReason.trim()) {
            toast.error("Preencha o motivo da solicitação")
            return
          }
          setManagerModalOpen(true)
        }}
        onRemoteSubmit={() => void handleRequestRemoteOverride()}
      />

      <ManagerCredentialsModal
        open={managerModalOpen}
        onOpenChange={setManagerModalOpen}
        email={managerEmail}
        onEmailChange={setManagerEmail}
        password={managerPassword}
        onPasswordChange={setManagerPassword}
        isAuthorizing={transitionMutation.isPending}
        onAuthorize={() => void handleForceWithCredentials()}
      />
    </JustificationProvider>
  )
}
