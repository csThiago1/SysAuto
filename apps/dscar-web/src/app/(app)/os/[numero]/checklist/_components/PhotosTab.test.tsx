import { describe, expect, it, vi } from "vitest"
import { fireEvent, render, screen } from "@testing-library/react"

const { upload } = vi.hoisted(() => ({ upload: vi.fn().mockResolvedValue({}) }))

vi.mock("../_hooks/useChecklistPhotos", () => ({
  useChecklistPhotos: () => ({ data: [{ id: "A", slot: "chave", url: null }], isLoading: false }),
  useUploadChecklistPhoto: () => ({ mutateAsync: upload, isPending: false }),
}))

import { PhotosTab } from "./PhotosTab"

describe("PhotosTab", () => {
  it("a foto tirada no item sobe com o slot e o nome do item", () => {
    render(<PhotosTab osId="os-1" locked={false} />)
    const file = new File(["x"], "f.jpg", { type: "image/jpeg" })

    fireEvent.change(screen.getByLabelText("Tirar foto: Painel / KM"), { target: { files: [file] } })

    expect(upload).toHaveBeenCalledWith({ file, slot: "painel_km", caption: "Painel / KM" })
  })

  it("item já fotografado pede outra foto e o checklist travado não aceita", () => {
    render(<PhotosTab osId="os-1" locked />)
    expect(screen.getByLabelText("Tirar outra foto: Chave")).toBeDisabled()
  })
})
