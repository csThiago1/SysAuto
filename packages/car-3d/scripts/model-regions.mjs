// Caixas das peças dos modelos definitivos, derivadas de medidas de cada .glb já normalizado
// (metro, frente +z, esquerda +x, chão em y = 0). Usado por prepare-models.mjs.
//
// Medidas do lado esquerdo (+x); o direito é o espelho. Origem dos números: nós com nome (portas,
// para-brisa, vidro traseiro, tampa, faróis, lanternas, rodas, retrovisor) no Polo, Virtus e Spark EUV;
// no Onix (sem nomes úteis), as malhas por material (vidro, luzes, rodas) e o bounding box do carro.
// Ajuste fino feito na tela /dev/car-3d volta para cá.
//
// Precedência de panelAt: a caixa de menor volume vence. As grandes (capô, teto, portas, laterais,
// para-choques) se repartem quase sem sobrepor; as pequenas (faróis, lanternas, grade, retrovisores,
// rodas, colunas A, vidros em degraus) ficam por cima.

const PAD = 0.03;
const round = (n) => Math.round(n * 1000) / 1000;

const box = ([x0, x1], [y0, y1], [z0, z1]) => ({
  center: [round((x0 + x1) / 2), round((y0 + y1) / 2), round((z0 + z1) / 2)],
  size: [round(x1 - x0), round(y1 - y0), round(z1 - z0)],
});
const grow = ([x, y, z], d = PAD) => box([x[0] - d, x[1] + d], [y[0] - d, y[1] + d], [z[0] - d, z[1] + d]);
const mirror = (b) => ({ center: [-b.center[0], b.center[1], b.center[2]], size: b.size });
const pair = (panels, base, boxes) => {
  panels[`${base}_e`] = boxes;
  panels[`${base}_d`] = boxes.map(mirror);
};

/**
 * Degraus que seguem um vidro inclinado (para-brisa, vidro traseiro, coluna A): `low` e `high` são
 * [z, y] das pontas da linha; cada degrau cobre uma faixa de altura e a faixa de z da linha nela.
 */
function steps(xRange, low, high, n, pad, zShift = [0, 0]) {
  const out = [];
  for (let i = 0; i < n; i++) {
    const [za, zb] = [i / n, (i + 1) / n].map((t) => low[0] + (high[0] - low[0]) * t);
    const [ya, yb] = [i / n, (i + 1) / n].map((t) => low[1] + (high[1] - low[1]) * t);
    out.push(box(xRange, [ya - pad, yb + pad], [Math.min(za, zb) - pad + zShift[0], Math.max(za, zb) + pad + zShift[1]]));
  }
  return out;
}

export function regionsFor(key, m, paintMaterials) {
  const { hw, roof, zF, zR, wheel, lid } = m;
  const top = roof - m.roofBand; // abaixo: portas e laterais; acima: teto
  const side = [hw - m.sideDepth, hw + 0.08];
  const archF = wheel.front + wheel.r + PAD;
  const archR = wheel.rear - wheel.r - PAD;
  const hood = [m.bumperF, m.windshield.base[1] + m.cowl];
  const p = {};

  p.parachoque_diant = [box([-hw - 0.08, hw + 0.08], [0, m.bumperF], [archF, zF + 0.06])];
  p.parachoque_tras = [box([-hw - 0.08, hw + 0.08], [0, m.bumperR], [zR - 0.06, archR])];
  p.capo = [box([-m.hoodX, m.hoodX], hood, [m.windshield.base[0], zF + 0.06])];
  pair(p, "paralama_diant", [
    box([m.hoodX, hw + 0.08], [0.05, hood[1]], [m.doors.front[1], archF]),
    box([m.hoodX, hw + 0.08], hood, [archF, zF + 0.06]),
  ]);

  pair(p, "porta_diant", [box(side, [m.doorBottom, top], m.doors.front)]);
  pair(p, "soleira", [box(side, [0.05, m.doorBottom], [archR + 2 * (wheel.r + PAD), archF - 2 * (wheel.r + PAD)])]);
  if (m.bed) {
    // picape: atrás da última porta, o resto da cabine e a lateral da caçamba (só a casca; por dentro é caçamba)
    const bedSide = [hw - 0.12, hw + 0.08];
    if (m.doors.rear) pair(p, "porta_tras", [box(side, [m.doorBottom, top], m.doors.rear)]); // cabine dupla
    pair(p, "lateral_tras", [
      box(side, [0.05, top], [m.bed.z[1], (m.doors.rear ?? m.doors.front)[0]]),
      box(bedSide, [0.05, m.bed.top + 0.04], [zR - 0.06, m.bed.z[1]]),
    ]);
    p.cacamba = [box([-bedSide[0], bedSide[0]], [m.bed.floor - 0.03, m.bed.top + 0.04], m.bed.z)];
    // parede da cabine virada para a caçamba, abaixo do piso dela (pintura que só se vê pelo vão)
    if (m.bed.wall) p.cacamba.push(box([-side[0], side[0]], m.bed.wall.y, m.bed.wall.z));
  } else if (m.slide) {
    // van: a corrediça é só do lado direito (-x); à esquerda a lateral vai até a porta da frente
    p.lateral_tras_e = [box(side, [0.05, top], [zR - 0.06, m.doors.front[0]])];
    p.lateral_tras_d = [mirror(box(side, [0.05, top], [zR - 0.06, m.slide[0]]))];
    p.porta_lateral_corredica = [mirror(box(side, [m.doorBottom, top], m.slide))];
  } else {
    pair(p, "porta_tras", [box(side, [m.doorBottom, top], m.doors.rear)]);
    // atrás da porta traseira: sobre a roda e, mais atrás, só por fora da tampa (coluna C incluída)
    const behind = Math.max(archR, lid.z[1]);
    pair(p, "lateral_tras", [
      box(side, [0.05, top], [behind, m.doors.rear[0]]),
      box([lid.x + 0.01, hw + 0.08], [m.bumperR, top], [zR - 0.06, behind]),
    ]);
  }

  p.teto = [box([-hw + 0.1, hw - 0.1], [top, roof + 0.16], m.roofZ)]; // + barras e antena
  p.tampa_tras = [grow([[-lid.x, lid.x], lid.y, lid.z])];

  const ws = m.windshield;
  p.parabrisa = steps([-ws.x, ws.x], ws.base, ws.top, 4, 0.07);
  const rg = m.rearGlass;
  p.vidro_tras = steps([-rg.x, rg.x], rg.base, rg.top, 3, 0.07);
  // coluna A: degraus na borda do para-brisa, um pouco para trás dele (onde começa o vidro da porta)
  pair(p, "coluna_a", steps([ws.x - 0.07, ws.x + 0.12], ws.base, ws.top, 4, 0.03, [-0.14, 0]));

  pair(p, "retrovisor", m.mirror.map((b) => grow(b)));
  pair(p, "farol", m.headlight.map((b) => grow(b, 0.02)));
  pair(p, "lanterna", m.taillight.map((b) => grow(b, 0.02)));
  p.grade = m.grille.map((g) => grow(g, 0.02));
  // para dentro, a caixa da roda pega também a caixa de roda (forro do para-lama)
  const tire = (z) => [box([wheel.x[0] - 0.12, wheel.x[1] + PAD], [-PAD, 2 * wheel.r + PAD], [z - wheel.r - PAD, z + wheel.r + PAD])];
  pair(p, "roda_diant", tire(wheel.front));
  pair(p, "roda_tras", tire(wheel.rear));

  return { model: key, paintMaterials, panels: p };
}

/**
 * hw: meia largura da lataria (sem retrovisor); roof: topo do teto; roofBand: altura da faixa do teto;
 * zF/zR: frente e traseira; sideDepth: profundidade das caixas laterais; wheel: raio, faixa x do pneu
 * esquerdo e z dos eixos; doorBottom: base das portas; doors: z [traseira, dianteira] de cada porta;
 * bumperF/bumperR: topo dos para-choques; hoodX: meia largura do capô; cowl: quanto o capô sobe acima
 * da base do para-brisa; windshield/rearGlass: meia largura e [z, y] da base e do topo; lid: tampa
 * traseira (meia largura, y, z); roofZ: z do teto; headlight/taillight/mirror: listas de caixas do lado
 * esquerdo; grille: caixas da grade. Picape: bed (z, piso e borda da caçamba); doors.rear só na cabine dupla. Van: slide (z da
 * corrediça, lado direito), sem doors.rear.
 */
export const LANDMARKS = {
  polo: {
    hw: 0.87,
    roof: 1.437,
    roofBand: 0.13,
    zF: 2.04,
    zR: -2.04,
    sideDepth: 0.32,
    wheel: { r: 0.298, x: [0.631, 0.822], front: 1.212, rear: -1.35 },
    doorBottom: 0.27,
    doors: { front: [-0.34, 0.76], rear: [-1.216, -0.34] },
    bumperF: 0.584,
    bumperR: 0.646,
    hoodX: 0.66,
    cowl: 0.12,
    windshield: { x: 0.717, base: [1.065, 0.926], top: [0.204, 1.344] },
    rearGlass: { x: 0.631, base: [-1.89, 1.014], top: [-1.469, 1.306] },
    lid: { x: 0.638, y: [0.646, 1.38], z: [-1.967, -1.383] },
    roofZ: [-1.47, 0.24],
    headlight: [[[0.416, 0.797], [0.584, 0.748], [1.532, 1.918]]],
    taillight: [[[0.506, 0.77], [0.744, 0.968], [-1.9, -1.603]]],
    mirror: [[[0.8, 0.982], [0.966, 1.068], [0.474, 0.618]]],
    grille: [
      [[-0.396, 0.396], [0.6, 0.74], [1.85, 2.04]],
      [[-0.339, 0.339], [0.222, 0.476], [1.747, 1.884]],
    ],
  },
  virtus: {
    hw: 0.87,
    roof: 1.505,
    roofBand: 0.13,
    zF: 2.285,
    zR: -2.285,
    sideDepth: 0.32,
    wheel: { r: 0.33, x: [0.638, 0.845], front: 1.403, rear: -1.249 },
    doorBottom: 0.34,
    doors: { front: [-0.15, 0.92], rear: [-1.113, -0.15] },
    bumperF: 0.66,
    bumperR: 0.675,
    hoodX: 0.66,
    cowl: 0.12,
    windshield: { x: 0.705, base: [1.256, 0.991], top: [0.395, 1.409] },
    rearGlass: { x: 0.605, base: [-1.822, 1.159], top: [-1.066, 1.413] },
    lid: { x: 0.627, y: [0.675, 1.177], z: [-2.217, -1.445] },
    roofZ: [-1.09, 0.42],
    headlight: [[[0.431, 0.798], [0.677, 0.855], [1.728, 2.179]]],
    // lanterna na lataria e o pedaço dela na tampa
    taillight: [
      [[0.572, 0.78], [0.838, 0.989], [-2.142, -1.725]],
      [[0.335, 0.579], [0.849, 0.988], [-2.193, -2.112]],
    ],
    mirror: [[[0.75, 0.989], [0.952, 1.153], [0.528, 0.938]]],
    grille: [
      [[-0.449, 0.449], [0.612, 0.801], [2.089, 2.28]],
      [[-0.328, 0.328], [0.286, 0.54], [2.01, 2.148]],
    ],
  },
  onix: {
    hw: 0.92,
    roof: 1.567,
    roofBand: 0.13,
    zF: 2.367,
    zR: -2.367,
    sideDepth: 0.32,
    wheel: { r: 0.335, x: [0.679, 0.924], front: 1.476, rear: -1.287 },
    doorBottom: 0.27,
    doors: { front: [-0.11, 0.98], rear: [-1.177, -0.11] },
    bumperF: 0.67,
    bumperR: 0.697,
    hoodX: 0.7,
    cowl: 0.12,
    windshield: { x: 0.75, base: [1.346, 0.955], top: [0.45, 1.49] },
    rearGlass: { x: 0.766, base: [-1.826, 1.114], top: [-1.0, 1.49] },
    lid: { x: 0.643, y: [0.697, 1.208], z: [-2.32, -1.792] },
    roofZ: [-1.05, 0.5],
    headlight: [[[0.494, 0.832], [0.673, 0.874], [1.691, 2.192]]],
    taillight: [[[0.401, 0.777], [0.932, 1.063], [-2.275, -2.016]]],
    mirror: [[[0.8, 1.088], [1.06, 1.163], [0.722, 0.931]]],
    grille: [[[-0.5, 0.5], [0.33, 0.8], [2.1, 2.37]]],
  },
  spark_euv: {
    hw: 0.876,
    roof: 1.607,
    roofBand: 0.13,
    zF: 2.005,
    zR: -2.005,
    sideDepth: 0.32,
    wheel: { r: 0.327, x: [0.64, 0.872], front: 1.269, rear: -1.292 },
    doorBottom: 0.36,
    doors: { front: [-0.21, 0.845], rear: [-1.193, -0.21] },
    bumperF: 0.75,
    bumperR: 0.673,
    hoodX: 0.7,
    cowl: 0.12,
    windshield: { x: 0.752, base: [1.091, 1.076], top: [0.24, 1.575] },
    rearGlass: { x: 0.618, base: [-1.927, 1.186], top: [-1.773, 1.565] },
    lid: { x: 0.622, y: [0.673, 1.566], z: [-1.999, -1.764] },
    roofZ: [-1.8, 0.26],
    headlight: [[[0.38, 0.692], [0.757, 0.971], [1.78, 1.9]]],
    taillight: [[[0.61, 0.724], [0.497, 1.053], [-1.918, -1.848]]],
    mirror: [[[0.86, 1.03], [1.08, 1.26], [0.48, 0.78]]],
    grille: [
      [[-0.38, 0.38], [0.757, 0.971], [1.85, 2.005]],
      [[-0.346, 0.346], [0.242, 0.641], [1.85, 2.0]],
    ],
  },
  tcross: {
    hw: 0.876,
    roof: 1.523,
    roofBand: 0.13,
    zF: 2.108,
    zR: -2.108,
    sideDepth: 0.32,
    wheel: { r: 0.3335, x: [0.64, 0.854], front: 1.272, rear: -1.375 },
    doorBottom: 0.28,
    doors: { front: [-0.29, 0.8], rear: [-1.31, -0.29] },
    bumperF: 0.7,
    bumperR: 0.62,
    hoodX: 0.68,
    cowl: 0.12,
    windshield: { x: 0.704, base: [1.13, 0.987], top: [0.28, 1.445] },
    rearGlass: { x: 0.653, base: [-1.943, 1.105], top: [-1.62, 1.397] },
    lid: { x: 0.654, y: [0.62, 1.47], z: [-2.03, -1.465] },
    roofZ: [-1.55, 0.36],
    headlight: [[[0.38, 0.82], [0.674, 0.868], [1.535, 1.992]]],
    taillight: [[[0.45, 0.8], [0.827, 1.041], [-1.99, -1.67]]],
    mirror: [[[0.787, 1.025], [1.065, 1.198], [0.467, 0.68]]],
    grille: [
      [[-0.4, 0.4], [0.69, 0.86], [1.95, 2.11]],
      [[-0.6, 0.6], [0.25, 0.6], [1.9, 2.11]],
    ],
  },
  tracker: {
    hw: 0.893,
    roof: 1.58,
    roofBand: 0.13,
    zF: 2.159,
    zR: -2.159,
    sideDepth: 0.32,
    wheel: { r: 0.322, x: [0.66, 0.872], front: 1.263, rear: -1.307 },
    doorBottom: 0.3,
    doors: { front: [-0.26, 0.825], rear: [-1.245, -0.26] },
    bumperF: 0.74,
    bumperR: 0.7,
    hoodX: 0.68,
    cowl: 0.12,
    windshield: { x: 0.708, base: [1.152, 1.031], top: [0.25, 1.481] },
    rearGlass: { x: 0.604, base: [-2.012, 1.151], top: [-1.65, 1.432] },
    lid: { x: 0.665, y: [0.706, 1.523], z: [-2.089, -1.553] },
    roofZ: [-1.55, 0.3],
    headlight: [[[0.4, 0.85], [0.742, 0.909], [1.552, 2.0]]],
    // lanterna na lataria e o pedaço dela na tampa
    taillight: [
      [[0.56, 0.82], [1.03, 1.2], [-1.94, -1.6]],
      [[0.3, 0.65], [1.034, 1.183], [-2.01, -1.865]],
    ],
    mirror: [[[0.808, 1.045], [1.123, 1.23], [0.535, 0.724]]],
    grille: [
      [[-0.4, 0.4], [0.78, 0.88], [1.95, 2.16]],
      [[-0.62, 0.62], [0.42, 0.78], [1.9, 2.16]],
    ],
  },
  // o modelo fica 1,1 cm para a direita do centro (retrovisor esquerdo mais saliente); as medidas são a média
  saveiro: {
    hw: 0.845,
    roof: 1.465,
    roofBand: 0.13,
    zF: 2.239,
    zR: -2.239,
    sideDepth: 0.32,
    wheel: { r: 0.2975, x: [0.61, 0.83], front: 1.431, rear: -1.3215 },
    doorBottom: 0.27,
    doors: { front: [-0.259, 1.022] },
    bed: { z: [-1.98, -0.37], floor: 0.5, top: 1.07 },
    bumperF: 0.62,
    bumperR: 0.63,
    hoodX: 0.64,
    cowl: 0.12,
    windshield: { x: 0.634, base: [1.273, 0.97], top: [0.459, 1.371] },
    rearGlass: { x: 0.615, base: [-0.315, 1.06], top: [-0.369, 1.412] },
    lid: { x: 0.6, y: [0.53, 1.1], z: [-2.18, -1.98] },
    roofZ: [-0.37, 0.48],
    headlight: [[[0.4, 0.76], [0.605, 0.81], [1.7, 2.16]]],
    taillight: [[[0.6, 0.8], [0.714, 0.983], [-2.12, -1.95]]],
    mirror: [[[0.8, 0.95], [0.93, 1.08], [0.78, 0.98]]],
    grille: [
      [[-0.42, 0.42], [0.62, 0.78], [2.05, 2.24]],
      [[-0.35, 0.35], [0.28, 0.4], [2.1, 2.24]],
    ],
  },
  // cabine dupla; as rodas da frente vêm esterçadas, daí a faixa x larga do pneu
  ranger: {
    hw: 0.93,
    roof: 1.746,
    roofBand: 0.13,
    zF: 2.648,
    zR: -2.648,
    sideDepth: 0.32,
    wheel: { r: 0.39, x: [0.6, 0.99], front: 1.742, rear: -1.414 },
    doorBottom: 0.48,
    doors: { front: [0.05, 1.1], rear: [-0.8, 0.05] },
    bed: { z: [-2.44, -0.9], floor: 0.72, top: 1.24, wall: { y: [0.38, 0.72], z: [-0.92, -0.8] } },
    bumperF: 0.78,
    bumperR: 0.66,
    hoodX: 0.72,
    cowl: 0.12,
    windshield: { x: 0.72, base: [1.425, 1.195], top: [0.576, 1.665] },
    rearGlass: { x: 0.62, base: [-0.945, 1.31], top: [-0.898, 1.652] },
    lid: { x: 0.7, y: [0.7, 1.27], z: [-2.6, -2.44] },
    roofZ: [-0.91, 0.59],
    headlight: [[[0.44, 0.81], [0.806, 1.1], [2.17, 2.525]]],
    taillight: [[[0.72, 0.852], [0.85, 1.245], [-2.558, -2.346]]],
    mirror: [[[0.84, 1.072], [1.23, 1.405], [0.797, 0.956]]],
    grille: [[[-0.6, 0.6], [0.82, 1.1], [2.45, 2.65]]],
  },
  // furgão sem vidro traseiro: a caixa do vidro fica na metade de cima das portas de trás
  ducato: {
    hw: 1.04,
    roof: 2.245,
    roofBand: 0.15,
    zF: 2.5,
    zR: -2.5,
    sideDepth: 0.3,
    wheel: { r: 0.3505, x: [0.771, 1.025], front: 1.5425, rear: -1.4605 },
    doorBottom: 0.4,
    doors: { front: [0.18, 1.25] },
    slide: [-1.07, 0.18],
    bumperF: 0.98,
    bumperR: 0.48,
    hoodX: 0.8,
    cowl: 0.12,
    windshield: { x: 0.9, base: [1.95, 1.33], top: [1.25, 2.05] },
    rearGlass: { x: 0.6, base: [-2.42, 1.45], top: [-2.4, 1.95] },
    lid: { x: 0.82, y: [0.45, 2.1], z: [-2.46, -2.36] },
    roofZ: [-2.35, 1.2],
    headlight: [[[0.55, 0.95], [1.0, 1.244], [1.8, 2.315]]],
    taillight: [[[0.84, 1.03], [0.868, 1.419], [-2.39, -2.29]]],
    mirror: [[[1.05, 1.254], [1.28, 1.62], [1.2, 1.35]]],
    grille: [[[-0.5, 0.5], [0.7, 0.95], [2.3, 2.5]]],
  },
};
