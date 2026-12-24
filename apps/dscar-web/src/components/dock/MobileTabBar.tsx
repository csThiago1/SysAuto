"use client";

import { useMemo, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { useSession } from "next-auth/react";
import { LayoutGrid, Plus } from "lucide-react";
import type { Route } from "next";
import { ROLE_HIERARCHY, type PaddockRole, type ExtraPermission } from "@paddock/types";
import {
  isGroupActive,
  MOBILE_TABS,
  FAB_HIDDEN_SUBPATHS,
  type NavItem,
} from "./nav-config";
import { useOverdueOrders } from "@/hooks/useOverdueOrders";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
import { AccountSheetBlock, SheetTools } from "./DockActions";
import { AREA_ICONS } from "./area-icons";
import { AREAS, areaOfPath, sectionsForArea } from "./areas";
import { useActiveArea } from "./useActiveArea";
import { cn } from "@/lib/utils";

interface TabButtonProps {
  item: NavItem;
  active: boolean;
  badge?: number;
  onClick: () => void;
}

function TabButton({ item, active, badge, onClick }: TabButtonProps) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={item.label}
      aria-current={active ? "page" : undefined}
      className={cn(
        "relative flex h-[60px] flex-1 flex-col items-center justify-center gap-0.5 text-xs transition-colors",
        // Rótulo em branco na ativa: vermelho em texto de 12px não aguenta o sol.
        active ? "font-semibold text-foreground" : "text-muted-foreground"
      )}
    >
      {/* Onde você está: a faixa vermelha inclinada, atrás do ícone. */}
      <span
        className={cn(
          "flex h-7 w-12 items-center justify-center",
          active && "bg-primary text-primary-foreground [clip-path:polygon(5px_0,100%_0,calc(100%-5px)_100%,0_100%)]"
        )}
      >
        <item.icon className="h-5 w-5" />
      </span>
      <span className="max-w-[64px] truncate">{item.label.split(" ")[0]}</span>
      {badge != null && (
        <span
          className={cn(
            "absolute right-1/2 top-1 flex h-4 min-w-[16px] translate-x-6 items-center justify-center rounded-full px-1 font-mono text-2xs font-bold leading-none ring-2 ring-card",
            active ? "bg-foreground text-background" : "bg-primary text-primary-foreground"
          )}
        >
          {badge > 9 ? "9+" : badge}
        </span>
      )}
    </button>
  );
}

export function MobileTabBar(): React.ReactElement {
  const pathname = usePathname();
  const router = useRouter();
  const { data: session } = useSession();
  const [moreOpen, setMoreOpen] = useState(false);

  const { data: overdueData } = useOverdueOrders();
  const overdueCount = (overdueData ?? []).filter(
    (o) => o.urgency === "overdue" || o.urgency === "due_today"
  ).length;

  const role = (session?.role ?? "STOREKEEPER") as PaddockRole;
  const perms = (session?.extraPermissions ?? []) as ExtraPermission[];
  const level = ROLE_HIERARCHY[role] ?? 0;

  // Modo operação: tabs fixas pra todos; navegação completa só no "Mais" (MANAGER+)
  const fixed = MOBILE_TABS;
  const { areas } = useActiveArea();
  // O menu inteiro de uma vez, agrupado por área: nada de trocar de área pra achar um módulo.
  const menu = useMemo(
    () =>
      level >= ROLE_HIERARCHY.MANAGER
        ? AREAS.filter((a) => areas.includes(a.id)).map((a) => ({
            ...a,
            items: sectionsForArea(role, perms, a.id).flatMap((s) => s.items),
          }))
        : [],
    [level, role, perms, areas]
  );

  const fabVisible =
    level >= ROLE_HIERARCHY.CONSULTANT &&
    // fora da oficina ele cobria valores de listas (Contas a Pagar) sem ter relação com a tela
    (areaOfPath(pathname) === "oficina" || pathname === "/dashboard") &&
    !FAB_HIDDEN_SUBPATHS.some((p) => pathname.includes(p));

  function go(item: NavItem) {
    const href = item.href ?? item.children?.[0]?.href;
    if (href) router.push(href as Route);
    setMoreOpen(false);
  }

  return (
    <>
    {fabVisible && (
      <button
        type="button"
        aria-label="Nova OS"
        onClick={() => router.push("/recepcao" as Route)}
        // A faixa inclinada da marca no lugar da bolinha: diz o que faz e tem alvo maior.
        data-barra-app
        className="fixed right-3 z-40 flex h-12 items-center gap-2 bg-primary px-6 font-cond text-[17px] font-bold uppercase tracking-wide text-primary-foreground transition-transform [clip-path:polygon(8px_0,100%_0,calc(100%-8px)_100%,0_100%)] active:scale-95 md:hidden"
        style={{ bottom: "calc(4.5rem + env(safe-area-inset-bottom))" }}
      >
        <Plus className="h-5 w-5" aria-hidden />
        Nova OS
      </button>
    )}
    <nav
      aria-label="Navegação"
      data-barra-app
      className="fixed bottom-0 left-0 right-0 z-40 flex items-stretch border-t border-border bg-card md:hidden"
      style={{ paddingBottom: "env(safe-area-inset-bottom)" }}
    >
      {fixed.map((item) => (
        <TabButton
          key={item.id}
          item={item}
          active={isGroupActive(pathname, item)}
          badge={
            item.dynamicBadge === "overdue" && overdueCount > 0 ? overdueCount : undefined
          }
          onClick={() => go(item)}
        />
      ))}

      {/* Sempre presente: sem o header, esta folha e o unico caminho pra busca,
          notificacao, tema e SAIR no telefone. Antes ela so aparecia pra
          MANAGER+ (quem tinha modulos extras) — um almoxarife ficaria sem sair. */}
      {(
        <Sheet open={moreOpen} onOpenChange={setMoreOpen}>
          <SheetTrigger asChild>
            <button
              type="button"
              aria-label="Conta e mais módulos"
              className="flex h-[60px] flex-1 flex-col items-center justify-center gap-0.5 text-xs text-muted-foreground"
            >
              <span className="flex h-7 w-12 items-center justify-center">
                <LayoutGrid className="h-5 w-5" />
              </span>
              <span>Mais</span>
            </button>
          </SheetTrigger>
          <SheetContent side="bottom" className="max-h-[88dvh] space-y-5 overflow-y-auto rounded-t-lg">
            <SheetTitle className="sr-only">Conta e módulos</SheetTitle>
            <SheetDescription className="sr-only">
              Busca, notificações, tema, sair e lista de módulos
            </SheetDescription>

            <SheetTools />

            {menu.map((a) => {
              const Icone = AREA_ICONS[a.id];
              return (
                <section key={a.id} aria-label={a.label} className="space-y-1.5">
                  <p className="section-divider">
                    <Icone className="h-4 w-4 text-muted-foreground" aria-hidden />
                    {a.label}
                  </p>
                  <div className="grid grid-cols-2 gap-1">
                    {a.items.map((item) => {
                      const active = isGroupActive(pathname, item);
                      return (
                        <button
                          key={item.id}
                          type="button"
                          onClick={() => go(item)}
                          aria-label={item.label}
                          aria-current={active ? "page" : undefined}
                          className={cn(
                            "flex min-h-11 min-w-0 items-center gap-2.5 rounded-sm px-3 py-1.5 text-left text-sm leading-tight",
                            active
                              ? "bg-primary font-medium text-primary-foreground [clip-path:polygon(6px_0,100%_0,calc(100%-6px)_100%,0_100%)]"
                              : "text-foreground/85 active:bg-muted"
                          )}
                        >
                          <item.icon className="h-4 w-4 shrink-0" aria-hidden />
                          <span className="min-w-0">{item.label}</span>
                        </button>
                      );
                    })}
                  </div>
                </section>
              );
            })}

            <div className="border-t border-border pt-4">
              <AccountSheetBlock />
            </div>
          </SheetContent>
        </Sheet>
      )}
    </nav>
    </>
  );
}
