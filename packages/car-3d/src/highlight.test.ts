import { afterEach, describe, expect, it, vi } from "vitest";
import { buildHighlightUniforms, MAX_HIGHLIGHT_BOXES } from "./highlight";
import type { Regions, RegionBox } from "./regions";

const box = (x: number): RegionBox => ({ center: [x, 0, 0], size: [1, 2, 3], rotationY: 0.5 });

afterEach(() => vi.restoreAllMocks());

describe("buildHighlightUniforms", () => {
  const regions: Regions = {
    model: "t",
    paintMaterials: [],
    // ordem de PANEL_KEYS: capo, teto, ..., grade
    panels: { capo: [box(1)], teto: [box(2), box(3)], grade: [box(4)] },
  };

  it("empacota todas as caixas; só as das peças acesas levam cor", () => {
    const u = buildHighlightUniforms(
      [
        { panel: "teto", color: "#00ff00" },
        { panel: "teto", color: "#ff0000" }, // repetida: vale a primeira
        { panel: "farol_e", color: "#0000ff" }, // sem volume no modelo: ignorada
      ],
      regions,
    );
    expect(u.count).toBe(4);
    expect(Array.from(u.centers.slice(0, 12))).toEqual([1, 0, 0, 2, 0, 0, 3, 0, 0, 4, 0, 0]);
    expect(Array.from(u.sizes.slice(0, 3))).toEqual([1, 2, 3]);
    expect(u.rotY[0]).toBeCloseTo(0.5);
    expect(Array.from(u.colors.slice(0, 16))).toEqual([0, 0, 0, 0, 0, 1, 0, 1, 0, 1, 0, 1, 0, 0, 0, 0]);
    expect(u.centers.length).toBe(MAX_HIGHLIGHT_BOXES * 3);
  });

  it("nada aceso (ou só peça que o modelo não tem): nenhuma caixa", () => {
    expect(buildHighlightUniforms([], regions).count).toBe(0);
    expect(buildHighlightUniforms([{ panel: "farol_e", color: "#0000ff" }], regions).count).toBe(0);
  });

  it("corta no limite e avisa uma vez", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const many: Regions = { model: "t", paintMaterials: [], panels: { capo: Array.from({ length: 70 }, (_, i) => box(i)) } };
    const u = buildHighlightUniforms([{ panel: "capo", color: "#ea0e03" }], many);
    expect(u.count).toBe(MAX_HIGHLIGHT_BOXES);
    // chamado a cada render: o aviso não pode repetir
    buildHighlightUniforms([{ panel: "capo", color: "#ea0e03" }], many);
    expect(warn).toHaveBeenCalledTimes(1);
  });
});
