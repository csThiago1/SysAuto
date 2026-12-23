import "@testing-library/jest-dom";

// ponytail: stub mínimo pra Radix no jsdom (sem ResizeObserver nativo)
global.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as never;

// ponytail: jsdom não implementa URL.createObjectURL/revokeObjectURL
if (!URL.createObjectURL) URL.createObjectURL = () => "blob:mock";
if (!URL.revokeObjectURL) URL.revokeObjectURL = () => {};

// jsdom não tem matchMedia; sem isto qualquer tela que use useIsMobile quebra no teste.
if (typeof window !== "undefined" && !window.matchMedia) {
  window.matchMedia = (query: string): MediaQueryList =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    }) as MediaQueryList
}
