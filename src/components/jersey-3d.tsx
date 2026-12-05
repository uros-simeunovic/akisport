import { useEffect, useRef } from "react"
import * as THREE from "three"
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js"
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js"
import type { JerseyDesign } from "@/lib/jersey"
import { ATLAS_SIZE, paintJerseyAtlas } from "@/lib/jersey-3d-atlas"
import { readyDesign, type ReadyDesign } from "@/lib/jersey-designs"

/** Jersey model sewn from the size L pattern in Blender (see 3d/build_jersey.py). */
const MODEL_URL = "/dres-3d/dres-L.glb"
const CAMERA_DISTANCE = 2.4

/*
 * Interactive 3D jersey. Drag sideways to turn it, tap to flip front/back. A pattern design is
 * painted per pattern piece into a canvas that is used as the model's texture, so every change
 * is instant. A ready-made design is a texture made from a real print file; its two colors can
 * be changed in the shader, with a mask that marks them.
 * Loaded lazily (three.js is large), see jersey-configurator.tsx.
 */

type Side = "front" | "back"

type Props = {
  design: JerseyDesign
  side: Side
  onSideChange: (side: Side) => void
  onError: () => void
}

/** Fine knit of a sports mesh fabric, used as a bump map. */
function fabricTexture() {
  const c = document.createElement("canvas")
  c.width = c.height = 64
  const ctx = c.getContext("2d")!
  ctx.fillStyle = "#fff"
  ctx.fillRect(0, 0, 64, 64)
  ctx.fillStyle = "#777"
  for (let y = 0; y < 4; y++) {
    for (let x = 0; x < 4; x++) {
      ctx.beginPath()
      ctx.arc(x * 16 + 8 + (y % 2) * 8, y * 16 + 8, 3.2, 0, Math.PI * 2)
      ctx.fill()
    }
  }
  const t = new THREE.CanvasTexture(c)
  t.wrapS = t.wrapT = THREE.RepeatWrapping
  t.repeat.set(75, 75) // the atlas spans 130 cm: one knit cell is about 4 mm
  return t
}

const TAU = Math.PI * 2
const faceAngle = (side: Side) => (side === "front" ? 0 : Math.PI)
/** The angle showing `side` that is closest to `current`. */
const nearest = (side: Side, current: number) => faceAngle(side) + TAU * Math.round((current - faceAngle(side)) / TAU)
const facing = (angle: number): Side => (Math.cos(angle) >= 0 ? "front" : "back")

export default function Jersey3D({ design, side, onSideChange, onError }: Props) {
  const hostRef = useRef<HTMLDivElement>(null)
  const designRef = useRef(design)
  const repaintRef = useRef<() => void>(() => {})
  const turnToRef = useRef<(s: Side) => void>(() => {})
  const reportedSide = useRef<Side>(side)
  const callbacks = useRef({ onSideChange, onError })

  designRef.current = design
  callbacks.current = { onSideChange, onError }

  useEffect(() => {
    const host = hostRef.current!
    let renderer: THREE.WebGLRenderer
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
    } catch {
      callbacks.current.onError()
      return
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2))
    renderer.outputColorSpace = THREE.SRGBColorSpace
    renderer.toneMapping = THREE.NeutralToneMapping
    const canvas = renderer.domElement
    canvas.style.cssText = "display:block;width:100%;height:100%;touch-action:pan-y;cursor:grab"
    canvas.setAttribute("aria-label", "3D prikaz dresa. Prevuci levo ili desno da ga okreneš.")
    canvas.setAttribute("role", "img")
    host.appendChild(canvas)

    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(26, 1, 1, 10) // tight near/far: depth precision for the thin hem layers on phones
    camera.position.set(0, 0.06, CAMERA_DISTANCE)
    camera.lookAt(0, 0, 0)

    // Soft studio light, generated locally (no HDR download)
    const pmrem = new THREE.PMREMGenerator(renderer)
    const envMap = pmrem.fromScene(new RoomEnvironment(), 0.04).texture
    scene.environment = envMap
    scene.environmentIntensity = 0.45
    const key = new THREE.DirectionalLight(0xffffff, 1.7)
    key.position.set(1.4, 1.8, 2.4)
    const rim = new THREE.DirectionalLight(0xffd2b0, 1.1)
    rim.position.set(-2, 1.2, -1.8)
    scene.add(key, rim)

    // Design texture
    const paint = document.createElement("canvas")
    paint.width = paint.height = ATLAS_SIZE
    const paintCtx = paint.getContext("2d")!
    const map = new THREE.CanvasTexture(paint)
    map.colorSpace = THREE.SRGBColorSpace
    map.flipY = false // glTF texture convention
    map.anisotropy = renderer.capabilities.getMaxAnisotropy()
    const bumpMap = fabricTexture()

    // Recoloring of ready designs, in the shader. The main color keeps the design's shading
    // (relative to its luminance), the second color is flat.
    const noMask = new THREE.DataTexture(new Uint8Array([0, 0, 0, 255]), 1, 1)
    noMask.needsUpdate = true
    const recolor = {
      uRecolor: { value: 0 },
      uMask: { value: noMask as THREE.Texture },
      uPrimary: { value: new THREE.Color() },
      uSecondary: { value: new THREE.Color() },
      uUseP: { value: 0 },
      uUseS: { value: 0 },
      uBaseLum: { value: 0.5 },
    }

    const material = new THREE.MeshPhysicalMaterial({
      map,
      bumpMap,
      bumpScale: 0.6,
      roughness: 0.82,
      sheen: 0.22,
      sheenRoughness: 0.55,
      sheenColor: new THREE.Color(0xffffff),
      side: THREE.DoubleSide,
    })
    material.onBeforeCompile = (shader) => {
      Object.assign(shader.uniforms, recolor)
      shader.fragmentShader =
        `uniform float uRecolor, uUseP, uUseS, uBaseLum;
uniform sampler2D uMask;
uniform vec3 uPrimary, uSecondary;
` +
        shader.fragmentShader.replace(
          "#include <map_fragment>",
          `#ifdef USE_MAP
  vec4 sampledDiffuseColor = texture2D( map, vMapUv );
  if ( uRecolor > 0.5 ) {
    vec2 w = texture2D( uMask, vMapUv ).rg;
    float l = dot( sampledDiffuseColor.rgb, vec3( 0.2126, 0.7152, 0.0722 ) );
    vec3 c = mix( sampledDiffuseColor.rgb, uPrimary * min( l / uBaseLum, 1.4 ), w.r * uUseP );
    sampledDiffuseColor.rgb = mix( c, uSecondary, w.g * uUseS );
  }
  diffuseColor *= sampledDiffuseColor;
#endif`,
        )
    }

    // Ready designs: textures load on first use and stay cached while the viewer is open
    const big = renderer.capabilities.maxTextureSize >= 4096 && Math.min(screen.width, screen.height) >= 700
    const loader = new THREE.TextureLoader()
    const presets = new Map<string, Promise<{ map: THREE.Texture; mask: THREE.Texture }>>()
    const loadTex = (url: string, color: boolean) =>
      loader.loadAsync(url).then((t) => {
        t.flipY = false
        t.colorSpace = color ? THREE.SRGBColorSpace : THREE.NoColorSpace
        t.anisotropy = renderer.capabilities.getMaxAnisotropy()
        return t
      })
    const loadPreset = (p: ReadyDesign) => {
      let entry = presets.get(p.id)
      if (!entry) {
        entry = Promise.all([loadTex(big ? p.texture : p.texture2k, true), loadTex(p.mask, false)]).then(
          ([map, mask]) => ({ map, mask }),
        )
        presets.set(p.id, entry)
      }
      return entry
    }

    const pivot = new THREE.Group()
    pivot.rotation.x = 0.06
    scene.add(pivot)
    let disposed = false
    let jersey: THREE.Object3D | null = null
    // morph targets baked in Blender: the jersey turning to its left / right (see build_jersey.py)
    let swingMesh: THREE.Mesh | null = null
    let swingL = -1
    let swingR = -1
    new GLTFLoader().load(
      MODEL_URL,
      (gltf) => {
        if (disposed) return
        jersey = gltf.scene
        jersey.traverse((o) => {
          const mesh = o as THREE.Mesh
          if (mesh.isMesh) {
            ;(mesh.material as THREE.Material).dispose()
            mesh.material = material
            const dict = mesh.morphTargetDictionary
            if (dict && "SwingL" in dict && "SwingR" in dict) {
              swingMesh = mesh
              swingL = dict.SwingL
              swingR = dict.SwingR
              mesh.morphTargetInfluences?.fill(0) // the file may store them switched on
            }
          }
        })
        // center the jersey on the pivot
        const box = new THREE.Box3().setFromObject(jersey)
        jersey.position.sub(box.getCenter(new THREE.Vector3()))
        pivot.add(jersey)
        render()
      },
      undefined,
      () => !disposed && callbacks.current.onError(),
    )

    const render = () => renderer.render(scene, camera)
    repaintRef.current = () => {
      const d = designRef.current
      const preset = readyDesign(d.preset)
      if (!preset) {
        paintJerseyAtlas(paintCtx, d)
        map.needsUpdate = true
        material.map = map
        recolor.uRecolor.value = 0
        return
      }
      loadPreset(preset)
        .then((t) => {
          const now = designRef.current
          if (disposed || now.preset !== preset.id) return
          material.map = t.map
          recolor.uMask.value = t.mask
          recolor.uRecolor.value = 1
          recolor.uBaseLum.value = preset.baseLum
          recolor.uPrimary.value.set(now.primary)
          recolor.uSecondary.value.set(now.secondary)
          recolor.uUseP.value = now.primary.toLowerCase() === preset.primary ? 0 : 1
          recolor.uUseS.value = now.secondary.toLowerCase() === preset.secondary ? 0 : 1
        })
        .catch(() => {})
    }
    repaintRef.current()

    // Names and numbers use Barlow Condensed: repaint once it is loaded
    const sample = "0123456789ĆČŠŽĐćčšžđ"
    Promise.all([
      document.fonts.load('800 100px "Barlow Condensed"', sample),
      document.fonts.load('700 100px "Barlow Condensed"', sample),
    ])
      .then(() => !disposed && repaintRef.current())
      .catch(() => {})

    /* ---------- rotation ---------- */

    const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches
    let target = faceAngle(reportedSide.current)
    let angle = target
    let sway = 0
    let lastInput = performance.now()

    const report = () => {
      const s = facing(target)
      if (s !== reportedSide.current) {
        reportedSide.current = s
        callbacks.current.onSideChange(s)
      }
    }
    turnToRef.current = (s) => {
      target = nearest(s, angle)
      lastInput = performance.now()
    }

    let drag: {
      id: number
      startX: number
      lastX: number
      moved: boolean
    } | null = null
    const onDown = (e: PointerEvent) => {
      drag = {
        id: e.pointerId,
        startX: e.clientX,
        lastX: e.clientX,
        moved: false,
      }
      canvas.setPointerCapture(e.pointerId)
      canvas.style.cursor = "grabbing"
      lastInput = performance.now()
    }
    const onMove = (e: PointerEvent) => {
      if (!drag || e.pointerId !== drag.id) return
      const dx = e.clientX - drag.lastX
      drag.lastX = e.clientX
      if (Math.abs(e.clientX - drag.startX) > 6) drag.moved = true
      target += dx * 0.011
      angle = target
      lastInput = performance.now()
      report()
    }
    const onUp = (e: PointerEvent) => {
      if (!drag || e.pointerId !== drag.id) return
      const tapped = !drag.moved && e.type === "pointerup"
      drag = null
      canvas.style.cursor = "grab"
      if (tapped) {
        target = nearest(facing(target) === "front" ? "back" : "front", angle)
        report()
      }
      lastInput = performance.now()
    }
    canvas.addEventListener("pointerdown", onDown)
    canvas.addEventListener("pointermove", onMove)
    canvas.addEventListener("pointerup", onUp)
    canvas.addEventListener("pointercancel", onUp)

    /* ---------- loop, only while on screen ---------- */

    const clock = new THREE.Clock()
    const loop = () => {
      const dt = Math.min(clock.getDelta(), 0.05)
      if (!drag) angle += (target - angle) * (1 - Math.exp(-dt * 7))
      // Gentle idle sway after a few seconds without input
      const idle = !reduceMotion && !drag && performance.now() - lastInput > 2500
      sway += ((idle ? 1 : 0) - sway) * (1 - Math.exp(-dt * 1.5))
      pivot.rotation.y = angle + sway * 0.16 * Math.sin(clock.elapsedTime * 0.55)
      updateSwing(dt)
      render()
    }

    /*
     * Cloth swing: a damped spring follows the jersey's turning speed, and drives the baked
     * shapes. Turning fast makes the hem and sleeves lag and flare; when the jersey stops they
     * swing back past the middle once or twice and settle.
     */
    const SWING_W = 4 // rad/s the shapes were simulated at
    let prevRot = pivot.rotation.y
    let spin = 0
    let spinVel = 0
    const updateSwing = (dt: number) => {
      const w = dt > 0 ? (pivot.rotation.y - prevRot) / dt : 0
      prevRot = pivot.rotation.y
      if (!swingMesh || reduceMotion || dt <= 0) return
      spinVel += (90 * (w - spin) - 9 * spinVel) * dt
      spin += spinVel * dt
      const x = spin / SWING_W
      const inf = swingMesh.morphTargetInfluences!
      inf[swingL] = Math.min(Math.max(x, 0), 1.8)
      inf[swingR] = Math.min(Math.max(-x, 0), 1.8)
    }

    const resize = () => {
      const { clientWidth: w, clientHeight: h } = host
      if (!w || !h) return
      renderer.setSize(w, h, false)
      camera.aspect = w / h
      // Keep the whole jersey in view on narrow screens
      camera.position.z = w / h < 0.95 ? CAMERA_DISTANCE / Math.max(w / h, 0.6) : CAMERA_DISTANCE
      camera.updateProjectionMatrix()
      render()
    }
    const ro = new ResizeObserver(resize)
    ro.observe(host)
    resize()

    const io = new IntersectionObserver(([entry]) => {
      renderer.setAnimationLoop(entry.isIntersecting ? loop : null)
      clock.getDelta()
    })
    io.observe(host)

    return () => {
      disposed = true
      io.disconnect()
      ro.disconnect()
      renderer.setAnimationLoop(null)
      canvas.removeEventListener("pointerdown", onDown)
      canvas.removeEventListener("pointermove", onMove)
      canvas.removeEventListener("pointerup", onUp)
      canvas.removeEventListener("pointercancel", onUp)
      jersey?.traverse((o) => (o as THREE.Mesh).geometry?.dispose())
      material.dispose()
      map.dispose()
      noMask.dispose()
      presets.forEach((p) =>
        p
          .then((t) => {
            t.map.dispose()
            t.mask.dispose()
          })
          .catch(() => {}),
      )
      bumpMap.dispose()
      envMap.dispose()
      pmrem.dispose()
      renderer.dispose()
      canvas.remove()
    }
  }, [])

  useEffect(() => {
    repaintRef.current()
  }, [design])

  // Buttons outside the canvas (Napred / Pozadi) turn the jersey
  useEffect(() => {
    if (side !== reportedSide.current) {
      reportedSide.current = side
      turnToRef.current(side)
    }
  }, [side])

  return <div ref={hostRef} className="h-full w-full" />
}
