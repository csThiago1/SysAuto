"use client";

import React, { useMemo } from "react";
import { useDroppable } from "@dnd-kit/core";
import { SortableContext, verticalListSortingStrategy } from "@dnd-kit/sortable";
import type { ServiceOrder, ServiceOrderStatus } from "@paddock/types";
import { SERVICE_ORDER_STATUS_CONFIG } from "@paddock/utils";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { KanbanCard } from "./KanbanCard";

interface KanbanColumnProps {
  status: ServiceOrderStatus;
  orders: ServiceOrder[];
}

export const KanbanColumn = React.memo(function KanbanColumn({
  status,
  orders,
}: KanbanColumnProps): React.ReactElement {
  const { setNodeRef, isOver } = useDroppable({ id: status });
  const cfg = SERVICE_ORDER_STATUS_CONFIG[status];

  // Stable array reference — SortableContext only re-processes when IDs actually change
  const ids = useMemo(() => orders.map((o) => o.id), [orders]);
  const vazia = orders.length === 0;

  return (
    <div className={cn("flex shrink-0 flex-col", vazia ? "w-[168px]" : "w-[264px]")}>
      <div className={cn("flex items-baseline justify-between gap-2 px-1 pb-2", vazia && "opacity-50")}>
        <span className="label-mono truncate text-foreground/80">{cfg.label}</span>
        <span className="shrink-0 font-mono text-xs text-muted-foreground">{orders.length}</span>
      </div>

      {/* Coluna vazia não desenha caixa: fica só o título, e a área de soltar
          aparece quando um card passa por cima. */}
      <div
        ref={setNodeRef}
        className={cn(
          "max-h-[calc(100vh-220px)] min-h-[100px] space-y-2 overflow-y-auto rounded-md border border-dashed border-transparent p-2 transition-colors",
          !vazia && "bg-muted/25",
          isOver && "border-primary/50 bg-primary/5"
        )}
      >
        <SortableContext items={ids} strategy={verticalListSortingStrategy}>
          {orders.map((order) => (
            <KanbanCard key={order.id} order={order} />
          ))}
        </SortableContext>
      </div>
    </div>
  );
});

/** Skeleton shown while data is loading */
export function KanbanColumnSkeleton(): React.ReactElement {
  return (
    <div className="flex w-[264px] min-w-[264px] flex-col">
      <Skeleton className="h-10 rounded-b-none" />
      <div className="rounded-b-md border border-t-0 border-border bg-muted/30 p-2 space-y-2 min-h-[200px]">
        {Array.from({ length: 3 }).map((_, i) => (
          <Skeleton key={i} className="h-24 rounded-md" />
        ))}
      </div>
    </div>
  );
}
