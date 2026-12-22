"use client";

import React from "react";
import { useRouter } from "next/navigation";
import { useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { AlertTriangle, Clock, GripVertical } from "lucide-react";
import type { ServiceOrder, ServiceOrderStatus } from "@paddock/types";
import {
  SERVICE_ORDER_STATUS_CONFIG,
  getDaysInShopColor,
} from "@paddock/utils";
import { cn } from "@/lib/utils";

// ── Helpers ──────────────────────────────────────────────────────────────────

function getDaysOverdue(order: ServiceOrder): number | null {
  if (!order.estimated_delivery_date) return null;
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const due = new Date(order.estimated_delivery_date);
  return Math.floor((today.getTime() - due.getTime()) / 86400000);
}

function DaysInShopBadge({ days }: { days: number | null }): React.ReactElement | null {
  if (days === null || days < 0) return null;
  return (
    <span
      title={`${days} dia${days !== 1 ? "s" : ""} na oficina`}
      className={cn("flex shrink-0 items-center gap-1 font-mono text-xs", getDaysInShopColor(days))}
    >
      <Clock className="h-3 w-3" aria-hidden />
      {days}d
    </span>
  );
}

// ── Shared card body ──────────────────────────────────────────────────────────

interface CardContentProps {
  order: ServiceOrder;
  className?: string;
  /** Alça de arrastar (props do dnd-kit) — omitida no overlay de drag */
  dragHandle?: React.ReactNode;
}

const CardContent = React.memo(function CardContent({
  order,
  className,
  dragHandle,
}: CardContentProps): React.ReactElement {
  const statusCfg = SERVICE_ORDER_STATUS_CONFIG[order.status as ServiceOrderStatus];
  const daysOverdue = getDaysOverdue(order);
  const isOverdue = daysOverdue !== null && daysOverdue > 0;

  const insurer = order.insurer_detail;

  // A coluna já diz o status: o card não repete o nome, só carrega a faixa
  // da cor. Quem manda no card é a placa, que é como o pátio chama o carro.
  return (
    <div
      className={cn(
        "rounded-md border border-border bg-card px-3 py-2.5",
        statusCfg?.border ?? "",
        className
      )}
    >
      <div className="flex items-center gap-1.5">
        {dragHandle}
        <span data-plate className="min-w-0 flex-1 truncate text-[15px] leading-none text-foreground">
          {order.plate}
        </span>
        <DaysInShopBadge days={order.days_in_shop} />
      </div>

      {order.vehicle_needs_review && (
        <span className="mt-2 inline-block whitespace-nowrap rounded-sm border border-warning-500/30 bg-warning-500/10 px-1.5 py-0.5 text-xs font-semibold leading-none text-warning-400">
          Veículo a confirmar
        </span>
      )}

      <p className="mt-2 truncate text-[13px] leading-tight text-foreground/85">
        {[order.make, order.model, order.year ? String(order.year) : ""].filter(Boolean).join(" · ")}
      </p>
      <p className="mt-0.5 truncate text-xs text-muted-foreground">{order.customer_name}</p>

      <div className="mt-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 text-xs">
        <span className="flex min-w-0 items-center gap-1.5 text-muted-foreground">
          <span className="shrink-0 font-mono">#{order.number}</span>
          {insurer && (
            <>
              {insurer.logo ? (
                // eslint-disable-next-line @next/next/no-img-element
                <img src={insurer.logo} alt="" className="h-3.5 w-3.5 shrink-0 object-contain" />
              ) : (
                <span
                  aria-hidden
                  className="flex h-3.5 w-3.5 shrink-0 items-center justify-center rounded-full text-2xs font-bold text-white"
                  style={{ backgroundColor: insurer.brand_color ?? "#6366f1" }}
                >
                  {insurer.abbreviation?.charAt(0)}
                </span>
              )}
              <span className="truncate">{insurer.display_name ?? insurer.name}</span>
            </>
          )}
        </span>
        {isOverdue && (
          <span className="flex items-center gap-1 font-semibold text-error-400">
            <AlertTriangle className="h-3 w-3" aria-hidden />
            <span className="font-mono">{daysOverdue}d</span> atraso
          </span>
        )}
      </div>
    </div>
  );
});

// ── Draggable card ────────────────────────────────────────────────────────────

interface KanbanCardProps {
  order: ServiceOrder;
}

export const KanbanCard = React.memo(function KanbanCard({
  order,
}: KanbanCardProps): React.ReactElement {
  const router = useRouter();
  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({ id: order.id });

  const style: React.CSSProperties = {
    transform: CSS.Transform.toString(transform),
    transition,
  };

  const handleNavigate = () => {
    if (!isDragging) router.push(`/os/${order.number}`);
  };

  // Alça dedicada: dnd-kit reserva Space/Enter para arrastar, o que colidia
  // com Enter-para-abrir quando os listeners ficavam no card inteiro — sem
  // alça própria, teclado/leitor de tela não conseguia arrastar de jeito nenhum.
  const dragHandle = (
    <button
      ref={setActivatorNodeRef}
      type="button"
      {...attributes}
      {...listeners}
      onClick={(e) => e.stopPropagation()}
      aria-label={`Arrastar OS #${order.number} para mudar status`}
      className="-ml-1.5 shrink-0 cursor-grab rounded p-0.5 text-muted-foreground/50 hover:bg-muted/60 hover:text-muted-foreground active:cursor-grabbing max-md:p-2"
    >
      <GripVertical className="h-3.5 w-3.5" />
    </button>
  );

  return (
    <div
      ref={setNodeRef}
      style={style}
      role="button"
      tabIndex={0}
      aria-label={`OS #${order.number} — ${order.plate}`}
      className="select-none"
      onClick={handleNavigate}
      onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handleNavigate(); } }}
    >
      <CardContent
        order={order}
        dragHandle={dragHandle}
        className={cn(
          isDragging
            ? "opacity-40 shadow-lg"
            : "shadow-kanban transition-colors duration-150 hover:bg-muted/40"
        )}
      />
    </div>
  );
});

// ── Overlay ───────────────────────────────────────────────────────────────────

export function KanbanCardOverlay({ order }: { order: ServiceOrder }): React.ReactElement {
  return (
    <CardContent
      order={order}
      className="rotate-1 cursor-grabbing shadow-kanban-drag"
    />
  );
}
