"use client"

/**
 * Documentos Fiscais Emitidos — CONSULTANT+
 * Ciclo 06C
 *
 * Lista NFS-e / NF-e / NFC-e emitidas pela empresa, com filtros por período, tipo e status.
 * As NFS-e emitidas fora do ERP vêm da Receita como histórico: só PDF e XML.
 */

import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { DateField } from "@/components/ui/date-field"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select";
import { useState } from "react"
import { FileCode, FileText, MoreHorizontal, RefreshCw, XCircle, CheckCircle2, Clock, AlertCircle, Mail, X, ArrowRightLeft } from "lucide-react"
import { toast } from "sonner"

import { formatCurrency } from "@paddock/utils"

import { Button } from "@/components/ui/button"
import { ScrollFade } from "@/components/ui/scroll-fade"
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog"
import { useFiscalDocuments, useTotaisDocumentos, useCancelFiscalDoc, useSendFiscalEmail, useSubstituirNfse, useCCe } from "@/hooks/useFiscal"
import { useDebounce } from "@/hooks/useDebounce"
import { usePermission } from "@/hooks/usePermission"
import type { FiscalDocumentList } from "@/hooks/useFiscal"
import { cn } from "@/lib/utils"
import { ApiError } from "@/lib/api"
import { explainSefazError } from "@/lib/sefaz-errors"
import { SectionLabel } from "@/components/ui/section-label"
import { KpiStrip, type KpiItem } from "@/components/ui/kpi-strip"
import { PageHeader } from "@/components/ui/page-header"

// ─── Status config ────────────────────────────────────────────────────────────
// dot = faixa do card denso (mobile) | color/bg seguem o badge existente (desktop)

const STATUS_CONFIG: Record<
  string,
  { label: string; icon: React.ElementType; color: string; bg: string; dot: string }
> = {
  pending: {
    label: "Aguardando",
    icon: Clock,
    color: "text-warning-400",
    bg: "bg-warning-400/10",
    dot: "bg-warning-400",
  },
  authorized: {
    label: "Autorizada",
    icon: CheckCircle2,
    color: "text-success-400",
    bg: "bg-success-400/10",
    dot: "bg-success-400",
  },
  rejected: {
    label: "Rejeitada",
    icon: AlertCircle,
    color: "text-error-400",
    bg: "bg-error-500/10",
    dot: "bg-error-400",
  },
  cancelled: {
    label: "Cancelada",
    icon: XCircle,
    color: "text-muted-foreground",
    bg: "bg-muted/50",
    dot: "bg-muted-foreground",
  },
}

const DOC_TYPE_LABELS: Record<string, string> = {
  nfse: "NFS-e",
  nfe: "NF-e",
  nfce: "NFC-e",
}

const JUSTIFICATIVA_OPTIONS = [
  { value: "01", label: "01 — Erro cadastral" },
  { value: "02", label: "02 — Erro descrição" },
  { value: "03", label: "03 — Erro tributação" },
  { value: "04", label: "04 — Erro valor" },
  { value: "05", label: "05 — Outros" },
  { value: "99", label: "99 — Não especificado" },
]

// ─── Substituir Dialog ─────────────────────────────────────────────────────────

interface SubstituirDialogProps {
  doc: FiscalDocumentList | null
  open: boolean
  onClose: () => void
}

function SubstituirDialog({ doc, open, onClose }: SubstituirDialogProps) {
  const [serviceOrderId, setServiceOrderId] = useState("")
  const [codigoJustificativa, setCodigoJustificativa] = useState("01")

  const substituirMutation = useSubstituirNfse()

  async function handleSubmit() {
    if (!doc?.key) {
      toast.error("Documento sem chave de acesso.")
      return
    }
    try {
      const result = await substituirMutation.mutateAsync({
        chave_nfse_substituida: doc.key,
        service_order_id: serviceOrderId.trim() || undefined,
        codigo_justificativa: codigoJustificativa,
      })
      toast.success(`NFS-e substituída. Nova ref: ${result.nova_ref}`)
      setServiceOrderId("")
      setCodigoJustificativa("01")
      onClose()
    } catch {
      toast.error("Erro ao substituir NFS-e. Verifique os dados e tente novamente.")
    }
  }

  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <ArrowRightLeft className="h-4 w-4 text-primary" />
            Substituir NFS-e
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-4 py-2">
          {doc && (
            <div className="rounded-lg bg-muted/40 border border-border px-3 py-2 text-xs space-y-0.5">
              <p className="text-muted-foreground">NFS-e a ser substituída:</p>
              <p className="font-mono text-foreground/80 truncate">{doc.key ?? doc.ref ?? "—"}</p>
              {doc.numero && (
                <p className="text-muted-foreground">Número: {doc.numero}</p>
              )}
            </div>
          )}

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">
              ID da Ordem de Serviço <span className="text-muted-foreground">(UUID)</span>
            </label>
            <Input
              type="text"
              value={serviceOrderId}
              onChange={(e) => setServiceOrderId(e.target.value)}
              placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
              className="w-full font-mono"
            />
          </div>

          <div className="space-y-1.5">
            <label className="text-xs font-medium text-foreground">
              Código de justificativa
            </label>
            <NativeSelect
              value={codigoJustificativa}
              onChange={(e) => setCodigoJustificativa(e.target.value)}
            >
              {JUSTIFICATIVA_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </NativeSelect>
          </div>
        </div>

        <DialogFooter className="gap-2">
          <Button
            type="button"
            variant="ghost"
            onClick={onClose}
            disabled={substituirMutation.isPending}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            onClick={handleSubmit}
            disabled={substituirMutation.isPending}
          >
            {substituirMutation.isPending ? "Substituindo..." : "Substituir NFS-e"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ─── Send Email Dialog ────────────────────────────────────────────────────────

function SendEmailDialog({
  doc,
  open,
  onOpenChange,
}: {
  doc: FiscalDocumentList | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [emailInput, setEmailInput] = useState("")
  const [emails, setEmails] = useState<string[]>([])
  const sendEmail = useSendFiscalEmail()

  function isValidEmail(value: string): boolean {
    return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(value.trim())
  }

  function handleAdd() {
    const trimmed = emailInput.trim()
    if (!trimmed) return
    if (!isValidEmail(trimmed)) {
      toast.error("Email inválido.")
      return
    }
    if (emails.includes(trimmed)) {
      toast.error("Email já adicionado.")
      return
    }
    if (emails.length >= 10) {
      toast.error("Máximo de 10 emails por envio.")
      return
    }
    setEmails((prev) => [...prev, trimmed])
    setEmailInput("")
  }

  function handleRemove(email: string) {
    setEmails((prev) => prev.filter((e) => e !== email))
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter") {
      e.preventDefault()
      handleAdd()
    }
  }

  async function handleSend() {
    if (!doc) return
    if (emails.length === 0) {
      toast.error("Adicione ao menos um email.")
      return
    }
    try {
      await sendEmail.mutateAsync({ documentId: doc.id, emails })
      toast.success("Documento enviado por email com sucesso.")
      onOpenChange(false)
      setEmails([])
      setEmailInput("")
    } catch {
      toast.error("Erro ao enviar email. Tente novamente.")
    }
  }

  function handleClose(open: boolean) {
    if (!open) {
      setEmails([])
      setEmailInput("")
    }
    onOpenChange(open)
  }

  const docLabel = doc
    ? `${DOC_TYPE_LABELS[doc.document_type] ?? doc.document_type.toUpperCase()} ${doc.numero ? `#${doc.numero}` : doc.ref ?? ""}`
    : ""

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Enviar Documento por Email</DialogTitle>
          {doc && (
            <p className="text-xs text-muted-foreground mt-1">{docLabel}</p>
          )}
        </DialogHeader>

        <div className="space-y-4 mt-4">
          {/* Input */}
          <div className="flex gap-2">
            <Input
              type="email"
              value={emailInput}
              onChange={(e) => setEmailInput(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="email@exemplo.com"
              disabled={emails.length >= 10}
              className="flex-1"
            />
            <Button
              type="button"
              variant="outline"
              onClick={handleAdd}
              disabled={emails.length >= 10 || !emailInput.trim()}
            >
              Adicionar
            </Button>
          </div>

          {/* Chips */}
          {emails.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {emails.map((email) => (
                <span
                  key={email}
                  className="inline-flex items-center gap-1 rounded-full bg-muted/60 border border-border px-3 py-1 text-xs text-foreground"
                >
                  {email}
                  <button
                    type="button"
                    onClick={() => handleRemove(email)}
                    className="ml-0.5 text-muted-foreground hover:text-foreground transition-colors"
                    aria-label={`Remover ${email}`}
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          )}

          <p className="text-xs text-muted-foreground">
            {emails.length}/10 email(s) adicionado(s). Pressione Enter ou clique em Adicionar.
          </p>
        </div>

        <DialogFooter className="mt-6 gap-2">
          <Button
            type="button"
            variant="ghost"
            onClick={() => handleClose(false)}
            disabled={sendEmail.isPending}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            onClick={handleSend}
            disabled={emails.length === 0 || sendEmail.isPending}
          >
            {sendEmail.isPending ? "Enviando..." : "Enviar"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ─── CCe Dialog ──────────────────────────────────────────────────────────────

function CceDialog({
  doc,
  open,
  onOpenChange,
}: {
  doc: FiscalDocumentList | null
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const [correcao, setCorrecao] = useState("")
  const cceMutation = useCCe()

  const charCount = correcao.length
  const isValid = charCount >= 15 && charCount <= 1000

  async function handleSubmit(): Promise<void> {
    if (!doc || !isValid) return
    try {
      await cceMutation.mutateAsync({ documentId: doc.id, correcao })
      toast.success(`Carta de Correção #${(doc.cce_count || 0) + 1} emitida com sucesso.`)
      setCorrecao("")
      onOpenChange(false)
    } catch {
      toast.error("Erro ao emitir Carta de Correção. Tente novamente.")
    }
  }

  function handleClose(value: boolean) {
    if (!value) setCorrecao("")
    onOpenChange(value)
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>Carta de Correção Eletrônica</DialogTitle>
          <DialogDescription>
            NF-e {doc?.numero ? `#${doc.numero}` : doc?.ref ?? ""}
            {doc?.cce_count ? ` — ${doc.cce_count}/20 CCe emitida(s)` : ""}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 mt-2">
          {/* Aviso */}
          <div className="rounded-lg bg-warning-400/10 border border-warning-400/20 p-3">
            <p className="text-xs text-warning-400">
              A CCe só permite corrigir dados secundários. Não é possível alterar
              valores, quantidades, dados do emitente/destinatário ou impostos.
            </p>
          </div>

          {/* Textarea */}
          <div>
            <label
              htmlFor="cce-correcao"
              className="block text-sm font-medium text-foreground mb-1.5"
            >
              Texto da correção
            </label>
            <textarea
              id="cce-correcao"
              value={correcao}
              onChange={(e) => setCorrecao(e.target.value)}
              placeholder="Descreva a correção a ser aplicada (mín. 15 caracteres)..."
              rows={5}
              maxLength={1000}
              className={cn(
                "w-full rounded-md border bg-muted/50 px-3 py-2 text-sm text-foreground",
                "placeholder:text-muted-foreground resize-none",
                "focus:outline-none focus:ring-2 focus:ring-primary/50",
                charCount > 0 && charCount < 15
                  ? "border-error-400"
                  : "border-border"
              )}
            />
            <p
              className={cn(
                "text-xs mt-1 text-right",
                charCount > 0 && charCount < 15
                  ? "text-error-400"
                  : "text-muted-foreground"
              )}
            >
              {charCount}/1000 caracteres
              {charCount > 0 && charCount < 15 && " (mínimo 15)"}
            </p>
          </div>
        </div>

        <DialogFooter className="mt-4">
          <Button
            type="button"
            variant="ghost"
            onClick={() => handleClose(false)}
          >
            Cancelar
          </Button>
          <Button
            type="button"
            disabled={!isValid || cceMutation.isPending}
            onClick={handleSubmit}
          >
            {cceMutation.isPending ? "Emitindo..." : "Emitir CCe"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

// ─── Dropdown Actions ────────────────────────────────────────────────────────

function DropdownActions({
  doc,
  canCancel,
  canSubstituir,
  onSendEmail,
  onSubstituir,
  onCCe,
  onCancel,
}: {
  doc: FiscalDocumentList
  canCancel: boolean
  canSubstituir: boolean
  onSendEmail: (doc: FiscalDocumentList) => void
  onSubstituir: (doc: FiscalDocumentList) => void
  onCCe: (doc: FiscalDocumentList) => void
  onCancel: (id: string) => void
}) {
  const [open, setOpen] = useState(false)

  const actions: { label: string; onClick: () => void; className: string }[] = []

  actions.push({
    label: "Enviar por Email",
    onClick: () => { onSendEmail(doc); setOpen(false) },
    className: "text-foreground/70 hover:text-foreground",
  })

  if (canSubstituir && doc.document_type === "nfse") {
    actions.push({
      label: "Substituir NFS-e",
      onClick: () => { onSubstituir(doc); setOpen(false) },
      className: "text-info-400/80 hover:text-info-400",
    })
  }

  if (canCancel && doc.document_type === "nfe" && (doc.cce_count ?? 0) < 20) {
    actions.push({
      label: `Carta de Correção${(doc.cce_count ?? 0) > 0 ? ` (${doc.cce_count})` : ""}`,
      onClick: () => { onCCe(doc); setOpen(false) },
      className: "text-warning-400/80 hover:text-warning-400",
    })
  }

  if (canCancel) {
    actions.push({
      label: "Cancelar",
      onClick: () => { onCancel(doc.id); setOpen(false) },
      className: "text-error-400/80 hover:text-error-400",
    })
  }

  return (
    <div className="relative">
      <Button
        variant="ghost"
        size="icon-sm"
        title="Mais ações"
        data-tip-align="end"
        onClick={() => setOpen(!open)}
      >
        <MoreHorizontal className="h-4 w-4" />
      </Button>
      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-full mt-1 z-50 min-w-[160px] rounded-lg bg-popover border border-border shadow-lg py-1">
            {actions.map((action) => (
              <button
                key={action.label}
                onClick={action.onClick}
                className={cn(
                  "w-full text-left px-3 py-1.5 text-xs hover:bg-muted/50 transition-colors",
                  action.className,
                )}
              >
                {action.label}
              </button>
            ))}
          </div>
        </>
      )}
    </div>
  )
}

// ─── Row ──────────────────────────────────────────────────────────────────────

function FiscalDocRow({
  doc,
  canCancel,
  canSubstituir,
  onCancel,
  onSendEmail,
  onSubstituir,
  onCCe,
}: {
  doc: FiscalDocumentList
  canCancel: boolean
  canSubstituir: boolean
  onCancel: (id: string) => void
  onSendEmail: (doc: FiscalDocumentList) => void
  onSubstituir: (doc: FiscalDocumentList) => void
  onCCe: (doc: FiscalDocumentList) => void
}) {
  const cfg = STATUS_CONFIG[doc.status] ?? STATUS_CONFIG.pending
  const Icon = cfg.icon

  const valorFmt = doc.amount
    ? new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(
        Number(doc.amount)
      )
    : "—"

  const dateFmt = new Date(doc.created_at).toLocaleDateString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  })

  const isRejected = doc.status === "rejected" && !!doc.mensagem_sefaz
  const sefazHint = isRejected ? explainSefazError(doc.mensagem_sefaz) : null

  // Cada ação tem casa fixa na tabela: o mesmo ícone cai na mesma coluna em toda linha.
  const vazio = <span aria-hidden className="hidden w-9 shrink-0 md:block" />

  return (
    <>
    <TableRow className={cn(isRejected && "border-b-0")}>
      {/* Tipo */}
      <TableCell className="text-xs font-mono text-foreground/70">
        {DOC_TYPE_LABELS[doc.document_type] ?? doc.document_type.toUpperCase()}
        {/* Produção é o normal: só a homologação ganha texto. */}
        {doc.environment === "homologacao" && <p className="mt-0.5 font-sans text-warning-400">Homologação</p>}
      </TableCell>

      {/* Cliente */}
      <TableCell className="max-w-[22rem]">
        <p className="truncate text-sm text-foreground" title={doc.destinatario_nome}>
          {doc.destinatario_nome || "—"}
        </p>
        <p className="mt-0.5 truncate font-mono text-xs text-muted-foreground">
          {doc.importada ? <span className="font-sans">Emitida fora do ERP</span> : doc.ref}
        </p>
      </TableCell>

      {/* Número */}
      <TableCell className="font-mono text-xs tabular-nums text-foreground/70">
        {doc.numero ?? "—"}
      </TableCell>

      {/* Valor */}
      <TableCell className="text-right font-mono text-xs tabular-nums text-foreground">
        {valorFmt}
      </TableCell>

      {/* Status */}
      <TableCell>
        <span
          className={cn(
            "inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs",
            cfg.bg,
            cfg.color
          )}
        >
          <Icon className="h-3 w-3" />
          {cfg.label}
        </span>
      </TableCell>

      {/* Data */}
      <TableCell className="font-mono text-xs tabular-nums text-muted-foreground">{dateFmt}</TableCell>

      {/* Ações — downloads inline + menu dropdown para operações */}
      <TableCell className="text-right">
        <div className="flex items-center justify-end gap-1">
          {/* Downloads — sempre visíveis */}
          {doc.pdf_url ? (
            <Button asChild variant="ghost" size="icon-sm" title="Abrir PDF">
              <a
                href={`/api/proxy${doc.pdf_url.replace("/api/v1/", "/")}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                <FileText className="h-4 w-4" />
              </a>
            </Button>
          ) : (
            vazio
          )}
          {doc.xml_url ? (
            <Button asChild variant="ghost" size="icon-sm" title="Baixar XML">
              <a
                href={`/api/proxy${doc.xml_url.replace("/api/v1/", "/")}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                <FileCode className="h-4 w-4" />
              </a>
            </Button>
          ) : (
            vazio
          )}

          {/* Operações — dropdown */}
          {doc.status === "authorized" && !doc.importada ? (
            <DropdownActions
              doc={doc}
              canCancel={canCancel}
              canSubstituir={canSubstituir}
              onSendEmail={onSendEmail}
              onSubstituir={onSubstituir}
              onCCe={onCCe}
              onCancel={onCancel}
            />
          ) : (
            vazio
          )}
        </div>
      </TableCell>
    </TableRow>
    {isRejected && (
      <TableRow className="bg-error-500/5">
        <TableCell colSpan={7} >
          <div className="flex items-start gap-2">
            <AlertCircle className="h-3.5 w-3.5 text-error-400 mt-0.5 shrink-0" />
            <div className="min-w-0 space-y-0.5">
              <p className="text-xs text-error-400">{doc.mensagem_sefaz}</p>
              {sefazHint && (
                <p className="text-xs text-muted-foreground">
                  <span className="font-medium text-foreground/70">Como resolver:</span>{" "}
                  {sefazHint}
                </p>
              )}
            </div>
          </div>
        </TableCell>
      </TableRow>
    )}
    </>
  )
}

// ─── Card (mobile) ─────────────────────────────────────────────────────────────

function FiscalDocCard({
  doc,
  canCancel,
  canSubstituir,
  onCancel,
  onSendEmail,
  onSubstituir,
  onCCe,
}: {
  doc: FiscalDocumentList
  canCancel: boolean
  canSubstituir: boolean
  onCancel: (id: string) => void
  onSendEmail: (doc: FiscalDocumentList) => void
  onSubstituir: (doc: FiscalDocumentList) => void
  onCCe: (doc: FiscalDocumentList) => void
}) {
  const cfg = STATUS_CONFIG[doc.status] ?? STATUS_CONFIG.pending
  const Icon = cfg.icon

  const valorFmt = doc.amount
    ? new Intl.NumberFormat("pt-BR", { style: "currency", currency: "BRL" }).format(
        Number(doc.amount)
      )
    : "—"

  const dateFmt = new Date(doc.created_at).toLocaleDateString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  })

  const isRejected = doc.status === "rejected" && !!doc.mensagem_sefaz
  const sefazHint = isRejected ? explainSefazError(doc.mensagem_sefaz) : null

  // Cada ação tem casa fixa na tabela: o mesmo ícone cai na mesma coluna em toda linha.
  const vazio = <span aria-hidden className="hidden w-9 shrink-0 md:block" />

  return (
    <div className="relative rounded-md bg-card px-3 py-2.5">
      <span aria-hidden className={cn("absolute left-0 top-2 bottom-2 w-[3px] rounded-r-[3px]", cfg.dot)} />

      <div className="flex items-baseline justify-between gap-2">
        <span className="font-mono text-[13px] font-semibold text-primary truncate">
          {DOC_TYPE_LABELS[doc.document_type] ?? doc.document_type.toUpperCase()}
          {doc.numero && <span className="font-normal text-muted-foreground"> · {doc.numero}</span>}
        </span>
        <span className={cn("inline-flex items-center gap-1 text-[11px] font-semibold shrink-0", cfg.color)}>
          <Icon className="h-3 w-3" />
          {cfg.label}
        </span>
      </div>

      <p className="mt-0.5 truncate text-sm text-foreground">{doc.destinatario_nome || "—"}</p>

      <div className="grid grid-cols-[minmax(0,1fr)_112px_84px] gap-2.5 items-baseline mt-[5px] font-mono text-[11.5px] tabular-nums text-muted-foreground">
        <span className={cn("truncate", doc.environment === "homologacao" && "text-warning-400")}>
          {doc.environment === "homologacao" ? "Homolog." : doc.importada ? "Fora do ERP" : "Produção"}
        </span>
        <span className="text-right text-foreground font-semibold text-[12.5px]">{valorFmt}</span>
        <span className="text-right">{dateFmt}</span>
      </div>

      {isRejected && (
        <div className="flex items-start gap-2 border-t border-border pt-2 mt-2">
          <AlertCircle className="h-3.5 w-3.5 text-error-400 mt-0.5 shrink-0" />
          <div className="min-w-0 space-y-0.5">
            <p className="text-xs text-error-400">{doc.mensagem_sefaz}</p>
            {sefazHint && (
              <p className="text-xs text-muted-foreground">
                <span className="font-medium text-foreground/70">Como resolver:</span>{" "}
                {sefazHint}
              </p>
            )}
          </div>
        </div>
      )}

      <div className="-mb-1.5 -mr-2 flex items-center justify-end gap-1">
        {doc.pdf_url ? (
          <Button asChild variant="ghost" size="icon-sm" title="Abrir PDF">
            <a
              href={`/api/proxy${doc.pdf_url.replace("/api/v1/", "/")}`}
              target="_blank"
              rel="noopener noreferrer"
            >
              <FileText className="h-4 w-4" />
            </a>
          </Button>
        ) : (
            vazio
          )}
        {doc.xml_url ? (
          <Button asChild variant="ghost" size="icon-sm" title="Baixar XML">
            <a
              href={`/api/proxy${doc.xml_url.replace("/api/v1/", "/")}`}
              target="_blank"
              rel="noopener noreferrer"
            >
              <FileCode className="h-4 w-4" />
            </a>
          </Button>
        ) : (
            vazio
          )}
        {doc.status === "authorized" && !doc.importada ? (
          <DropdownActions
            doc={doc}
            canCancel={canCancel}
            canSubstituir={canSubstituir}
            onSendEmail={onSendEmail}
            onSubstituir={onSubstituir}
            onCCe={onCCe}
            onCancel={onCancel}
          />
        ) : (
            vazio
          )}
      </div>
    </div>
  )
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function FiscalDocumentosPage() {
  const canCancel = usePermission("MANAGER")
  const canSubstituir = usePermission("ADMIN")

  const [docType, setDocType] = useState("")
  const [docStatus, setDocStatus] = useState("")

  const [de, setDe] = useState("")
  const [ate, setAte] = useState("")
  const [busca, setBusca] = useState("")
  const [page, setPage] = useState(1)
  const buscaDebounced = useDebounce(busca, 300)

  const filtros = { document_type: docType, de, ate, busca: buscaDebounced }
  const { data, isLoading, isError, refetch } = useFiscalDocuments({ ...filtros, status: docStatus, page })
  const { data: totais } = useTotaisDocumentos(filtros)
  const docs = data?.results ?? []
  const total = data?.count ?? 0
  const totalPaginas = Math.max(1, Math.ceil(total / 25))
  const mensagemVazia = isError
    ? "Erro ao carregar os documentos. Tente recarregar a página."
    : "Nenhum documento fiscal encontrado."

  // Qualquer mudança de filtro volta para a primeira página
  const filtro = (set: (v: string) => void) => (v: string) => {
    set(v)
    setPage(1)
  }

  const cancelMutation = useCancelFiscalDoc()

  // Email dialog state
  const [emailDialogDoc, setEmailDialogDoc] = useState<FiscalDocumentList | null>(null)
  const [emailDialogOpen, setEmailDialogOpen] = useState(false)

  // Substituir dialog state
  const [substituirDoc, setSubstituirDoc] = useState<FiscalDocumentList | null>(null)

  // CCe dialog state
  const [cceDoc, setCceDoc] = useState<FiscalDocumentList | null>(null)
  const [cceOpen, setCceOpen] = useState(false)

  async function handleCancel(id: string) {
    const justificativa = window.prompt("Justificativa para cancelamento (mín. 15 caracteres):")
    if (!justificativa || justificativa.trim().length < 15) {
      toast.error("Justificativa deve ter ao menos 15 caracteres.")
      return
    }
    try {
      await cancelMutation.mutateAsync({ id, justificativa })
      toast.success("Documento cancelado.")
    } catch (error) {
      toast.error(error instanceof ApiError ? error.message : "Erro ao cancelar documento.")
    }
  }

  function handleOpenEmailDialog(doc: FiscalDocumentList) {
    setEmailDialogDoc(doc)
    setEmailDialogOpen(true)
  }

  function handleOpenCCe(doc: FiscalDocumentList) {
    setCceDoc(doc)
    setCceOpen(true)
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <PageHeader
        title="Documentos Fiscais"
        actions={
          <Button variant="ghost" size="icon" title="Atualizar" data-tip-align="end" onClick={() => refetch()}>
            <RefreshCw className="h-4 w-4" />
          </Button>
        }
      />

      {/* KPIs */}
      <KpiStrip
        items={[
          { label: "Aguardando", value: String(totais?.pending ?? "—"), icon: <Clock size={14} />, iconClass: "bg-warning-400/10 text-warning-400" },
          { label: "Autorizadas", value: String(totais?.authorized ?? "—"), icon: <CheckCircle2 size={14} />, iconClass: "bg-success-400/10 text-success-400" },
          { label: "Rejeitadas", value: String(totais?.rejected ?? "—"), icon: <AlertCircle size={14} />, iconClass: "bg-error-400/10 text-error-400" },
          { label: "Canceladas", value: String(totais?.cancelled ?? "—"), icon: <XCircle size={14} />, iconClass: "bg-muted text-muted-foreground" },
        ] satisfies KpiItem[]}
      />

      {/* Filtros */}
      <div className="flex flex-wrap gap-2">
        <NativeSelect
          value={docType}
          onChange={(e) => filtro(setDocType)(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
        >
          <option value="">Todos os tipos</option>
          <option value="nfse">NFS-e</option>
          <option value="nfe">NF-e</option>
          <option value="nfce">NFC-e</option>
        </NativeSelect>
        <NativeSelect
          value={docStatus}
          onChange={(e) => filtro(setDocStatus)(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
        >
          <option value="">Todos os status</option>
          <option value="pending">Aguardando</option>
          <option value="authorized">Autorizada</option>
          <option value="rejected">Rejeitada</option>
          <option value="cancelled">Cancelada</option>
        </NativeSelect>
        <div className="grid w-full grid-cols-2 gap-2 sm:w-[22rem]">
          <DateField value={de} onChange={filtro(setDe)} />
          <DateField value={ate} onChange={filtro(setAte)} />
        </div>
        <Input
          placeholder="Buscar cliente, número ou chave"
          value={busca}
          onChange={(e) => filtro(setBusca)(e.target.value)}
          className="min-w-0 flex-1 max-md:basis-full md:min-w-[14rem] md:max-w-sm"
        />
      </div>

      {/* Cards (mobile) */}
      {isLoading ? (
        <div className="space-y-2 md:hidden">
          {[...Array(3)].map((_, i) => (
            <div key={i} className="h-24 bg-muted/50 rounded-md border border-border animate-pulse" />
          ))}
        </div>
      ) : docs.length === 0 ? (
        <div className="bg-muted/50 rounded-md border border-border py-10 text-center text-muted-foreground text-sm md:hidden">
          {mensagemVazia}
        </div>
      ) : (
        <div className="space-y-2 md:hidden">
          {docs.map((doc) => (
            <FiscalDocCard
              key={doc.id}
              doc={doc}
              canCancel={canCancel}
              canSubstituir={canSubstituir}
              onCancel={handleCancel}
              onSendEmail={handleOpenEmailDialog}
              onSubstituir={(d) => setSubstituirDoc(d)}
              onCCe={handleOpenCCe}
            />
          ))}
        </div>
      )}

      {/* Tabela (desktop) */}
      <div className="hidden md:block rounded-md bg-muted/30 border border-white/[0.07]">
        <ScrollFade>
        <Table>
          <TableHeader>
            <TableRow>
              {["Tipo", "Cliente", "Número", "Valor", "Status", "Emissão", ""].map(
                (h) => (
                  <TableHead
                    key={h}
                    className={cn(
                      h === "Valor" && "text-right"
                    )}
                  >
                    {h}
                  </TableHead>
                )
              )}
            </TableRow>
          </TableHeader>
          <TableBody>
            {isLoading ? (
              <TableRow>
                <TableCell colSpan={7} className="py-12 text-center text-xs text-muted-foreground">
                  Carregando...
                </TableCell>
              </TableRow>
            ) : docs.length === 0 ? (
              <TableRow>
                <TableCell colSpan={7} className="py-12 text-center text-xs text-muted-foreground">
                  {mensagemVazia}
                </TableCell>
              </TableRow>
            ) : (
              docs.map((doc) => (
                <FiscalDocRow
                  key={doc.id}
                  doc={doc}
                  canCancel={canCancel}
                  canSubstituir={canSubstituir}
                  onCancel={handleCancel}
                  onSendEmail={handleOpenEmailDialog}
                  onSubstituir={(d) => setSubstituirDoc(d)}
                  onCCe={handleOpenCCe}
                />
              ))
            )}
          </TableBody>
        </Table>
        </ScrollFade>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>
          {total} {total === 1 ? "documento" : "documentos"}
          {totais && <> · {formatCurrency(totais.valor_autorizado)} em autorizadas</>}
        </span>
        {totalPaginas > 1 && (
          <span className="flex items-center gap-2">
            <Button type="button" size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              Anterior
            </Button>
            {page}/{totalPaginas}
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={page >= totalPaginas}
              onClick={() => setPage(page + 1)}
            >
              Próxima
            </Button>
          </span>
        )}
      </div>

      {/* Email Dialog */}
      <SendEmailDialog
        doc={emailDialogDoc}
        open={emailDialogOpen}
        onOpenChange={setEmailDialogOpen}
      />

      {/* Substituir Dialog */}
      <SubstituirDialog
        doc={substituirDoc}
        open={Boolean(substituirDoc)}
        onClose={() => setSubstituirDoc(null)}
      />

      {/* CCe Dialog */}
      <CceDialog doc={cceDoc} open={cceOpen} onOpenChange={setCceOpen} />
    </div>
  )
}
