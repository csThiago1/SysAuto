import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { describe, it, expect, vi } from "vitest"
import type { ServiceOrder, ValidationBlock } from "@paddock/types"
import { NAV_DESTINATIONS, NavigateResolver, OSNavigationProvider } from "./NavigateResolver"
import { DataResolver } from "./DataResolver"
import { getResolver, hasResolverFor } from "./index"

const ORDER = { id: "os-1", number: 42, invoice_issued: false } as unknown as ServiceOrder
const block = (code: string): ValidationBlock =>
  ({ code, message: `msg ${code}` }) as unknown as ValidationBlock

describe("NavigateResolver", () => {
  it("rota: ENTRY_CHECKLIST vira link para o checklist", () => {
    render(<NavigateResolver block={block("ENTRY_CHECKLIST")} order={ORDER} onResolved={vi.fn()} />)
    expect(screen.getByRole("link", { name: "Fazer checklist de entrada" })).toHaveAttribute(
      "href",
      "/os/42/checklist",
    )
  })

  it("seção com provider: clique chama goTo", async () => {
    const goTo = vi.fn()
    render(
      <OSNavigationProvider goTo={goTo}>
        <NavigateResolver block={block("SIGNATURE_APPROVAL")} order={ORDER} onResolved={vi.fn()} />
      </OSNavigationProvider>,
    )
    await userEvent.click(screen.getByRole("button", { name: "Coletar assinatura de aprovação" }))
    expect(goTo).toHaveBeenCalledWith("closing")
  })

  it("seção sem provider: link Abrir a OS", () => {
    render(<NavigateResolver block={block("SIGNATURE_APPROVAL")} order={ORDER} onResolved={vi.fn()} />)
    expect(screen.getByRole("link", { name: "Abrir a OS" })).toHaveAttribute("href", "/os/42")
  })

  it("INVOICE_ISSUED com nota emitida cai no fallback", () => {
    const issued = { ...ORDER, invoice_issued: true } as ServiceOrder
    render(<NavigateResolver block={block("INVOICE_ISSUED")} order={issued} onResolved={vi.fn()} />)
    expect(screen.getByText(/Resolva em outra tela/)).toBeInTheDocument()
  })

  it("registro cobre a tabela e CASUALTY_NUMBER_REQUIRED, não COMPLEMENT_BILLED", () => {
    for (const code of [...Object.keys(NAV_DESTINATIONS), "CASUALTY_NUMBER_REQUIRED"]) {
      expect(hasResolverFor(code), code).toBe(true)
    }
    expect(hasResolverFor("COMPLEMENT_BILLED")).toBe(false)
    expect(getResolver("CASUALTY_NUMBER_REQUIRED")).toBe(DataResolver)
  })
})
