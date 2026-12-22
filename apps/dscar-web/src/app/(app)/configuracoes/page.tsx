import Link from "next/link"
import type { Route } from "next"
import { ArrowRight, ShieldCheck, Users } from "lucide-react"
import { PageHeader } from "@/components/ui/page-header"

export const metadata = { title: "Configurações — DS Car" }

const ITENS = [
  { href: "/configuracoes/usuarios", label: "Usuários", descricao: "Quem acessa o sistema e com qual papel", Icon: Users },
  { href: "/configuracoes/permissoes", label: "Permissões", descricao: "O que cada papel pode ver e fazer", Icon: ShieldCheck },
] as const

export default function ConfiguracoesPage() {
  return (
    <div className="space-y-6">
      <PageHeader title="Configurações" description="Acesso e permissões do sistema" />
      <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
        {ITENS.map(({ href, label, descricao, Icon }) => (
          <Link
            key={href}
            href={href as Route}
            className="group flex min-h-11 items-center gap-3 rounded-md border border-border bg-card p-4 transition-colors hover:border-foreground/30"
          >
            <Icon className="h-5 w-5 shrink-0 text-muted-foreground" aria-hidden />
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold text-foreground">{label}</span>
              <span className="block truncate text-xs text-muted-foreground">{descricao}</span>
            </span>
            <ArrowRight className="h-4 w-4 shrink-0 text-muted-foreground transition-colors group-hover:text-foreground" aria-hidden />
          </Link>
        ))}
      </div>
    </div>
  )
}
