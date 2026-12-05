import { textOn, type JerseyDesign } from "@/lib/jersey"
import { ATLAS_CM, hems, landmarks, pieces, type PieceName } from "@/lib/jersey-3d-layout"

/*
 * Paints a jersey design into the texture atlas of the 3D model. Everything is drawn per
 * pattern piece in centimeters (see jersey-3d-layout.ts), so the layout matches the cut pieces
 * and a design drawn here could also be exported for sublimation print.
 */

export const ATLAS_SIZE = 2048
const K = ATLAS_SIZE / ATLAS_CM // px per cm

type Ctx = CanvasRenderingContext2D

/** Run `draw` with the canvas set up in a piece's coordinates (cm, y up), clipped to the piece. */
function onPiece(ctx: Ctx, piece: PieceName, draw: (w: number, h: number) => void) {
  const { atlas, size } = pieces[piece]
  ctx.save()
  ctx.translate(atlas[0] * K, (ATLAS_CM - atlas[1]) * K)
  ctx.scale(K, -K)
  ctx.beginPath()
  // a little margin so texture filtering at the cut edges never picks up a neighbor; sleeves
  // also cover their hem allowance below y = 0
  const below = piece.startsWith("sleeve") ? hems.sleeve + 0.5 : 0.5
  ctx.rect(-0.5, -below, size[0] + 1, size[1] + below + 0.5)
  ctx.clip()
  draw(size[0], size[1])
  ctx.restore()
}

function fill(ctx: Ctx, color: string, x: number, y: number, w: number, h: number) {
  ctx.fillStyle = color
  ctx.fillRect(x, y, w, h)
}

function band(ctx: Ctx, color: string, from: [number, number], to: [number, number], width: number) {
  ctx.strokeStyle = color
  ctx.lineWidth = width
  ctx.lineCap = "square"
  ctx.beginPath()
  ctx.moveTo(...from)
  ctx.lineTo(...to)
  ctx.stroke()
}

type Region = { from: number; to: number; bg: string }

/** Text centered at (x, y) cm with a given cap height, colored per background region. */
function text(
  ctx: Ctx,
  regions: Region[],
  value: string,
  x: number,
  y: number,
  height: number,
  maxWidth: number,
  weight: number,
  tracking = 0,
) {
  for (const r of regions) {
    ctx.save()
    ctx.beginPath()
    ctx.rect(r.from, -100, r.to - r.from, 300)
    ctx.clip()
    ctx.translate(x, y)
    ctx.scale(1, -1) // text upright in the y-up piece space
    // fonts are rasterized in px, so draw at px size and scale down
    const s = 1 / K
    ctx.scale(s, s)
    const size = height * K * 1.36 // cap height → font size for Barlow Condensed
    ctx.font = `${weight} ${size}px "Barlow Condensed", sans-serif`
    ;(ctx as Ctx & { letterSpacing?: string }).letterSpacing = `${Math.round(size * tracking)}px`
    ctx.textAlign = "center"
    ctx.textBaseline = "middle"
    ctx.lineJoin = "round"
    const dark = textOn(r.bg) === "#1c1b1f"
    ctx.lineWidth = size * 0.06
    ctx.strokeStyle = dark ? "rgba(255,255,255,0.35)" : "rgba(0,0,0,0.35)"
    ctx.strokeText(value, 0, 0, maxWidth * K)
    ctx.fillStyle = textOn(r.bg)
    ctx.fillText(value, 0, 0, maxWidth * K)
    ctx.restore()
  }
}

/** Placeholder club crest: a small shield. */
function crest(ctx: Ctx, x: number, y: number, fill: string, line: string) {
  const w = 7
  const h = 8.5
  ctx.beginPath()
  ctx.moveTo(x - w / 2, y + h / 2)
  ctx.lineTo(x + w / 2, y + h / 2)
  ctx.lineTo(x + w / 2, y - h * 0.05)
  ctx.quadraticCurveTo(x + w / 2, y - h * 0.38, x, y - h / 2)
  ctx.quadraticCurveTo(x - w / 2, y - h * 0.38, x - w / 2, y - h * 0.05)
  ctx.closePath()
  ctx.fillStyle = fill
  ctx.fill()
  ctx.lineWidth = 0.5
  ctx.strokeStyle = line
  ctx.stroke()
}

export function paintJerseyAtlas(ctx: Ctx, d: JerseyDesign) {
  const S = ATLAS_SIZE
  ctx.clearRect(0, 0, S, S)
  ctx.fillStyle = d.primary
  ctx.fillRect(0, 0, S, S)

  const P = d.primary
  const Q = d.secondary
  const other = (c: string) => (c === Q ? P : Q)
  const { armpitY, shoulderY, neckY, frontNeckDepth } = landmarks.body
  const yoke = shoulderY - 4

  // Wearer's left half in the second color ("polja"): front x > center, back x < center
  const halves = d.pattern === "polja"

  for (const piece of ["front", "back"] as const) {
    onPiece(ctx, piece, (w, h) => {
      const c = w / 2
      switch (d.pattern) {
        case "jednobojni":
          fill(ctx, Q, -1, -1, 4.5, armpitY + 1) // side panels
          fill(ctx, Q, w - 3.5, -1, 4.5, armpitY + 1)
          fill(ctx, Q, -1, yoke, w + 2, h) // shoulder yoke
          break
        case "pruge": {
          const period = 9
          for (let k = -4; k <= 4; k++) fill(ctx, Q, c + k * period - 2.1, -1, 4.2, h + 2)
          break
        }
        case "dijagonala":
          // over the wearer's left shoulder down to the right hip, on both sides
          if (piece === "front") band(ctx, Q, [w - 10, h + 4], [4, -4], 12)
          else band(ctx, Q, [10, h + 4], [w - 4, -4], 12)
          break
        case "polja":
          if (piece === "front") fill(ctx, Q, c, -1, w, h + 2)
          else fill(ctx, Q, -1, -1, c + 1, h + 2)
          break
      }
      fill(ctx, Q, -1, -1, w + 2, hems.body + 2) // hem band: 2 cm above the fold, and the allowance
    })
  }

  // Sleeves with a contrasting cuff
  for (const piece of ["sleeveR", "sleeveL"] as const) {
    const color = halves && piece === "sleeveL" ? Q : P
    onPiece(ctx, piece, (w, h) => {
      fill(ctx, color, -1, -hems.sleeve - 1, w + 2, h + hems.sleeve + 2)
      fill(ctx, other(color), -1, -hems.sleeve - 1, w + 2, hems.sleeve + 4.2) // cuff and its allowance
    })
  }

  onPiece(ctx, "collar", (w, h) => fill(ctx, d.pattern === "jednobojni" ? P : Q, -1, -1, w + 2, h + 2))

  // Front: crest on the wearer's left chest (viewer's right)
  onPiece(ctx, "front", (w) => {
    const x = w / 2 + 10
    const bg = halves ? Q : P
    crest(ctx, x, neckY - frontNeckDepth - 9, other(bg), textOn(bg))
  })

  // Back: name and number
  const number = d.number.trim()
  const name = d.name.trim().toUpperCase()
  onPiece(ctx, "back", (w) => {
    const c = w / 2
    const regions: Region[] = halves
      ? [
          { from: -1, to: c, bg: Q },
          { from: c, to: w + 1, bg: P },
        ]
      : [{ from: -1, to: w + 1, bg: P }]
    if (name) text(ctx, regions, name, c, neckY - 15, 5.5, 34, 700, 0.06)
    if (number) text(ctx, regions, number, c, neckY - 36, 22, 34, 800)
  })
}
