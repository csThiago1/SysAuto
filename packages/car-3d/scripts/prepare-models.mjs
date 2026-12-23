// Prepara os modelos definitivos a partir dos .glb baixados do Sketchfab pelo Thiago.
// Rodar: npm run prepare-models -w @paddock/car-3d [-- <key>...]   (padrão: todos de MODELS)
// Origem: ~/Downloads/car-3d/<src> (ou CAR3D_SRC). Saída: apps/dscar-web/public/car-3d/<key>.glb e
// regions/<key>.regions.json. Passos:
//   1. apaga interior, emblemas e placas: nós por nome e peças soltas (componentes conexos) por caixa; onde o
//      emblema estava fundido numa peça maior, corta os triângulos (`cuts`) e tampa o furo (`patches`);
//   2. normaliza para a convenção de regions.ts: metro, frente +z, esquerda +x, chão em y = 0, centro em x/z;
//      vidros escurecidos e sem transmissão (sem interior, vidro transparente mostraria o carro oco);
//   3. otimiza com o CLI do glTF Transform (npx; meshopt em vez do draco do plano: o decoder do meshopt vem no
//      bundle do three, o do draco o drei busca no gstatic, o que quebraria o app offline — desvio registrado no
//      plano, Task 14 Step 2);
//   4. escreve o regions.json a partir das medidas de LANDMARKS (tiradas dos nós com nome de cada .glb,
//      ou do bounding box onde não há nome). Ajuste fino na tela /dev/car-3d volta para LANDMARKS.
import { execFileSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { join } from "node:path";
import { NodeIO } from "@gltf-transform/core";
import { ALL_EXTENSIONS } from "@gltf-transform/extensions";
import { LANDMARKS, regionsFor } from "./model-regions.mjs";

const OUT = new URL("../../../apps/dscar-web/public/car-3d/", import.meta.url);
const SRC = process.env.CAR3D_SRC ?? join(homedir(), "Downloads/car-3d");

/** Tampa redonda de raio r no lado externo da roda (normal +x à esquerda, -x à direita), no plano x. */
function hubCap(x, y, z, r) {
  const s = Math.sign(x);
  return Array.from({ length: 24 }, (_, k) => {
    const a = (2 * Math.PI * k) / 24;
    return [x, y + r * Math.cos(a), z + s * r * Math.sin(a)];
  });
}

/**
 * Caixa [[x0,x1],[y0,y1],[z0,z1]] e pontos no espaço já normalizado (metros, frente +z, esquerda +x).
 * dropParts: peça solta inteira dentro da caixa sai. cuts: triângulos da malha (e do material, se dado) com centro
 * na caixa saem.
 * patches: polígono convexo (anti-horário visto de fora) com o material de origem, para tampar o furo de um corte.
 */
const MODELS = {
  polo: {
    src: "polo.glb",
    scale: 100,
    turn: false,
    dropNodes: /^(INTERIOR)$/,
    dropParts: [
      [[-0.3, 0.28], [0.4, 0.535], [1.99, 2.05]], // placa dianteira
      [[-0.1, 0.08], [0.53, 0.69], [1.9, 2.03]], // logo VW dianteiro
      [[-0.3, 0.28], [0.41, 0.54], [-2.045, -1.99]], // placa traseira
      [[-0.07, 0.05], [0.79, 0.92], [-1.97, -1.94]], // logo VW traseiro
      [[-0.1, 0.07], [0.74, 0.775], [-1.97, -1.95]], // letreiro POLO
      [[-0.6, -0.45], [0.715, 0.742], [-1.925, -1.88]], // letreiro 170 TSI
      // logo VW cromado sobre a tampa escura do miolo das 4 rodas (a tampa, 5,6 cm, é maior e fica)
      [[0.8, 0.83], [0.2705, 0.324], [1.1862, 1.2395]],
      [[-0.85, -0.82], [0.2705, 0.324], [1.1862, 1.2395]],
      [[0.8, 0.83], [0.2705, 0.324], [-1.377, -1.3237]],
      [[-0.85, -0.82], [0.2705, 0.324], [-1.377, -1.3237]],
    ],
    paint: ["CarPaint"],
    glass: ["windows"],
    simplifyError: 0.0001,
  },
  virtus: {
    src: "virtus.glb",
    scale: 100,
    turn: false,
    dropNodes: /^(INTERIOR)$/,
    dropParts: [
      [[-0.21, 0.21], [0.48, 0.63], [2.25, 2.29]], // placa dianteira e letras
      [[-0.09, 0.09], [0.64, 0.8], [2.16, 2.245]], // logo VW dianteiro
      [[-0.21, 0.215], [0.76, 0.91], [-2.2, -2.14]], // placa traseira e letras
      [[-0.05, 0.05], [0.955, 1.05], [-2.22, -2.18]], // logo VW traseiro
      [[-0.13, 0.13], [0.705, 0.735], [-2.195, -2.185]], // letreiro VIRTUS
      [[-0.49, -0.425], [0.705, 0.735], [-2.17, -2.15]], // letreiro TSI
      // logo VW cromado sobre a tampa escura do miolo das 4 rodas (a tampa, 5,8 cm, é maior e fica)
      [[0.81, 0.86], [0.3025, 0.357], [1.3752, 1.43]],
      [[-0.86, -0.81], [0.3025, 0.357], [1.3752, 1.43]],
      [[0.81, 0.86], [0.3025, 0.357], [-1.2755, -1.221]],
      [[-0.86, -0.81], [0.3025, 0.357], [-1.2755, -1.221]],
    ],
    paint: ["CarP"],
    glass: ["Windwos", "D_glass"],
    simplifyError: 0.0001,
  },
  onix: {
    src: "onix.glb",
    scale: 1,
    turn: true, // a frente vem em -z
    // onix_90_26: as duas gravatas (frente e traseira); frontbump: a placa traseira, apesar do nome
    // group_2: letreiro ONIX
    dropNodes: /^(onix_90_26|frontbump|group_2)$/,
    dropParts: [[[-0.1, 0.1], [0.99, 1.06], [-2.32, -2.29]]], // contorno cromado da gravata traseira
    // gravata dianteira: o contorno cromado é fundido no friso (group_1) e a moldura escura em volta, na grade
    // (onix_90_20); cortar os dois abre um furo de 26 cm no friso, que uma faixa cromada fecha
    cuts: [
      { mesh: /^group_1_group_1\.1/, box: [[-0.12, 0.12], [0.675, 0.74], [2.27, 2.34]] },
      { mesh: /^onix_90_20_/, box: [[-0.125, 0.125], [0.675, 0.738], [2.2, 2.36]] },
    ],
    patches: [
      {
        material: "group_1.1", // friso: base mais à frente que o topo, como nas pontas que ficaram
        points: [[-0.13, 0.6925, 2.312], [0.13, 0.6925, 2.312], [0.13, 0.7105, 2.294], [-0.13, 0.7105, 2.294]],
      },
    ],
    paint: ["primary"],
    glass: ["onix_90_8.0"], // "glass" é a lente dos faróis
    simplifyError: 0.0001,
  },
  spark_euv: {
    src: "spark_euv.glb",
    scale: 100,
    turn: false,
    // INT.006 = interior; 2713/2720 = gravatas; 11.014–019 = gravatas das rodas; 289/290.002/94.004 = placas;
    // ACTIVE, SPARK, 2717 e EUV1 (portas) = letreiros
    dropNodes:
      /^(INT\.006|polySurface2713\.00[345]|polySurface2720\.00[345]|polySurface11\.01[4-9]|polySurface289(\.001)?|polySurface290\.002|polySurface94\.004|pasted__ACTIVE_Logo\.001|pasted__SPARK\.001|polySurface2717\.00[23]|pasted__EUV1\.00[3678])$/,
    dropParts: [],
    // sem as gravatas (11.014–019), a tampa do miolo das rodas fica com um furo em forma de gravata
    patches: [
      { material: "EXT_Plastic_S", points: hubCap(0.839, 0.3295, 1.275, 0.0285) },
      { material: "EXT_Plastic_S", points: hubCap(-0.839, 0.3295, 1.275, 0.0285) },
      { material: "EXT_Plastic_S", points: hubCap(0.839, 0.327, -1.286, 0.0285) },
      { material: "EXT_Plastic_S", points: hubCap(-0.839, 0.327, -1.286, 0.0285) },
    ],
    paint: ["EXT_CarPaint"],
    glass: ["Windows"],
    simplifyError: 0.0002, // 954 mil triângulos no original
  },
  tcross: {
    src: "tcross.glb",
    scale: 1,
    turn: false,
    // inner/_fj_/Warm_box/usb = interior; BADG = emblemas e placas (textura); 93/94 = rodas aro 16 sobrepostas às 17;
    // 91/92 = miolo das rodas com o logo VW na textura
    // 85/86 = logo VW e letreiros da tampa
    dropNodes: /inner|_fj_|BADG|Warm_box|usb_|^9[1-4]_|^8[56]_trunk_metal/,
    dropParts: [
      [[-0.08, 0.08], [0.69, 0.87], [1.9, 2.12]], // logo VW dianteiro
    ],
    // o logo VW das rodas é textura num disco do miolo, na malha dos pneus: corta o disco e tampa de preto
    cuts: [
      { mesh: /tire_map/, box: [[0.82, 0.86], [0.295, 0.372], [1.233, 1.311]] },
      { mesh: /tire_map/, box: [[-0.86, -0.82], [0.295, 0.372], [1.233, 1.311]] },
      { mesh: /tire_map/, box: [[0.82, 0.86], [0.295, 0.372], [-1.414, -1.336]] },
      { mesh: /tire_map/, box: [[-0.86, -0.82], [0.295, 0.372], [-1.414, -1.336]] },
    ],
    patches: [
      { material: "B_metal", points: hubCap(0.838, 0.3336, 1.2719, 0.034) },
      { material: "B_metal", points: hubCap(-0.838, 0.3336, 1.2719, 0.034) },
      { material: "B_metal", points: hubCap(0.838, 0.3336, -1.3751, 0.034) },
      { material: "B_metal", points: hubCap(-0.838, 0.3336, -1.3751, 0.034) },
    ],
    paint: ["carpaint"],
    glass: ["glass", "black_glass"],
    simplifyError: 0.0001,
  },
  saveiro: {
    src: "saveiro.glb",
    scale: 100,
    turn: false,
    dropNodes: /^Int[ #]/,
    dropParts: [
      [[-0.1, 0.1], [0.6, 0.78], [2.0, 2.3]], // logo VW dianteiro
      [[-0.24, 0.24], [0.39, 0.58], [2.05, 2.3]], // placa dianteira
      [[-0.09, 0.09], [0.84, 1.0], [-2.3, -2.05]], // logo VW traseiro
      [[-0.46, 0.46], [0.7, 0.795], [-2.3, -2.05]], // letreiro ROBUST
      [[-0.24, 0.24], [0.38, 0.56], [-2.3, -2.05]], // placa traseira
      // logo VW do miolo das 4 rodas (o modelo fica 1,1 cm para a esquerda do centro)
      [[0.7, 0.86], [0.272, 0.323], [1.405, 1.456]],
      [[-0.88, -0.7], [0.272, 0.323], [1.405, 1.456]],
      [[0.7, 0.86], [0.272, 0.323], [-1.346, -1.295]],
      [[-0.88, -0.7], [0.272, 0.323], [-1.346, -1.295]],
    ],
    paint: ["CarPaint"],
    glass: ["windows"],
    simplifyError: 0.0001,
  },
  ducato: {
    src: "ducato.glb",
    scale: 0.01,
    turn: false,
    dropNodes: /_interior_|driving_wheel/,
    dropParts: [
      [[-0.09, 0.09], [0.79, 0.97], [2.2, 2.55]], // logo Fiat dianteiro
      [[0.34, 0.49], [1.145, 1.295], [-2.47, -2.36]], // logo Fiat traseiro, com o aro
    ],
    paint: ["varnish"],
    glass: ["glass"],
    simplifyError: 0.0001,
  },
  tracker: {
    src: "tracker.glb",
    scale: 100,
    turn: false,
    dropNodes: /^$/,
    // nós sem nome útil: interior (Dash, Seat, Door, Roof, Red, ...), placas (Plate1) e gravatas (Black_Normal)
    dropMaterials:
      /^(Dash_|Seats?_|Door_|Roof_(N_|color|Fabric)|Red_|Display_|Floor_|black_Screen|SW_Stitch|belt|Plate1|Black_Normal|METN_Normal|Chrome_Normal_2)/,
    dropParts: [
      [[-0.12, 0.12], [0.78, 0.88], [2.0, 2.2]], // contorno da gravata dianteira
      [[0.2, 0.42], [0.65, 0.75], [1.9, 2.2]], // emblema RS da grade
      [[-0.12, 0.12], [1.03, 1.13], [-2.2, -1.9]], // contorno da gravata traseira
      [[-0.7, -0.5], [0.96, 1.05], [-2.2, -1.8]], // emblema RS da tampa
      [[0.16, 0.62], [0.72, 0.81], [-2.2, -1.9]], // letreiro TRACKER 335T
      [[-0.62, -0.34], [0.72, 0.82], [-2.2, -1.9]], // letreiro do fabricante
      // contorno cromado da gravata no miolo das 4 rodas
      [[0.8, 0.9], [0.305, 0.338], [1.235, 1.291]],
      [[-0.9, -0.8], [0.305, 0.338], [1.235, 1.291]],
      [[0.8, 0.9], [0.305, 0.338], [-1.335, -1.279]],
      [[-0.9, -0.8], [0.305, 0.338], [-1.335, -1.279]],
    ],
    paint: ["CarPaint"],
    glass: ["Windows", "D_windows", "Roof_glass"],
    simplifyError: 0.0001,
  },
  ranger: {
    src: "ranger.glb",
    scale: 1,
    turn: false,
    dropNodes: /^$/,
    dropMaterials: /^(interior|Material__29)$/, // Material__29 = fundo azul dos dois ovais Ford
    dropParts: [],
    cuts: [
      { mesh: /^Object_/, material: "chrome", box: [[-0.13, 0.13], [0.9, 1.02], [2.6, 2.66]] }, // aro e letra do oval dianteiro
      { mesh: /^Object_/, material: "chrome", box: [[-0.13, 0.13], [0.98, 1.095], [-2.6, -2.56]] }, // idem, traseiro
      { mesh: /^Object_/, material: "black", box: [[-0.14, 0.14], [0.97, 1.105], [-2.59, -2.54]] }, // base preta do oval traseiro
      { mesh: /^Object_/, material: "black", box: [[-0.67, -0.45], [1.1, 1.135], [-2.56, -2.51]] }, // emblema SPORT
      // letreiro TURBO da saída de ar dos para-lamas
      { mesh: /^Object_/, material: "chrome", box: [[0.87, 0.9], [1.005, 1.035], [1.17, 1.26]] },
      { mesh: /^Object_/, material: "chrome", box: [[-0.9, -0.87], [1.005, 1.035], [1.17, 1.26]] },
      // oval cromado no miolo das rodas (as da frente vêm esterçadas ~16° à esquerda)
      { mesh: /^Object_/, material: "chrome", box: [[0.86, 0.89], [0.376, 0.405], [1.685, 1.745]] },
      { mesh: /^Object_/, material: "chrome", box: [[-0.89, -0.86], [0.376, 0.405], [1.735, 1.795]] },
      { mesh: /^Object_/, material: "chrome", box: [[0.87, 0.89], [0.376, 0.405], [-1.445, -1.385]] },
      { mesh: /^Object_/, material: "chrome", box: [[-0.895, -0.87], [0.376, 0.405], [-1.445, -1.385]] },
    ],
    // RANGER vem em baixo-relevo (até 7 mm) na lataria da tampa: uma chapa da mesma pintura, 2 mm à frente
    // da superfície (reta na altura, abaulada na largura), cobre a faixa
    patches: Array.from({ length: 20 }, (_, i) => {
      const z = (x, top) => -(2.402 + (top ? 0.124 - 0.065 * x * x : 0.14 - 0.077 * x * x));
      const [x0, x1] = [-0.58 + i * 0.058, -0.58 + (i + 1) * 0.058];
      return {
        material: "carpaint",
        points: [[x0, 0.75, z(x0, false)], [x0, 0.87, z(x0, true)], [x1, 0.87, z(x1, true)], [x1, 0.75, z(x1, false)]],
      };
    }),
    paint: ["carpaint"],
    glass: ["windows_glass"],
    simplifyError: 0.0002,
  },
};

const io = new NodeIO().registerExtensions(ALL_EXTENSIONS);

function transformPoint(m, [x, y, z]) {
  return [
    m[0] * x + m[4] * y + m[8] * z + m[12],
    m[1] * x + m[5] * y + m[9] * z + m[13],
    m[2] * x + m[6] * y + m[10] * z + m[14],
  ];
}

/** Itera as primitivas com a posição de cada vértice no espaço da cena. */
function* primitives(doc) {
  const nodes = [];
  doc.getRoot().listScenes()[0].traverse((n) => nodes.push(n));
  for (const node of nodes) {
    const mesh = node.getMesh();
    if (!mesh) continue;
    const world = node.getWorldMatrix();
    for (const prim of mesh.listPrimitives()) {
      const pos = prim.getAttribute("POSITION");
      const v = [];
      const points = Array.from({ length: pos.getCount() }, (_, i) => transformPoint(world, pos.getElement(i, v)));
      yield { node, prim, points };
    }
  }
}

function sceneBounds(doc) {
  const min = [Infinity, Infinity, Infinity];
  const max = [-Infinity, -Infinity, -Infinity];
  for (const { prim, points } of primitives(doc)) {
    const idx = prim.getIndices()?.getArray();
    for (const i of idx ?? points.keys()) {
      for (let d = 0; d < 3; d++) {
        min[d] = Math.min(min[d], points[i][d]);
        max[d] = Math.max(max[d], points[i][d]);
      }
    }
  }
  return { min, max };
}

const within = (box, min, max) => box.every(([a, b], d) => min[d] >= a && max[d] <= b);

/**
 * Apaga as peças soltas (componentes conexos por posição) inteiramente dentro de alguma caixa e,
 * nas malhas de `cuts` (emblema fundido numa peça maior), os triângulos com centro dentro da caixa.
 * `toNorm` leva um ponto da cena original para o espaço normalizado, onde as caixas estão.
 */
function dropParts(doc, boxes, cuts, toNorm) {
  let dropped = 0;
  for (const { node, prim, points } of primitives(doc)) {
    const indices = prim.getIndices();
    if (!indices) continue;
    const idx = indices.getArray();
    const parent = Int32Array.from(points.keys());
    const find = (a) => {
      while (parent[a] !== a) a = parent[a] = parent[parent[a]];
      return a;
    };
    const seen = new Map();
    points.forEach((p, i) => {
      const key = p.map((c) => Math.round(c * 1e6)).join(",");
      const j = seen.get(key);
      if (j === undefined) seen.set(key, i);
      else parent[find(i)] = find(j);
    });
    for (let t = 0; t < idx.length; t += 3) {
      parent[find(idx[t + 1])] = find(idx[t]);
      parent[find(idx[t + 2])] = find(idx[t]);
    }
    const comps = new Map();
    for (let t = 0; t < idx.length; t += 3) {
      const r = find(idx[t]);
      let c = comps.get(r);
      if (!c) comps.set(r, (c = { min: [Infinity, Infinity, Infinity], max: [-Infinity, -Infinity, -Infinity] }));
      for (let k = 0; k < 3; k++) {
        const q = toNorm(points[idx[t + k]]);
        for (let d = 0; d < 3; d++) {
          c.min[d] = Math.min(c.min[d], q[d]);
          c.max[d] = Math.max(c.max[d], q[d]);
        }
      }
    }
    const drop = new Set([...comps].filter(([, c]) => boxes.some((b) => within(b, c.min, c.max))).map(([r]) => r));
    const matName = prim.getMaterial()?.getName();
    const myCuts = cuts
      .filter((c) => c.mesh.test(node.getName()) && (!c.material || c.material === matName))
      .map((c) => c.box);
    const cut = (t) => {
      if (myCuts.length === 0) return false;
      const c = [0, 1, 2].map((d) => [0, 1, 2].reduce((sum, k) => sum + toNorm(points[idx[t + k]])[d], 0) / 3);
      return myCuts.some((b) => within(b, c, c));
    };
    if (drop.size === 0 && myCuts.length === 0) continue;
    const kept = [];
    for (let t = 0; t < idx.length; t += 3) {
      if (drop.has(find(idx[t])) || cut(t)) dropped++;
      else kept.push(idx[t], idx[t + 1], idx[t + 2]);
    }
    indices.setArray(new Uint32Array(kept));
  }
  return dropped;
}

/**
 * Polígono convexo `points` (espaço normalizado, anti-horário visto de fora) com o material `material`. Se as malhas
 * desse material têm UV, o de todos os pontos é o do vértice mais próximo (mesma cor/textura da peça em volta).
 */
function addPatch(doc, { material, points }) {
  const root = doc.getRoot();
  const mat = root.listMaterials().find((m) => m.getName() === material);
  if (!mat) throw new Error(`patch: material ${material} não existe`);
  const [a, b, c] = points;
  const u = [0, 1, 2].map((d) => b[d] - a[d]);
  const v = [0, 1, 2].map((d) => c[d] - a[d]);
  const n = [u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]];
  const len = Math.hypot(...n);
  const buffer = root.listBuffers()[0];
  const acc = (type, array) => doc.createAccessor().setType(type).setArray(array).setBuffer(buffer);
  const prim = doc
    .createPrimitive()
    .setMaterial(mat)
    .setAttribute("POSITION", acc("VEC3", new Float32Array(points.flat())))
    .setAttribute("NORMAL", acc("VEC3", new Float32Array(points.flatMap(() => n.map((x) => x / len)))))
    .setIndices(acc("SCALAR", new Uint16Array(points.slice(2).flatMap((_, i) => [0, i + 1, i + 2]))));
  let best = null;
  for (const { prim: p, points: pts } of primitives(doc)) {
    const uv = p.getAttribute("TEXCOORD_0");
    if (p.getMaterial() !== mat || !uv) continue;
    pts.forEach((q, i) => {
      const d = Math.hypot(...[0, 1, 2].map((k) => q[k] - a[k]));
      if (!best || d < best.d) best = { d, uv: uv.getElement(i, []) };
    });
  }
  if (best) prim.setAttribute("TEXCOORD_0", acc("VEC2", new Float32Array(points.flatMap(() => best.uv))));
  root.listScenes()[0].addChild(doc.createNode(`patch_${material}`).setMesh(doc.createMesh().addPrimitive(prim)));
}

async function prepare(key, cfg) {
  const doc = await io.read(join(SRC, cfg.src));
  const root = doc.getRoot();
  const scene = root.listScenes()[0];
  for (const node of root.listNodes()) if (cfg.dropNodes.test(node.getName())) node.dispose();
  // modelos sem nome nos nós (Tracker): interior, placas e emblemas saem pelo material
  if (cfg.dropMaterials) {
    for (const mesh of root.listMeshes()) {
      for (const prim of mesh.listPrimitives()) if (cfg.dropMaterials.test(prim.getMaterial()?.getName() ?? "")) prim.dispose();
    }
  }

  // normalização: escala, meia-volta em y quando a frente vem em -z, chão em 0, centro em x/z
  const b = sceneBounds(doc);
  const s = cfg.scale;
  const sign = cfg.turn ? -1 : 1;
  const center = [(b.min[0] + b.max[0]) / 2, b.min[1], (b.min[2] + b.max[2]) / 2];
  const toNorm = ([x, y, z]) => [sign * (x - center[0]) * s, (y - center[1]) * s, sign * (z - center[2]) * s];
  const dropped = dropParts(doc, cfg.dropParts, cfg.cuts ?? [], toNorm);
  const car = doc
    .createNode(key)
    .setScale([s, s, s])
    .setRotation(cfg.turn ? [0, 1, 0, 0] : [0, 0, 0, 1])
    .setTranslation(toNorm([0, 0, 0]));
  for (const child of scene.listChildren()) {
    scene.removeChild(child);
    car.addChild(child);
  }
  scene.addChild(car);
  for (const patch of cfg.patches ?? []) addPatch(doc, patch);

  for (const m of root.listMaterials()) {
    m.setExtension("KHR_materials_transmission", null);
    // vidro da Ranger vem metálico e com textura translúcida: refletia o estúdio e mostrava o carro oco
    if (cfg.glass.includes(m.getName())) {
      m.setBaseColorFactor([0.02, 0.025, 0.03, 0.88]).setBaseColorTexture(null);
      m.setMetallicFactor(0).setMetallicRoughnessTexture(null);
    }
  }
  const names = new Set(root.listMaterials().map((m) => m.getName()));
  for (const n of [...cfg.paint, ...cfg.glass]) if (!names.has(n)) throw new Error(`${key}: material ${n} não existe`);

  const tmp = join(mkdtempSync(join(tmpdir(), "car3d-")), `${key}.glb`);
  await io.write(tmp, doc);
  const out = new URL(`${key}.glb`, OUT).pathname;
  execFileSync(
    "npx",
    [
      "--yes",
      "@gltf-transform/cli@4.5.1",
      "optimize",
      tmp,
      out,
      "--compress", "meshopt",
      "--texture-compress", "webp",
      "--texture-size", "1024",
      "--simplify-error", String(cfg.simplifyError),
      "--palette", "false", // não fundir materiais: a lataria é achada pelo nome
      "--instance", "false",
    ],
    { stdio: "inherit" },
  );
  console.log(`${key}: ${dropped} triângulos de emblema/placa removidos`);
}

// --regions: só reescreve os regions.json (os .glb já estão em public/)
const regionsOnly = process.argv.includes("--regions");
const args = process.argv.slice(2).filter((a) => a !== "--regions");
for (const key of args.length ? args : Object.keys(MODELS)) {
  const cfg = MODELS[key];
  if (!cfg) throw new Error(`modelo desconhecido: ${key}`);
  if (!regionsOnly) await prepare(key, cfg);
  if (LANDMARKS[key]) {
    const regions = regionsFor(key, LANDMARKS[key], cfg.paint);
    writeFileSync(new URL(`regions/${key}.regions.json`, OUT), `${JSON.stringify(regions, null, 2)}\n`);
  }
}
