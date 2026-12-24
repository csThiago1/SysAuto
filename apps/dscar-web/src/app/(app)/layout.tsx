import React from "react";
import { Sidebar } from "@/components/dock/Sidebar";
import { MobileTabBar } from "@/components/dock/MobileTabBar";
import { CommandPalette } from "@/components/CommandPalette";
import { RealtimeProvider } from "@/components/RealtimeProvider";
import { KeyboardInset } from "@/components/KeyboardInset";
import { ScrollToTop } from "@/components/ScrollToTop";

export default function AppLayout({
  children,
}: {
  children: React.ReactNode;
}): React.ReactElement {
  return (
    // dvh, não vh: no Safari do iPhone 100vh passa por baixo da barra do navegador.
    // O recorte do relógio/Dynamic Island fica fora da área que rola, senão o texto passa por trás dele.
    <div data-casca className="flex h-dvh overflow-hidden bg-background pt-[env(safe-area-inset-top)]">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-4 focus:left-4 focus:z-[100] focus:rounded-md focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground focus:shadow-lg"
      >
        Ir para o conteúdo principal
      </a>
      <Sidebar />
      <main
        id="main-content"
        // O main é o único dono do gutter: página não soma padding próprio.
        // O after é a folga do botão "+"; em padding ele subiria as barras sticky do rodapé.
        className="min-w-0 flex-1 overflow-y-auto overflow-x-hidden bg-background px-2 pb-[calc(4.5rem+env(safe-area-inset-bottom))] pt-3 after:block after:h-14 after:content-[''] md:px-8 md:pb-8 md:pt-8 md:after:hidden"
      >
        {children}
      </main>
      <MobileTabBar />
      <CommandPalette />
      <RealtimeProvider />
      <KeyboardInset />
      <ScrollToTop />
    </div>
  );
}
