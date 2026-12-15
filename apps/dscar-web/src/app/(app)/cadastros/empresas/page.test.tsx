import { fireEvent, render, screen, waitFor } from "@testing-library/react"
import { beforeEach, describe, expect, it, vi } from "vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { toast } from "sonner"
import EmpresasPage from "./page"

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }))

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

  async function abrirEPreencher() {
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") return respostaPost
      return new Response(
        JSON.stringify(String(url).includes("certificados") ? [] : [EMPRESA]),
        { status: 200, headers: { "Content-Type": "application/json" } },
      )
    })
    vi.stubGlobal("fetch", fetchMock)
    renderPage()
    fireEvent.click(await screen.findByText("DS Car"))
    const arquivo = await screen.findByLabelText("Arquivo do certificado (.pfx)")
    const senha = screen.getByLabelText("Senha do certificado") as HTMLInputElement
    const pfx = new File(["x"], "cert.pfx")
    fireEvent.change(arquivo, { target: { files: [pfx] } })
    fireEvent.change(senha, { target: { value: "segredo" } })
    fireEvent.click(screen.getByText("Enviar certificado (.pfx)"))
    return { fetchMock, senha, pfx }
  }

  let respostaPost: Response

  it("envia empresa_id, arquivo e senha e limpa a senha no sucesso", async () => {
    respostaPost = new Response(JSON.stringify(certificadoEm(365)), {
      status: 201,
      headers: { "Content-Type": "application/json" },
    })
    const { fetchMock, senha, pfx } = await abrirEPreencher()
    await waitFor(() => expect(toast.success).toHaveBeenCalled())
    const chamada = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")
    const body = chamada?.[1]?.body as FormData
    expect(body.get("empresa_id")).toBe(EMPRESA_ID)
    expect(body.get("arquivo")).toBe(pfx)
    expect(body.get("senha")).toBe("segredo")
    expect(senha.value).toBe("")
  })

  it("mostra a mensagem do 400 no toast", async () => {
    respostaPost = new Response(JSON.stringify({ arquivo: ["Senha do certificado incorreta."] }), {
      status: 400,
      headers: { "Content-Type": "application/json" },
    })
    await abrirEPreencher()
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Senha do certificado incorreta."),
    )
  })
})
