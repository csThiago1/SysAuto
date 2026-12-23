"use client"

/**
 * Notas recebidas — NF-e e NFS-e emitidas contra as empresas do grupo (distribuição da
 * Receita), com manifestação do destinatário, lançamento no contas a pagar e atalho para a entrada no estoque.
 */

import { useState } from "react"
import Link from "next/link"
import type { Route } from "next"
import {
  FileCode,
  FileText,
  HandCoins,
  MoreHorizontal,
  PackageSearch,
  RefreshCw,
  SlidersHorizontal,
  Wallet,
} from "lucide-react"
import { toast } from "sonner"
import { z } from "zod"

import { formatCNPJ, formatCurrency, formatDate } from "@paddock/utils"

import { Button } from "@/components/ui/button"
import { PageHeader } from "@/components/ui/page-header"
import { DateField } from "@/components/ui/date-field"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select"
import { ScrollFade } from "@/components/ui/scroll-fade"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useDebounce } from "@/hooks/useDebounce"
import {
  useEstadoDistribuicao,
  useManifestarNota,
  useNotasRecebidas,
  useSincronizarNotas,
  type EventoManifestacao,
  type NotaRecebida,
} from "@/hooks/useFiscal"
import { usePermission } from "@/hooks/usePermission"
import { useEmpresas } from "@/hooks/usePricingProfile"
import { isTouchDevice } from "@/app/(app)/os/[numero]/_components/PdfShareActions"
import { diasParaPrazo } from "@/lib/fiscal-prazo"
import { cn } from "@/lib/utils"

import { FinanceiroDialog } from "./_components/financeiro-dialog"
import { EVENTOS_COM_DIALOG, ManifestarDialog } from "./_components/manifestar-dialog"

const FISCAL = "/api/proxy/fiscal"
const MANIFESTACAO_LABEL: Record<string, string> = {
  sem: "Sem manifestação",
  ciencia: "Ciência",
  confirmada: "Confirmada",
  desconhecida: "Desconhecida",
  nao_realizada: "Não realizada",
}
const SITUACAO: Record<string, { label: string; cor: string; faixa: string }> = {
  autorizada: { label: "Autorizada", cor: "text-success-400", faixa: "bg-success-500" },
  cancelada: { label: "Cancelada", cor: "text-error-400", faixa: "bg-error-500" },
  denegada: { label: "Denegada", cor: "text-error-400", faixa: "bg-error-500" },
  substituida: { label: "Substituída", cor: "text-warning-400", faixa: "bg-warning-500" },
}
const CONCLUSIVAS = ["confirmada", "desconhecida", "nao_realizada"]

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`
const dataHora = (s: string) =>
  new Date(s).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" })

const ErroApi = z.object({ detail: z.string().optional() })

async function baixar(nota: NotaRecebida, formato: "xml" | "pdf") {
  // No computador o PDF abre numa aba aberta já no toque (antes da rede): o navegador não bloqueia.
  const toque = isTouchDevice()
  const aba = formato === "pdf" && !toque ? window.open("", "_blank") : null
  try {
    const res = await fetch(`${FISCAL}/notas-recebidas/${nota.id}/${formato}/`)
    if (!res.ok) {
      const erro = ErroApi.safeParse(await res.json().catch(() => null))
      aba?.close()
      toast.error((erro.success && erro.data.detail) || "Não foi possível baixar o arquivo.")
      return
    }
    const blob = await res.blob()
    const nome = `${nota.chave}.${formato}`
    // Celular/app instalado: abrir o PDF prende o usuário na tela cheia; usa o menu de compartilhar.
    if (formato === "pdf" && toque && typeof navigator.canShare === "function") {
      const arquivo = new File([blob], nome, { type: "application/pdf" })
      if (navigator.canShare({ files: [arquivo] })) {
        try {
          await navigator.share({ files: [arquivo], title: nome })
          return
        } catch (err) {
          if (err instanceof DOMException && err.name === "AbortError") return
          // sem permissão de compartilhar: cai no download comum
        }
      }
    }
    const url = URL.createObjectURL(blob)
    if (aba) {
      aba.location.href = url
    } else {
      const a = document.createElement("a")
      a.href = url
      a.download = nome
      a.click()
    }
    setTimeout(() => URL.revokeObjectURL(url), 60_000)
  } catch {
    aba?.close()
    toast.error("Não foi possível baixar o arquivo.")
  }
}

// O prazo legal é longo (180 dias): só entra na tela quando está perto ou vencido.
const PRAZO_VISIVEL_DIAS = 30

function prazoInfo(nota: NotaRecebida): { texto: string; vencido: boolean } {
  if (nota.tipo !== "nfe") return { texto: "—", vencido: false }
  if (CONCLUSIVAS.includes(nota.manifestacao) || nota.situacao === "cancelada") {
    return { texto: "—", vencido: false }
  }
  const dias = diasParaPrazo(nota.prazo_manifestacao || null, new Date())
  if (dias === null) return { texto: "—", vencido: false }
  if (dias < 0) return { texto: "prazo vencido", vencido: true }
  if (dias === 0) return { texto: "vence hoje", vencido: false }
  if (dias > PRAZO_VISIVEL_DIAS) return { texto: "—", vencido: false }
  return { texto: dias === 1 ? "falta 1 dia" : `faltam ${dias} dias`, vencido: false }
}

// ─── Ações por nota ───────────────────────────────────────────────────────────

function AcoesNota({
  nota,
  canManage,
  canFinanceiro,
  onFinanceiro,
  onDialog,
}: {
  nota: NotaRecebida
  canManage: boolean
  canFinanceiro: boolean
  onFinanceiro: () => void
  onDialog: (evento: Exclude<EventoManifestacao, "ciencia">) => void
}) {
  const manifestar = useManifestarNota()
  const podeManifestar =
    canManage &&
    nota.tipo === "nfe" &&
    !CONCLUSIVAS.includes(nota.manifestacao) &&
    nota.situacao !== "cancelada"

  async function ciencia() {
    try {
      await manifestar.mutateAsync({ id: nota.id, evento: "ciencia" })
      toast.success("Ciência registrada na Receita.")
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Não foi possível manifestar a nota.")
    }
  }

  // Na tabela cada ação tem casa fixa: o mesmo ícone cai na mesma coluna em toda linha.
  const vazio = <span aria-hidden className="hidden w-9 shrink-0 md:block" />

  const podeGerarFinanceiro =
    canFinanceiro &&
    nota.xml_completo &&
    nota.situacao === "autorizada" &&
    !["desconhecida", "nao_realizada"].includes(nota.manifestacao)

  // No celular não há legenda de hover: a ação do financeiro leva o texto ao lado do ícone.
  const comTexto = "max-md:w-auto max-md:gap-1.5 max-md:px-2"

  return (
    <div className="flex items-center gap-1 md:justify-end">
      {nota.conta_a_pagar_id ? (
        <Button asChild size="icon-sm" variant="ghost" title="Ver no contas a pagar" className={comTexto}>
          <Link
            href={`/financeiro/contas-pagar/${nota.conta_a_pagar_id}` as Route}
            aria-label="Ver no contas a pagar"
          >
            <Wallet className="h-4 w-4 text-success-400" />
            <span className="text-xs md:hidden">No financeiro</span>
          </Link>
        </Button>
      ) : podeGerarFinanceiro ? (
        <Button
          type="button"
          size="icon-sm"
          variant="ghost"
          title="Gerar financeiro"
          className={comTexto}
          onClick={onFinanceiro}
        >
          <HandCoins className="h-4 w-4" />
          <span className="text-xs md:hidden">Gerar financeiro</span>
        </Button>
      ) : (
        vazio
      )}
      {nota.xml_completo ? (
        <>
          <Button type="button" size="icon-sm" variant="ghost" title="Baixar XML" onClick={() => baixar(nota, "xml")}>
            <FileCode className="h-4 w-4" />
          </Button>
          <Button
            type="button"
            size="icon-sm"
            variant="ghost"
            title={nota.tipo === "nfe" ? "Abrir DANFE" : "Abrir DANFSe"}
            onClick={() => baixar(nota, "pdf")}
          >
            <FileText className="h-4 w-4" />
          </Button>
        </>
      ) : (
        <>
          {vazio}
          {vazio}
        </>
      )}
      {nota.nfe_entrada_id ? (
        <Button asChild size="icon-sm" variant="ghost" title="Ver entrada no estoque">
          <Link href={`/estoque/nfe-recebida/${nota.nfe_entrada_id}` as Route} aria-label="Ver entrada no estoque">
            <PackageSearch className="h-4 w-4" />
          </Link>
        </Button>
      ) : (
        vazio
      )}
      {podeManifestar ? (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              size="icon-sm"
              variant="ghost"
              title="Manifestar"
              data-tip-align="end"
              disabled={manifestar.isPending}
            >
              <MoreHorizontal className="h-4 w-4" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuLabel>Manifestar</DropdownMenuLabel>
            {nota.manifestacao === "sem" && (
              <DropdownMenuItem onSelect={ciencia}>Ciência</DropdownMenuItem>
            )}
            {(Object.keys(EVENTOS_COM_DIALOG) as (keyof typeof EVENTOS_COM_DIALOG)[]).map((ev) => (
              <DropdownMenuItem key={ev} onSelect={() => onDialog(ev)}>
                {EVENTOS_COM_DIALOG[ev]}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      ) : (
        vazio
      )}
    </div>
  )
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function NotasRecebidasPage() {
  const agora = new Date()
  const [empresa, setEmpresa] = useState("")
  const [de, setDe] = useState(iso(new Date(agora.getFullYear(), agora.getMonth(), 1)))
  const [ate, setAte] = useState(iso(new Date(agora.getFullYear(), agora.getMonth() + 1, 0)))
  const [tipo, setTipo] = useState("")
  const [manifestacao, setManifestacao] = useState("")
  const [busca, setBusca] = useState("")
  const [page, setPage] = useState(1)
  const [filtrosAbertos, setFiltrosAbertos] = useState(false)
  // O período do mês já vem preenchido: não conta como filtro escolhido.
  const filtrosAtivos = [empresa, tipo, manifestacao].filter(Boolean).length
  const [dialog, setDialog] = useState<{
    nota: NotaRecebida
    evento: Exclude<EventoManifestacao, "ciencia">
  } | null>(null)

  const [financeiro, setFinanceiro] = useState<NotaRecebida | null>(null)

  const canManage = usePermission("MANAGER")
  const canFinanceiro = usePermission("CONSULTANT")
  const { data: empresas = [] } = useEmpresas()
  const { data: estado = [] } = useEstadoDistribuicao()
  const sincronizar = useSincronizarNotas()
  const buscaDebounced = useDebounce(busca, 300)
  const { data, isLoading, isError } = useNotasRecebidas({
    empresa_cnpj: empresa,
    de,
    ate,
    tipo,
    manifestacao,
    busca: buscaDebounced,
    page,
  })
  const notas = data?.results ?? []
  const totalPaginas = Math.max(1, Math.ceil((data?.count ?? 0) / 25))

  // Qualquer mudança de filtro volta para a primeira página
  const filtro = (set: (v: string) => void) => (v: string) => {
    set(v)
    setPage(1)
  }

  async function buscarNaReceita() {
    try {
      const r = await sincronizar.mutateAsync(empresa || undefined)
      toast.info(r.detail === "Sincronização já em andamento." ? r.detail : "Buscando na Receita…")
    } catch (e) {
      toast.error(e instanceof Error ? e.message : "Não foi possível consultar a Receita.")
    }
  }

  const nomeEmpresa = (cnpj: string) =>
    empresas.find((e) => e.cnpj.replace(/\D/g, "") === cnpj)?.nome_fantasia ?? formatCNPJ(cnpj)

  // A busca mais antiga entre empresas e serviços: é a que diz o quão atual está a lista.
  const consultas = estado.map((e) => e.ultima_consulta_em).filter((d): d is string => !!d)
  const ultimaConsulta = consultas.length > 0 ? consultas.reduce((a, b) => (a < b ? a : b)) : null
  const detalheConsultas = estado
    .map(
      (e) =>
        `${nomeEmpresa(e.cnpj)} (${e.servico}): ${e.ultima_consulta_em ? dataHora(e.ultima_consulta_em) : "nunca consultada"}`,
    )
    .join("\n")

  return (
    <div className="space-y-5">
      <PageHeader
        title="Notas recebidas"
        description={
          ultimaConsulta && (
            <span title={detalheConsultas}>Última busca na Receita: {dataHora(ultimaConsulta)}</span>
          )
        }
        actions={
          canManage && (
            <Button type="button" onClick={buscarNaReceita} disabled={sincronizar.isPending}>
              <RefreshCw className={cn("h-4 w-4", sincronizar.isPending && "animate-spin")} />
              {sincronizar.isPending ? "Iniciando..." : "Buscar na Receita"}
            </Button>
          )
        }
      />

      <div className="flex flex-wrap items-start gap-2">
        <div className={cn("flex w-full flex-wrap items-start gap-2 md:contents", !filtrosAbertos && "max-md:hidden")}>
        <NativeSelect
          value={empresa}
          onChange={(e) => filtro(setEmpresa)(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto max-w-[15rem]"
          aria-label="Empresa"
        >
          <option value="">Todas as empresas</option>
          {empresas.map((e) => (
            <option key={e.id} value={e.cnpj.replace(/\D/g, "")}>
              {e.nome_fantasia} · {formatCNPJ(e.cnpj)}
            </option>
          ))}
        </NativeSelect>
        <div className="grid w-full grid-cols-2 gap-2 sm:w-[22rem]">
          <DateField value={de} onChange={filtro(setDe)} />
          <DateField value={ate} onChange={filtro(setAte)} />
        </div>
        <NativeSelect
          value={tipo}
          onChange={(e) => filtro(setTipo)(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
          aria-label="Tipo"
        >
          <option value="">NF-e e NFS-e</option>
          <option value="nfe">NF-e</option>
          <option value="nfse">NFS-e</option>
        </NativeSelect>
        <NativeSelect
          value={manifestacao}
          onChange={(e) => filtro(setManifestacao)(e.target.value)}
          className="w-auto"
          wrapperClassName="w-auto"
          aria-label="Manifestação"
        >
          <option value="">Toda manifestação</option>
          {Object.entries(MANIFESTACAO_LABEL).map(([v, l]) => (
            <option key={v} value={v}>
              {l}
            </option>
          ))}
        </NativeSelect>
        </div>
        <Input
          placeholder="Buscar emitente, número ou chave"
          value={busca}
          onChange={(e) => filtro(setBusca)(e.target.value)}
          className="min-w-0 flex-1 max-md:order-first md:min-w-[14rem] md:max-w-sm"
        />
        <Button
          type="button"
          variant="outline"
          className="max-md:order-first md:hidden"
          aria-expanded={filtrosAbertos}
          onClick={() => setFiltrosAbertos((v) => !v)}
        >
          <SlidersHorizontal className="h-4 w-4" /> Filtros
          {filtrosAtivos > 0 && <span className="font-mono tabular-nums">{filtrosAtivos}</span>}
        </Button>
      </div>

      {isError && (
        <p className="py-12 text-center text-sm text-error-400">
          Erro ao carregar as notas. Tente recarregar a página.
        </p>
      )}
      {isLoading && <p className="py-12 text-center text-xs text-muted-foreground">Carregando...</p>}
      {!isLoading && !isError && notas.length === 0 && (
        <p className="py-12 text-center text-xs text-muted-foreground">Nenhuma nota recebida no período.</p>
      )}

      {/* Cards (mobile) */}
      <div className="space-y-2 md:hidden">
        {notas.map((n) => {
          const sit = SITUACAO[n.situacao]
          const prazo = prazoInfo(n)
          return (
            <div
              key={n.id}
              className="relative overflow-hidden rounded-[11px] bg-muted/50 py-2.5 pl-4 pr-3"
            >
              <span className={cn("absolute inset-y-0 left-0 w-[3px]", sit?.faixa)} />
              <p className="truncate text-sm font-medium text-foreground">{n.emitente_nome || "—"}</p>
              <p className="truncate font-mono text-[11px] tabular-nums text-muted-foreground">
                {formatCNPJ(n.emitente_cnpj)}
              </p>
              <div className="mt-1.5 grid grid-cols-[minmax(0,1fr)_112px] gap-x-2 gap-y-0.5 font-mono text-xs tabular-nums">
                <span className="truncate text-foreground/80">
                  {n.tipo === "nfe" ? "NF-e" : "NFS-e"} {n.numero}/{n.serie || "—"}
                </span>
                <span className="text-right font-semibold text-foreground">{formatCurrency(n.valor_total)}</span>
                <span className="truncate text-muted-foreground">
                  {formatDate(n.data_emissao)} · {n.manifestacao_label}
                </span>
                {/* A faixa já diz a situação; texto só para o que foge de "Autorizada" ou para o prazo. */}
                {n.situacao !== "autorizada" ? (
                  <span className={cn("text-right", sit?.cor)}>{sit?.label ?? n.situacao}</span>
                ) : (
                  <span className={cn("text-right", prazo.vencido ? "text-error-400" : "text-warning-400")}>
                    {prazo.texto === "—" ? "" : prazo.texto}
                  </span>
                )}
              </div>
              <div className="-mb-1.5 -mr-2 mt-0.5 flex justify-end">
                <AcoesNota
                  nota={n}
                  canManage={canManage}
                  canFinanceiro={canFinanceiro}
                  onFinanceiro={() => setFinanceiro(n)}
                  onDialog={(ev) => setDialog({ nota: n, evento: ev })}
                />
              </div>
            </div>
          )
        })}
      </div>

      {/* Tabela (desktop) */}
      {notas.length > 0 && (
        <ScrollFade className="hidden rounded-md bg-muted/30 md:block">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Emitente</TableHead>
                <TableHead>Nota</TableHead>
                <TableHead>Emissão</TableHead>
                <TableHead className="text-right">Valor</TableHead>
                <TableHead>Manifestação</TableHead>
                <TableHead>
                  <span className="sr-only">Ações</span>
                </TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {notas.map((n) => {
                const sit = SITUACAO[n.situacao]
                const prazo = prazoInfo(n)
                return (
                  <TableRow key={n.id}>
                    <TableCell className="max-w-[22rem]">
                      <p className="truncate text-sm font-medium text-foreground" title={n.emitente_nome}>
                        {n.emitente_nome || "—"}
                      </p>
                      <p className="mt-0.5 font-mono text-xs tabular-nums text-muted-foreground">
                        {formatCNPJ(n.emitente_cnpj)}
                      </p>
                    </TableCell>
                    <TableCell className="whitespace-nowrap font-mono text-xs tabular-nums">
                      {n.tipo === "nfe" ? "NF-e" : "NFS-e"} {n.numero}/{n.serie || "—"}
                      {/* Autorizada é o normal: só o que foge disso ganha texto. */}
                      {n.situacao !== "autorizada" && (
                        <p className={cn("mt-0.5 font-sans", sit?.cor)}>{sit?.label ?? n.situacao}</p>
                      )}
                    </TableCell>
                    <TableCell className="whitespace-nowrap font-mono text-xs tabular-nums text-muted-foreground">{formatDate(n.data_emissao)}</TableCell>
                    <TableCell className="text-right font-mono text-xs tabular-nums">
                      {formatCurrency(n.valor_total)}
                    </TableCell>
                    <TableCell className="whitespace-nowrap text-xs">
                      <p className={cn(n.manifestacao === "sem" && "text-muted-foreground")}>{n.manifestacao_label}</p>
                      {prazo.texto !== "—" && (
                        <p className={cn("mt-0.5", prazo.vencido ? "text-error-400" : "text-warning-400")}>
                          {prazo.texto}
                        </p>
                      )}
                    </TableCell>
                    <TableCell>
                      <AcoesNota
                        nota={n}
                        canManage={canManage}
                        canFinanceiro={canFinanceiro}
                        onFinanceiro={() => setFinanceiro(n)}
                        onDialog={(ev) => setDialog({ nota: n, evento: ev })}
                      />
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        </ScrollFade>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
        <span>
          {data?.count ?? 0} {(data?.count ?? 0) === 1 ? "nota" : "notas"}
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

      {financeiro && <FinanceiroDialog nota={financeiro} onClose={() => setFinanceiro(null)} />}
      {dialog && <ManifestarDialog nota={dialog.nota} evento={dialog.evento} onClose={() => setDialog(null)} />}
    </div>
  )
}
