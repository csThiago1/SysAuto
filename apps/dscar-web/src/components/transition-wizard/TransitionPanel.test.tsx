import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, it, expect, vi, beforeEach } from "vitest"
import { TransitionPanel } from "./TransitionPanel"
import type { ServiceOrder } from "@paddock/types"

type Reqs = NonNullable<ServiceOrder["transition_requirements"]>

function orderWith(reqs: Reqs): Partial<ServiceOrder> {
  return { id: "os-1", number: 42, status: "reception", transition_requirements: reqs }
}

const open = { can_proceed: false, soft_blocks: [], warnings: [], has_pending_override: false }

const mockUseServiceOrder = vi.fn<(...args: unknown[]) => { data: Partial<ServiceOrder> | undefined; isLoading: boolean }>()
vi.mock("@/app/(app)/os/[numero]/_hooks/useServiceOrder", () => ({
  useServiceOrder: (...args: unknown[]) => mockUseServiceOrder(...args),
}))

const mockTransitionMutate = vi.fn().mockResolvedValue({})
vi.mock("@/hooks/useTransitionValidation", () => ({
  useTransitionWithValidation: () => ({ mutateAsync: mockTransitionMutate, isPending: false }),
  useRequestOverride: () => ({ mutateAsync: vi.fn().mockResolvedValue({}), isPending: false }),
}))

vi.mock("@/lib/api", () => ({ apiFetch: vi.fn().mockResolvedValue({}) }))

const mockInvalidate = vi.fn()
vi.mock("@tanstack/react-query", async (imp) => {
  const real = await imp<typeof import("@tanstack/react-query")>()
  return { ...real, useQueryClient: () => ({ invalidateQueries: mockInvalidate }) }
})

beforeEach(() => {
  mockInvalidate.mockClear()
  mockTransitionMutate.mockClear()
})

describe("TransitionPanel", () => {
  it("mostra a mensagem do bloqueio de initial_survey", () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({
        initial_survey: { ...open, hard_blocks: [{ code: "CUSTOMER_TYPE_SET", message: "Tipo de OS não definido" }] },
      }),
      isLoading: false,
    })
    render(<TransitionPanel orderId="os-1" target="initial_survey" onSuccess={vi.fn()} />)
    expect(screen.getByText("Tipo de OS não definido")).toBeInTheDocument()
  })

  it("põe AUTH_DATE_SET no fim da lista", () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({
        authorized: {
          ...open,
          hard_blocks: [
            { code: "AUTH_DATE_SET", message: "Data de autorização" },
            { code: "DEDUCTIBLE_SET", message: "Franquia definida" },
          ],
        },
      }),
      isLoading: false,
    })
    render(<TransitionPanel orderId="os-1" target="authorized" onSuccess={vi.fn()} />)
    const a = screen.getByText("Franquia definida")
    const b = screen.getByText("Data de autorização")
    expect(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it("não oferece liberação do gerente com VEHICLE_NEEDS_REVIEW", () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({
        initial_survey: { ...open, hard_blocks: [{ code: "VEHICLE_NEEDS_REVIEW", message: "Veículo precisa de revisão" }] },
      }),
      isLoading: false,
    })
    render(<TransitionPanel orderId="os-1" target="initial_survey" onSuccess={vi.fn()} />)
    expect(screen.queryByRole("button", { name: /liberação do gerente/i })).not.toBeInTheDocument()
  })

  it("invalida a OS quando um resolver chama onResolved", async () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({
        initial_survey: { ...open, hard_blocks: [{ code: "CUSTOMER_TYPE_SET", message: "Tipo de OS não definido" }] },
      }),
      isLoading: false,
    })
    const user = userEvent.setup()
    render(<TransitionPanel orderId="os-1" target="initial_survey" onSuccess={vi.fn()} />)
    await user.click(screen.getByRole("button", { name: /resolver aqui/i }))
    await user.click(screen.getByRole("button", { name: /particular/i }))
    await vi.waitFor(() =>
      expect(mockInvalidate).toHaveBeenCalledWith({ queryKey: ["service-orders", "os-1"] }),
    )
  })

  it("erro do motor (VALIDATION_ERROR) mostra a mensagem e não libera o avanço", () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({
        initial_survey: {
          ...open,
          hard_blocks: [
            { code: "VALIDATION_ERROR", message: "Não foi possível conferir as pendências desta etapa." },
          ],
        },
      }),
      isLoading: false,
    })
    render(<TransitionPanel orderId="os-1" target="initial_survey" onSuccess={vi.fn()} />)
    expect(screen.getAllByText(/Não foi possível conferir as pendências desta etapa/).length).toBeGreaterThan(0)
    expect(screen.queryByRole("button", { name: /avançar para/i })).not.toBeInTheDocument()
  })

  it("sem bloqueios, avançar chama a mutation e depois onSuccess", async () => {
    mockUseServiceOrder.mockReturnValue({
      data: orderWith({ initial_survey: { ...open, can_proceed: true, hard_blocks: [] } }),
      isLoading: false,
    })
    const onSuccess = vi.fn()
    const user = userEvent.setup()
    render(<TransitionPanel orderId="os-1" target="initial_survey" onSuccess={onSuccess} />)
    await user.click(screen.getByRole("button", { name: /avançar para/i }))
    expect(mockTransitionMutate).toHaveBeenCalledWith({ new_status: "initial_survey" })
    expect(onSuccess).toHaveBeenCalledTimes(1)
  })
})
