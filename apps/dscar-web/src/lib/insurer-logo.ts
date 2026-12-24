/** Logos conferidos em `public/insurers`, casados pelo nome da seguradora. */
const LOGOS: [RegExp, string][] = [
  [/porto/, "porto-seguro.svg"],
  [/azul/, "azul.svg"],
  [/bradesco/, "bradesco.svg"],
  [/allianz/, "allianz.svg"],
  [/hdi/, "hdi.svg"],
  [/itau/, "itau.svg"],
  [/mapfre/, "mapfre.svg"],
  [/tokio/, "tokio-marine.png"],
  [/yelum|liberty/, "yelum.svg"],
  [/zurich/, "zurich.svg"],
  [/sompo/, "sompo.png"],
  [/sancor/, "sancor.svg"],
  [/sura/, "sura.svg"],
  [/mitsui/, "mitsui-sumitomo.svg"],
  [/banco do brasil|bb seguro|brasilseg/, "bb-seguros.svg"],
]

interface Nomeada {
  logo?: string | null
  name?: string | null
  display_name?: string | null
}

/**
 * Logo da marca conhecida; para as demais, o cadastrado na seguradora; senão `null`.
 * A marca conhecida vence porque os logos cadastrados dessas seguradoras estavam ilegíveis.
 */
export function insurerLogo(insurer: Nomeada | null | undefined): string | null {
  if (!insurer) return null
  const nome = `${insurer.display_name ?? ""} ${insurer.name ?? ""}`
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
  const achado = LOGOS.find(([re]) => re.test(nome))
  return achado ? `/insurers/${achado[1]}` : insurer.logo || null
}
