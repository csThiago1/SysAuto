"use client"

import { useState } from "react"
import { PdfShareActions, isTouchDevice } from "./PdfShareActions"
import {
  FileText,
  ShieldCheck,
  CheckCircle,
  Receipt,
  ClipboardCheck,
  Download,
  ChevronDown,
  ChevronRight,
  Eye,
  Printer,
} from "lucide-react"
import { format } from "date-fns"
import { ptBR } from "date-fns/locale"
import type { ServiceOrder, PDFDocumentType, DocumentGeneration } from "@paddock/types"
import { useDocumentHistory } from "@/hooks/useDocuments"
import { Button } from "@/components/ui/button"

const TYPE_ICONS: Record<PDFDocumentType, typeof FileText> = {
  os_cliente: Printer,
  os_report: FileText,
  warranty: ShieldCheck,
  settlement: CheckCircle,
  receipt: Receipt,
  checklist_entrada: ClipboardCheck,
  checklist_cruzamento: ClipboardCheck,
}

interface Props {
  order: ServiceOrder
}

export function DocumentHistorySection({ order }: Props) {
  const { data: history, isLoading } = useDocumentHistory(order.id)
  const [expandedType, setExpandedType] = useState<PDFDocumentType | null>(null)
  // No celular o PDF não abre em aba (prende no app instalado): mostra o compartilhar na linha
  const [sharingId, setSharingId] = useState<string | null>(null)

  if (isLoading) {
    return (
      <div className="bg-muted/50 border border-border rounded-md overflow-hidden animate-pulse">
        <div className="h-32" />
      </div>
    )
  }

  const docs = history ?? []

  const grouped = docs.reduce<Record<string, DocumentGeneration[]>>(
    (acc, doc) => {
      const key = doc.document_type
      if (!acc[key]) acc[key] = []
      acc[key].push(doc)
      return acc
    },
    {},
  )

  for (const key of Object.keys(grouped)) {
    grouped[key].sort((a, b) => b.version - a.version)
  }

  function handleDownload(docId: string) {
    if (isTouchDevice()) {
      setSharingId(docId)
      return
    }
    window.open(`/api/proxy/documents/${docId}/download/`, "_blank", "noopener")
  }

  return (
    <div className="bg-muted/50 border border-border rounded-md shadow-sm overflow-hidden">
      <div className="flex items-center gap-2 px-5 py-3 border-b border-border bg-muted/30">
        <FileText className="h-4 w-4 text-muted-foreground" />
        <h2 className="label-mono">
          Documentos Gerados
        </h2>
        {docs.length > 0 && (
          <span className="ml-auto text-xs font-mono text-muted-foreground">
            {docs.length} documento{docs.length !== 1 ? "s" : ""}
          </span>
        )}
      </div>

      <div className="p-5">
        {docs.length === 0 ? (
          <p className="text-sm text-muted-foreground text-center py-4">
            Nenhum documento gerado ainda.
          </p>
        ) : (
          <div className="space-y-3">
            {Object.entries(grouped).map(([type, versions]) => {
              const latest = versions[0]
              const Icon = TYPE_ICONS[type as PDFDocumentType] ?? FileText
              const isExpanded = expandedType === type
              const hasOlderVersions = versions.length > 1

              return (
                <div
                  key={type}
                  className="bg-muted/30 border border-white/5 rounded-lg overflow-hidden"
                >
                  <div className="flex items-center gap-3 px-4 py-3">
                    <Icon className="h-4 w-4 text-primary/80 shrink-0" />
                    <div className="flex-1 min-w-0">
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-medium text-foreground">
                          {latest.document_type_display}
                        </span>
                        <span className="text-xs font-mono bg-primary/20 text-primary/80 px-1.5 py-0.5 rounded">
                          v{latest.version}
                        </span>
                      </div>
                      <p className="text-xs text-muted-foreground mt-0.5">
                        Gerado por {latest.generated_by_name} ·{" "}
                        {format(new Date(latest.generated_at), "dd/MM/yyyy 'às' HH:mm", {
                          locale: ptBR,
                        })}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => handleDownload(latest.id)}
                        className="text-muted-foreground hover:text-foreground"
                      >
                        <Download className="h-3.5 w-3.5" />
                        PDF
                      </Button>
                      {hasOlderVersions && (
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() =>
                            setExpandedType(isExpanded ? null : (type as PDFDocumentType))
                          } className="text-muted-foreground hover:text-foreground"
                        >
                          {isExpanded ? (
                            <ChevronDown className="h-3.5 w-3.5" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" />
                          )}
                          {versions.length - 1} anterior{versions.length - 1 !== 1 ? "es" : ""}
                        </Button>
                      )}
                    </div>
                  </div>

                  {versions.map((v) =>
                    v.id === sharingId ? (
                      <div
                        key={v.id}
                        className="flex items-center justify-between gap-2 border-t border-border px-4 py-3"
                      >
                        <span className="text-xs text-muted-foreground">v{v.version}</span>
                        <PdfShareActions
                          docId={v.id}
                          filename={`OS ${order.number} - ${v.document_type_display} v${v.version}.pdf`}
                          size="sm"
                        />
                      </div>
                    ) : null,
                  )}
                  {isExpanded && hasOlderVersions && (
                    <div className="border-t border-white/5 bg-white/[0.02]">
                      {versions.slice(1).map((doc) => (
                        <div
                          key={doc.id}
                          className="flex items-center gap-3 px-4 py-2 border-b border-white/5 last:border-0"
                        >
                          <span className="text-xs font-mono text-muted-foreground w-8">
                            v{doc.version}
                          </span>
                          <span className="text-xs text-muted-foreground flex-1">
                            {format(new Date(doc.generated_at), "dd/MM/yyyy HH:mm", {
                              locale: ptBR,
                            })}{" "}
                            — {doc.generated_by_name}
                          </span>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm" aria-label="Baixar PDF"
                            onClick={() => handleDownload(doc.id)}
                            className="text-muted-foreground hover:text-foreground"
                          >
                            <Download className="h-3 w-3" />
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            onClick={() =>
                              window.open(
                                `/api/proxy/documents/${doc.id}/snapshot/`,
                                "_blank",
                              )
                            }
                            title="Ver snapshot (auditoria)"
                            className="text-muted-foreground hover:text-foreground"
                          >
                            <Eye className="h-3 w-3" />
                          </Button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )}
      </div>
    </div>
  )
}
