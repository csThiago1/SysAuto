"use client"

import { Button } from "@/components/ui/button"
import React, { useState } from "react"
import Link from "next/link"
import { useRouter } from "next/navigation"
import { ExternalLink, Car, DollarSign, CheckCircle, ArrowUp, ArrowDown, ArrowUpDown } from "lucide-react"
import { formatDate, formatCurrency } from "@paddock/utils"

import type { ServiceOrder } from "@paddock/types"
import { SERVICE_ORDER_STATUS_CONFIG } from "@paddock/utils"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
  StatusBadge,
  ClosureDots,
} from "@/components/ui"
import { ScrollFade } from "@/components/ui/scroll-fade"
import dynamic from "next/dynamic"
import { cn } from "@/lib/utils"

const BillingModal = dynamic(
  () => import("../[numero]/_components/BillingModal").then((m) => ({ default: m.BillingModal })),
  { ssr: false },
)

interface ServiceOrderTableProps {
  orders: ServiceOrder[]
  ordering?: string
  onOrderingChange?: (ordering: string) => void
}

function SortIcon({ field, ordering }: { field: string; ordering?: string }) {
  if (ordering === field) return <ArrowUp className="h-3 w-3 ml-1 inline-block" />
  if (ordering === `-${field}`) return <ArrowDown className="h-3 w-3 ml-1 inline-block" />
  return <ArrowUpDown className="h-3 w-3 ml-1 inline-block opacity-0 group-hover/th:opacity-50" />
}

function isOrderLate(order: ServiceOrder): boolean {
  return !!order.estimated_delivery_date && new Date(order.estimated_delivery_date) < new Date() && order.status !== "delivered"
}

export function ServiceOrderTable({ orders, ordering, onOrderingChange }: ServiceOrderTableProps) {
  const router = useRouter()
  const [billingOrder, setBillingOrder] = useState<ServiceOrder | null>(null)

  const toggleSort = (field: string) => {
    if (!onOrderingChange) return
    if (ordering === field) onOrderingChange(`-${field}`)
    else if (ordering === `-${field}`) onOrderingChange("")
    else onOrderingChange(field)
  }

  const sortableClass = onOrderingChange ? "cursor-pointer select-none group/th hover:text-foreground transition-colors" : ""

  const BILLABLE_STATUSES = new Set([
    "authorized", "repair", "mechanic", "bodywork", "painting",
    "assembly", "polishing", "washing", "final_survey", "ready",
  ])

  return (
    <>
    {/* Mobile card view */}
    <div className="md:hidden space-y-2">
      {orders.map((order) => {
        const isLate = isOrderLate(order)
        const isBillable = !order.invoice_issued && BILLABLE_STATUSES.has(order.status)
        const statusCfg = SERVICE_ORDER_STATUS_CONFIG[order.status]
        const vehicle = [order.make, order.model, order.year ? `(${order.year})` : ""].filter(Boolean).join(" ")

        return (
          <div
            key={order.id}
            role="button"
            tabIndex={0}
            aria-label={`OS ${order.number}${order.plate ? `, placa ${order.plate}` : ""}, ${order.customer_name || "sem nome"}, ${statusCfg.label}`}
            onClick={() => router.push(`/os/${order.number}`)}
            onKeyDown={(e) => { if (e.key === "Enter" && e.target === e.currentTarget) router.push(`/os/${order.number}`) }}
            className="animate-card-in relative rounded-md bg-card px-3 py-2.5 cursor-pointer opacity-0 hover:bg-primary/5 transition-[transform,background-color] duration-150 ease-out active:scale-[0.98]"
          >
            <span aria-hidden className={cn("absolute left-0 top-2 bottom-2 w-[3px] rounded-r-[3px]", statusCfg.dot)} />

            {/* Identidade: numero + placa sao como o patio chama a OS — Rajdhani,
                nao mono generica. O nome do cliente vem depois. */}
            <div className="flex items-center justify-between gap-2">
              <span className="flex min-w-0 items-baseline gap-2">
                <span className="font-plate text-[15px] font-semibold leading-none tracking-[0.04em] text-primary">
                  #{order.number}
                </span>
                {order.plate && (
                  <span className="truncate font-plate text-[13px] font-bold leading-none tracking-[0.08em] text-foreground/80">
                    {order.plate}
                  </span>
                )}
              </span>
              <span className="flex shrink-0 items-center gap-1.5">
                <span className={cn("text-[11px] font-semibold", statusCfg.text)}>{statusCfg.label}</span>
                <ClosureDots closureStatus={order.closure_status} />
              </span>
            </div>

            <p className="mt-1.5 truncate text-[13.5px] font-medium text-foreground">
              {order.customer_name || "Sem nome"}
            </p>
            {vehicle && (
              <p className="truncate font-mono text-[11px] text-muted-foreground">{vehicle}</p>
            )}

            {/* Rodape: 3 colunas fixas, um dado por celula. Antes as duas datas
                empilhavam na 3a coluna e a vazia sobrava como traco solto. */}
            <div className="mt-2 grid grid-cols-[minmax(0,1fr)_92px_72px] items-baseline gap-2.5 border-t border-border/60 pt-2 font-mono text-[11.5px] tabular-nums text-muted-foreground">
              <span className="truncate">
                {order.customer_type === "insurer"
                  ? (order.insurer_detail?.display_name ?? "Seguradora")
                  : "Particular"}
              </span>
              <span className="text-right text-[12.5px] font-semibold text-foreground">
                {formatCurrency(order.total)}
              </span>
              <span
                className={cn("text-right", isLate && "font-medium text-error-400")}
                title={order.estimated_delivery_date ? "Previsão de entrega" : undefined}
              >
                {order.estimated_delivery_date ? (
                  <>
                    <span className="text-muted-foreground/60">prev </span>
                    {formatDate(order.estimated_delivery_date)}
                  </>
                ) : (
                  <span className="text-muted-foreground/50">sem prazo</span>
                )}
              </span>
            </div>

            {(isBillable || order.invoice_issued) && (
              <div className="mt-1.5 flex items-center border-t border-border/60 pt-1 text-xs">
                {isBillable ? (
                  <Button
                    variant="ghost"
                    size="sm"
                    className="-ml-2 text-success-400 hover:bg-success-500/10 hover:text-success-400"
                    type="button"
                    onClick={(e) => { e.stopPropagation(); setBillingOrder(order) }}
                  >
                    <DollarSign className="h-3.5 w-3.5" />
                    Faturar OS
                  </Button>
                ) : (
                  <span className="inline-flex items-center gap-1.5 py-1 text-success-400" title="OS faturada">
                    <CheckCircle className="h-3.5 w-3.5" />
                    Faturada
                  </span>
                )}
              </div>
            )}
          </div>
        )
      })}
    </div>

    {/* Table */}
    <div className="hidden md:block rounded-md border bg-muted/50">
      <ScrollFade>
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/30 hover:bg-muted/30 border-b border-border">
            <TableHead className={cn("w-[80px] label-mono text-muted-foreground", sortableClass)} onClick={() => toggleSort("number")}>
              OS<SortIcon field="number" ordering={ordering} />
            </TableHead>
            <TableHead className={cn("w-[150px] label-mono text-muted-foreground", sortableClass)} onClick={() => toggleSort("status")}>
              STATUS<SortIcon field="status" ordering={ordering} />
            </TableHead>
            <TableHead className={cn("min-w-[160px] label-mono text-muted-foreground", sortableClass)} onClick={() => toggleSort("customer_name")}>
              CLIENTE<SortIcon field="customer_name" ordering={ordering} />
            </TableHead>
            <TableHead className="w-[140px] label-mono text-muted-foreground">SEGURADORA</TableHead>
            <TableHead className={cn("w-[100px] label-mono text-muted-foreground", sortableClass)} onClick={() => toggleSort("plate")}>
              PLACA<SortIcon field="plate" ordering={ordering} />
            </TableHead>
            <TableHead className="min-w-[150px] label-mono text-muted-foreground">VEÍCULO</TableHead>
            <TableHead className={cn("w-[130px] label-mono text-muted-foreground", sortableClass)} onClick={() => toggleSort("entry_date")}>
              DATAS<SortIcon field="entry_date" ordering={ordering} />
            </TableHead>
            <TableHead className="w-[50px] label-mono text-muted-foreground"><span className="sr-only">Faturamento</span></TableHead>
            <TableHead className="w-[50px]"></TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {orders.map((order) => {
            const isLate = isOrderLate(order)

            return (
              <TableRow
                key={order.id}
                className="group hover:bg-primary/5 cursor-pointer transition-colors"
                onClick={() => router.push(`/os/${order.number}`)}
              >
                {/* OS Number */}
                <TableCell className="font-medium text-foreground">
                  <span className="text-primary font-bold">#{order.number}</span>
                </TableCell>

                {/* Status — logo depois do número: não some quando a tabela rola */}
                <TableCell>
                  <div className="flex items-center gap-2">
                    <StatusBadge status={order.status} />
                    <ClosureDots closureStatus={order.closure_status} />
                  </div>
                </TableCell>

                {/* Cliente */}
                <TableCell>
                  <span className="text-sm font-medium text-foreground truncate block max-w-[200px]">
                    {order.customer_name || "Sem nome"}
                  </span>
                </TableCell>

                {/* Seguradora */}
                <TableCell>
                  <div className="flex items-center gap-2">
                    <div className="h-6 w-6 rounded-full flex items-center justify-center shrink-0 overflow-hidden bg-muted/50 border border-border">
                      {order.customer_type === "insurer" && order.insurer_detail?.logo ? (
                        <img src={order.insurer_detail.logo} alt={order.insurer_detail?.display_name ?? ""} className="h-full w-full object-contain p-0.5" />
                      ) : order.customer_type === "insurer" && order.insurer_detail?.abbreviation ? (
                        <span
                          className="h-full w-full flex items-center justify-center text-foreground text-2xs font-bold"
                          style={{ backgroundColor: order.insurer_detail?.brand_color ?? "#6366f1" }}
                        >
                          {order.insurer_detail.abbreviation.slice(0, 2)}
                        </span>
                      ) : (
                        <img src="/dscar-logo.png" alt="DS Car" className="h-4 w-4 object-contain" />
                      )}
                    </div>
                    <span className="text-xs text-foreground/60 truncate max-w-[100px]">
                      {order.customer_type === "insurer"
                        ? (order.insurer_detail?.display_name ?? "Seguradora")
                        : "Particular"}
                    </span>
                  </div>
                </TableCell>

                {/* Placa */}
                <TableCell>
                  <span className="text-xs font-mono text-foreground/70 bg-muted/50 px-1.5 py-0.5 rounded border border-border uppercase">
                    {order.plate || "—"}
                  </span>
                </TableCell>

                {/* Veículo */}
                <TableCell>
                  <span className="text-sm text-foreground/80 flex items-center gap-1.5">
                    {order.make_logo ? (
                      <img src={order.make_logo} alt={order.make} className="h-4 w-4 object-contain shrink-0" />
                    ) : (
                      <Car className="h-3.5 w-3.5 text-muted-foreground shrink-0" />
                    )}
                    <span className="truncate">
                      {order.make} {order.model} {order.year ? `(${order.year})` : ""}
                    </span>
                  </span>
                </TableCell>

                {/* Datas */}
                <TableCell>
                  <div className="flex flex-col gap-0.5 text-xs">
                    <div className="flex items-center justify-between gap-2 text-foreground/60">
                      <span className="text-muted-foreground">Entr:</span>
                      <span>{formatDate(order.entry_date)}</span>
                    </div>
                    <div className={cn(
                      "flex items-center justify-between gap-2 font-medium",
                      isLate ? "text-error-600" : "text-foreground/70"
                    )}>
                      <span className={cn(isLate ? "text-error-400" : "text-muted-foreground")}>Prev:</span>
                      <span>{formatDate(order.estimated_delivery_date)}</span>
                    </div>
                  </div>
                </TableCell>

                {/* Faturamento */}
                <TableCell>
                  {!order.invoice_issued && BILLABLE_STATUSES.has(order.status) ? (
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      className="text-success-400 hover:bg-success-500/10 hover:text-success-400"
                      onClick={(e) => { e.stopPropagation(); setBillingOrder(order) }}
                      aria-label="Faturar OS"
                    >
                      <DollarSign className="h-4 w-4" />
                    </Button>
                  ) : order.invoice_issued ? (
                    <span className="inline-flex w-full justify-center" title="OS faturada">
                      <CheckCircle className="h-4 w-4 text-success-400" />
                    </span>
                  ) : null}
                </TableCell>

                {/* Ação */}
                <TableCell className="text-right">
                  <Button asChild variant="ghost" size="icon-sm">
                    <Link href={`/os/${order.number}`} aria-label="Abrir OS">
                      <ExternalLink className="h-4 w-4" />
                    </Link>
                  </Button>
                </TableCell>
              </TableRow>
            )
          })}
        </TableBody>
      </Table>
      </ScrollFade>
    </div>

      {billingOrder && (
        <BillingModal
          open={!!billingOrder}
          onOpenChange={(open) => { if (!open) setBillingOrder(null) }}
          order={billingOrder}
        />
      )}
    </>
  )
}
