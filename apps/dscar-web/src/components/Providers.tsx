"use client";

import React from "react";
import { SessionProvider } from "next-auth/react";
import { QueryClientProvider } from "@tanstack/react-query";
import { getQueryClient } from "@/lib/query-client";
import { Toaster } from "sonner";
import { ThemeProvider, useTheme } from "./ThemeProvider";
import { useIsDesktop } from "@/hooks/useIsDesktop";

/** Toasts no tema do app; no celular no topo (embaixo ficava atrás da barra de abas). */
function ToasterDaMarca(): React.ReactElement {
  const { theme } = useTheme();
  const desktop = useIsDesktop();
  return (
    <Toaster
      theme={theme}
      position={desktop ? "bottom-right" : "top-center"}
      // No celular o topo fica embaixo da barra de status / Dynamic Island: desce pela área segura
      mobileOffset={{
        top: "calc(env(safe-area-inset-top) + 8px)",
        left: 16,
        right: 16,
      }}
      toastOptions={{
        classNames: {
          toast: "!gap-3 !rounded-md !border !border-border !bg-card !px-4 !py-3.5 !text-[13px] !text-foreground !shadow-dropdown",
          description: "!text-muted-foreground",
          // O ícone carrega o estado; sem faixa lateral nem botão de fechar (some sozinho, arrasta pra dispensar).
          success: "[&_[data-icon]]:!text-success-500",
          error: "[&_[data-icon]]:!text-error-500",
          warning: "[&_[data-icon]]:!text-warning-500",
          info: "[&_[data-icon]]:!text-info-500",
        },
      }}
    />
  );
}

interface ProvidersProps {
  children: React.ReactNode;
}

export function Providers({ children }: ProvidersProps): React.ReactElement {
  const queryClient = getQueryClient();

  return (
    <SessionProvider>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          {children}
          <ToasterDaMarca />
        </ThemeProvider>
      </QueryClientProvider>
    </SessionProvider>
  );
}
