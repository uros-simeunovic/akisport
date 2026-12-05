import { lazy, Suspense, useEffect, useRef, useState } from "react"
import { ArrowRight, Check } from "lucide-react"
import { cn } from "@/lib/utils"
import { Reveal } from "@/components/reveal"
import { colorLabel, defaultJerseyDesign, jerseyColors, jerseyPatterns, type JerseyDesign } from "@/lib/jersey"
import { readyDesign, readyDesigns } from "@/lib/jersey-designs"

import { JerseyPhoto } from "@/components/jersey-photo"

// three.js is large: the 3D view loads only when the section comes into view
const Jersey3D = lazy(() => import("@/components/jersey-3d"))

type ViewMode = "3d" | "foto"

const EMAIL = "info@sportskidresovi.rs"

function ViewerSkeleton() {
  return (
    <div className="flex h-full items-center justify-center">
      <div className="h-2/3 w-1/2 animate-pulse bg-card [clip-path:polygon(28%_0,72%_0,100%_18%,88%_34%,80%_28%,80%_100%,20%_100%,20%_28%,12%_34%,0_18%)]" />
    </div>
  )
}

function Swatches({
  label,
  value,
  onChange,
  original,
}: {
  label: string
  value: string
  onChange: (hex: string) => void
  /** a ready design's own color, offered first */
  original?: string
}) {
  const colors = original ? [{ hex: original, label: "Originalna" }, ...jerseyColors] : jerseyColors
  const current = original && value === original ? "Originalna" : colorLabel(value)
  return (
    <fieldset>
      <legend className="mb-3 flex w-full items-baseline justify-between text-sm font-medium">
        {label}
        <span className="label-mono">{current}</span>
      </legend>
      <div
        className={cn(
          "grid grid-cols-5 gap-2 sm:gap-1.5",
          original ? "grid-cols-6 sm:grid-cols-11" : "sm:grid-cols-10",
        )}
      >
        {colors.map((c) => (
          <button
            key={c.hex}
            type="button"
            onClick={() => onChange(c.hex)}
            aria-label={c.label}
            aria-pressed={value === c.hex}
            className={cn(
              "h-11 w-full border transition-transform duration-200 hover:scale-110 active:scale-95 sm:aspect-square sm:h-auto",
              value === c.hex
                ? "border-foreground outline-2 outline-offset-2 outline-accent outline"
                : "border-foreground/20",
            )}
            style={{ backgroundColor: c.hex }}
          />
        ))}
      </div>
    </fieldset>
  )
}

export function JerseyConfigurator() {
  const [design, setDesign] = useState<JerseyDesign>(defaultJerseyDesign)
  const [side, setSide] = useState<"front" | "back">("front")
  const [load, setLoad] = useState(false)
  const [mode, setMode] = useState<ViewMode>("3d")
  const stageRef = useRef<HTMLDivElement>(null)
  const dragX = useRef<number | null>(null)

  useEffect(() => {
    const el = stageRef.current
    if (!el) return
    if (typeof IntersectionObserver === "undefined") {
      setLoad(true)
      return
    }
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setLoad(true)
          io.disconnect()
        }
      },
      { rootMargin: "600px 0px" },
    )
    io.observe(el)
    return () => io.disconnect()
  }, [])

  const update = (patch: Partial<JerseyDesign>) => setDesign((d) => ({ ...d, ...patch }))
  const show = (s: "front" | "back") => setSide(s)
  const flip = () => setSide((s) => (s === "front" ? "back" : "front"))

  const preset = readyDesign(design.preset)
  const pickPreset = (id: string) => {
    const p = readyDesign(id)!
    update({ preset: id, primary: p.primary, secondary: p.secondary })
  }
  const pickPattern = (pattern: JerseyDesign["pattern"]) =>
    setDesign((d) =>
      d.preset
        ? {
            ...d,
            pattern,
            preset: null,
            primary: defaultJerseyDesign.primary,
            secondary: defaultJerseyDesign.secondary,
          }
        : { ...d, pattern },
    )
  const colorName = (hex: string, original?: string) => (hex === original ? "originalna" : colorLabel(hex))

  const patternLabel = jerseyPatterns.find((p) => p.id === design.pattern)?.label
  const mailBody = [
    "Zdravo, zanima me izrada dresova po ovom predlogu:",
    "",
    preset ? `Gotov dizajn: ${preset.label}` : `Šara: ${patternLabel}`,
    `Osnovna boja: ${colorName(design.primary, preset?.primary)}`,
    `Druga boja: ${colorName(design.secondary, preset?.secondary)}`,
    ...(preset ? [] : [`Ime: ${design.name || "-"}`, `Broj: ${design.number || "-"}`]),
    "",
    "Broj komada:",
    "Veličine:",
  ].join("\n")
  const mailto = `mailto:${EMAIL}?subject=${encodeURIComponent("Upit za dres")}&body=${encodeURIComponent(mailBody)}`

  return (
    <section id="dizajn" className="scroll-mt-16 py-24 md:py-36">
      <div className="gutter mx-auto max-w-[1440px]">
        <Reveal className="mb-12 md:mb-16">
          <h2 className="display text-[clamp(2.75rem,6vw,5.5rem)]">Složi svoj dres</h2>
          <p className="mt-5 max-w-[48ch] leading-relaxed text-muted-foreground">
            Izaberi gotov dizajn ili šaru, promeni boje, pa okreni dres i pogledaj ga sa svih strana.
          </p>
        </Reveal>

        <div className="grid gap-10 md:grid-cols-12 md:gap-12">
          {/* Stage */}
          <div className="md:col-span-7">
            <div
              ref={stageRef}
              className="relative aspect-square overflow-hidden border border-border bg-deep md:aspect-[5/4]"
            >
              <div
                aria-hidden
                className="pointer-events-none absolute inset-0"
                style={{
                  background: "radial-gradient(60% 55% at 50% 42%, oklch(0.72 0.16 48 / 0.14), transparent 70%)",
                }}
              />
              <div
                aria-hidden
                className="pointer-events-none absolute bottom-[9%] left-1/2 h-[7%] w-[46%] -translate-x-1/2 rounded-[50%] bg-black/60 blur-xl"
              />
              {!load ? (
                <ViewerSkeleton />
              ) : mode === "3d" ? (
                <div className="relative h-full select-none">
                  <Suspense fallback={<ViewerSkeleton />}>
                    <Jersey3D design={design} side={side} onSideChange={setSide} onError={() => setMode("foto")} />
                  </Suspense>
                </div>
              ) : (
                /* Tap flips the jersey, a horizontal swipe flips it too */
                <div
                  className="relative h-full cursor-pointer touch-pan-y select-none"
                  onPointerDown={(e) => (dragX.current = e.clientX)}
                  onPointerUp={(e) => {
                    if (dragX.current === null) return
                    const dx = e.clientX - dragX.current
                    dragX.current = null
                    if (Math.abs(dx) > 40 || Math.abs(dx) < 6) flip()
                  }}
                >
                  {preset ? (
                    <img
                      src={preset.thumb}
                      alt={`Dizajn ${preset.label}, napred i pozadi`}
                      className="h-full w-full object-contain p-8"
                    />
                  ) : (
                    <JerseyPhoto design={design} side={side} />
                  )}
                </div>
              )}
              <div className="absolute right-3 top-3 flex" role="group" aria-label="Vrsta prikaza">
                {(["3d", "foto"] as const).map((m) => (
                  <button
                    key={m}
                    type="button"
                    onClick={() => setMode(m)}
                    aria-pressed={mode === m}
                    className={cn(
                      "h-8 border px-3 text-xs font-medium uppercase tracking-wide transition-colors",
                      mode === m
                        ? "border-accent bg-accent text-accent-foreground"
                        : "border-border bg-deep/70 text-foreground/65 hover:text-foreground",
                    )}
                  >
                    {m === "3d" ? "3D" : "Foto"}
                  </button>
                ))}
              </div>
            </div>
            <div className="mt-3 flex items-center justify-between gap-4">
              <div className="flex gap-2" role="group" aria-label="Strana dresa">
                {(["front", "back"] as const).map((s) => (
                  <button
                    key={s}
                    type="button"
                    onClick={() => show(s)}
                    aria-pressed={side === s}
                    className={cn(
                      "h-9 border px-4 text-sm transition-colors active:scale-[0.98]",
                      side === s
                        ? "border-foreground/60 text-foreground"
                        : "border-border text-foreground/65 hover:border-foreground/40 hover:text-foreground",
                    )}
                  >
                    {s === "front" ? "Napred" : "Pozadi"}
                  </button>
                ))}
              </div>
              <p className="label-mono hidden sm:block">
                {mode === "3d" ? "Prevuci da okreneš, klikni za drugu stranu" : "Klikni dres da ga okreneš"}
              </p>
            </div>
          </div>

          {/* Controls */}
          <div className="flex min-w-0 flex-col gap-9 md:col-span-5">
            <fieldset className="min-w-0">
              <div className="mb-3 flex items-baseline justify-between gap-4">
                <legend className="text-sm font-medium">Gotovi dizajni</legend>
                <span className="label-mono text-foreground/50">{readyDesigns.length} dizajna</span>
              </div>
              <div className="-mx-6 flex snap-x snap-mandatory scroll-px-6 gap-3 overflow-x-auto px-6 pb-2 [scrollbar-width:none] sm:mx-0 sm:grid sm:grid-cols-2 sm:overflow-visible sm:px-0 sm:pb-0">
                {readyDesigns.map((p) => {
                  const on = design.preset === p.id
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => pickPreset(p.id)}
                      aria-pressed={on}
                      className={cn(
                        "group relative flex w-[42%] shrink-0 snap-start flex-col overflow-hidden border text-left transition-all duration-300 active:scale-[0.98] sm:w-auto",
                        on ? "border-accent" : "border-border hover:border-foreground/40",
                      )}
                    >
                      <span
                        className="relative block aspect-[4/5] overflow-hidden bg-[#121316]"
                        style={{
                          backgroundImage: `radial-gradient(70% 55% at 50% 45%, ${p.primary}38, transparent 70%)`,
                        }}
                      >
                        <img
                          src={p.thumb}
                          alt={p.label}
                          loading="lazy"
                          className="absolute inset-0 h-full w-full object-contain p-3 drop-shadow-[0_14px_18px_rgba(0,0,0,0.55)] transition-transform duration-500 ease-out group-hover:-translate-y-1 group-hover:scale-[1.04]"
                        />
                        {on && (
                          <span className="absolute top-2 right-2 grid size-6 place-items-center bg-accent text-accent-foreground">
                            <Check className="size-3.5" strokeWidth={3} />
                          </span>
                        )}
                      </span>
                      <span className="flex items-center justify-between gap-2 border-t border-border/60 px-3 py-2.5">
                        <span
                          className={cn(
                            "line-clamp-2 text-[0.8rem] leading-tight",
                            on ? "font-medium text-foreground" : "text-foreground/75 group-hover:text-foreground",
                          )}
                        >
                          {p.label}
                        </span>
                        <span className="flex shrink-0 -space-x-1">
                          {[p.primary, p.secondary].map((c) => (
                            <span key={c} className="size-3 rounded-full ring-1 ring-black/40" style={{ background: c }} />
                          ))}
                        </span>
                      </span>
                    </button>
                  )
                })}
              </div>
            </fieldset>

            <fieldset>
              <legend className="mb-3 text-sm font-medium">Šara</legend>
              <div className="grid grid-cols-2 gap-2">
                {jerseyPatterns.map((p) => (
                  <button
                    key={p.id}
                    type="button"
                    onClick={() => pickPattern(p.id)}
                    aria-pressed={!preset && design.pattern === p.id}
                    className={cn(
                      "h-11 border px-4 text-left text-sm transition-all duration-200 active:scale-[0.98]",
                      !preset && design.pattern === p.id
                        ? "border-accent bg-accent font-medium text-accent-foreground"
                        : "border-border text-foreground/75 hover:border-foreground/40 hover:text-foreground",
                    )}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </fieldset>

            <Swatches
              label="Osnovna boja"
              value={design.primary}
              original={preset?.primary}
              onChange={(hex) => update({ primary: hex })}
            />
            <Swatches
              label="Druga boja"
              value={design.secondary}
              original={preset?.secondary}
              onChange={(hex) => update({ secondary: hex })}
            />

            {preset ? (
              <p className="text-sm leading-relaxed text-muted-foreground">
                Imena i brojeve za svakog igrača ubacujemo u pripremu po vašem spisku.
              </p>
            ) : (
              <div className="grid grid-cols-[1fr_6rem] gap-3">
                <div className="flex min-w-0 flex-col gap-2">
                  <label htmlFor="dres-ime" className="text-sm font-medium">
                    Ime na leđima
                  </label>
                  <input
                    id="dres-ime"
                    value={design.name}
                    maxLength={14}
                    autoComplete="off"
                    onChange={(e) => update({ name: e.target.value })}
                    onFocus={() => show("back")}
                    className="h-11 w-full min-w-0 border border-border bg-card px-3 uppercase tracking-wide text-foreground transition-colors placeholder:normal-case placeholder:tracking-normal placeholder:text-muted-foreground focus:border-accent focus:outline-none"
                    placeholder="npr. Petrović"
                  />
                </div>
                <div className="flex min-w-0 flex-col gap-2">
                  <label htmlFor="dres-broj" className="text-sm font-medium">
                    Broj
                  </label>
                  <input
                    id="dres-broj"
                    value={design.number}
                    inputMode="numeric"
                    maxLength={2}
                    autoComplete="off"
                    onChange={(e) =>
                      update({
                        number: e.target.value.replace(/\D/g, "").slice(0, 2),
                      })
                    }
                    onFocus={() => show("back")}
                    className="tabular h-11 w-full min-w-0 border border-border bg-card px-3 text-foreground transition-colors focus:border-accent focus:outline-none"
                  />
                </div>
              </div>
            )}

            <div className="border-t border-border pt-7">
              <a
                href={mailto}
                className="group inline-flex h-12 items-center gap-3 bg-accent px-7 text-sm font-semibold text-accent-foreground transition-all duration-200 hover:brightness-110 active:translate-y-px active:scale-[0.98]"
              >
                Pošalji upit za ovaj dres
                <ArrowRight className="size-4 transition-transform duration-200 group-hover:translate-x-1" />
              </a>
              <p className="mt-4 max-w-[46ch] text-sm leading-relaxed text-muted-foreground">
                Prikaz je ilustrativan. Grb, sponzore i tačan kroj pripremamo zajedno sa vama.
              </p>
            </div>
          </div>
        </div>
      </div>
    </section>
  )
}
