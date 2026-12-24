import { existsSync } from "node:fs"
import { describe, expect, it } from "vitest"
import { insurerLogo } from "./insurer-logo"

describe("insurerLogo", () => {
  it("marca conhecida vence o logo cadastrado; a desconhecida usa o cadastrado", () => {
    expect(insurerLogo({ logo: "/media/x.png", name: "Porto Seguro" })).toBe("/insurers/porto-seguro.svg")
    expect(insurerLogo({ logo: "/media/x.png", name: "Seguradora Qualquer" })).toBe("/media/x.png")
  })

  it("casa a marca pelo nome, sem acento nem caixa, e o arquivo existe", () => {
    for (const nome of ["PORTO SEGURO CIA", "Azul Seguros", "Bradesco Auto/RE", "Itaú Seguros", "Tokio Marine", "Liberty", "Yelum", "HDI Seguros", "Allianz", "Mapfre", "Zurich", "Sompo", "Sancor", "Sura", "Mitsui Sumitomo", "BB Seguros"]) {
      const src = insurerLogo({ logo: "", display_name: nome })
      expect(src, nome).toMatch(/^\/insurers\//)
      expect(existsSync(`public${src}`), src ?? nome).toBe(true)
    }
  })

  it("marca desconhecida ou sem seguradora não tem logo", () => {
    expect(insurerLogo({ logo: null, name: "Seguradora Qualquer" })).toBeNull()
    expect(insurerLogo(null)).toBeNull()
  })
})
