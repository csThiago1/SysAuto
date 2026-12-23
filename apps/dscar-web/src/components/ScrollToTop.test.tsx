import { render } from "@testing-library/react"
import { expect, it, vi } from "vitest"
import { ScrollToTop } from "./ScrollToTop"

let pathname = "/financeiro"
vi.mock("next/navigation", () => ({ usePathname: () => pathname }))

it("volta ao topo só quando a tela muda", () => {
  const tela = <main id="main-content"><ScrollToTop /></main>
  const { container, rerender } = render(tela)
  const main = container.querySelector("main")!
  main.scrollTop = 300
  rerender(<main id="main-content"><ScrollToTop /></main>)
  expect(main.scrollTop).toBe(300)
  pathname = "/os/kanban"
  rerender(<main id="main-content"><ScrollToTop /></main>)
  expect(main.scrollTop).toBe(0)
})
