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
import { insurerLogo } from "@/lib/insurer-logo";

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
      className={cn("flex shrink-0 items-center gap-1 font-mono text-[15px] font-semibold", getDaysInShopColor(days))}
    >
      <Clock className="h-4 w-4" aria-hidden />
      {days}d
    </span>
  );
}

/** Logo da montadora em ladrilho branco (logos escuros somem no tema escuro); sem logo, monograma. */
function MakeTile({ order }: { order: ServiceOrder }): React.ReactElement {
  return order.make_logo ? (
    <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-sm bg-white p-1.5">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={order.make_logo} alt="" className="h-full w-full object-contain" />
    </span>
  ) : (
    <span
      aria-hidden
      className="flex h-11 w-11 shrink-0 items-center justify-center rounded-sm bg-muted font-cond text-[17px] font-bold uppercase text-foreground/70"
    >
      {order.make?.slice(0, 2) || "?"}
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
  const logoSeguradora = insurerLogo(insurer);

  // A coluna já diz o status: o card não repete o nome, só carrega a faixa
  // da cor. Quem manda no card é a placa, que é como o pátio chama o carro.
  return (
    <div
      className={cn(
        "rounded-md border border-border bg-card p-3",
        statusCfg?.border ?? "",
        className
      )}
    >
      <div className="flex items-center gap-3">
        <MakeTile order={order} />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2">
            <span data-plate className="min-w-0 flex-1 truncate text-[22px] leading-none text-foreground">
              {order.plate}
            </span>
            <DaysInShopBadge days={order.days_in_shop} />
          </div>
          <p className="mt-1.5 truncate text-sm leading-tight text-foreground/85">
            {[order.make, order.model, order.year ? String(order.year) : ""].filter(Boolean).join(" · ")}
          </p>
        </div>
        {dragHandle}
      </div>

      {order.vehicle_needs_review && (
        <span className="mt-2.5 inline-block whitespace-nowrap rounded-sm border border-warning-500/30 bg-warning-500/10 px-1.5 py-1 text-xs font-semibold leading-none text-warning-400">
          Veículo a confirmar
        </span>
      )}

      <p className="mt-2.5 truncate text-sm text-muted-foreground">{order.customer_name}</p>

      <div className="mt-2.5 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 border-t border-border/70 pt-2.5 text-[13px]">
        <span className="flex min-w-0 items-center gap-2 text-muted-foreground">
          <span className="shrink-0 font-mono font-semibold text-foreground/80">#{order.number}</span>
          {insurer &&
            (logoSeguradora ? (
              // Ladrilho branco e largura livre: logo de seguradora é palavra, não cabe num quadrado.
              <span
                title={insurer.display_name ?? insurer.name}
                className="flex h-7 min-w-0 items-center rounded-sm bg-white px-1.5"
              >
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={logoSeguradora}
                  alt={insurer.display_name ?? insurer.name}
                  className="h-[18px] w-auto max-w-[92px] object-contain"
                />
              </span>
            ) : (
              <span className="truncate">{insurer.display_name ?? insurer.name}</span>
            ))}
        </span>
        {isOverdue && (
          <span className="flex items-center gap-1 font-semibold text-error-400">
            <AlertTriangle className="h-4 w-4" aria-hidden />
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
      className="-mr-1.5 shrink-0 cursor-grab self-stretch rounded px-1 text-muted-foreground/50 hover:bg-muted/60 hover:text-muted-foreground active:cursor-grabbing max-md:px-2"
    >
      <GripVertical className="h-4 w-4" />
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
