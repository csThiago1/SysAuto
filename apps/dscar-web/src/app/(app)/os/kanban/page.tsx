"use client";

import React, { useState } from "react";
import dynamic from "next/dynamic";
import Link from "next/link";
import { useSession } from "next-auth/react";
import { podeAbrirOS } from "@/components/dock/nav-config";
import { AlertCircle, CheckCircle, LayoutList, Plus, XCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PageHeader } from "@/components/ui/page-header";
import { useServiceOrders } from "@/hooks/useServiceOrders";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { cn } from "@/lib/utils";

const KanbanBoard = dynamic(
  () => import("@/components/kanban/KanbanBoard").then((m) => ({ default: m.KanbanBoard })),
  {
    ssr: false,
    loading: () => (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        Carregando quadro…
      </div>
    ),
  },
);

export default function KanbanPage(): React.ReactElement {
  const { data: session } = useSession();
  const [showDelivered, setShowDelivered] = useState(false);
  const [showCancelled, setShowCancelled] = useState(false);

  // Sem entregues/canceladas: exclui delivered/cancelled do backend — reduz payload ~70%
  // Com entregues ou canceladas: busca tudo (toggle explícito do usuário)
  const fetchAll = showDelivered || showCancelled;
  const { data, isLoading, isError, error } = useServiceOrders(
    fetchAll
      ? { is_active: "true", page_size: "200", ordering: "-opened_at" }
      : { is_active: "true", exclude_closed: "true", page_size: "150", ordering: "-opened_at" }
  );

  const orders = data?.results ?? [];

  return (
    <ErrorBoundary>
    <div className="flex flex-col h-full gap-4">
      <PageHeader
        title="Kanban"
        description={`${orders.length} ordem${orders.length !== 1 ? "s" : ""} ativa${orders.length !== 1 ? "s" : ""}`}
        actions={
          <>
            <Button
              type="button"
              variant="outline"
              aria-pressed={showDelivered}
              onClick={() => setShowDelivered((v) => !v)}
              className={cn(showDelivered && "border-success-500/40 bg-success-500/10 text-success-400 hover:bg-success-500/15")}
            >
              <CheckCircle className="h-4 w-4" />
              {showDelivered ? "Ocultar Entregues" : "Mostrar Entregues"}
            </Button>
            <Button
              type="button"
              variant="outline"
              aria-pressed={showCancelled}
              onClick={() => setShowCancelled((v) => !v)}
              className={cn(showCancelled && "border-error-500/40 bg-error-500/10 text-error-400 hover:bg-error-500/15")}
            >
              <XCircle className="h-4 w-4" />
              {showCancelled ? "Ocultar Canceladas" : "Mostrar Canceladas"}
            </Button>
            <Button variant="outline" asChild>
              <Link href="/os">
                <LayoutList className="h-4 w-4" />
                Ver Lista
              </Link>
            </Button>
            {podeAbrirOS(session?.role) && (
              <Button asChild>
                <Link href="/recepcao">
                  <Plus className="h-4 w-4" />
                  Nova OS
                </Link>
              </Button>
            )}
          </>
        }
      />

      {/* Error */}
      {isError && (
        <div className="flex items-center gap-2 rounded-md border border-error-500/30 bg-error-500/10 px-4 py-3 text-sm text-error-400">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>
            Erro ao carregar OS:{" "}
            {error instanceof Error ? error.message : "Tente novamente"}
          </span>
        </div>
      )}

      {/* Board — overflow-x-auto real fica dentro do KanbanBoard (mesmo container do DndContext) */}
      <div className="relative flex-1 min-h-0">
        <KanbanBoard orders={orders} isLoading={isLoading} showDelivered={showDelivered} showCancelled={showCancelled} />
        <div
          aria-hidden
          className="pointer-events-none absolute inset-y-0 right-0 w-8 bg-gradient-to-l from-background/90 to-transparent md:hidden"
        />
      </div>
    </div>
    </ErrorBoundary>
  );
}
