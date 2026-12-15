"use client"

import { useRef, useState } from "react"
import { Plus, Building2, ShieldCheck } from "lucide-react"
import { toast } from "sonner"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Checkbox } from "@/components/ui/checkbox"
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import {
  useEmpresas,
  useCreateEmpresa,
  useUpdateEmpresa,
  useCertificados,
  useUploadCertificado,
} from "@/hooks/usePricingProfile"
import type { CertificadoDigital } from "@/hooks/usePricingProfile"
import { ScrollFade } from "@/components/ui/scroll-fade"
import { PermissionGate } from "@/components/PermissionGate"
import type { EmpresaPayload } from "@/hooks/usePricingProfile"
import { TableSkeleton } from "@/components/ui/table-skeleton"
import { formatCNPJ, onlyDigits } from "@paddock/utils"
import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table"

const DIAS_AVISO_VENCIMENTO = 30

/** Dias inteiros do dia de hoje até o dia do vencimento (negativo = já venceu). */
function diasAteVencer(validoAte: string, hoje: Date = new Date()): number {
  const fim = new Date(validoAte)
  const a = Date.UTC(hoje.getFullYear(), hoje.getMonth(), hoje.getDate())
  const b = Date.UTC(fim.getFullYear(), fim.getMonth(), fim.getDate())
  return Math.round((b - a) / 86_400_000)
}

function formatarData(iso: string): string {
  return new Date(iso).toLocaleDateString("pt-BR")
}

/** Situação do certificado: vermelho com ≤ 30 dias; "vencido" se passou; "Sem certificado" se não há. */
function EstadoCertificado({
  certificado,
  compacto = false,
}: {
  certificado: CertificadoDigital | undefined
  compacto?: boolean
}) {
  if (!certificado) return <span className="text-muted-foreground">Sem certificado</span>
  const dias = diasAteVencer(certificado.valido_ate)
  const data = formatarData(certificado.valido_ate)
  const prefixo = compacto ? "" : "Certificado digital: "
  if (dias < 0) return <span className="text-destructive">{prefixo}vencido em {data}</span>
  if (dias <= DIAS_AVISO_VENCIMENTO) {
    return (
      <span className="text-destructive">
        {prefixo}válido até {data} (vence em {dias} {dias === 1 ? "dia" : "dias"})
      </span>
    )
  }
  return <span>{prefixo}válido até {data}</span>
}

function CertificadoEmpresa({
  empresaId,
  certificado,
}: {
  empresaId: string
  certificado: CertificadoDigital | undefined
}) {
  const { mutateAsync: enviar, isPending } = useUploadCertificado()
  const arquivoRef = useRef<HTMLInputElement>(null)
  const [senha, setSenha] = useState("")

  async function handleEnviar() {
    const arquivo = arquivoRef.current?.files?.[0]
    if (!arquivo || !senha) {
      toast.error("Escolha o arquivo .pfx e informe a senha.")
      return
    }
    try {
      await enviar({ empresaId, arquivo, senha })
      toast.success("Certificado enviado.")
      setSenha("")
      if (arquivoRef.current) arquivoRef.current.value = ""
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Erro ao enviar o certificado.")
    }
  }

  return (
    <div className="space-y-2 rounded-md border p-3" data-testid={`certificado-${empresaId}`}>
      <p className="flex min-w-0 flex-wrap items-center gap-2 text-sm">
        <ShieldCheck className="h-4 w-4 shrink-0 text-muted-foreground" />
        <EstadoCertificado certificado={certificado} />
      </p>
      <PermissionGate role="ADMIN">
        <div className="flex flex-col gap-2 sm:flex-row sm:flex-wrap sm:items-center">
          <input
            ref={arquivoRef}
            type="file"
            accept=".pfx,.p12"
            aria-label="Arquivo do certificado (.pfx)"
            className="w-full min-w-0 text-xs sm:flex-1"
          />
          <Input
            type="password"
            autoComplete="off"
            placeholder="Senha do certificado"
            aria-label="Senha do certificado"
            className="w-full min-w-0 sm:flex-1"
            value={senha}
            onChange={(e) => setSenha(e.target.value)}
          />
          <Button type="button" size="sm" variant="outline" className="w-full sm:w-auto" onClick={handleEnviar} disabled={isPending}>
            {isPending ? "Enviando..." : "Enviar certificado (.pfx)"}
          </Button>
        </div>
      </PermissionGate>
    </div>
  )
}

const EMPTY_FORM: EmpresaPayload = {
  cnpj: "",
  nome_fantasia: "",
  razao_social: "",
  inscricao_estadual: "",
  padrao_seguradora: false,
  padrao_particular: false,
}

export default function EmpresasPage() {
  const { data: empresas = [], isLoading } = useEmpresas()
  const { mutateAsync: criar, isPending: isCreating } = useCreateEmpresa()
  const { mutateAsync: atualizar, isPending: isUpdating } = useUpdateEmpresa()
  const isPending = isCreating || isUpdating
  const { data: certificados } = useCertificados()

  const [sheetOpen, setSheetOpen] = useState(false)
  const [editingId, setEditingId] = useState<string | null>(null)
  const [form, setForm] = useState<EmpresaPayload>(EMPTY_FORM)

  const set = <K extends keyof EmpresaPayload>(field: K, value: EmpresaPayload[K]) =>
    setForm((p) => ({ ...p, [field]: value }))

  function openNew() {
    setEditingId(null)
    setForm(EMPTY_FORM)
    setSheetOpen(true)
  }

  function openEdit(e: (typeof empresas)[number]) {
    setEditingId(e.id)
    setForm({
      cnpj: e.cnpj,
      nome_fantasia: e.nome_fantasia,
      razao_social: e.razao_social,
      inscricao_estadual: e.inscricao_estadual ?? "",
      padrao_seguradora: e.padrao_seguradora ?? false,
      padrao_particular: e.padrao_particular ?? false,
    })
    setSheetOpen(true)
  }

  // Um padrão por pagador: marcar aqui desmarca nas outras empresas.
  async function soltarPadroes() {
    const flags = (["padrao_seguradora", "padrao_particular"] as const).filter((f) => form[f])
    const outras = empresas.filter((e) => e.id !== editingId && flags.some((f) => e[f]))
    for (const e of outras) {
      await atualizar({
        id: e.id,
        data: Object.fromEntries(flags.filter((f) => e[f]).map((f) => [f, false])),
      })
    }
  }

  async function handleSave() {
    if (!form.cnpj || !form.nome_fantasia || !form.razao_social) {
      toast.error("Preencha CNPJ, nome fantasia e razão social.")
      return
    }
    try {
      await soltarPadroes()
      if (editingId) {
        await atualizar({ id: editingId, data: form })
        toast.success("Empresa atualizada.")
      } else {
        await criar({ ...form, is_active: true })
        toast.success("Empresa cadastrada com sucesso.")
      }
      setSheetOpen(false)
      setForm(EMPTY_FORM)
    } catch {
      toast.error("Erro ao salvar empresa. Verifique os dados e tente novamente.")
    }
  }

  return (
    <div className="px-0 py-3 md:p-6 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-y-2">
        <div className="min-w-0">
          <h1 className="page-title">Empresas</h1>
          <p className="text-sm text-muted-foreground mt-1">
            Os CNPJs do grupo. Cada título e cada nota saem por um deles; o padrão de cada
            pagador já vem escolhido no faturamento.
          </p>
        </div>
        <Button onClick={openNew}>
          <Plus className="h-4 w-4 mr-1" />
          Nova Empresa
        </Button>
      </div>

      {isLoading ? (
        <TableSkeleton columns={6} rows={4} />
      ) : empresas.length === 0 ? (
        <div className="rounded-md border px-4 py-12 text-center space-y-3">
          <Building2 className="mx-auto h-8 w-8 text-muted-foreground/40" />
          <p className="text-sm text-muted-foreground">Nenhuma empresa cadastrada.</p>
          <Button variant="outline" size="sm" onClick={openNew}>
            <Plus className="h-3.5 w-3.5 mr-1" />
            Cadastrar primeira empresa
          </Button>
        </div>
      ) : (
        <ScrollFade className="rounded-md border">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/50">
                <TableHead>Nome Fantasia</TableHead>
                <TableHead>CNPJ</TableHead>
                <TableHead>Razão Social</TableHead>
                <TableHead>Padrão para</TableHead>
                <TableHead>Certificado</TableHead>
                <TableHead>Status</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {empresas.map((e) => (
                <TableRow key={e.id} className="cursor-pointer" onClick={() => openEdit(e)}>
                  <TableCell className="font-medium">{e.nome_fantasia}</TableCell>
                  <TableCell className="text-muted-foreground font-mono text-xs">{formatCNPJ(e.cnpj)}</TableCell>
                  <TableCell>{e.razao_social}</TableCell>
                  <TableCell className="text-xs text-muted-foreground">
                    {[e.padrao_seguradora && "Seguradora", e.padrao_particular && "Particular"]
                      .filter(Boolean)
                      .join(" · ") || "—"}
                  </TableCell>
                  <TableCell className="text-xs">
                    {certificados && (
                      <EstadoCertificado
                        compacto
                        certificado={certificados.find((c) => c.empresa_id === e.id)}
                      />
                    )}
                  </TableCell>
                  <TableCell>
                    <span
                      className={[
                        "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium",
                        e.is_active
                          ? "bg-success-500/10 text-success-400"
                          : "bg-muted text-muted-foreground",
                      ].join(" ")}
                    >
                      {e.is_active ? "Ativa" : "Inativa"}
                    </span>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </ScrollFade>
      )}

      <Sheet open={sheetOpen} onOpenChange={setSheetOpen}>
        <SheetContent className="w-full sm:w-[420px]">
          <SheetHeader>
            <SheetTitle>{editingId ? "Editar Empresa" : "Nova Empresa"}</SheetTitle>
          </SheetHeader>
          <div className="mt-6 space-y-4">
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">CNPJ *</Label>
              <Input
                placeholder="00.000.000/0000-00"
                inputMode="numeric"
                value={formatCNPJ(form.cnpj)}
                onChange={(e) => set("cnpj", onlyDigits(e.target.value))}
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Nome Fantasia *</Label>
              <Input
                placeholder="Ex: DS Car Centro Automotivo"
                value={form.nome_fantasia}
                onChange={(e) => set("nome_fantasia", e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Razão Social *</Label>
              <Input
                placeholder="Ex: DS Car Comércio e Serviços Ltda"
                value={form.razao_social}
                onChange={(e) => set("razao_social", e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs font-medium">Inscrição Estadual</Label>
              <Input
                placeholder="Opcional"
                value={form.inscricao_estadual ?? ""}
                onChange={(e) => set("inscricao_estadual", e.target.value)}
              />
            </div>
            <fieldset className="space-y-2">
              <legend className="text-xs font-medium mb-1">CNPJ padrão ao faturar</legend>
              <label htmlFor="padrao_seguradora" className="flex items-center gap-2 text-sm">
                <Checkbox
                  id="padrao_seguradora"
                  checked={form.padrao_seguradora ?? false}
                  onCheckedChange={(v) => set("padrao_seguradora", v === true)}
                />
                Para a seguradora (sinistro)
              </label>
              <label htmlFor="padrao_particular" className="flex items-center gap-2 text-sm">
                <Checkbox
                  id="padrao_particular"
                  checked={form.padrao_particular ?? false}
                  onCheckedChange={(v) => set("padrao_particular", v === true)}
                />
                Para o particular (franquia, serviços, acessórios)
              </label>
            </fieldset>
            {editingId && certificados && (
              <CertificadoEmpresa
                empresaId={editingId}
                certificado={certificados.find((c) => c.empresa_id === editingId)}
              />
            )}
            <div className="flex gap-2 pt-2">
              <Button variant="outline" className="flex-1" onClick={() => setSheetOpen(false)}>
                Cancelar
              </Button>
              <Button className="flex-1" onClick={handleSave} disabled={isPending}>
                {isPending ? "Salvando..." : "Salvar"}
              </Button>
            </div>
          </div>
        </SheetContent>
      </Sheet>
    </div>
  )
}
