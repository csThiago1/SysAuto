"use client";

import { sair } from "@/lib/sair";

import Link from "next/link";
import type { Route } from "next";
import { usePathname } from "next/navigation";
import { useSession } from "next-auth/react";
import { ChevronRight, LogOut, Plus } from "lucide-react";
import type { PaddockRole, ExtraPermission } from "@paddock/types";
import { NotificationBell } from "@/components/header/NotificationBell";
import { OfflineStatusBar } from "@/components/offline/OfflineStatusBar";
import { ThemeToggle } from "@/components/ThemeToggle";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  ROLE_LABELS,
  getInitials,
  isActiveRoute,
  isGroupActive,
  podeAbrirOS,
  type NavItem,
} from "./nav-config";
import { AREA_ICONS } from "./area-icons";
import { AREAS, sectionsForArea } from "./areas";
import { useActiveArea } from "./useActiveArea";
import { usePlacar } from "./Placar";
import { SearchTrigger } from "./DockActions";
import { useIsDesktop } from "@/hooks/useIsDesktop";

/** Entre irmãos, acende só o href mais específico (/financeiro/dre, não /financeiro). */
export function activeHref(pathname: string, hrefs: string[]): string | undefined {
  return hrefs
    .filter((h) => isActiveRoute(pathname, h))
    .sort((a, b) => b.length - a.length)[0];
}

/** Faixa vermelha inclinada do item ativo (a mesma do site). */
const ATIVO =
  "bg-primary text-primary-foreground font-medium [clip-path:polygon(6px_0,100%_0,calc(100%-6px)_100%,0_100%)]";

function Row({
  href,
  label,
  icon: Icon,
  active,
  count,
}: {
  href: string;
  label: string;
  icon: NavItem["icon"];
  active: boolean;
  count?: number;
}) {
  return (
    <Link
      href={href as Route}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-10 items-center gap-3 rounded-sm px-3 text-sm transition-colors",
        active ? ATIVO : "text-foreground/75 hover:bg-muted/60 hover:text-foreground"
      )}
    >
      <Icon className="h-4 w-4 shrink-0" aria-hidden />
      <span className="flex-1 truncate">{label}</span>
      {count != null && (
        <span className="font-plate text-[15px] font-bold leading-none tabular-nums">{count}</span>
      )}
    </Link>
  );
}

/** Item com até 2 filhos vira linhas soltas; com mais, um grupo que abre no lugar. */
function Item({ item, pathname, counts }: { item: NavItem; pathname: string; counts: Record<string, number | undefined> }) {
  const kids = item.children ?? [];
  const ativo = activeHref(pathname, kids.map((k) => k.href));
  if (kids.length <= 2) {
    const rows = kids.length ? kids : [{ id: item.id, label: item.label, icon: item.icon, href: item.href ?? "/" }];
    return (
      <>
        {rows.map((r) => (
          <Row
            key={r.id}
            href={r.href}
            label={r.label}
            icon={r.icon}
            active={kids.length ? r.href === ativo : isActiveRoute(pathname, r.href)}
            count={counts[r.href]}
          />
        ))}
      </>
    );
  }
  return (
    <details open={isGroupActive(pathname, item)}>
      <summary className="flex h-10 cursor-pointer list-none items-center gap-3 rounded-sm px-3 text-sm text-foreground/75 hover:bg-muted/60 hover:text-foreground [&::-webkit-details-marker]:hidden">
        <item.icon className="h-4 w-4 shrink-0" aria-hidden />
        <span className="flex-1 truncate">{item.label}</span>
        <ChevronRight className="h-3.5 w-3.5 transition-transform [details[open]>summary>&]:rotate-90" aria-hidden />
      </summary>
      <div className="ml-5 border-l border-border pl-1.5">
        {kids.map((c) => (
          <Row key={c.id} href={c.href} label={c.label} icon={c.icon} active={c.href === ativo} />
        ))}
      </div>
    </details>
  );
}

export function Sidebar(): React.ReactElement {
  const pathname = usePathname();
  const { data: session } = useSession();
  const role = (session?.role ?? "STOREKEEPER") as PaddockRole;
  const perms = (session?.extraPermissions ?? []) as ExtraPermission[];
  const roleLabel = ROLE_LABELS[session?.role ?? ""] ?? session?.role ?? "";

  const { area, areas } = useActiveArea();
  const items = sectionsForArea(role, perms, area).flatMap((s) => s.items);
  // A barra fica escondida (CSS) no celular: sempre desenhada (sem pular no
  // desktop), mas a contagem do pátio só busca dados em tela md+. O sino divide a query de
  // atrasadas com a barra de abas do celular, então não pesa a mais.
  const desktop = useIsDesktop();
  const counts = { "/os": usePlacar(desktop).patio };

  return (
    // Na Mesa de OS a fila ocupa o lugar do menu.
    <aside className={cn("hidden w-[248px] shrink-0 flex-col border-r border-border bg-card", pathname !== "/os/mesa" && "md:flex")}>
      <div className="space-y-4 p-4 pt-5">
        {/* Logo "Parada Obrigatória" (ticket): branca no escuro, preta no claro */}
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/logo-ticket-preta.svg" alt="DS Car Centro Automotivo" className="ml-1 h-[72px] w-auto dark:hidden" />
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/logo-ticket-branca.svg" alt="" aria-hidden className="ml-1 hidden h-[72px] w-auto dark:block" />
        {podeAbrirOS(role) && (
          <Button asChild size="lg" className="w-full font-cond text-[17px] font-bold uppercase tracking-wide">
            <Link href="/recepcao">
              <Plus className="h-4 w-4" aria-hidden />
              Nova OS
            </Link>
          </Button>
        )}
      </div>

      {/* Áreas numa linha de abas: sempre no mesmo lugar, acima dos módulos. */}
      <nav aria-label="Áreas" className="flex border-y border-border">
        {AREAS.filter((a) => areas.includes(a.id)).map((a) => {
          const Icone = AREA_ICONS[a.id];
          const ativa = a.id === area;
          return (
            <Link
              key={a.id}
              href={a.home}
              aria-current={ativa ? "page" : undefined}
              className={cn(
                "-mb-px flex min-w-0 flex-1 flex-col items-center gap-1 border-b-2 py-2.5 font-cond text-[11px] font-semibold uppercase transition-colors",
                ativa
                  ? "border-primary text-foreground"
                  : "border-transparent text-foreground/55 hover:text-foreground"
              )}
            >
              <Icone className="h-[18px] w-[18px]" aria-hidden />
              {a.label}
            </Link>
          );
        })}
      </nav>

      <nav aria-label="Módulos" className="flex-1 space-y-0.5 overflow-y-auto p-3 pb-8 [mask-image:linear-gradient(to_bottom,black_calc(100%-28px),transparent)]">
        {items.map((i) => (
          <Item key={i.id} item={i} pathname={pathname} counts={counts} />
        ))}
      </nav>

      <div className="flex items-center gap-1 border-t border-border p-3">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              aria-label="Menu do usuário"
              className="flex min-w-0 flex-1 items-center gap-2.5 rounded-md p-1 text-left hover:bg-muted/60"
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-primary text-xs font-bold text-primary-foreground">
                {getInitials(session?.user?.name)}
              </span>
              <span className="min-w-0 leading-tight">
                <span className="block truncate text-[13px] font-medium text-foreground">{session?.user?.name ?? "Usuário"}</span>
                <span className="block truncate text-[11px] text-muted-foreground">{roleLabel}</span>
              </span>
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="start" className="w-56">
            <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">
              DS Car{roleLabel ? ` · ${roleLabel}` : ""}
            </DropdownMenuLabel>
            <DropdownMenuSeparator />
            <div className="flex items-center justify-between px-2 py-1.5">
              <span className="text-[13px] text-muted-foreground">Tema</span>
              <ThemeToggle />
            </div>
            <DropdownMenuSeparator />
            <DropdownMenuItem onClick={() => void sair()}>
              <LogOut className="mr-2 h-4 w-4" />
              Sair
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <SearchTrigger soIcone className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm text-muted-foreground transition-colors hover:bg-muted hover:text-foreground" />
        <OfflineStatusBar />
        <NotificationBell />
      </div>
    </aside>
  );
}
