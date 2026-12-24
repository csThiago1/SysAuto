import { renderHook, waitFor } from "@testing-library/react"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { expect, it, vi } from "vitest"
import { usePerson, usePersons } from "./usePersons"

vi.mock("@/lib/api", () => ({
  apiFetch: vi.fn(async () => ({ count: 0, next: null, previous: null, results: [] })),
}))

it("a lista sem filtro não vira a ficha de pessoa nenhuma", async () => {
  const qc = new QueryClient()
  const { result } = renderHook(() => ({ lista: usePersons(), ficha: usePerson(null) }), {
    wrapper: ({ children }) => <QueryClientProvider client={qc}>{children}</QueryClientProvider>,
  })
  await waitFor(() => expect(result.current.lista.data).toBeDefined())
  expect(result.current.ficha.data).toBeUndefined()
})
