import { PANEL_KEYS, type PanelKey } from "./panels";
import type { Regions } from "./regions";

/** Limite de caixas no shader (uniforms de tamanho fixo); os modelos têm até 48. */
export const MAX_HIGHLIGHT_BOXES = 64;

// Aviso de corte só uma vez por sessão: o chamador pode rodar isto a cada render.
let warnedCut = false;

export type HighlightUniforms = {
  centers: Float32Array;
  sizes: Float32Array;
  rotY: Float32Array;
  /** rgb + aceso (1) ou apagado (0) por caixa. */
  colors: Float32Array;
  count: number;
};

function hexToRgb(hex: string): [number, number, number] {
  const n = parseInt(hex.replace("#", ""), 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
}

/**
 * Todas as caixas do modelo, na ordem de panelAt, com a cor das peças acesas (a primeira de `highlights` vence
 * numa peça repetida). Vão todas porque o shader repete a regra do toque: num ponto, vale a caixa de menor
 * volume — assim acende exatamente o que um toque ali marcaria, sem vazar para a peça vizinha.
 */
export function buildHighlightUniforms(
  highlights: { panel: PanelKey; color: string }[],
  regions: Regions,
): HighlightUniforms {
  const u: HighlightUniforms = {
    centers: new Float32Array(MAX_HIGHLIGHT_BOXES * 3),
    sizes: new Float32Array(MAX_HIGHLIGHT_BOXES * 3),
    rotY: new Float32Array(MAX_HIGHLIGHT_BOXES),
    colors: new Float32Array(MAX_HIGHLIGHT_BOXES * 4),
    count: 0,
  };
  const lit = new Map<PanelKey, [number, number, number]>();
  for (const h of highlights) if (!lit.has(h.panel) && regions.panels[h.panel]?.length) lit.set(h.panel, hexToRgb(h.color));
  if (lit.size === 0) return u; // nada aceso: o shader nem percorre as caixas
  const boxes = PANEL_KEYS.flatMap((panel) => (regions.panels[panel] ?? []).map((box) => ({ box, rgb: lit.get(panel) })));
  if (boxes.length > MAX_HIGHLIGHT_BOXES && !warnedCut) {
    warnedCut = true;
    console.warn(`car-3d: ${boxes.length} caixas, cortando em ${MAX_HIGHLIGHT_BOXES}`);
  }
  for (const { box, rgb } of boxes.slice(0, MAX_HIGHLIGHT_BOXES)) {
    const i = u.count++;
    u.centers.set(box.center, i * 3);
    u.sizes.set(box.size, i * 3);
    u.rotY[i] = box.rotationY ?? 0;
    if (rgb) u.colors.set([...rgb, 1], i * 4);
  }
  return u;
}
