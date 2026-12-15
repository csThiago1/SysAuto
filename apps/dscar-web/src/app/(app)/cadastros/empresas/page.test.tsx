import { fireEvent, render, screen } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import EmpresasPage from "./page"

let mockRole = "ADMIN"
vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { role: mockRole }, status: "authenticated" }),
}))

const EMPRESA_ID = "3f1a2b4c-5d6e-4f70-8a9b-0c1d2e3f4a5b"
const EMPRESA = {
  id: EMPRESA_ID,
  cnpj: "12345678000195",
  nome_fantasia: "DS Car",
  razao_social: "D S CAR CENTRO AUTOMOTIVO LTDA",
  inscricao_estadual: "",
  is_active: true,
}

function certificadoEm(dias: number) {
  const fim = new Date()
  fim.setDate(fim.getDate() + dias)
  return {
    id: "c1",
    empresa_id: EMPRESA_ID,
    titular_cnpj: "12345678000195",
    titular_nome: "DS CAR",
    valido_de: "2026-01-01T00:00:00Z",
    valido_ate: fim.toISOString(),
  }
}

function mockApi(certificados: unknown[]) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) =>
      new Response(JSON.stringify(String(url).includes("certificados") ? certificados : [EMPRESA]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      }),
    ),
  )
}

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <EmpresasPage />
    </QueryClientProvider>,
  )
}

describe("EmpresasPage — certificado digital", () => {
  beforeEach(() => {
    vi.unstubAllGlobals()
    mockRole = "ADMIN"
  })

  it("avisa em vermelho que o certificado vence em 10 dias", async () => {
    mockApi([certificadoEm(10)])
    renderPage()
    const aviso = await screen.findByText(/vence em 10 dias/)
    expect(aviso.className).toContain("text-destructive")
  })

  it("mostra Sem certificado quando a empresa não tem", async () => {
    mockApi([])
    renderPage()
    expect(await screen.findByText("Sem certificado")).toBeInTheDocument()
  })

  it("mostra vencido quando a data passou", async () => {
    mockApi([certificadoEm(-3)])
    renderPage()
    expect(await screen.findByText(/vencido em/)).toBeInTheDocument()
  })

  it("certificado longe de vencer não fica vermelho", async () => {
    mockApi([certificadoEm(200)])
    renderPage()
    const ok = await screen.findByText(/válido até/)
    expect(ok.className).not.toContain("text-destructive")
  })

  it("botão de enviar certificado só para ADMIN ou acima", async () => {
    mockApi([])
    const { unmount } = renderPage()
    fireEvent.click(await screen.findByText("DS Car"))
    expect(await screen.findByText("Enviar certificado (.pfx)")).toBeInTheDocument()
    unmount()

    mockRole = "MANAGER"
    renderPage()
    fireEvent.click(await screen.findByText("DS Car"))
    await screen.findAllByText("Sem certificado")
    expect(screen.queryByText("Enviar certificado (.pfx)")).toBeNull()
  })
})
