"use client"

import { Table, TableHeader, TableBody, TableRow, TableHead, TableCell } from "@/components/ui/table";
import { Input } from "@/components/ui/input"
import { NativeSelect } from "@/components/ui/native-select";
import { useState } from "react"
import { Plus, Trash2, Wifi } from "lucide-react"
import { toast } from "sonner"
import {
  useImpressoras,
  useImpressoraCreate,
  useImpressoraUpdate,
  useImpressoraDelete,
  useTestarImpressora,
} from "@/hooks/useInventory"
import type { ModeloImpressora } from "@paddock/types"
import type { ImpressoraEtiqueta } from "@/hooks/useInventory"
import { PageHeader } from "@/components/ui/page-header"
import { Button } from "@/components/ui/button"

const MODELOS: { value: ModeloImpressora; label: string }[] = [
  { value: "zebra_gk420", label: "Zebra GK420t" },
  { value: "zebra_zd220", label: "Zebra ZD220" },
  { value: "argox_os214", label: "Argox OS-214" },
  { value: "elgin_l42", label: "Elgin L42" },
  { value: "outro", label: "Outro" },
]

function ImpressoraRow({ impressora }: { impressora: ImpressoraEtiqueta }) {
  const testar = useTestarImpressora(impressora.id)
  const deleteMutation = useImpressoraDelete()

  async function handleTestar() {
    try {
      const result = await testar.mutateAsync()
      toast.success(result.detail)
    } catch {
      toast.error("Impressora não respondeu.")
    }
  }

  async function handleDelete() {
    try {
      await deleteMutation.mutateAsync(impressora.id)
      toast.success("Impressora removida.")
    } catch {
      toast.error("Erro ao remover impressora.")
    }
  }

  return (
    <TableRow>
      <TableCell className="text-foreground font-medium">{impressora.nome}</TableCell>
      <TableCell className="text-foreground/60">{impressora.modelo_display}</TableCell>
      <TableCell className="text-foreground/60 font-mono text-xs">{impressora.endpoint}</TableCell>
      <TableCell className="text-foreground/60 text-xs">
        {impressora.largura_mm} × {impressora.altura_mm} mm
      </TableCell>
      <TableCell>
        <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium ${
          impressora.is_active
            ? "text-success-400 bg-success-400/10"
            : "text-muted-foreground bg-muted/50"
        }`}>
          {impressora.is_active ? "Ativa" : "Inativa"}
        </span>
      </TableCell>
      <TableCell>
        <div className="flex items-center gap-2">
          <Button
            onClick={handleTestar}
            disabled={testar.isPending}
            variant="ghost"
            size="sm"
            className="text-info-400 hover:text-info-500"
          >
            <Wifi className="h-3 w-3" />
            Testar
          </Button>
          <Button
            onClick={handleDelete}
            disabled={deleteMutation.isPending}
            variant="ghost"
            size="sm"
            className="text-error-400 hover:text-error-400"
          >
            <Trash2 className="h-3 w-3" />
            Remover
          </Button>
        </div>
      </TableCell>
    </TableRow>
  )
}

export default function ImpressorasPage() {
  const { data: impressoras = [], isLoading } = useImpressoras()
  const createMutation = useImpressoraCreate()

  const [showForm, setShowForm] = useState(false)
  const [form, setForm] = useState({
    nome: "",
    modelo: "zebra_gk420" as ModeloImpressora,
    endpoint: "",
    largura_mm: 100,
    altura_mm: 50,
  })

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault()
    try {
      await createMutation.mutateAsync(form)
      toast.success("Impressora cadastrada.")
      setShowForm(false)
      setForm({ nome: "", modelo: "zebra_gk420", endpoint: "", largura_mm: 100, altura_mm: 50 })
    } catch {
      toast.error("Erro ao cadastrar impressora.")
    }
  }

  return (
    <div className="space-y-4">
      <PageHeader
        title="Impressoras de Etiqueta"
        description={
          <>
            {impressoras.length} impressora{impressoras.length !== 1 ? "s" : ""} cadastrada{impressoras.length !== 1 ? "s" : ""}
          </>
        }
        actions={
          <Button onClick={() => setShowForm(!showForm)}>
            <Plus className="h-4 w-4" />
            Nova Impressora
          </Button>
        }
      />

      {showForm && (
        <form onSubmit={handleCreate} className="rounded-lg border border-border bg-muted/50 p-4 space-y-4">
          <h2 className="text-sm font-semibold text-foreground">Nova Impressora</h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Nome</label>
              <Input
                required
                value={form.nome}
                onChange={(e) => setForm({ ...form, nome: e.target.value })}
                placeholder="Ex: Zebra GK420d"
                className="w-full"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Modelo</label>
              <NativeSelect
                value={form.modelo}
                onChange={(e) => setForm({ ...form, modelo: e.target.value as ModeloImpressora })}
              >
                {MODELOS.map((m) => (
                  <option key={m.value} value={m.value}>{m.label}</option>
                ))}
              </NativeSelect>
            </div>
            <div className="sm:col-span-2 space-y-1">
              <label className="text-xs text-muted-foreground">Endpoint (URL ou IP:porta)</label>
              <Input
                required
                value={form.endpoint}
                onChange={(e) => setForm({ ...form, endpoint: e.target.value })}
                placeholder="Ex: http://192.168.1.100:9100"
                className="w-full"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Largura (mm)</label>
              <Input
                type="number"
                value={form.largura_mm}
                onChange={(e) => setForm({ ...form, largura_mm: parseInt(e.target.value) })}
                className="w-full"
              />
            </div>
            <div className="space-y-1">
              <label className="text-xs text-muted-foreground">Altura (mm)</label>
              <Input
                type="number"
                value={form.altura_mm}
                onChange={(e) => setForm({ ...form, altura_mm: parseInt(e.target.value) })}
                className="w-full"
              />
            </div>
          </div>
          <div className="flex items-center gap-3">
            <Button
              type="submit"
              disabled={createMutation.isPending}
            >
              {createMutation.isPending ? "Salvando..." : "Salvar"}
            </Button>
            <Button
              type="button"
              onClick={() => setShowForm(false)}
              variant="ghost"
            >
              Cancelar
            </Button>
          </div>
        </form>
      )}

      {isLoading ? (
        <div className="text-muted-foreground text-sm">Carregando...</div>
      ) : impressoras.length === 0 && !showForm ? (
        <div className="rounded-lg border border-border bg-muted/50 p-8 text-center text-muted-foreground text-sm">
          Nenhuma impressora cadastrada.
        </div>
      ) : (
        <div className="rounded-lg border border-border overflow-hidden">
          <Table>
            <TableHeader>
              <TableRow className="bg-muted/50">
                <TableHead>Nome</TableHead>
                <TableHead>Modelo</TableHead>
                <TableHead>Endpoint</TableHead>
                <TableHead>Etiqueta</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Ações</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {impressoras.map((impressora) => (
                <ImpressoraRow key={impressora.id} impressora={impressora} />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}
