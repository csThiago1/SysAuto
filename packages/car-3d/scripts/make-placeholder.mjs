// Gera os 5 carros provisórios (carroceria arredondada, sem marca) e o regions.json de cada um, derivado das mesmas medidas.
// Rodar: npm run make-placeholder -w @paddock/car-3d
// Convenção (regions.ts): frente = +z, y para cima, lado esquerdo = +x. Unidade: metro.
// O ajuste fino das caixas é na tela /dev/car-3d; se ajustar lá, exporte e salve por cima do JSON.
import { mkdirSync, writeFileSync } from "node:fs";
import { Document, NodeIO } from "@gltf-transform/core";

const OUT = new URL("../../../apps/dscar-web/public/car-3d/", import.meta.url);

/**
 * c = vão livre (fundo da lataria), belt = linha da janela (topo da lataria), roof = teto.
 * cabFront/cabRear = cabine (vidros) em z. doorFront/bPillar/rearDoorRear = portas em z.
 * hoodDrop = quanto o capô desce até o nariz. rakeF/rakeR = comprimento em z do para-brisa e do vidro traseiro.
 */
const BODIES = {
  hatch: { L: 3.95, W: 1.72, c: 0.3, belt: 0.95, roof: 1.45, r: 0.31, frontAxle: 1.25, rearAxle: -1.25,
    cabFront: 0.55, cabRear: -1.9, doorFront: 0.55, bPillar: -0.45, rearDoorRear: -1.25,
    hoodDrop: 0.14, rakeF: 0.65, rakeR: 0.3 },
  sedan: { L: 4.5, W: 1.75, c: 0.3, belt: 0.95, roof: 1.46, r: 0.31, frontAxle: 1.31, rearAxle: -1.31,
    cabFront: 0.65, cabRear: -1.1, doorFront: 0.65, bPillar: -0.35, rearDoorRear: -1.2,
    hoodDrop: 0.14, rakeF: 0.7, rakeR: 0.6 },
  suv: { L: 4.35, W: 1.8, c: 0.4, belt: 1.1, roof: 1.68, r: 0.36, frontAxle: 1.31, rearAxle: -1.31,
    cabFront: 0.65, cabRear: -2.05, doorFront: 0.65, bPillar: -0.35, rearDoorRear: -1.25,
    hoodDrop: 0.1, rakeF: 0.6, rakeR: 0.25 },
  pickup: { L: 4.7, W: 1.8, c: 0.4, belt: 1.05, roof: 1.7, r: 0.36, frontAxle: 1.47, rearAxle: -1.47,
    cabFront: 0.95, cabRear: -0.35, doorFront: 0.95, bPillar: -0.3, rearDoorRear: null, bedFloor: 0.65,
    hoodDrop: 0.1, rakeF: 0.5, rakeR: 0.08 },
  van: { L: 5.0, W: 2.0, c: 0.35, belt: 1.1, roof: 2.3, r: 0.35, frontAxle: 1.85, rearAxle: -1.35,
    cabFront: 1.55, cabRear: -2.5, doorFront: 1.45, bPillar: 0.65, rearDoorRear: null, glassFrom: 0.65,
    slideRear: -0.5,
    hoodDrop: 0.15, rakeF: 0.45, rakeR: 0.08 },
};

const MATERIALS = {
  paint: { color: [0.8, 0.8, 0.8, 1], metallic: 0.55, roughness: 0.32 },
  glass: { color: [0.05, 0.07, 0.09, 1], metallic: 0.6, roughness: 0.06 },
  tire: { color: [0.03, 0.03, 0.03, 1], metallic: 0, roughness: 0.85 },
  rim: { color: [0.72, 0.73, 0.75, 1], metallic: 0.9, roughness: 0.3 },
  trim: { color: [0.05, 0.05, 0.055, 1], metallic: 0.1, roughness: 0.6 },
  headlight: { color: [0.92, 0.93, 0.95, 1], metallic: 0.1, roughness: 0.12 },
  taillight: { color: [0.7, 0.04, 0.04, 1], metallic: 0.1, roughness: 0.2 },
};

const END = 0.3; // trecho das pontas em que a carroceria afina e arredonda
const SHELL = 0.06; // espessura da casca lateral das caixas de peça
const RAKE_P = 1.7; // curvatura do para-brisa e do vidro traseiro

const round = (n) => Math.round(n * 1000) / 1000;
const clamp01 = (t) => Math.min(1, Math.max(0, t));
const quarter = (d) => 1 - Math.sqrt(1 - d * d); // canto em quarto de círculo
const rake = (t) => 1 - (1 - clamp01(t)) ** RAKE_P;
const rakeInv = (h) => 1 - (1 - clamp01(h)) ** (1 / RAKE_P);

/** Caixa por limites [x0,x1],[y0,y1],[z0,z1] → { center, size }. */
const box = ([x0, x1], [y0, y1], [z0, z1]) => ({
  center: [round((x0 + x1) / 2), round((y0 + y1) / 2), round((z0 + z1) / 2)],
  size: [round(x1 - x0), round(y1 - y0), round(z1 - z0)],
});
const mirror = (b) => ({ center: [-b.center[0], b.center[1], b.center[2]], size: b.size });
/** Peça com par esquerdo/direito: a caixa vem do lado esquerdo (+x) e o direito é o espelho. */
const pair = (panels, base, boxes) => {
  panels[`${base}_e`] = boxes;
  panels[`${base}_d`] = boxes.map(mirror);
};

/** Medidas derivadas, usadas tanto nas malhas quanto nas caixas das peças. */
function shape(b) {
  const { L, W, c, belt, roof, r } = b;
  const hw = W / 2;
  const van = b.glassFrom !== undefined;
  const pickup = b.bedFloor !== undefined;
  const inset = van ? 0.02 : 0.06; // recuo da cabine em relação à lateral
  const tumble = van ? 0.03 : 0.1; // quanto a cabine fecha até o teto
  const H = roof - belt;
  const R = r + 0.05; // raio da caixa de roda
  const dEnd = (z) => Math.max(clamp01((z - (L / 2 - END)) / END), clamp01((-L / 2 + END - z) / END));
  const wAt = (z) => (pickup && z < b.cabRear ? hw : hw - 0.12 * quarter(dEnd(z)));
  const archAt = (z) =>
    Math.max(...[b.frontAxle, b.rearAxle].map((a) => (Math.abs(z - a) < R ? r + Math.sqrt(R * R - (z - a) ** 2) : 0)));
  const bottomAt = (z) => Math.max(c + 0.07 * dEnd(z) ** 2, archAt(z));
  const topAt = (z) => {
    if (z >= b.cabFront) {
      const u = (z - b.cabFront) / (L / 2 - b.cabFront);
      return belt - b.hoodDrop * u ** 1.5 - 0.05 * quarter(clamp01((z - (L / 2 - END)) / END));
    }
    if (z >= b.cabRear) return belt;
    return belt - 0.02 - 0.05 * quarter(clamp01((-L / 2 + END - z) / END));
  };
  const cabH = (z) => H * Math.min(rake((b.cabFront - z) / b.rakeF), rake((z - b.cabRear) / b.rakeR));
  const wn = hw - 0.12; // meia largura nas pontas
  const noseTop = topAt(L / 2);
  const tailTop = topAt(-L / 2);
  const farol = { x: [wn - 0.36, wn - 0.05], y: [noseTop - 0.16, noseTop - 0.045] };
  const lanterna = pickup
    ? { x: [hw - 0.065, hw - 0.008], y: [belt - 0.36, belt - 0.06] }
    : van
      ? { x: [wn - 0.14, wn - 0.03], y: [c + 0.4, c + 0.75] }
      : { x: [wn - 0.25, wn - 0.03], y: [tailTop - 0.19, tailTop - 0.05] };
  const mirrorZ = [b.cabFront - 0.27, b.cabFront - 0.19];
  const windshield = [belt + 0.05, roof - 0.05]; // faixa de altura do vidro
  const rearGlass = van ? [roof - 0.75, roof - 0.18] : [belt + 0.06, roof - 0.06];
  return { hw, van, pickup, inset, tumble, H, R, dEnd, wAt, bottomAt, topAt, cabH, wn, noseTop, tailTop, farol, lanterna, mirrorZ, windshield, rearGlass };
}

/** Normais suaves: média das faces (ponderada pela área) em cada vértice. */
function finish(pos, idx) {
  const nor = new Array(pos.length).fill(0);
  for (let t = 0; t < idx.length; t += 3) {
    const [a, b, c] = [idx[t] * 3, idx[t + 1] * 3, idx[t + 2] * 3];
    const u = [pos[b] - pos[a], pos[b + 1] - pos[a + 1], pos[b + 2] - pos[a + 2]];
    const v = [pos[c] - pos[a], pos[c + 1] - pos[a + 1], pos[c + 2] - pos[a + 2]];
    const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
    for (const i of [a, b, c]) for (let k = 0; k < 3; k++) nor[i + k] += n[k];
  }
  for (let i = 0; i < nor.length; i += 3) {
    const len = Math.hypot(nor[i], nor[i + 1], nor[i + 2]) || 1;
    for (let k = 0; k < 3; k++) nor[i + k] /= len;
  }
  return { pos, nor, idx };
}

/** Junta malhas num só primitivo. */
function merge(geoms) {
  const out = { pos: [], nor: [], idx: [] };
  for (const g of geoms) {
    const base = out.pos.length / 3;
    out.pos.push(...g.pos);
    out.nor.push(...g.nor);
    out.idx.push(...g.idx.map((i) => i + base));
  }
  return out;
}

/**
 * Seção em z: retângulo [cx-w, cx+w] × [y0, y1] de cantos arredondados (rt em cima, rb embaixo), que pode
 * fechar para wTop no alto. Pontos em sentido anti-horário visto de +z, sempre na mesma quantidade.
 */
function section(z, w, y0, y1, { cx = 0, wTop = w, rt = 0.06, rb = 0.03, seg = 5 } = {}) {
  const h = y1 - y0;
  const t = Math.max(0.001, Math.min(rt, h * 0.45, wTop * 0.9));
  const bt = Math.max(0.001, Math.min(rb, h * 0.45, w * 0.9));
  const corners = [
    [w - bt, y0 + bt, bt, -90],
    [wTop - t, y1 - t, t, 0],
    [-(wTop - t), y1 - t, t, 90],
    [-(w - bt), y0 + bt, bt, 180],
  ];
  return corners.flatMap(([x, y, rad, from]) =>
    Array.from({ length: seg + 1 }, (_, i) => {
      const a = ((from + (90 * i) / seg) * Math.PI) / 180;
      return [cx + x + rad * Math.cos(a), y + rad * Math.sin(a), z];
    }),
  );
}

/** Liga seções consecutivas (z crescente) e tampa as duas pontas com face plana. */
function loft(rings) {
  const n = rings[0].length;
  const pos = rings.flat(2);
  const idx = [];
  for (let i = 0; i < rings.length - 1; i++) {
    for (let j = 0; j < n; j++) {
      const [a, b] = [i * n + j, i * n + ((j + 1) % n)];
      idx.push(a, b, b + n, a, b + n, a + n);
    }
  }
  for (const [ring, front] of [[rings[0], false], [rings.at(-1), true]]) {
    const base = pos.length / 3;
    pos.push(...[0, 1, 2].map((k) => ring.reduce((s, p) => s + p[k], 0) / n), ...ring.flat());
    for (let j = 0; j < n; j++) {
      const [a, b] = [base + 1 + j, base + 1 + ((j + 1) % n)];
      idx.push(base, ...(front ? [a, b] : [b, a]));
    }
  }
  return finish(pos, idx);
}

/** Caixa de cantos levemente arredondados. */
const block = ([x0, x1], [y0, y1], [z0, z1], rad = 0.008) => {
  const opts = { cx: (x0 + x1) / 2, rt: rad, rb: rad, seg: 2 };
  return loft([z0, z1].map((z) => section(z, (x1 - x0) / 2, y0, y1, opts)));
};
const flipX = (g) => {
  const pos = g.pos.map((v, i) => (i % 3 === 0 ? -v : v));
  const idx = [];
  for (let t = 0; t < g.idx.length; t += 3) idx.push(g.idx[t], g.idx[t + 2], g.idx[t + 1]);
  return finish(pos, idx);
};

const rotX = (g, a) => {
  const [co, si] = [Math.cos(a), Math.sin(a)];
  const turn = (v) => v.flatMap((_, i) => (i % 3 ? [] : [v[i], v[i + 1] * co - v[i + 2] * si, v[i + 1] * si + v[i + 2] * co]));
  return { pos: turn(g.pos), nor: turn(g.nor), idx: g.idx };
};

/** Faixa entre duas linhas de pontos; a normal é (b − a) × (próximo − a). */
function strip(a, b) {
  const n = a.length;
  const idx = [];
  for (let i = 0; i < n - 1; i++) idx.push(i, n + i, n + i + 1, i, n + i + 1, i + 1);
  return finish([...a, ...b].flat(), idx);
}

/** Sólido de revolução em torno de x: perfil [x, raio] percorrido do lado de dentro para o de fora. */
function lathe(profile, seg = 40) {
  const pos = [];
  const idx = [];
  const m = profile.length;
  for (let i = 0; i <= seg; i++) {
    const a = (i / seg) * Math.PI * 2;
    for (const [x, rad] of profile) pos.push(x, rad * Math.cos(a), rad * Math.sin(a));
  }
  for (let i = 0; i < seg; i++) {
    for (let j = 0; j < m - 1; j++) {
      const [a, b] = [i * m + j, (i + 1) * m + j];
      idx.push(a, b, b + 1, a, b + 1, a + 1);
    }
  }
  return finish(pos, idx);
}

/** Posições em z de z0 a z1: passo fixo mais os pontos pedidos, sem repetidos. */
function stations(z0, z1, step, extra = []) {
  const zs = [...extra.filter((z) => z > z0 && z < z1)];
  const n = Math.ceil((z1 - z0) / step);
  for (let i = 0; i <= n; i++) zs.push(z0 + ((z1 - z0) * i) / n);
  zs.sort((p, q) => p - q);
  return zs.filter((z, i) => i === 0 || z - zs[i - 1] > 0.004);
}

/** Malhas do carro: [nome, material, geometria] no espaço do modelo. */
function parts(b) {
  const { L, c, belt, roof, r } = b;
  const s = shape(b);
  const { hw, wAt, bottomAt, topAt, cabH, R } = s;
  const out = [];
  const add = (name, material, geometry) => out.push({ name, material, geometry });
  const both = (name, material, geometry) => {
    add(`${name}_e`, material, geometry);
    add(`${name}_d`, material, flipX(geometry));
  };

  // pontos onde a forma muda rápido: pontas arredondadas e caixas de roda
  const ends = [0, 0.3, 0.55, 0.75, 0.9, 0.97].flatMap((k) => [L / 2 - END * (1 - k), -L / 2 + END * (1 - k)]);
  const arches = [b.frontAxle, b.rearAxle].flatMap((a) =>
    Array.from({ length: 13 }, (_, i) => a + R * Math.sin(((i - 6) * Math.PI) / 12)),
  );
  const bodyRear = s.pickup ? b.cabRear : -L / 2;
  add(
    "lataria",
    "paint",
    loft(stations(bodyRear, L / 2, 0.1, [...ends, ...arches, b.cabFront, b.cabRear]).map((z) => section(z, wAt(z), bottomAt(z), topAt(z)))),
  );

  if (s.pickup) {
    const zs = stations(-L / 2, b.cabRear, 0.1, [...ends, ...arches]);
    both("cacamba_lateral", "paint", loft(zs.map((z) => section(z, 0.035, bottomAt(z), belt, { cx: hw - 0.035, rt: 0.025, rb: 0.01 }))));
    add("cacamba_fundo", "trim", block([-hw + 0.068, hw - 0.068], [c, b.bedFloor], [-L / 2 + 0.03, b.cabRear]));
    add("tampa_cacamba", "paint", block([-hw + 0.07, hw - 0.07], [c + 0.12, belt - 0.01], [-L / 2 + 0.005, -L / 2 + 0.065], 0.02));
    add("parachoque_cacamba", "trim", block([-hw + 0.01, hw - 0.01], [c - 0.03, c + 0.13], [-L / 2 - 0.07, -L / 2 + 0.03], 0.03));
    both("caixa_roda_tras", "trim", block([hw - 0.36, hw - 0.035], [c + 0.005, r + R + 0.015], [b.rearAxle - R - 0.015, b.rearAxle + R + 0.015]));
  }
  for (const [name, axle] of [["caixa_roda_diant", b.frontAxle], ...(s.pickup ? [] : [["caixa_roda_tras", b.rearAxle]])]) {
    add(name, "trim", block([-hw + 0.035, hw - 0.035], [c + 0.005, r + R + 0.015], [axle - R - 0.015, axle + R + 0.015]));
  }

  // cabine: casca pintada (teto e colunas) com os vidros por cima
  const cabSection = (z) => {
    const h = cabH(z);
    const wB = wAt(z) - s.inset;
    return { wB, wT: wB - s.tumble * (h / s.H), y0: belt - 0.03, y1: belt + h, rt: Math.min(0.09, h * 0.45) };
  };
  const rakeT = [0.04, 0.15, 0.3, 0.5, 0.7, 0.85, 1];
  const cabZ = stations(b.cabRear + b.rakeR, b.cabFront - b.rakeF, 0.2, ends)
    .concat(rakeT.map((t) => b.cabRear + b.rakeR * t), rakeT.map((t) => b.cabFront - b.rakeF * t))
    .sort((p, q) => p - q)
    .filter((z, i, all) => i === 0 || z - all[i - 1] > 0.004);
  add(
    "cabine",
    "paint",
    loft(cabZ.map((z) => {
      const q = cabSection(z);
      return section(z, q.wB, q.y0, q.y1, { wTop: q.wT, rt: q.rt, rb: 0.004 });
    })),
  );

  // para-brisa e vidro traseiro: faixa sobre o topo da seção no trecho inclinado
  const across = (z) => {
    const q = cabSection(z);
    const x = q.wT - q.rt - 0.01;
    return [[x, q.y1 + 0.005, z], [-x, q.y1 + 0.005, z]];
  };
  const glassBand = ([y0, y1], zOf) => {
    const [t0, t1] = [y0, y1].map((y) => rakeInv((y - belt) / s.H));
    const pts = Array.from({ length: 9 }, (_, i) => across(zOf(t0 + ((t1 - t0) * i) / 8))).sort((p, q) => p[0][2] - q[0][2]);
    return strip(pts.map((p) => p[0]), pts.map((p) => p[1]));
  };
  add("parabrisa", "glass", glassBand(s.windshield, (t) => b.cabFront - b.rakeF * t));
  add("vidro_tras", "glass", glassBand(s.rearGlass, (t) => b.cabRear + b.rakeR * t));

  // vidros laterais: entre as colunas, da linha da janela até a curva do teto
  const winStart = b.glassFrom ?? b.cabRear + Math.max(b.rakeR * 0.35, 0.1);
  const pillars = [b.rearDoorRear, b.bPillar].filter((p) => p != null && p > winStart + 0.25 && p < b.cabFront - 0.4);
  const edges = [winStart - 0.035, ...pillars, b.cabFront - 0.065];
  const windows = [];
  for (let i = 0; i < edges.length - 1; i++) {
    const lower = [];
    const upper = [];
    for (const z of stations(edges[i] + 0.035, edges[i + 1] - 0.035, 0.05)) {
      const q = cabSection(z);
      const [yLo, yHi] = [belt + 0.045, q.y1 - q.rt - 0.015];
      if (yHi - yLo < 0.05) continue;
      const xAt = (y) => q.wB + ((q.wT - q.wB) * (y - q.y0)) / (q.y1 - q.rt - q.y0) + 0.005;
      lower.push([xAt(yLo), yLo, z]);
      upper.push([xAt(yHi), yHi, z]);
    }
    if (lower.length > 1) windows.push(strip(lower, upper));
  }
  both("vidros_laterais", "glass", merge(windows));

  both("retrovisor", "paint", block([hw - 0.05, hw + 0.13], [belt - 0.04, belt + 0.1], s.mirrorZ, 0.03));

  // frisos das portas e maçanetas; na van a corrediça é só do lado direito
  const seam = (z) => block([hw - 0.004, hw + 0.003], [bottomAt(z) + 0.1, belt - 0.07], [z - 0.004, z + 0.004], 0.002);
  const handle = (z) => block([hw - 0.004, hw + 0.013], [belt - 0.155, belt - 0.13], [z + 0.05, z + 0.18], 0.006);
  const doorRears = [b.bPillar, ...(b.rearDoorRear == null ? [] : [b.rearDoorRear])];
  const lines = merge([b.doorFront, ...doorRears].map(seam).concat(doorRears.map(handle)));
  add("frisos_e", "trim", lines);
  add("frisos_d", "trim", flipX(b.slideRear === undefined ? lines : merge([lines, seam(b.slideRear), handle(b.slideRear)])));

  const nose = [L / 2 - 0.01, L / 2 + 0.012];
  const tail = [-L / 2 - 0.012, -L / 2 + 0.01];
  both("farol", "headlight", block(s.farol.x, s.farol.y, nose, 0.02));
  add("grade", "trim", block([-s.farol.x[0] + 0.03, s.farol.x[0] - 0.03], s.farol.y, nose, 0.02));
  add("entrada_ar", "trim", block([-s.wn + 0.22, s.wn - 0.22], [bottomAt(L / 2) + 0.05, bottomAt(L / 2) + 0.15], nose, 0.02));
  both("lanterna", "taillight", block(s.lanterna.x, s.lanterna.y, tail, 0.015));

  // roda: pneu de ombro arredondado, prato escuro e cinco raios; o lado de fora é +x
  const hx = 0.11;
  const spoke = block([hx - 0.028, hx - 0.01], [0.12 * r, 0.64 * r], [-0.028, 0.028], 0.006);
  const wheel = [
    ["tire", lathe([[-hx, 0.55 * r], [-hx, 0.9 * r], [-hx * 0.75, r], [hx * 0.75, r], [hx, 0.9 * r], [hx, 0.66 * r]])],
    ["trim", lathe([[hx - 0.012, 0.62 * r], [hx - 0.028, 0.56 * r], [hx - 0.028, 0]])],
    ["rim", merge([
      lathe([[hx, 0.66 * r], [hx - 0.012, 0.62 * r]]),
      lathe([[hx - 0.028, 0.2 * r], [hx - 0.006, 0.17 * r], [hx - 0.006, 0]]),
      ...[0, 1, 2, 3, 4].map((k) => rotX(spoke, (k * 2 * Math.PI) / 5)),
    ])],
  ];
  for (const [name, z] of [["roda_diant", b.frontAxle], ["roda_tras", b.rearAxle]]) {
    for (const [side, sx] of [["e", 1], ["d", -1]]) {
      const at = [sx * round(hw - 0.07), r, z];
      for (const [material, g] of wheel) out.push({ name: `${name}_${side}`, material, geometry: sx > 0 ? g : flipX(g), at });
    }
  }
  return out;
}

/** Caixas das peças (espaço do modelo), derivadas das mesmas medidas das malhas. */
function regions(key, b) {
  const { L, c, belt, roof, r } = b;
  const s = shape(b);
  const { hw, inset } = s;
  // casca do lado esquerdo: o centro da roda (hw - 0.07) fica fora dela e o pneu sai além (hw + 0.04)
  const side = [hw - SHELL, hw + 0.01];
  const corner = [hw - 0.16, hw + 0.01]; // pontas, onde a lateral afina
  const top = s.van ? roof - 0.08 : belt + 0.02; // van: lataria sobe até o teto
  const bumperTop = s.farol.y[0] - 0.02;
  const rearBumperTop = s.pickup ? c + 0.14 : c + 0.3;
  const p = {};

  const frontCorner = box(corner, [c - 0.02, bumperTop], [L / 2 - END, L / 2 - 0.12]);
  p.parachoque_diant = [box([-hw - 0.02, hw + 0.02], [c - 0.02, bumperTop], [L / 2 - 0.12, L / 2 + 0.04]), frontCorner, mirror(frontCorner)];
  const rearCorner = box(corner, [c - 0.04, rearBumperTop], [-L / 2 + 0.12, -L / 2 + END]);
  p.parachoque_tras = [box([-hw - 0.02, hw + 0.02], [c - 0.04, rearBumperTop], [-L / 2 - 0.08, -L / 2 + 0.12]), rearCorner, mirror(rearCorner)];
  p.capo = [box([-hw + 0.02, hw - 0.02], [s.noseTop - 0.03, belt + 0.04], [b.cabFront, L / 2 + 0.02])];
  p.teto = [box([-hw + inset - 0.02, hw - inset + 0.02], [roof - 0.09, roof + 0.04], [b.cabRear + b.rakeR * 0.75, b.cabFront - b.rakeF * 0.75])];

  // picape: a tampa da caçamba tem 6 cm; a caixa pega também a face de dentro dela
  const tampaDepth = s.pickup ? 0.08 : 0.04;
  const tampa = [box([-hw + 0.04, hw - 0.04], [rearBumperTop, s.van ? roof - 0.04 : belt + 0.04], [-L / 2 - 0.04, -L / 2 + tampaDepth])];
  if (!s.pickup && b.cabRear + L / 2 > 0.3) {
    tampa.push(box([-hw + 0.04, hw - 0.04], [belt - 0.14, belt + 0.04], [-L / 2 + 0.04, b.cabRear]));
  }
  p.tampa_tras = tampa;
  if (s.pickup) p.cacamba = [box([-hw + 0.05, hw - 0.05], [b.bedFloor - 0.03, belt + 0.02], [-L / 2 + tampaDepth, b.cabRear])];

  pair(p, "paralama_diant", [box(side, [c, belt + 0.02], [b.doorFront, L / 2 - 0.12]), box(corner, [bumperTop, belt + 0.02], [L / 2 - END, L / 2 - 0.12])]);
  pair(p, "porta_diant", [box(side, [c + 0.12, belt + 0.02], [b.bPillar, b.doorFront])]);
  const doorsRear = b.rearDoorRear ?? b.bPillar;
  if (b.rearDoorRear !== null) pair(p, "porta_tras", [box(side, [c + 0.12, belt + 0.02], [b.rearDoorRear, b.bPillar])]);
  pair(p, "soleira", [box(side, [c - 0.02, c + 0.12], [doorsRear, b.doorFront])]);

  const tailCorner = (yTop) => box(corner, [rearBumperTop, yTop], [-L / 2 + 0.04, -L / 2 + END]);
  if (b.slideRear === undefined) {
    // a coluna C não tem peça própria na taxonomia: conta como lateral traseira
    const colunaC = box([hw - inset - 0.16, hw - inset + 0.03], [belt, roof - 0.05], [b.cabRear - 0.03, b.cabRear + b.rakeR + 0.05]);
    pair(p, "lateral_tras", [box(side, [c, top], [-L / 2 - 0.02, doorsRear]), colunaC, ...(s.pickup ? [] : [tailCorner(top)])]);
  } else {
    // van: a corrediça é só do lado direito (-x); à esquerda a lateral vai até a porta da frente
    // dividida na linha da janela: inteira, a caixa ficaria maior que a da roda e engoliria o pneu
    const tall = (z) => [box(side, [c, belt + 0.02], z), box(side, [belt + 0.02, top], z), tailCorner(belt + 0.02), tailCorner(top)];
    p.lateral_tras_e = tall([-L / 2 - 0.02, b.bPillar]);
    p.lateral_tras_d = tall([-L / 2 - 0.02, b.slideRear]).map(mirror);
    p.porta_lateral_corredica = [mirror(box(side, [c, top], [b.slideRear, b.bPillar]))];
  }

  pair(p, "retrovisor", [box([hw - 0.07, hw + 0.15], [belt - 0.06, belt + 0.12], [s.mirrorZ[0] - 0.02, s.mirrorZ[1] + 0.02])]);
  // coluna A inclinada: três caixas em degrau acompanhando o para-brisa
  pair(p, "coluna_a", [0, 1, 2].map((k) =>
    box(
      [hw - inset - 0.15, hw - inset + 0.03],
      [belt + s.H * rake(k / 3) - 0.04, belt + s.H * rake((k + 1) / 3) + 0.03],
      [b.cabFront - (b.rakeF * (k + 1)) / 3 - 0.02, b.cabFront - (b.rakeF * k) / 3 + 0.02],
    ),
  ));
  const glassX = hw - inset - 0.04;
  p.parabrisa = [box([-glassX, glassX], [belt + 0.01, roof + 0.01], [b.cabFront - b.rakeF - 0.02, b.cabFront + 0.03])];
  p.vidro_tras = [box([-glassX, glassX], [s.rearGlass[0] - 0.03, s.rearGlass[1] + 0.04], [b.cabRear - 0.05, b.cabRear + b.rakeR + 0.03])];

  const pad = ({ x, y }, z) => box([x[0] - 0.02, x[1] + 0.02], [y[0] - 0.02, y[1] + 0.02], z);
  pair(p, "farol", [pad(s.farol, [L / 2 - 0.04, L / 2 + 0.05])]);
  p.grade = [box([-s.farol.x[0] + 0.02, s.farol.x[0] - 0.02], [s.farol.y[0] - 0.02, s.farol.y[1] + 0.02], [L / 2 - 0.04, L / 2 + 0.05])];
  pair(p, "lanterna", [pad(s.lanterna, [-L / 2 - 0.05, -L / 2 + 0.04])]);

  const wheel = (z) => [box([hw - 0.2, hw + 0.06], [-0.03, 2 * r + 0.03], [z - r - 0.03, z + r + 0.03])];
  pair(p, "roda_diant", wheel(b.frontAxle));
  pair(p, "roda_tras", wheel(b.rearAxle));

  return { model: key, paintMaterials: ["paint"], panels: p };
}

async function writeModel(bodyType, b) {
  const doc = new Document();
  const buffer = doc.createBuffer();
  const mats = Object.fromEntries(
    Object.entries(MATERIALS).map(([name, m]) => [
      name,
      doc.createMaterial(name).setBaseColorFactor(m.color).setMetallicFactor(m.metallic).setRoughnessFactor(m.roughness),
    ]),
  );
  const scene = doc.createScene(`placeholder_${bodyType}`);
  const accessor = (type, array) => doc.createAccessor().setType(type).setArray(array).setBuffer(buffer);
  const nodes = new Map(); // mesmo nome = mesma malha, um primitivo por material (pneu + aro)
  for (const part of parts(b)) {
    const g = part.geometry;
    // o nó fica no centro da peça: é o que o teste confere contra a caixa dela
    const at = part.at ?? [0, 1, 2].map((k) => {
      const vals = g.pos.filter((_, i) => i % 3 === k);
      return round((Math.min(...vals) + Math.max(...vals)) / 2);
    });
    const local = part.at ? g.pos : g.pos.map((v, i) => v - at[i % 3]);
    const prim = doc
      .createPrimitive()
      .setAttribute("POSITION", accessor("VEC3", new Float32Array(local)))
      .setAttribute("NORMAL", accessor("VEC3", new Float32Array(g.nor)))
      .setIndices(accessor("SCALAR", new Uint16Array(g.idx)))
      .setMaterial(mats[part.material]);
    let mesh = nodes.get(part.name);
    if (!mesh) {
      mesh = doc.createMesh(part.name);
      nodes.set(part.name, mesh);
      scene.addChild(doc.createNode(part.name).setMesh(mesh).setTranslation(at));
    }
    mesh.addPrimitive(prim);
  }
  await new NodeIO().write(new URL(`placeholder-${bodyType}.glb`, OUT).pathname, doc);
}

mkdirSync(new URL("regions/", OUT), { recursive: true });
for (const [bodyType, b] of Object.entries(BODIES)) {
  await writeModel(bodyType, b);
  const json = regions(`placeholder_${bodyType}`, b);
  writeFileSync(new URL(`regions/placeholder-${bodyType}.regions.json`, OUT), `${JSON.stringify(json, null, 2)}\n`);
}
