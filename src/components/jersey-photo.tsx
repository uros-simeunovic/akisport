import { useEffect, useRef, useState } from "react"
import { cn } from "@/lib/utils"
import { textOn, type JerseyDesign } from "@/lib/jersey"
import { jerseyPhotos, type PhotoView, type Poly } from "@/lib/jersey-photos"

/*
 * Photoreal jersey preview. The design is painted in photo space, then a small WebGL shader
 * multiplies it with a photo of a plain white jersey: the photo supplies folds, shadows and
 * fabric texture, and its brightness gradient slightly warps the design so stripes and
 * numbers follow the folds (the same trick as a displacement map in a mockup template).
 */

type Side = "front" | "back"

/* ---------- design painter ---------- */

function fillPoly(ctx: CanvasRenderingContext2D, poly: Poly) {
  ctx.beginPath()
  poly.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)))
  ctx.closePath()
  ctx.fill()
}

function paintDesign(ctx: CanvasRenderingContext2D, view: PhotoView, side: Side, d: JerseyDesign) {
  const { width: W, height: H, centerX, torso } = view
  ctx.clearRect(0, 0, W, H)
  ctx.fillStyle = d.primary
  ctx.fillRect(0, 0, W, H)

  // On the back the garment is mirrored: the half that is on the viewer's right
  // from the front is on the viewer's left from behind.
  const secondaryOnRight = side === "front"
  const regions: { x: number; w: number; bg: string }[] = [{ x: 0, w: W, bg: d.primary }]

  ctx.fillStyle = d.secondary
  switch (d.pattern) {
    case "jednobojni":
      fillPoly(ctx, view.yoke)
      view.sidePanels.forEach((p) => fillPoly(ctx, p))
      break
    case "pruge": {
      const period = (torso.right - torso.left) / 6.5
      const stripe = period * 0.46
      for (let k = -5; k <= 5; k++) {
        ctx.fillRect(centerX + k * period - stripe / 2, 0, stripe, H)
      }
      break
    }
    case "dijagonala":
      if (view.sash) {
        const { from, to, width } = view.sash
        ctx.save()
        ctx.lineWidth = width
        ctx.lineCap = "butt"
        ctx.strokeStyle = d.secondary
        ctx.beginPath()
        ctx.moveTo(from[0] - (to[0] - from[0]) * 0.3, from[1] - (to[1] - from[1]) * 0.3)
        ctx.lineTo(to[0] + (to[0] - from[0]) * 0.1, to[1] + (to[1] - from[1]) * 0.1)
        ctx.stroke()
        ctx.restore()
      }
      break
    case "polja":
      if (secondaryOnRight) ctx.fillRect(centerX, 0, W - centerX, H)
      else ctx.fillRect(0, 0, centerX, H)
      regions.length = 0
      regions.push(
        { x: 0, w: centerX, bg: secondaryOnRight ? d.primary : d.secondary },
        { x: centerX, w: W - centerX, bg: secondaryOnRight ? d.secondary : d.primary }
      )
      break
  }

  // Sleeves and trims
  for (const which of ["left", "right"] as const) {
    const halves = d.pattern === "polja" && (which === "right") === secondaryOnRight
    const sleeve = halves ? d.secondary : d.primary
    ctx.fillStyle = sleeve
    fillPoly(ctx, view.sleeves[which])
    ctx.fillStyle = sleeve === d.secondary ? d.primary : d.secondary
    fillPoly(ctx, view.cuffs[which])
  }
  ctx.fillStyle = d.pattern === "jednobojni" ? d.primary : d.secondary
  fillPoly(ctx, view.collar)
  ctx.fillStyle = d.secondary
  fillPoly(ctx, view.hem)

  // Name and number, colored per background region so they stay readable
  ctx.textAlign = "center"
  ctx.textBaseline = "middle"
  ctx.lineJoin = "round"
  const drawText = (text: string, x: number, y: number, font: string, maxWidth: number, stroke: number) => {
    ctx.font = font
    for (const r of regions) {
      ctx.save()
      ctx.beginPath()
      ctx.rect(r.x, 0, r.w, H)
      ctx.clip()
      ctx.lineWidth = stroke
      ctx.strokeStyle = textOn(r.bg) === "#1c1b1f" ? "rgba(255,255,255,0.35)" : "rgba(0,0,0,0.35)"
      ctx.strokeText(text, x, y, maxWidth)
      ctx.fillStyle = textOn(r.bg)
      ctx.fillText(text, x, y, maxWidth)
      ctx.restore()
    }
  }
  const number = d.number.trim()
  const name = d.name.trim().toUpperCase()
  if (view.number && number) {
    const { x, y, size } = view.number
    drawText(number, x, y, `800 ${size}px "Barlow Condensed", sans-serif`, size * 1.6, size * 0.05)
  }
  if (view.name && name) {
    const { x, y, size, maxWidth } = view.name
    const spaced = ctx as CanvasRenderingContext2D & { letterSpacing?: string }
    spaced.letterSpacing = `${Math.round(size * 0.06)}px`
    drawText(name, x, y, `700 ${size}px "Barlow Condensed", sans-serif`, maxWidth, size * 0.08)
    spaced.letterSpacing = "0px"
  }
}

/* ---------- WebGL compositor ---------- */

const VERT = `
attribute vec2 aPos;
varying vec2 vUv;
void main() {
  vUv = aPos * 0.5 + 0.5;
  gl_Position = vec4(aPos, 0.0, 1.0);
}`

const FRAG = `
precision highp float;
varying vec2 vUv;
uniform sampler2D uPhoto;
uniform sampler2D uDesign;
uniform sampler2D uBlur;
uniform vec2 uTexel;
uniform float uWhite;
uniform float uWarp;

vec3 toLinear(vec3 c) { return pow(c, vec3(2.2)); }
vec3 toSrgb(vec3 c) { return pow(c, vec3(1.0 / 2.2)); }
float lum(vec2 uv) { return dot(toLinear(texture2D(uPhoto, uv).rgb), vec3(0.2126, 0.7152, 0.0722)); }
// Folds only: a blurred copy of the photo, so fine fabric texture does not jitter the design
float fold(vec2 uv) { return dot(toLinear(texture2D(uBlur, uv).rgb), vec3(0.2126, 0.7152, 0.0722)); }

void main() {
  vec4 photo = texture2D(uPhoto, vUv);
  if (photo.a < 0.004) { gl_FragColor = vec4(0.0); return; }

  // Brightness gradient of the blurred photo acts as a displacement map
  vec2 o = uTexel * 8.0;
  vec2 grad = vec2(fold(vUv + vec2(o.x, 0.0)) - fold(vUv - vec2(o.x, 0.0)),
                   fold(vUv + vec2(0.0, o.y)) - fold(vUv - vec2(0.0, o.y)));
  vec3 design = toLinear(texture2D(uDesign, vUv + grad * uWarp).rgb);

  float shade = lum(vUv) / uWhite;               // ~1.0 on lit fabric
  vec3 col = design * min(shade, 1.0);            // folds and shadows from the photo
  col += max(shade - 1.0, 0.0) * 0.7;             // keep the photo's brightest highlights
  col += 0.03 * shade * shade * (1.0 - design);   // soft sheen so dark colors still read as fabric

  gl_FragColor = vec4(toSrgb(col) * photo.a, photo.a);
}`

function createCompositor(canvas: HTMLCanvasElement, photo: HTMLImageElement) {
  const gl = canvas.getContext("webgl", { premultipliedAlpha: true, alpha: true, antialias: false })
  if (!gl) return null

  const shader = (type: number, src: string) => {
    const s = gl.createShader(type)!
    gl.shaderSource(s, src)
    gl.compileShader(s)
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) ?? "shader")
    return s
  }
  const program = gl.createProgram()!
  gl.attachShader(program, shader(gl.VERTEX_SHADER, VERT))
  gl.attachShader(program, shader(gl.FRAGMENT_SHADER, FRAG))
  gl.linkProgram(program)
  gl.useProgram(program)

  const buf = gl.createBuffer()
  gl.bindBuffer(gl.ARRAY_BUFFER, buf)
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]), gl.STATIC_DRAW)
  const aPos = gl.getAttribLocation(program, "aPos")
  gl.enableVertexAttribArray(aPos)
  gl.vertexAttribPointer(aPos, 2, gl.FLOAT, false, 0, 0)

  const texture = (unit: number, source: TexImageSource) => {
    const t = gl.createTexture()
    gl.activeTexture(gl.TEXTURE0 + unit)
    gl.bindTexture(gl.TEXTURE_2D, t)
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, source)
    return t
  }
  const photoTex = texture(0, photo)
  const blurTex = texture(2, blurred(photo))
  const designTex = gl.createTexture()

  canvas.width = photo.naturalWidth
  canvas.height = photo.naturalHeight
  gl.viewport(0, 0, canvas.width, canvas.height)
  gl.uniform1i(gl.getUniformLocation(program, "uPhoto"), 0)
  gl.uniform1i(gl.getUniformLocation(program, "uDesign"), 1)
  gl.uniform1i(gl.getUniformLocation(program, "uBlur"), 2)
  gl.uniform2f(gl.getUniformLocation(program, "uTexel"), 1 / canvas.width, 1 / canvas.height)
  gl.uniform1f(gl.getUniformLocation(program, "uWhite"), whiteLevel(photo))
  gl.uniform1f(gl.getUniformLocation(program, "uWarp"), 0.06)

  return {
    render(design: HTMLCanvasElement) {
      gl.activeTexture(gl.TEXTURE1)
      gl.bindTexture(gl.TEXTURE_2D, designTex)
      gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, true)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE)
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE)
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, design)
      gl.clearColor(0, 0, 0, 0)
      gl.clear(gl.COLOR_BUFFER_BIT)
      gl.drawArrays(gl.TRIANGLES, 0, 6)
    },
    dispose() {
      gl.deleteTexture(photoTex)
      gl.deleteTexture(blurTex)
      gl.deleteTexture(designTex)
      gl.deleteBuffer(buf)
      gl.deleteProgram(program)
    },
  }
}

// Quarter-size blurred copy of the photo (GPU filtering smooths it further when sampled)
function blurred(photo: HTMLImageElement) {
  const c = document.createElement("canvas")
  c.width = Math.max(1, Math.round(photo.naturalWidth / 4))
  c.height = Math.max(1, Math.round(photo.naturalHeight / 4))
  const ctx = c.getContext("2d")!
  ctx.filter = "blur(3px)"
  ctx.drawImage(photo, 0, 0, c.width, c.height)
  return c
}

// Linear luminance of lit fabric: the 92nd percentile of the jersey's pixels
function whiteLevel(photo: HTMLImageElement) {
  const c = document.createElement("canvas")
  const scale = 200 / Math.max(photo.naturalWidth, photo.naturalHeight)
  c.width = Math.round(photo.naturalWidth * scale)
  c.height = Math.round(photo.naturalHeight * scale)
  const ctx = c.getContext("2d")!
  ctx.drawImage(photo, 0, 0, c.width, c.height)
  const { data } = ctx.getImageData(0, 0, c.width, c.height)
  const values: number[] = []
  for (let i = 0; i < data.length; i += 4) {
    if (data[i + 3] < 250) continue
    const [r, g, b] = [data[i], data[i + 1], data[i + 2]].map((v) => (v / 255) ** 2.2)
    values.push(0.2126 * r + 0.7152 * g + 0.0722 * b)
  }
  values.sort((a, b) => a - b)
  return values[Math.floor(values.length * 0.92)] || 1
}

function loadImage(src: string) {
  return new Promise<HTMLImageElement>((resolve, reject) => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => reject(new Error(`Slika nije učitana: ${src}`))
    img.src = src
  })
}

/* ---------- component ---------- */

export function JerseyPhoto({ design, side }: { design: JerseyDesign; side: Side }) {
  const frontRef = useRef<HTMLCanvasElement>(null)
  const backRef = useRef<HTMLCanvasElement>(null)
  const viewsRef = useRef<{
    side: Side
    view: PhotoView
    paint: HTMLCanvasElement
    comp: NonNullable<ReturnType<typeof createCompositor>>
  }[]>([])
  const designRef = useRef(design)
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading")

  designRef.current = design

  const renderAll = () => {
    for (const v of viewsRef.current) {
      paintDesign(v.paint.getContext("2d")!, v.view, v.side, designRef.current)
      v.comp.render(v.paint)
    }
  }

  useEffect(() => {
    let cancelled = false
    const sides: [Side, HTMLCanvasElement | null][] = [
      ["front", frontRef.current],
      ["back", backRef.current],
    ]
    Promise.all(sides.map(([s]) => loadImage(jerseyPhotos[s].src)))
      .then((images) => {
        if (cancelled) return
        viewsRef.current = sides.map(([s, canvas], i) => {
          const view = jerseyPhotos[s]
          const comp = canvas && createCompositor(canvas, images[i])
          if (!comp) throw new Error("WebGL")
          const paint = document.createElement("canvas")
          paint.width = view.width
          paint.height = view.height
          return { side: s, view, paint, comp }
        })
        renderAll()
        setStatus("ready")
        // Repaint when the display font has loaded so names and numbers use Barlow Condensed
        const sample = "0123456789ĆČŠŽĐćčšžđ"
        Promise.all([
          document.fonts.load('800 100px "Barlow Condensed"', sample),
          document.fonts.load('700 100px "Barlow Condensed"', sample),
        ])
          .then(() => !cancelled && renderAll())
          .catch(() => {})
      })
      .catch(() => !cancelled && setStatus("error"))

    return () => {
      cancelled = true
      viewsRef.current.forEach((v) => v.comp.dispose())
      viewsRef.current = []
    }
  }, [])

  useEffect(() => {
    if (status === "ready") renderAll()
  }, [design, status])

  const { width, height } = jerseyPhotos.front

  return (
    <div className="relative h-full w-full [perspective:1600px]">
      {status === "error" && (
        <p className="absolute inset-0 flex items-center justify-center p-8 text-center text-sm text-muted-foreground">
          Prikaz dresa nije mogao da se učita.
        </p>
      )}
      <div
        className={cn(
          "relative h-full w-full transition-transform duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] [transform-style:preserve-3d] motion-reduce:transition-none",
          side === "back" && "[transform:rotateY(180deg)]",
          status !== "ready" && "opacity-0"
        )}
      >
        {(["front", "back"] as const).map((s) => (
          <canvas
            key={s}
            ref={s === "front" ? frontRef : backRef}
            width={width}
            height={height}
            aria-hidden={side !== s}
            className={cn(
              "absolute inset-0 m-auto h-full w-full object-contain [backface-visibility:hidden]",
              s === "back" && "[transform:rotateY(180deg)]"
            )}
          />
        ))}
      </div>
    </div>
  )
}
