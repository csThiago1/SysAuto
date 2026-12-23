"use client"

import React from "react"
import { useSession } from "next-auth/react"
import { ROLE_HIERARCHY, type PaddockRole } from "@paddock/types"
import type { ConsultantDashboardStats, ManagerDashboardStats } from "@paddock/types"
import { useDashboardStats } from "@/hooks"
import { Skeleton } from "@/components/ui"
import { ErrorBoundary } from "@/components/ErrorBoundary"
import { SearchTrigger } from "@/components/dock/DockActions"
import { NotificationBell } from "@/components/header/NotificationBell"
import { PatioAgora } from "./_components/PatioAgora"
import { TorreDeTempos } from "./_components/TorreDeTempos"
import { ConsultantDashboard } from "./_components/ConsultantDashboard"
import { ManagerDashboard } from "./_components/ManagerDashboard"

export default function DashboardPage(): React.ReactElement {
  const { data: session, status } = useSession()
  const role = (session?.role ?? "STOREKEEPER") as PaddockRole
  const level = ROLE_HIERARCHY[role] ?? 0

  // Map PaddockRole → API role param
  const roleParam =
    role === "CONSULTANT" ? "CONSULTANT" : level >= ROLE_HIERARCHY.MANAGER ? "MANAGER" : undefined

  const { data: stats, isLoading } = useDashboardStats(roleParam, status === "authenticated" && !!roleParam)
  const papel = stats && "role" in stats ? stats.role : undefined

  return (
    <ErrorBoundary>
      <div className="flex flex-col gap-7 md:gap-8">
        <h1 className="sr-only">Dashboard</h1>
        {/* Celular: sem barra lateral, o topo leva a marca, a busca e o sino. */}
        <div className="flex items-center justify-between md:hidden">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/logo-ticket-preta.svg" alt="DS Car Centro Automotivo" className="h-11 w-auto dark:hidden" />
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src="/logo-ticket-branca.svg" alt="" aria-hidden className="hidden h-11 w-auto dark:block" />
          <div className="flex items-center gap-1">
            <SearchTrigger soIcone className="flex h-11 w-11 items-center justify-center rounded-sm text-foreground active:bg-muted" />
            <NotificationBell />
          </div>
        </div>

        <PatioAgora porStatus={papel === "manager" ? (stats as ManagerDashboardStats).by_status : undefined} />
        <TorreDeTempos />

        {/* 2 — O mês (gerente) ou a minha carteira (consultor) */}
        {roleParam && isLoading && <Skeleton className="h-40 w-full" />}
        {papel === "manager" && <ManagerDashboard data={stats as ManagerDashboardStats} />}
        {papel === "consultant" && <ConsultantDashboard data={stats as ConsultantDashboardStats} />}
      </div>
    </ErrorBoundary>
  )
}
