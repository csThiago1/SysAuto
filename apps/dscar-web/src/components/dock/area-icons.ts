import { ChartColumn, Handshake, Wallet, Wrench, type LucideIcon } from "lucide-react";
import type { AreaId } from "./areas";

export const AREA_ICONS: Record<AreaId, LucideIcon> = {
  oficina: Wrench,
  comercial: Handshake,
  financeiro: Wallet,
  gestao: ChartColumn,
};
