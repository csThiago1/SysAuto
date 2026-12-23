import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MobileTabBar } from "./MobileTabBar";

const push = vi.fn();
let mockRole = "OWNER";
let mockPath = "/dashboard";
vi.mock("next/navigation", () => ({
  usePathname: () => mockPath,
  useRouter: () => ({ push }),
}));
vi.mock("next-auth/react", () => ({
  useSession: () => ({ data: { role: mockRole, extraPermissions: [] } }),
}));
vi.mock("@/hooks/useOverdueOrders", () => ({
  useOverdueOrders: () => ({ data: [] }),
}));

/** A folha "Mais" passou a abrigar o sino, que usa react-query. */
function wrap(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("MobileTabBar (modo operação)", () => {
  beforeEach(() => {
    push.mockClear();
    mockRole = "OWNER";
    mockPath = "/dashboard";
  });

  it("mostra as tabs do modo operação + Mais + FAB", () => {
    wrap(<MobileTabBar />);
    expect(screen.getByRole("button", { name: "Início" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "OS" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Agenda" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Apontar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Conta e mais módulos" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Nova OS" })).toBeInTheDocument();
  });

  it("Mais abre sheet com o menu de todas as áreas e navega", () => {
    wrap(<MobileTabBar />);
    fireEvent.click(screen.getByRole("button", { name: "Conta e mais módulos" }));
    // está em /dashboard (Gestão) e mesmo assim enxerga módulo da Oficina
    expect(screen.getByRole("button", { name: "Estoque Físico" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Configurações/ }));
    expect(push).toHaveBeenCalledWith("/configuracoes");
  });

  it("FAB Nova OS navega pro wizard de recepção", () => {
    wrap(<MobileTabBar />);
    fireEvent.click(screen.getByRole("button", { name: "Nova OS" }));
    expect(push).toHaveBeenCalledWith("/recepcao");
  });

  it.each(["/financeiro/contas-pagar", "/cadastros", "/os/123"])(
    "FAB some fora da oficina (%s), onde cobria valores das listas",
    (path) => {
      mockPath = path;
      wrap(<MobileTabBar />);
      expect(screen.queryByRole("button", { name: "Nova OS" })).not.toBeInTheDocument();
    },
  );

  it("FAB aparece nas telas da oficina", () => {
    mockPath = "/os/kanban";
    wrap(<MobileTabBar />);
    expect(screen.getByRole("button", { name: "Nova OS" })).toBeInTheDocument();
  });

  // A folha deixou de ser so "mais modulos": sem o header, ela e o unico
  // caminho pra sair do app. Um almoxarife nao tem modulos extras, mas continua
  // precisando sair — entao a aba fica, so a secao de modulos e que some.
  it("técnico (STOREKEEPER) mantém a folha da conta, sem módulos e sem FAB", () => {
    mockRole = "STOREKEEPER";
    wrap(<MobileTabBar />);
    expect(screen.getByRole("button", { name: "Apontar" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Conta e mais módulos" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Conta e mais módulos" }));
    expect(screen.getByRole("button", { name: /sair/i })).toBeInTheDocument();
    expect(screen.queryByText("Oficina")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nova OS" })).not.toBeInTheDocument();
  });
});
