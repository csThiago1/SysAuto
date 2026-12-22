import React from "react";
import { Sidebar } from "@/components/dock/Sidebar";
import { MobileTabBar } from "@/components/dock/MobileTabBar";
import { CommandPalette } from "@/components/CommandPalette";
import { RealtimeProvider } from "@/components/RealtimeProvider";

export default function AppLayout({
  children,
}: {
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-[100] focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground focus:shadow-lg"
      >
        Ir para o conteúdo principal
      </a>
      <Sidebar />
      <main
        id="main-content"
        // Sem header, o recorte da status bar (PWA iOS, viewport-fit=cover)
        // passa a ser responsabilidade do proprio conteudo.
        // O main é o único dono do gutter: página não soma padding próprio.
        className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden bg-background px-2 pb-[calc(4.5rem+env(safe-area-inset-bottom))] pt-[max(1.25rem,env(safe-area-inset-top))] md:px-8 md:pb-8 md:pt-8"
      >
        {children}
      </main>
      <MobileTabBar />
      <CommandPalette />
      <RealtimeProvider />
    </div>
  );
}
