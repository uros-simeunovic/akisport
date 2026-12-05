/*
 * Photo setup for the photoreal jersey preview.
 *
 * Each view is a photo of a plain white (or light grey) jersey cut out on a transparent
 * background. The design is painted in the photo's own pixel space using the regions below,
 * then multiplied with the photo so folds, shadows and fabric texture come from the photo.
 *
 * To swap in real photos: replace `src`, `width`, `height` and redraw the regions on the new
 * images (all coordinates are photo pixels, origin top-left).
 */

export type Point = [number, number]
export type Poly = Point[]

export type PhotoView = {
  src: string
  width: number
  height: number
  /** Vertical line through the middle of the torso (stripes and halves are centered on it). */
  centerX: number
  /** Torso bounding box, used for pattern extents. */
  torso: { left: number; right: number; top: number; bottom: number }
  sleeves: { left: Poly; right: Poly }
  cuffs: { left: Poly; right: Poly }
  collar: Poly
  yoke: Poly
  sidePanels: Poly[]
  hem: Poly
  /** Diagonal sash center line, only drawn when set. */
  sash?: { from: Point; to: Point; width: number }
  number?: { x: number; y: number; size: number }
  name?: { x: number; y: number; size: number; maxWidth: number }
}

const W = 1000

const mirror = (poly: Poly): Poly => poly.map(([x, y]) => [W - x, y] as Point).reverse()

const sleeveLeft: Poly = [
  [246, 284],
  [212, 292],
  [44, 478],
  [126, 596],
  [252, 548],
]
const cuffLeft: Poly = [
  [40, 476],
  [124, 600],
  [148, 573],
  [66, 455],
]
const sidePanels: Poly[] = [
  [
    [236, 300],
    [258, 300],
    [256, 1006],
    [234, 1006],
  ],
]
sidePanels.push(mirror(sidePanels[0]))

const shared = {
  width: W,
  height: 1150,
  centerX: 500,
  torso: { left: 222, right: 778, top: 160, bottom: 1046 },
  sleeves: { left: sleeveLeft, right: mirror(sleeveLeft) },
  cuffs: { left: cuffLeft, right: mirror(cuffLeft) },
  sidePanels,
  hem: [
    [210, 1008],
    [790, 1008],
    [790, 1050],
    [210, 1050],
  ] as Poly,
}

export const jerseyPhotos: { front: PhotoView; back: PhotoView } = {
  front: {
    ...shared,
    src: "/dres-foto/privremeni-front.png",
    collar: [
      [398, 160],
      [602, 160],
      [602, 192],
      [562, 236],
      [438, 236],
      [398, 192],
    ],
    yoke: [
      [196, 296],
      [240, 270],
      [404, 168],
      [596, 168],
      [760, 270],
      [804, 296],
    ],
    sash: { from: [262, 330], to: [770, 1010], width: 118 },
    number: { x: 500, y: 480, size: 130 },
  },
  back: {
    ...shared,
    src: "/dres-foto/privremeni-back.png",
    collar: [
      [398, 152],
      [602, 152],
      [602, 194],
      [398, 194],
    ],
    yoke: [
      [196, 296],
      [240, 270],
      [404, 168],
      [596, 168],
      [760, 270],
      [804, 296],
    ],
    name: { x: 500, y: 372, size: 66, maxWidth: 420 },
    number: { x: 500, y: 600, size: 320 },
  },
}
