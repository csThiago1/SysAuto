import type { BodyType } from "./panels";

export type ModelLicense = "CC0" | "CC-BY-4.0" | "CC-BY-NC-SA-4.0" | "PLACEHOLDER";

export type CarModelEntry = {
  key: string;
  title: string;
  file: string;
  regionsFile: string;
  bodyType: BodyType;
  /** make/family em slug, como vehicle_make/vehicle_family do estado do checklist. */
  families: { make: string; family: string }[];
  bodyDefault: boolean;
  license: ModelLicense;
  author: string;
  sourceUrl: string;
  /** O que prepare-models removeu deste modelo (CC BY exige indicar as modificações). */
  changes?: string;
};

const placeholder = (bodyType: BodyType, title: string): CarModelEntry => ({
  key: `placeholder_${bodyType}`,
  title,
  file: `placeholder-${bodyType}.glb`,
  regionsFile: `placeholder-${bodyType}.regions.json`,
  bodyType,
  families: [],
  bodyDefault: false,
  license: "PLACEHOLDER",
  author: "",
  sourceUrl: "",
});

const PLACEHOLDERS: Record<BodyType, CarModelEntry> = {
  hatch: placeholder("hatch", "Hatch (provisório)"),
  sedan: placeholder("sedan", "Sedã (provisório)"),
  suv: placeholder("suv", "SUV (provisório)"),
  pickup: placeholder("pickup", "Picape (provisório)"),
  van: placeholder("van", "Van (provisório)"),
};

const DDIAZ = "Ddiaz Design";

/**
 * Catálogo de modelos 3D: os reais antes dos provisórios. A ordem importa no padrão da carroceria
 * (o primeiro `bodyDefault` permitido vence): Virtus (NC) antes do Onix (CC BY), para quem não pode NC
 * cair no Onix. Título, autor, licença e link vêm do `asset.extras` de cada .glb (Sketchfab).
 */
export const CAR_MODELS: CarModelEntry[] = [
  {
    key: "polo",
    title: "2024 Volkswagen Polo 170 TSI",
    file: "polo.glb",
    regionsFile: "polo.regions.json",
    bodyType: "hatch",
    families: [{ make: "volkswagen", family: "polo" }],
    bodyDefault: true,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2024-volkswagen-polo-170-tsi-ec0f4dfd1ca84a859725e4002e9cf120",
    changes: "interior, emblemas e placas removidos",
  },
  {
    key: "virtus",
    title: "2024 Volkswagen Virtus TSI",
    file: "virtus.glb",
    regionsFile: "virtus.regions.json",
    bodyType: "sedan",
    families: [{ make: "volkswagen", family: "virtus" }],
    bodyDefault: true,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2024-volkswagen-virtus-tsi-2678bb3bfbe1482cb6faa084674e100b",
    changes: "interior, emblemas e placas removidos",
  },
  {
    key: "onix",
    title: "chevrolet onix",
    file: "onix.glb",
    regionsFile: "onix.regions.json",
    bodyType: "sedan", // é o Onix Plus
    // sem família: a malha é pobre, então só entra como sedã de quem não pode usar os modelos NC
    families: [],
    bodyDefault: true,
    license: "CC-BY-4.0",
    author: "uzb_rx7",
    sourceUrl: "https://sketchfab.com/3d-models/chevrolet-onix-bfd798c2695847b28ab681d42abc7056",
    changes: "gravatas, letreiro ONIX e placa traseira removidos; interior mantido",
  },
  {
    key: "spark_euv",
    title: "2026 Chevrolet Spark EUV",
    file: "spark_euv.glb",
    regionsFile: "spark_euv.regions.json",
    bodyType: "suv",
    families: [{ make: "chevrolet", family: "spark_euv" }],
    bodyDefault: false,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2026-chevrolet-spark-euv-620ce2baa45d466ca599412c3b843efc",
    changes: "interior, emblemas e placas removidos",
  },
  {
    key: "tcross",
    title: "2021 Volkswagen T-Cross 280 TSI",
    file: "tcross.glb",
    regionsFile: "tcross.regions.json",
    bodyType: "suv",
    families: [{ make: "volkswagen", family: "t_cross" }],
    bodyDefault: true,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2021-volkswagen-t-cross-280-tsi-e7a833769e774e62a6500c294cb1aea6",
    changes: "interior, emblemas e letreiros removidos",
  },
  {
    key: "tracker",
    title: "2022 Chevrolet Tracker RS 335T",
    file: "tracker.glb",
    regionsFile: "tracker.regions.json",
    bodyType: "suv",
    families: [{ make: "chevrolet", family: "tracker" }],
    bodyDefault: false,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2022-chevrolet-tracker-rs-335t-43e7378889b34e9cabf23e6f386d4b87",
    changes: "interior, emblemas, letreiros e placas removidos",
  },
  {
    key: "saveiro",
    title: "2022 Volkswagen Saveiro 1.6 Robust",
    file: "saveiro.glb",
    regionsFile: "saveiro.regions.json",
    bodyType: "pickup",
    families: [{ make: "volkswagen", family: "saveiro" }],
    bodyDefault: true,
    license: "CC-BY-NC-SA-4.0",
    author: DDIAZ,
    sourceUrl: "https://sketchfab.com/3d-models/2022-volkswagen-saveiro-16-robust-bd312f832dd64eb8acb01923b85283de",
    changes: "interior, emblemas, letreiro e placas removidos",
  },
  {
    key: "ranger",
    title: "Ford Ranger Next-Gen 2023 Sport",
    file: "ranger.glb",
    regionsFile: "ranger.regions.json",
    bodyType: "pickup",
    // as picapes médias, quase sempre cabine dupla, abrem com esta; a Saveiro segue padrão da carroceria (NC)
    families: [
      { make: "ford", family: "ranger" },
      { make: "toyota", family: "hilux" },
      { make: "chevrolet", family: "s10" },
      { make: "volkswagen", family: "amarok" },
      { make: "mitsubishi", family: "l200" },
      { make: "mitsubishi", family: "triton" },
      { make: "nissan", family: "frontier" },
      { make: "fiat", family: "toro" },
      { make: "fiat", family: "titano" },
      { make: "ram", family: "rampage" },
    ],
    bodyDefault: true,
    license: "CC-BY-4.0",
    author: "Asadawut.Kaewma",
    sourceUrl: "https://sketchfab.com/3d-models/ford-ranger-next-gen-2023-sport-e93ac097ee9a46a4a9decca9aceed03c",
    changes: "interior e emblemas removidos; nome em relevo da tampa coberto",
  },
  {
    key: "ducato",
    title: "2014 Fiat Ducato",
    file: "ducato.glb",
    regionsFile: "ducato.regions.json",
    bodyType: "van",
    families: [{ make: "fiat", family: "ducato" }],
    bodyDefault: true,
    license: "CC-BY-4.0",
    author: "razor24",
    sourceUrl: "https://sketchfab.com/3d-models/2014-fiat-ducato-8a651ad182414bb0a8b6c6d8d5bd7c01",
    changes: "interior e emblemas removidos",
  },
  ...Object.values(PLACEHOLDERS),
];

export const LICENSE_LABELS: Record<Exclude<ModelLicense, "PLACEHOLDER">, string> = {
  CC0: "CC0 1.0",
  "CC-BY-4.0": "CC BY 4.0",
  "CC-BY-NC-SA-4.0": "CC BY-NC-SA 4.0",
};

export const LICENSE_URLS: Record<Exclude<ModelLicense, "PLACEHOLDER">, string> = {
  CC0: "https://creativecommons.org/publicdomain/zero/1.0/",
  "CC-BY-4.0": "https://creativecommons.org/licenses/by/4.0/",
  "CC-BY-NC-SA-4.0": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
};

/** Família → padrão da carroceria → provisório, pulando NC quando o tenant não pode. */
export function resolveCarModel(
  q: { make: string | null; family: string | null; bodyType: BodyType; allowNc: boolean },
  catalog: CarModelEntry[] = CAR_MODELS,
): CarModelEntry {
  const allowed = catalog.filter((e) => q.allowNc || e.license !== "CC-BY-NC-SA-4.0");
  // a carroceria escolhida manda: o modelo da família só entra se for dessa carroceria (o Onix do catálogo
  // é o sedã; num Onix hatch abre o hatch padrão)
  const byFamily = allowed.find(
    (e) => e.bodyType === q.bodyType && e.families.some((f) => f.make === q.make && f.family === q.family),
  );
  return (
    byFamily ??
    allowed.find((e) => e.bodyDefault && e.bodyType === q.bodyType) ??
    PLACEHOLDERS[q.bodyType]
  );
}

export function creditLine(e: CarModelEntry): string | null {
  if (e.license === "PLACEHOLDER") return null;
  return `${e.title} · ${e.author} · ${LICENSE_LABELS[e.license]}`;
}
