import { render } from "@testing-library/react"
import { afterEach, expect, it, vi } from "vitest"
import { KeyboardInset } from "./KeyboardInset"

afterEach(() => vi.unstubAllGlobals())

it("encolhe a tela com o teclado aberto e volta ao fechar, sem confundir com zoom", () => {
  const vv = Object.assign(new EventTarget(), { height: 874, scale: 1, offsetTop: 0 })
  vi.stubGlobal("visualViewport", vv)
  vi.stubGlobal("innerHeight", 874)
  vi.stubGlobal("scrollTo", vi.fn())
  const root = document.documentElement
  const mudar = (height: number, scale = 1): void => {
    Object.assign(vv, { height, scale })
    vv.dispatchEvent(new Event("resize"))
  }
  const { unmount } = render(<KeyboardInset />)

  mudar(471)
  expect(root.hasAttribute("data-teclado")).toBe(true)
  expect(root.style.getPropertyValue("--tela")).toBe("471px")
  mudar(874)
  expect(root.hasAttribute("data-teclado")).toBe(false)
  expect(root.style.getPropertyValue("--tela")).toBe("")
  mudar(437, 2)
  expect(root.hasAttribute("data-teclado")).toBe(false)

  mudar(471)
  unmount()
  expect(root.hasAttribute("data-teclado")).toBe(false)
})
