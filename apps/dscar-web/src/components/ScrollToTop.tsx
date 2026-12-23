"use client"

import { useLayoutEffect } from "react"
import { usePathname } from "next/navigation"

/**
 * Leva o main ao topo a cada troca de tela. O Next pula essa rolagem quando o começo
 * da página cai na faixa do relógio do iPhone: para ele, aquilo já está visível.
 */
export function ScrollToTop(): null {
  const pathname = usePathname()
  useLayoutEffect(() => {
    const main = document.getElementById("main-content")
    if (main) main.scrollTop = 0
  }, [pathname])
  return null
}
