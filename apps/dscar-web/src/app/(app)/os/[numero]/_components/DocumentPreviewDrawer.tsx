"use client"

import { NativeSelect } from "@/components/ui/native-select"
import { useEffect, useState } from "react"
import { FileText, Loader2, Plus, Trash2 } from "lucide-react"
import { toast } from "sonner"
import type { ServiceOrder, PDFDocumentType, DocumentPreviewData } from "@paddock/types"
import { DOCUMENT_TYPE_CONFIG } from "@paddock/types"
import { useDocumentPreview, useGenerateDocument } from "@/hooks/useDocuments"
import { Button } from "@/components/ui/button"
import { PdfShareActions } from "./PdfShareActions"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Sheet, SheetContent, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { formatCpfCnpj, formatPhone, formatPlate, onlyDigits, onlyAlnum } from "@paddock/utils"

interface Props {
  order: ServiceOrder
  documentType: PDFDocumentType
  onClose: () => void
}

export function DocumentPreviewDrawer({ order, documentType, onClose }: Props) {
  const config = DOCUMENT_TYPE_CONFIG[documentType]
  const { data: previewData, isLoading } = useDocumentPreview(order.id, documentType)
  const generateMutation = useGenerateDocument(order.id)

  const [formData, setFormData] = useState<DocumentPreviewData | null>(null)
  const [generated, setGenerated] = useState<{ id: string; version: number } | null>(null)

  useEffect(() => {
    if (previewData) {
      setFormData(structuredClone(previewData))
    }
  }, [previewData])

  function updateField(path: string, value: string) {
    if (!formData) return
    const clone = structuredClone(formData)
    const keys = path.split(".")
    let obj: Record<string, unknown> = clone as unknown as Record<string, unknown>
    for (let i = 0; i < keys.length - 1; i++) {
      obj = obj[keys[i]] as Record<string, unknown>
    }
    obj[keys[keys.length - 1]] = value
    setFormData(clone as DocumentPreviewData)
  }

  function updateServiceField(index: number, field: string, value: string | number) {
    if (!formData) return
    const clone = structuredClone(formData)
    ;(clone.services[index] as unknown as Record<string, unknown>)[field] = value
    setFormData(clone)
  }

  function updateListItem(listKey: "warranty_coverage" | "warranty_exclusions", index: number, value: string) {
    if (!formData) return
    const clone = structuredClone(formData)
    const list = clone[listKey]
    if (list) list[index] = value
    setFormData(clone)
  }

  function addListItem(listKey: "warranty_coverage" | "warranty_exclusions") {
    if (!formData) return
    const clone = structuredClone(formData)
    const list = clone[listKey] ?? []
    list.push("")
    clone[listKey] = list
    setFormData(clone)
  }

  function removeListItem(listKey: "warranty_coverage" | "warranty_exclusions", index: number) {
    if (!formData) return
    const clone = structuredClone(formData)
    clone[listKey]?.splice(index, 1)
    setFormData(clone)
  }

  // Gera e mostra um link para o PDF em vez de abrir aba sozinho: no iPhone o Safari não
  // abre PDF de blob em aba nova e pausa a tela da OS enquanto o servidor gera o arquivo.
  async function handleGenerate() {
    if (!formData) return
    try {
      const result = await generateMutation.mutateAsync({
        document_type: documentType,
        data: formData,
      })
      setGenerated({ id: result.id, version: result.version })
      toast.success(`${config.label} v${result.version} gerado com sucesso!`)
    } catch {
      toast.error("Erro ao gerar documento. Tente novamente.")
    }
  }

  return (
    <Sheet open onOpenChange={() => onClose()}>
      <SheetContent
        className="w-full overflow-y-auto sm:w-[520px] sm:max-w-[520px]"
        // Sem foco automático no 1º campo: no celular o teclado subia e a tela dava zoom
        onOpenAutoFocus={(e) => e.preventDefault()}
      >
        <SheetHeader>
          <SheetTitle className="flex items-center gap-2 pr-8">
            <FileText className="h-5 w-5 text-primary" />
            {config.label} — OS #{order.number}
          </SheetTitle>
        </SheetHeader>

        {isLoading || !formData ? (
          <div className="flex items-center justify-center py-20">
            <Loader2 className="h-6 w-6 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <div className="mt-6 space-y-6">
            {/* Cliente (não aparece na OS Report — só em garantia/quitação/recibo) */}
            {formData.customer && (
            <section>
              <h3 className="label-mono text-muted-foreground mb-3">Dados do Cliente</h3>
              <div className="space-y-2">
                <div>
                  <Label className="text-xs text-muted-foreground">Nome</Label>
                  <Input
                    value={formData.customer.name}
                    onChange={(e) => updateField("customer.name", e.target.value)}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <Label className="text-xs text-muted-foreground">CPF</Label>
                    <Input
                      inputMode="numeric"
                      value={formatCpfCnpj(formData.customer.cpf)}
                      onChange={(e) => updateField("customer.cpf", onlyDigits(e.target.value))}
                      className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                    />
                  </div>
                  <div>
                    <Label className="text-xs text-muted-foreground">Telefone</Label>
                    <Input
                      inputMode="numeric"
                      value={formatPhone(formData.customer.phone)}
                      onChange={(e) => updateField("customer.phone", onlyDigits(e.target.value))}
                      className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                    />
                  </div>
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground">Endereço</Label>
                  <Input
                    value={formData.customer.address}
                    onChange={(e) => updateField("customer.address", e.target.value)}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                  />
                </div>
              </div>
            </section>
            )}

            {/* Veículo */}
            <section>
              <h3 className="label-mono text-muted-foreground mb-3">Dados do Veículo</h3>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <Label className="text-xs text-muted-foreground">Placa</Label>
                  <Input
                    value={formatPlate(formData.vehicle.plate)}
                    onChange={(e) => updateField("vehicle.plate", onlyAlnum(e.target.value))}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs font-mono"
                  />
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground">Modelo</Label>
                  <Input
                    value={`${formData.vehicle.make} ${formData.vehicle.model}`}
                    onChange={(e) => updateField("vehicle.model", e.target.value)}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                  />
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground">Ano</Label>
                  <Input
                    value={formData.vehicle.year}
                    onChange={(e) => updateField("vehicle.year", e.target.value)}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                  />
                </div>
                <div>
                  <Label className="text-xs text-muted-foreground">Cor</Label>
                  <Input
                    value={formData.vehicle.color}
                    onChange={(e) => updateField("vehicle.color", e.target.value)}
                    className="mt-1 h-9 text-base sm:h-8 sm:text-xs"
                  />
                </div>
              </div>
            </section>

            {/* Serviços */}
            <section>
              <h3 className="label-mono text-muted-foreground mb-3">Serviços</h3>
              <div className="space-y-2">
                {formData.services.map((svc, i) => (
                  <div key={i} className="bg-muted/30 rounded-lg p-3 space-y-2">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-mono text-muted-foreground w-6">{String(i + 1).padStart(2, "0")}</span>
                      <Input
                        value={svc.description}
                        onChange={(e) => updateServiceField(i, "description", e.target.value)}
                        className="h-9 text-base sm:h-7 sm:text-xs flex-1"
                      />
                      <Input
                        value={svc.total}
                        onChange={(e) => updateServiceField(i, "total", e.target.value)}
                        className="h-9 text-base sm:h-7 sm:text-xs w-24 text-right font-mono"
                        placeholder="R$"
                      />
                    </div>
                    {documentType === "warranty" && svc.warranty_months !== undefined && (
                      <div className="flex items-center gap-2 ml-8">
                        <Label className="text-xs text-muted-foreground shrink-0">Garantia:</Label>
                        <NativeSelect
                          wrapperClassName="w-auto"
                          value={svc.warranty_months}
                          onChange={(e) => updateServiceField(i, "warranty_months", parseInt(e.target.value))}
                          className="h-9 w-auto text-base sm:h-7 sm:text-xs"
                        >
                          <option value={0}>Sem garantia</option>
                          <option value={3}>3 meses</option>
                          <option value={6}>6 meses</option>
                          <option value={12}>12 meses</option>
                        </NativeSelect>
                        {svc.warranty_until && (
                          <span className="text-xs text-muted-foreground">até {svc.warranty_until}</span>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </section>

            {/* Cobertura (só garantia) */}
            {documentType === "warranty" && formData.warranty_coverage && (
              <section>
                <h3 className="label-mono text-muted-foreground mb-3">Cobertura da Garantia</h3>
                <div className="space-y-2">
                  {formData.warranty_coverage.map((item, i) => (
                    <div key={i} className="flex items-start gap-2">
                      <span className="text-success-400 mt-1.5 text-xs shrink-0">✔</span>
                      <Input
                        value={item}
                        onChange={(e) => updateListItem("warranty_coverage", i, e.target.value)}
                        className="h-9 text-base sm:h-7 sm:text-xs flex-1"
                      />
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label="Remover item"
                        className="text-muted-foreground hover:text-error-400"
                        type="button"
                        onClick={() => removeListItem("warranty_coverage", i)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ))}
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => addListItem("warranty_coverage")}
                    className="text-muted-foreground"
                  >
                    <Plus className="h-3 w-3" /> Adicionar
                  </Button>
                </div>
              </section>
            )}

            {documentType === "warranty" && formData.warranty_exclusions && (
              <section>
                <h3 className="label-mono text-muted-foreground mb-3">Exclusões da Garantia</h3>
                <div className="space-y-2">
                  {formData.warranty_exclusions.map((item, i) => (
                    <div key={i} className="flex items-start gap-2">
                      <span className="text-error-400 mt-1.5 text-xs shrink-0">✘</span>
                      <Input
                        value={item}
                        onChange={(e) => updateListItem("warranty_exclusions", i, e.target.value)}
                        className="h-9 text-base sm:h-7 sm:text-xs flex-1"
                      />
                      <Button
                        variant="ghost"
                        size="icon-sm"
                        aria-label="Remover item"
                        className="text-muted-foreground hover:text-error-400"
                        type="button"
                        onClick={() => removeListItem("warranty_exclusions", i)}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Button>
                    </div>
                  ))}
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => addListItem("warranty_exclusions")}
                    className="text-muted-foreground"
                  >
                    <Plus className="h-3 w-3" /> Adicionar
                  </Button>
                </div>
              </section>
            )}

            {/* Observações */}
            <section>
              <h3 className="label-mono text-muted-foreground mb-3">Observações</h3>
              <textarea
                value={formData.observations}
                onChange={(e) => updateField("observations", e.target.value)}
                rows={3}
                className="w-full rounded-md bg-muted/50 border border-border px-3 py-2 text-base sm:text-xs text-foreground placeholder:text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary"
                placeholder="Observações adicionais (opcional)"
              />
            </section>

            {/* Footer */}
            <div className="flex gap-2 justify-end border-t border-border pt-4">
              {generated ? (
                <>
                  <Button type="button" variant="ghost" onClick={onClose}>
                    Fechar
                  </Button>
                  <PdfShareActions
                    docId={generated.id}
                    filename={`OS ${order.number} - ${config.label} v${generated.version}.pdf`}
                    openLabel={`Abrir PDF (v${generated.version})`}
                  />
                </>
              ) : (
                <>
                  <Button type="button" variant="ghost" onClick={onClose}>
                    Cancelar
                  </Button>
                  <Button type="button" onClick={handleGenerate} disabled={generateMutation.isPending}>
                    {generateMutation.isPending ? (
                      <><Loader2 className="h-4 w-4 animate-spin" /> Gerando...</>
                    ) : (
                      <><FileText className="h-4 w-4" /> Gerar PDF</>
                    )}
                  </Button>
                </>
              )}
            </div>
          </div>
        )}
      </SheetContent>
    </Sheet>
  )
}
