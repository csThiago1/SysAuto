"use client"

import { useEffect } from "react"

/**
 * Encolhe o app até o topo do teclado. O iOS não encolhe a página: ele a empurra para cima,
 * e o conteúdo passa por trás do relógio com a barra inferior no meio da tela.
 * O CSS usa `data-teclado` e `--tela` (globals.css).
 */
export function KeyboardInset(): null {
  useEffect(() => {
    const vv = window.visualViewport
    if (!vv) return
    const root = document.documentElement
    let aberto = false

    const ajustar = (): void => {
      // Pinça de zoom também diminui o visualViewport, mas não é teclado.
      const agora = vv.scale === 1 && window.innerHeight - vv.height > 60
      if (agora) root.style.setProperty("--tela", `${vv.height}px`)
      else root.style.removeProperty("--tela")
      root.toggleAttribute("data-teclado", agora)
      if (agora) {
        window.scrollTo(0, 0)
        document.activeElement?.scrollIntoView({ block: "nearest" })
      } else if (aberto) window.scrollTo(0, 0)
      aberto = agora
    }
    const segurar = (): void => {
      if (aberto && (window.scrollY > 0 || vv.offsetTop > 0)) window.scrollTo(0, 0)
    }

    vv.addEventListener("resize", ajustar)
    vv.addEventListener("scroll", segurar)
    return () => {
      vv.removeEventListener("resize", ajustar)
      vv.removeEventListener("scroll", segurar)
      root.style.removeProperty("--tela")
      root.removeAttribute("data-teclado")
    }
  }, [])
  return null
}
