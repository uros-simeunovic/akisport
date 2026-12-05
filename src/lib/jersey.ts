export type JerseyPattern = "jednobojni" | "pruge" | "dijagonala" | "polja"

export type JerseyDesign = {
  pattern: JerseyPattern
  primary: string
  secondary: string
  name: string
  number: string
  /** a ready-made design (see jersey-designs.ts); null when the pattern above is used */
  preset: string | null
}

export const jerseyPatterns: { id: JerseyPattern; label: string }[] = [
  { id: "jednobojni", label: "Jednobojni" },
  { id: "pruge", label: "Pruge" },
  { id: "dijagonala", label: "Dijagonala" },
  { id: "polja", label: "Dva polja" },
]

export const jerseyColors: { hex: string; label: string }[] = [
  { hex: "#f26b21", label: "Narandžasta" },
  { hex: "#c8102e", label: "Crvena" },
  { hex: "#7a1f2b", label: "Bordo" },
  { hex: "#f2c230", label: "Žuta" },
  { hex: "#0f7b3d", label: "Zelena" },
  { hex: "#6cace4", label: "Nebo plava" },
  { hex: "#1d4ed8", label: "Plava" },
  { hex: "#1b2a4a", label: "Teget" },
  { hex: "#1c1b1f", label: "Crna" },
  { hex: "#f3f1ec", label: "Bela" },
]

export const defaultJerseyDesign: JerseyDesign = {
  pattern: "jednobojni",
  primary: "#f26b21",
  secondary: "#1c1b1f",
  name: "Jovanović",
  number: "9",
  preset: null,
}

export function colorLabel(hex: string) {
  return jerseyColors.find((c) => c.hex === hex)?.label ?? hex
}

function luminance(hex: string) {
  const n = parseInt(hex.slice(1), 16)
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map((c) => {
    const s = c / 255
    return s <= 0.04045 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

/** Readable text color (light or dark) for a given background color. */
export const textOn = (bg: string) => (luminance(bg) < 0.3 ? "#f6f4ef" : "#1c1b1f")
