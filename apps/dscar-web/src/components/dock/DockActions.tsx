"use client";

import { sair } from "@/lib/sair";

import { useSession } from "next-auth/react";
import { Search, LogOut } from "lucide-react";
import { NotificationBell } from "@/components/header/NotificationBell";
import { ThemeToggle } from "@/components/ThemeToggle";
import { Button } from "@/components/ui/button";
import { ROLE_LABELS, getInitials } from "./nav-config";

/**
 * Utilitários do app — busca e o bloco de conta do telefone.
 * No desktop os mesmos controles moram no rodapé da `Sidebar`.
 */

/**
 * Abre a paleta de comandos — a mesma tecla, num alvo clicável.
 * `atalho` sai no telefone: nao existe ⌘ pra prometer ali.
 */
export function SearchTrigger({
  className,
  atalho = true,
  soIcone,
}: {
  className?: string;
  atalho?: boolean;
  /** Só a lupa (trilho da barra lateral, topo do dashboard no celular). */
  soIcone?: boolean;
}) {
  return (
    <button
      type="button"
      aria-label="Buscar (⌘K)"
      title={soIcone ? "Buscar (⌘K)" : undefined}
      onClick={() =>
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "k", metaKey: true }))
      }
      className={
        className ??
        "flex h-11 items-center gap-2 rounded-md border border-border bg-card px-3 text-muted-foreground transition-colors hover:bg-muted hover:text-foreground"
      }
    >
      <Search className="h-4 w-4 shrink-0" />
      {!soIcone && <span className="flex-1 text-left">Buscar</span>}
      {atalho && !soIcone && (
        <kbd className="rounded-sm border border-border px-1.5 py-0.5 font-mono text-xs text-muted-foreground">
          ⌘K
        </kbd>
      )}
    </button>
  );
}

/** Ferramentas do topo do painel Mais: busca, sino e tema. */
export function SheetTools(): React.ReactElement {
  return (
    // pr-10: o X de fechar da folha mora no canto
    <div className="!mt-0 flex items-center gap-1 pr-10">
      <SearchTrigger
        atalho={false}
        className="mr-1 flex h-11 min-w-0 flex-1 items-center gap-2 rounded-md bg-muted px-3 text-base text-muted-foreground"
      />
      <NotificationBell />
      <ThemeToggle />
    </div>
  );
}

/** Rodapé do painel Mais: quem está logado e SAIR (sem header, é o único caminho pra sair no telefone). */
export function AccountSheetBlock(): React.ReactElement {
  const { data: session } = useSession();
  const roleLabel = ROLE_LABELS[session?.role ?? ""] ?? session?.role ?? "";

  return (
    <div className="flex items-center gap-3">
      <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-md bg-primary text-sm font-bold text-primary-foreground">
        {getInitials(session?.user?.name)}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold text-foreground">
          {session?.user?.name ?? "Usuário"}
        </p>
        <p className="truncate text-xs text-muted-foreground">
          DS Car{roleLabel ? ` · ${roleLabel}` : ""}
        </p>
      </div>
      <Button variant="outline" onClick={() => void sair()}>
        <LogOut className="h-4 w-4" aria-hidden />
        Sair
      </Button>
    </div>
  );
}
