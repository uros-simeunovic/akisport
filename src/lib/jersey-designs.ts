/*
 * Ready-made designs for the 3D jersey, made from real print files with
 * 3d/design_from_print.py. The texture is the whole print in the model's UV layout. The mask
 * marks the design's main color (red channel) and second color (green channel), so the
 * customer can recolor a ready design.
 */
import designs from "./jersey-designs.json"

export type ReadyDesign = {
  id: string
  label: string
  /** 4096 px texture, and a 2048 px one for phones */
  texture: string
  texture2k: string
  mask: string
  thumb: string
  /** the design's own colors */
  primary: string
  secondary: string
  /** linear luminance of the main color, the reference for keeping its shading when recolored */
  baseLum: number
}

/** written by `python 3d/design_from_print.py add ...` */
export const readyDesigns: ReadyDesign[] = designs

export const readyDesign = (id: string | null | undefined) => readyDesigns.find((d) => d.id === id)
