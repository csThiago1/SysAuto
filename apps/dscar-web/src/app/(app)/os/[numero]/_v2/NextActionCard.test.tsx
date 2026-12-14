import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, it, expect, vi } from "vitest"
import type { ServiceOrder, ServiceOrderStatus } from "@paddock/types"
import { NextActionCard } from "./NextActionCard"

vi.mock("next/navigation", () => ({ useRouter: () => ({ refresh: vi.fn() }) }))

vi.mock("@/components/transition-wizard", () => ({
  TransitionPanel: ({ target }: { target: string }) => <div data-testid="panel">{target}</div>,
  OSNavigationProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

function order(status: ServiceOrderStatus, allowed: ServiceOrderStatus[]): ServiceOrder {
  return { id: "os-1", number: 42, status, allowed_transitions: allowed, parts: [] } as unknown as ServiceOrder
}

describe("NextActionCard", () => {
  it("recepção: vez do consultor e painel para a vistoria inicial", () => {
    render(<NextActionCard order={order("reception", ["initial_survey", "cancelled"])} onNavigate={vi.fn()} />)
    expect(screen.getByText("Vez de: Consultor")).toBeInTheDocument()
    expect(screen.getByText("Recepção → Vistoria Inicial")).toBeInTheDocument()
    expect(screen.getByTestId("panel")).toHaveTextContent("initial_survey")
  })

  it("entregue não renderiza nada", () => {
    const { container } = render(<NextActionCard order={order("delivered", [])} onNavigate={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it("reparo: escolhe o setor antes de mostrar o painel", async () => {
    const user = userEvent.setup()
    render(
      <NextActionCard
        order={order("repair", ["mechanic", "bodywork", "polishing", "budget", "cancelled"])}
        onNavigate={vi.fn()}
      />,
    )
    expect(screen.getByRole("button", { name: "Mecânica" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Polimento" })).toBeInTheDocument()
    expect(screen.queryByTestId("panel")).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Funilaria" }))
    expect(screen.getByTestId("panel")).toHaveTextContent("bodywork")
  })

  it("nunca oferece Cancelada", () => {
    render(
      <NextActionCard
        order={order("repair", ["mechanic", "cancelled"])}
        onNavigate={vi.fn()}
      />,
    )
    expect(screen.queryByText(/Cancelada/)).not.toBeInTheDocument()
  })
})
