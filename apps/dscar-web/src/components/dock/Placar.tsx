"use client";

import { useServiceOrders } from "@/hooks/useServiceOrders";
import { useOverdueOrders } from "@/hooks/useOverdueOrders";

/** Pátio, atrasadas e entregas de hoje: os números do topo do dashboard e a contagem do menu. */
export function usePlacar(enabled: boolean = true): { patio?: number; atrasadas?: number; hoje?: number } {
  const { data: abertas } = useServiceOrders({ is_active: "true", exclude_closed: "true" }, 1, 1, enabled);
  const { data: prazos } = useOverdueOrders();
  return {
    patio: abertas?.count,
    atrasadas: prazos?.filter((o) => o.urgency === "overdue").length,
    hoje: prazos?.filter((o) => o.urgency === "due_today").length,
  };
}
