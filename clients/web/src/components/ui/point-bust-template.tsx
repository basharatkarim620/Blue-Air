"use client"

import * as React from "react"
import * as THREE from "three"

/* Point Bust — a one-page portfolio for Kedhareswer built around a bust made of ~60,000 points.
   The head turns to look at your pointer, and the points part around it like water. A giant
   pixel headline sits behind the bust and dithers away where the head crosses it.
   Scrolling drives one sticky stage:
     1. the headline blurs out and the screen pulls back into a dark frame on a pale page, while
        seven glass cards fly in from the camera (a brief composer types itself);
     2. the cards fly back past the camera, the frame opens up again and the camera dollies into
        an extreme close-up of the face on the left, with the Process section beside it;
     3. the head bursts into dust and re-forms on the right, beside the Build section.
   Scrolling back scrubs everything in reverse. The point cloud comes from one depth image
   (depth in red, shading in green, mask in alpha) served next to the two project pictures. */

const BASE = "https://kedhar-components.pages.dev/point-bust-template/"

export type PointBustCard = { title: string; count: string; image: string }

export type PointBustTemplateProps = {
  /** Height of the sticky stage. A definite length, never a percentage. */
  height?: string
  /** The giant pixel headline. It splits at the space nearest its middle: around the bust on wide screens, onto two lines on phones. A "\n" picks the split. */
  headline?: string
  name?: string
  /** Contact address for every mailto link. */
  email?: string
  timeZone?: string
  /** Points in the bust on a 900 px tall stage. The count scales with the stage height (squared), so the points keep the same spacing at every size. */
  points?: number
  projects?: [PointBustCard, PointBustCard]
  assetBase?: string
  className?: string
  style?: React.CSSProperties
}

const DEFAULT_PROJECTS: [PointBustCard, PointBustCard] = [
  { title: "Project 01", count: "4", image: "p1.webp" },
  { title: "Project 02", count: "9", image: "p2.webp" },
]

const TYPED = "Draft the Client 1 landing page and send it over by Friday."

const SHIPPED = { Day: [3, 5, 2, 6, 4, 7, 5, 3, 6, 8, 4, 6], Week: [6, 8, 4, 3, 9, 7, 8], Month: [3, 5, 4, 6, 2, 5, 7, 4, 3, 6, 8, 5, 4, 7, 3, 5, 6, 4, 8, 6, 3, 5, 7, 9, 4, 6, 5, 7, 8, 6] } as const
type Range = keyof typeof SHIPPED
const HOURS = [0, 0, 0, 0, 0, 9, 0, 0, 0, 3, 3, 3, 6, 4, 0, 0, 0, 5, 0, 9, 4, 0, 4, 6]

const useIso = typeof window !== "undefined" ? React.useLayoutEffect : React.useEffect

// #region scenes
/* Pure scroll choreography, lifted out and run by tests/point-bust-template.test.mjs.
   u is the scroll position in stage heights; the track is TRACK stage heights tall. */

export const TRACK = 9

export function clamp01(x: number): number {
  return x < 0 ? 0 : x > 1 ? 1 : x
}

/** Progress of u through [a, b], eased in and out. */
export function seg(u: number, a: number, b: number): number {
  const t = clamp01((u - a) / (b - a))
  return t * t * (3 - 2 * t)
}

export type SceneState = {
  heroOut: number
  pull: number
  cards: number[]
  title: number
  dolly: number
  memory: number
  burst: number
  build: number
}

/** Everything the stage needs at scroll position u. */
export function scene(u: number): SceneState {
  const cards: number[] = []
  for (let i = 0; i < 7; i++) cards.push(seg(u, 0.9 + i * 0.07, 1.38 + i * 0.07) * (1 - seg(u, 2.3 + i * 0.035, 2.8 + i * 0.035)))
  return {
    heroOut: seg(u, 0.18, 0.7),
    pull: seg(u, 0.45, 1.15) * (1 - seg(u, 2.5, 3.1)),
    cards,
    title: seg(u, 0.85, 1.25) * (1 - seg(u, 2.25, 2.6)),
    dolly: seg(u, 2.65, 3.45),
    memory: clamp01((u - 3.05) / (5.55 - 3.05)),
    burst: clamp01((u - 5.3) / (6.25 - 5.3)),
    build: clamp01((u - 5.95) / (7.7 - 5.95)),
  }
}

/** Where a nav link sends the scroll, in stage heights. */
export const ANCHORS = { work: 1.95, process: 4.1, build: 7.8 } as const

/** A 4x4 ordered-dither threshold in [0, 1). */
export function bayer(x: number, y: number): number {
  const m = [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]
  return (m[(y & 3) * 4 + (x & 3)] + 0.5) / 16
}

/** Split a headline into balanced lines: an explicit "\n" wins, else break at the space nearest the middle. */
export function headLines(text: string, narrow: boolean): string[] {
  if (!narrow) return [text.replace(/\n/g, " ")]
  if (text.includes("\n")) return text.split("\n")
  const mid = text.length / 2
  let best = -1
  for (let i = 0; i < text.length; i++) if (text[i] === " " && (best < 0 || Math.abs(i - mid) < Math.abs(best - mid))) best = i
  return best < 0 ? [text] : [text.slice(0, best), text.slice(best + 1)]
}

/** Grid stride that leaves about `target` points out of `masked` lit pixels. */
export function stride(masked: number, target: number): number {
  return Math.max(1, Math.sqrt(masked / Math.max(1, target)))
}

/** Translate for a scrolling text pane. It enters from below and settles with its top in view, then reads
    through any overflow. The last pane rests there; the others then leave at the top. */
export function paneY(t: number, paneH: number, contentH: number, rest: boolean): number {
  const from = paneH * 0.92
  const settle = contentH <= paneH ? (paneH - contentH) / 2 : 0
  const end = contentH <= paneH ? settle : paneH - contentH
  const gone = -contentH - 24
  const ease = (x: number) => x * x * (3 - 2 * x)
  const inEnd = rest ? 0.45 : 0.32
  const readEnd = rest ? 1 : 0.72
  if (t <= inEnd) return from + (settle - from) * (1 - Math.pow(1 - t / inEnd, 3))
  if (t <= readEnd) return settle + (end - settle) * ease((t - inEnd) / (readEnd - inEnd))
  return end + (gone - end) * Math.pow((t - readEnd) / (1 - readEnd), 2)
}
// #endregion

type HeadPose = { x: number; y: number; z: number; yaw: number; far: number }

function poses(size: string): { hero: HeadPose; left: HeadPose; right: HeadPose } {
  if (size === "s")
    return {
      hero: { x: 0, y: -0.46, z: 7.6, yaw: 0, far: 1 },
      left: { x: 0.12, y: 0.5, z: 6.5, yaw: 0.3, far: 0.6 },
      right: { x: -0.12, y: 0.5, z: 6.5, yaw: -0.3, far: 0.6 },
    }
  return {
    hero: { x: 0, y: -0.3, z: 5.6, yaw: 0, far: 1 },
    left: { x: -0.86, y: -0.12, z: 2.35, yaw: 0.38, far: 0.4 },
    right: { x: 0.86, y: -0.12, z: 2.35, yaw: -0.38, far: 0.4 },
  }
}

const VERT =
  "uniform mat4 uA;uniform mat4 uB;uniform float uBurst;uniform float uIntro;uniform float uTime;uniform float uRipple;" +
  "uniform float uSize;uniform float uAspect;uniform vec2 uView;uniform vec2 uPtr;attribute vec3 aRand;attribute float aShade;" +
  "varying float vA;varying float vS;varying float vM;" +
  "void main(){vec3 p=position;vec3 a=(uA*vec4(p,1.)).xyz;vec3 b=(uB*vec4(p,1.)).xyz;" +
  "float t=smoothstep(aRand.x*.42,.58+aRand.x*.42,uBurst);float k=sin(3.14159*t);" +
  "vec3 mid=mix(a,b,.5)+(aRand-.5)*vec3(3.4,2.4,2.2)+vec3(0.,.15,.4);" +
  "vec3 w=mix(mix(a,mid,t),mix(mid,b,t),t);" +
  "w+=vec3(sin(uTime*.8+aRand.y*40.),cos(uTime*.7+aRand.z*40.),0.)*.06*k;" +
  "float intro=smoothstep(aRand.y*.55,.45+aRand.y*.55,uIntro);" +
  "w+=(aRand-.5)*vec3(1.6,1.6,3.)*(1.-intro);" +
  "vec4 mv=viewMatrix*vec4(w,1.);vec4 cp=projectionMatrix*mv;" +
  "vec2 nd=cp.xy/cp.w;vec2 dd=(nd-uPtr)*vec2(uAspect,1.);float d=length(dd);" +
  "float push=uRipple*exp(-d*d/.02)*(1.-k);float wave=1.+.45*sin(d*48.-uTime*6.5);" +
  "if(d>.0001){nd+=dd/d*vec2(1./uAspect,1.)*push*.075*wave;}" +
  "float pitch=uSize/-mv.z/.74;nd+=(aRand.zx-.5)*1.3*pitch*(1.-smoothstep(1.5,2.4,pitch))/uView;" +
  "cp.xy=nd*cp.w;gl_Position=cp;" +
  "gl_PointSize=max(1.,pitch*mix(.86,.74,smoothstep(1.5,2.4,pitch))*(1.-.5*k));" +
  "vA=smoothstep(-1.,-.62,p.y)*intro*(1.-.45*k)*(1.-push*.55)*mix(.6,1.,smoothstep(1.5,2.4,pitch));vS=aShade;" +
  "vM=.5+.5*sin(uTime*.5+p.y*1.7+p.x*.9);}"

const FRAG =
  "uniform vec3 uC1;uniform vec3 uC2;varying float vA;varying float vS;varying float vM;" +
  "void main(){gl_FragColor=vec4(mix(uC1,uC2,vM)*(.22+.95*vS),vA);}"

type Cells = { cols: number; rows: number; on: Uint8Array }

// #region glyphs
/* A hand-drawn bitmap face for the headline: condensed capitals, one cell per stroke, ten rows tall
   (the comma drops one row below). An unknown character becomes a narrow gap. */
const GLYPHS: Record<string, string> = { "A": "..##../.#..#./.#..#./#....#/#....#/######/#....#/#....#/#....#/#....#", "B": "#####./#....#/#....#/#....#/#####./#....#/#....#/#....#/#....#/#####.", "C": ".####./#....#/#...../#...../#...../#...../#...../#...../#....#/.####.", "D": "####../#...#./#....#/#....#/#....#/#....#/#....#/#....#/#...#./####..", "E": "######/#...../#...../#...../#####./#...../#...../#...../#...../######", "F": "######/#...../#...../#...../#####./#...../#...../#...../#...../#.....", "G": ".####./#....#/#...../#...../#..###/#....#/#....#/#....#/#....#/.####.", "H": "#....#/#....#/#....#/#....#/######/#....#/#....#/#....#/#....#/#....#", "I": "#/#/#/#/#/#/#/#/#/#", "J": ".....#/.....#/.....#/.....#/.....#/.....#/.....#/#....#/#....#/.####.", "K": "#....#/#...#./#..#../#.#.../##..../##..../#.#.../#..#../#...#./#....#", "L": "#...../#...../#...../#...../#...../#...../#...../#...../#...../######", "M": "#....#/##..##/#.##.#/#.##.#/#....#/#....#/#....#/#....#/#....#/#....#", "N": "#....#/##...#/##...#/#.#..#/#.#..#/#..#.#/#..#.#/#...##/#...##/#....#", "O": ".####./#....#/#....#/#....#/#....#/#....#/#....#/#....#/#....#/.####.", "P": "#####./#....#/#....#/#....#/#####./#...../#...../#...../#...../#.....", "Q": ".####./#....#/#....#/#....#/#....#/#....#/#....#/#..#.#/#...#./.###.#", "R": "#####./#....#/#....#/#....#/#####./#.#.../#..#../#...#./#....#/#....#", "S": ".####./#....#/#...../#...../.####./.....#/.....#/.....#/#....#/.####.", "T": "#####/..#../..#../..#../..#../..#../..#../..#../..#../..#..", "U": "#....#/#....#/#....#/#....#/#....#/#....#/#....#/#....#/#....#/.####.", "V": "#....#/#....#/#....#/#....#/#....#/.#..#./.#..#./.#..#./..##../..##..", "W": "#....#/#....#/#....#/#....#/#....#/#.##.#/#.##.#/##..##/##..##/#....#", "X": "#....#/#....#/.#..#./.#..#./..##../..##../.#..#./.#..#./#....#/#....#", "Y": "#...#/#...#/.#.#./.#.#./..#../..#../..#../..#../..#../..#..", "Z": "######/.....#/....#./....#./...#../..#.../.#..../.#..../#...../######", "0": ".####./#....#/#...##/#..#.#/#..#.#/#.#..#/#.#..#/##...#/#....#/.####.", "1": ".#./##./.#./.#./.#./.#./.#./.#./.#./###", "2": ".####./#....#/.....#/.....#/....#./...#../..#.../.#..../#...../######", "3": ".####./#....#/.....#/.....#/..###./.....#/.....#/.....#/#....#/.####.", "4": "....#./...##./..#.#./.#..#./#...#./######/....#./....#./....#./....#.", "5": "######/#...../#...../#####./.....#/.....#/.....#/.....#/#....#/.####.", "6": ".####./#...../#...../#####./#....#/#....#/#....#/#....#/#....#/.####.", "7": "######/.....#/....#./....#./...#../...#../..#.../..#.../..#.../..#...", "8": ".####./#....#/#....#/#....#/.####./#....#/#....#/#....#/#....#/.####.", "9": ".####./#....#/#....#/#....#/#....#/.#####/.....#/.....#/.....#/.####.", ",": "../../../../../../../../.#/.#/#.", ".": "./././././././././#", "'": "#/#/#", "!": "#/#/#/#/#/#/#/./#/#", "?": ".####./#....#/.....#/....#./...#../..#.../..#.../....../..#.../..#...", "-": "..../..../..../..../..../####", "&": ".##.../#..#../#..#../.##.../.##..#/#..#.#/#...#./#...#./#..#.#/.##..#" }

/** Lays a line of text out as cells: two cells between glyphs, three for a space. */
function layoutLine(text: string): Cells {
  const rows = 11
  const parts: string[][] = []
  for (const ch of text.toUpperCase()) parts.push(ch === " " ? ["..."] : (GLYPHS[ch] || "..").split("/"))
  const cols = Math.max(1, parts.reduce((n, g, i) => n + g[0].length + (i ? 2 : 0), 0))
  const on = new Uint8Array(cols * rows)
  let x0 = 0
  parts.forEach((g, i) => {
    if (i) x0 += 2
    g.forEach((row, y) => {
      for (let x = 0; x < row.length; x++) if (row[x] === "#") on[y * cols + x0 + x] = 1
    })
    x0 += g[0].length
  })
  return { cols, rows, on }
}
// #endregion

function cell(i: number): number {
  const s = Math.sin(i * 12.9898) * 43758.5453
  return s - Math.floor(s)
}

const SECTIONS = [
  { id: "work", label: "Work", note: "Seven cards, one studio" },
  { id: "process", label: "Process", note: "How every detail is kept" },
  { id: "build", label: "Build", note: "Shipping it with you" },
] as const

function Key({ k }: { k: string }) {
  return <span className="pb-key">{k}</span>
}

export default function PointBustTemplate({
  height = "100svh",
  headline = "HI, I'M KEDHAR",
  name = "Kedhareswer",
  email = "hello@example.com",
  timeZone = "Asia/Kolkata",
  points = 26000,
  projects = DEFAULT_PROJECTS,
  assetBase = BASE,
  className,
  style,
}: PointBustTemplateProps) {
  const rootRef = React.useRef(null as HTMLDivElement | null)
  const trackRef = React.useRef(null as HTMLDivElement | null)
  const stageRef = React.useRef(null as HTMLDivElement | null)
  const glRef = React.useRef(null as HTMLCanvasElement | null)
  const clipRef = React.useRef(null as HTMLDivElement | null)
  const headRef = React.useRef(null as HTMLCanvasElement | null)
  const heroRef = React.useRef(null as HTMLDivElement | null)
  const frameRef = React.useRef(null as HTMLDivElement | null)
  const memRef = React.useRef(null as HTMLDivElement | null)
  const buildRef = React.useRef(null as HTMLDivElement | null)
  const [clock, setClock] = React.useState("--:--:--")
  const [range, setRange] = React.useState("Week" as Range)
  const [typed, setTyped] = React.useState(0)
  const [menu, setMenu] = React.useState(false)
  const menuRef = React.useRef(null as HTMLDivElement | null)
  const menuBtnRef = React.useRef(null as HTMLButtonElement | null)
  const menuId = "pb-menu-" + React.useId().replace(/:/g, "")
  const typingRef = React.useRef({ on: false, timer: 0 })
  const mailto = "mailto:" + email

  React.useEffect(() => {
    let f: Intl.DateTimeFormat
    try {
      f = new Intl.DateTimeFormat("en-GB", { timeZone, hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false })
    } catch {
      f = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false })
    }
    const tick = () => setClock(f.format(new Date()))
    tick()
    const id = window.setInterval(tick, 1000)
    return () => window.clearInterval(id)
  }, [timeZone])

  const startTyping = React.useCallback((on: boolean) => {
    const t = typingRef.current
    if (t.on === on) return
    t.on = on
    window.clearInterval(t.timer)
    if (!on) {
      setTyped(0)
      return
    }
    let n = 0
    t.timer = window.setInterval(() => {
      n++
      setTyped(n)
      if (n >= TYPED.length) window.clearInterval(t.timer)
    }, 38)
  }, [])

  useIso(() => {
    const root = rootRef.current!
    const track = trackRef.current!
    const stage = stageRef.current!
    const canvas = glRef.current!
    const clip = clipRef.current!
    const hcan = headRef.current!
    const hero = heroRef.current!
    const frame = frameRef.current!
    const mem = memRef.current!
    const build = buildRef.current!
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches

    let W = 1
    let H = 1
    let sz = "l"
    let k = 1
    let disposed = false

    // ---- WebGL -----------------------------------------------------------------------------------
    let renderer: THREE.WebGLRenderer | null = null
    try {
      renderer = new THREE.WebGLRenderer({ canvas, antialias: false, alpha: true, powerPreference: "high-performance" })
    } catch {
      renderer = null
    }
    const scene3 = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(28, 1, 0.05, 60)
    const uniforms = {
      uA: { value: new THREE.Matrix4() },
      uB: { value: new THREE.Matrix4() },
      uBurst: { value: 0 },
      uIntro: { value: reduce ? 1 : 0 },
      uTime: { value: 0 },
      uRipple: { value: 0 },
      uSize: { value: 4 },
      uAspect: { value: 1 },
      uView: { value: new THREE.Vector2(1, 1) },
      uPtr: { value: new THREE.Vector2(9, 9) },
      uC1: { value: new THREE.Color("#e3ea8c") },
      uC2: { value: new THREE.Color("#d6c6fb") },
    }
    const material = new THREE.ShaderMaterial({ uniforms, vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending })
    const geometry = new THREE.BufferGeometry()
    const cloud = new THREE.Points(geometry, material)
    cloud.frustumCulled = false
    scene3.add(cloud)
    let spacing = 0.01
    let loaded = false
    let introAt = 0

    const img = new Image()
    img.crossOrigin = "anonymous"
    img.onload = () => {
      if (disposed) return
      const c = document.createElement("canvas")
      c.width = img.naturalWidth
      c.height = img.naturalHeight
      const g = c.getContext("2d", { willReadFrequently: true })!
      g.drawImage(img, 0, 0)
      const d = g.getImageData(0, 0, c.width, c.height).data
      let lit = 0
      for (let i = 3; i < d.length; i += 4) if (d[i] > 127) lit++
      // the count follows the stage height, so the hero's points sit about 2.5 px apart at any size
      const sh = stage.getBoundingClientRect().height || window.innerHeight
      const want = Math.round(points * Math.max(0.3, Math.min(1.6, (sh / 900) ** 2)) * (window.innerWidth < 700 ? 0.8 : 1))
      const st = stride(lit, want)
      const pos: number[] = []
      const rnd: number[] = []
      const shade: number[] = []
      const ih = c.height
      let n = 0
      for (let gy = 0; gy < c.height; gy += st)
        for (let gx = 0; gx < c.width; gx += st) {
          const i = (Math.floor(gy) * c.width + Math.floor(gx)) * 4
          if (d[i + 3] < 128) continue
          pos.push(((gx - c.width / 2) / ih) * 2, (-(gy - ih / 2) / ih) * 2, (d[i] / 255 - 0.5) * 1.05)
          rnd.push(cell(n * 3 + 1), cell(n * 3 + 2), cell(n * 3 + 3))
          shade.push(d[i + 1] / 255)
          n++
        }
      spacing = (st / ih) * 2
      geometry.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3))
      geometry.setAttribute("aRand", new THREE.Float32BufferAttribute(rnd, 3))
      geometry.setAttribute("aShade", new THREE.Float32BufferAttribute(shade, 1))
      loaded = true
      introAt = performance.now()
      root.dataset.points = String(n)
      root.dataset.ready = ""
    }
    img.onerror = () => {
      root.dataset.ready = ""
    }
    img.src = assetBase + "head.webp"
    // the chrome fades in after the points start to gather, or after a moment if the bust is slow
    const readyTimer = window.setTimeout(() => (root.dataset.ready = ""), 2600)

    // ---- pixel headline -------------------------------------------------------------------------------
    const hg = hcan.getContext("2d")!
    let lines: Cells[] = []
    let narrow = false
    let split = false
    const rest = { x: 0, y: 0, r: 0 }
    const buildLines = () => {
      narrow = sz === "s"
      // on wide screens the line parts around the face: the first words to its left, the rest to its right
      const parts = headLines(headline, true)
      split = !narrow && parts.length === 2
      lines = parts.map(layoutLine)
    }

    // ---- layout ------------------------------------------------------------------------------------------
    const resize = () => {
      const r = stage.getBoundingClientRect()
      W = Math.max(1, r.width)
      H = Math.max(1, r.height)
      sz = W < 700 && H > W * 0.9 ? "s" : W < 1100 ? "m" : "l"
      k = Math.max(0.6, Math.min(1.15, Math.min(W / 1440, H / 900)))
      root.style.setProperty("--pb-k", k.toFixed(3))
      root.dataset.size = sz
      if (H < 560) root.dataset.short = ""
      else delete root.dataset.short
      const dpr = Math.min(2, window.devicePixelRatio || 1)
      renderer?.setPixelRatio(dpr)
      renderer?.setSize(W, H, false)
      hcan.width = Math.round(W * dpr)
      hcan.height = Math.round(H * dpr)
      buildLines()
    }

    // ---- pointer -----------------------------------------------------------------------------------
    const ptr = { x: 0, y: 0, inside: false, energy: 0, lx: 0, ly: 0 }
    const look = { yaw: 0, pitch: 0 }
    const onMove = (e: PointerEvent) => {
      const r = stage.getBoundingClientRect()
      const x = e.clientX - r.left
      const y = e.clientY - r.top
      ptr.energy = Math.min(1.6, ptr.energy + Math.hypot(x - ptr.lx, y - ptr.ly) / 260)
      ptr.lx = x
      ptr.ly = y
      ptr.x = x
      ptr.y = y
      ptr.inside = true
    }
    const onLeave = () => {
      ptr.inside = false
    }
    stage.addEventListener("pointermove", onMove)
    stage.addEventListener("pointerleave", onLeave)

    // ---- frame loop ----------------------------------------------------------------------------------
    let uS = -1
    let last = performance.now()
    let raf = 0
    let visible = true
    const tmp = { m: new THREE.Matrix4(), r: new THREE.Matrix4(), e: new THREE.Euler(), v: new THREE.Vector3() }
    const headMatrix = (p: HeadPose, out: THREE.Matrix4) => {
      const pivot = 0.25
      tmp.e.set(look.pitch * (0.35 + 0.65 * p.far), p.yaw + look.yaw * (0.35 + 0.65 * p.far), 0, "YXZ")
      tmp.r.makeRotationFromEuler(tmp.e)
      out.makeTranslation(p.x, p.y + pivot, 0).multiply(tmp.r).multiply(tmp.m.makeTranslation(0, -pivot, 0))
    }
    const mix = (a: HeadPose, b: HeadPose, t: number): HeadPose => ({ x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: a.z + (b.z - a.z) * t, yaw: a.yaw + (b.yaw - a.yaw) * t, far: a.far + (b.far - a.far) * t })
    const cards = Array.from(frame.querySelectorAll<HTMLElement>("[data-card]"))
    const titleEl = frame.querySelector<HTMLElement>(".pb-ftitle")
    const memInner = mem.firstElementChild as HTMLElement
    const buildInner = build.firstElementChild as HTMLElement

    const drawHeadline = (fade: number, hx: number, hy: number, hr: number, intro: number) => {
      hg.setTransform(1, 0, 0, 1, 0, 0)
      hg.clearRect(0, 0, hcan.width, hcan.height)
      if (fade <= 0.001 || !lines.length) return
      const dpr = hcan.width / W
      hg.setTransform(dpr, 0, 0, dpr, 0, 0)
      const margin = W * (narrow ? 0.05 : 0.03)
      const maxCols = Math.max(...lines.map((l) => l.cols))
      let cw = (W - 2 * margin) / maxCols
      let lefts: number[] = []
      if (split) {
        // the face sits in the gap; each half sizes to its own side so neither runs off the page
        const half = rest.r * 0.98
        cw = Math.min((rest.x - half - margin) / lines[0].cols, (W - margin - rest.x - half) / lines[1].cols, W / 90)
        lefts = [rest.x - half - lines[0].cols * cw, rest.x + half]
      }
      const ch = cw
      const gap = Math.max(0.6, cw * 0.18)
      const lineGap = ch * 3
      const totalH = split ? lines[0].rows * ch : lines.reduce((s, l) => s + l.rows * ch, 0) + lineGap * (lines.length - 1)
      let top = split ? rest.y - totalH / 2 : narrow ? H * 0.115 : H * 0.4 - totalH / 2
      hg.fillStyle = "rgba(214,214,222," + (0.92 * fade).toFixed(3) + ")"
      let idx = 0
      let inkL = W
      let inkR = 0
      lines.forEach((l, li) => {
        const left = split ? lefts[li] : (W - l.cols * cw) / 2
        inkL = Math.min(inkL, left)
        inkR = Math.max(inkR, left + l.cols * cw - gap)
        for (let y = 0; y < l.rows; y++)
          for (let x = 0; x < l.cols; x++) {
            if (!l.on[y * l.cols + x]) continue
            idx++
            if (intro < 1 && cell(idx * 7 + 3) * 0.85 > intro) continue
            const px = left + x * cw
            const py = top + y * ch
            const dx = (px - hx) / hr
            const dy = (py - hy) / (hr * 1.35)
            const f = clamp01((Math.sqrt(dx * dx + dy * dy) - 0.62) / 0.55)
            if (!narrow && f < 1 && f <= bayer(x, y)) continue
            hg.fillRect(px, py, cw - gap, ch - gap)
          }
        if (!split) top += l.rows * ch + lineGap
      })
      root.dataset.headline = Math.round(inkL) + "," + Math.round(inkR)
    }

    const frameRect = (pull: number) => {
      let fw: number
      let fh: number
      let fy: number
      if (sz === "s") {
        fw = W - 32
        fh = H * 0.4
        fy = H * 0.27
      } else {
        fw = Math.min(W * (sz === "m" ? 0.6 : 0.56), 1060)
        fh = H * 0.58
        fy = H * 0.235
      }
      const fx = (W - fw) / 2
      return { x: fx * pull, y: fy * pull, w: W + (fw - W) * pull, h: H + (fh - H) * pull, r: 26 * k * pull }
    }

    const loop = (now: number) => {
      raf = requestAnimationFrame(loop)
      if (!visible) return
      const dt = Math.min(0.05, (now - last) / 1000)
      last = now
      const tr = track.getBoundingClientRect()
      const u = Math.max(0, Math.min(TRACK - 1, -tr.top / H))
      uS = uS < 0 || reduce ? u : uS + (u - uS) * (1 - Math.exp(-dt * 7))
      const s = scene(uS)
      const P = poses(sz)

      // frame + background
      const fr = frameRect(s.pull)
      root.style.setProperty("--pb-pull", s.pull.toFixed(3))
      clip.style.clipPath = "inset(" + fr.y.toFixed(1) + "px " + (W - fr.x - fr.w).toFixed(1) + "px " + (H - fr.y - fr.h).toFixed(1) + "px " + fr.x.toFixed(1) + "px round " + fr.r.toFixed(1) + "px)"
      frame.style.transform = "translate(" + fr.x.toFixed(1) + "px," + fr.y.toFixed(1) + "px)"
      frame.style.width = fr.w.toFixed(1) + "px"
      frame.style.height = fr.h.toFixed(1) + "px"
      frame.style.visibility = s.pull > 0.02 ? "visible" : "hidden"
      cards.forEach((c, i) => {
        const v = s.cards[i]
        const o = 1 - v
        c.style.opacity = Math.min(1, v * 1.6).toFixed(3)
        c.style.filter = o > 0.002 ? "blur(" + (16 * o).toFixed(2) + "px)" : "none"
        const dx = Number(c.dataset.dx || 0) * o * 220 * k
        const dy = Number(c.dataset.dy || 0) * o * 160 * k
        c.style.translate = dx.toFixed(1) + "px " + dy.toFixed(1) + "px"
        c.style.scale = (1 + 0.9 * o * o).toFixed(3)
        c.style.visibility = v > 0.003 ? "visible" : "hidden"
      })
      if (titleEl) {
        titleEl.style.opacity = s.title.toFixed(3)
        titleEl.style.translate = "0 " + ((1 - s.title) * 14).toFixed(1) + "px"
      }
      startTyping(s.cards[5] > 0.9)

      // hero copy
      hero.style.opacity = (1 - s.heroOut).toFixed(3)
      hero.style.filter = s.heroOut > 0.002 ? "blur(" + (10 * s.heroOut).toFixed(2) + "px)" : "none"
      hero.style.visibility = s.heroOut < 0.995 ? "visible" : "hidden"

      // panes
      memInner.style.transform = "translateY(" + paneY(s.memory, mem.clientHeight, memInner.offsetHeight, false).toFixed(1) + "px)"
      buildInner.style.transform = "translateY(" + paneY(s.build, build.clientHeight, buildInner.offsetHeight, true).toFixed(1) + "px)"
      mem.style.visibility = s.memory > 0 && s.memory < 1 ? "visible" : "hidden"
      build.style.visibility = s.build > 0 ? "visible" : "hidden"

      // pointer + head
      const time = now / 1000
      ptr.energy *= Math.exp(-dt * 2.2)
      const vx = fr.w
      const vy = fr.h
      const tx = ptr.inside ? ((ptr.x - fr.x) / vx) * 2 - 1 : 9
      const ty = ptr.inside ? -(((ptr.y - fr.y) / vy) * 2 - 1) : 9
      uniforms.uPtr.value.set(tx, ty)
      const ripT = reduce || !ptr.inside ? 0 : Math.min(1.2, 0.55 + ptr.energy)
      uniforms.uRipple.value += (ripT - uniforms.uRipple.value) * (1 - Math.exp(-dt * 5))
      const ly = ptr.inside ? Math.max(-1, Math.min(1, (ptr.x / W) * 2 - 1)) : 0
      const lp = ptr.inside ? Math.max(-1, Math.min(1, (ptr.y / H) * 2 - 1)) : 0
      const ease = reduce ? 1 : 1 - Math.exp(-dt * 3.2)
      look.yaw += (ly * 0.5 - look.yaw) * ease
      look.pitch += (lp * 0.22 - look.pitch) * ease
      const A = mix(P.hero, P.left, s.dolly)
      headMatrix(A, uniforms.uA.value)
      headMatrix(P.right, uniforms.uB.value)
      uniforms.uBurst.value = reduce ? (s.burst > 0.5 ? 1 : 0) : s.burst
      const z = A.z + (P.right.z - A.z) * s.burst
      camera.position.set(0, 0, z)
      camera.aspect = vx / vy
      camera.updateProjectionMatrix()
      uniforms.uAspect.value = vx / vy
      // small points are jittered by up to one pitch: the regular grid would beat against the pixel grid
      uniforms.uView.value.set(vx * (renderer ? renderer.getPixelRatio() : 1), vy * (renderer ? renderer.getPixelRatio() : 1))
      uniforms.uTime.value = time
      if (loaded && !reduce) uniforms.uIntro.value = clamp01((now - introAt) / 1400)
      const intro = uniforms.uIntro.value
      const focal = vy / (2 * Math.tan((camera.fov * Math.PI) / 360))
      uniforms.uSize.value = focal * spacing * 0.74 * (renderer ? renderer.getPixelRatio() : 1)

      // the headline dithers away around the head's projected position
      tmp.v.set(0, 0.42, 0).applyMatrix4(uniforms.uA.value).project(camera)
      const hx = fr.x + (tmp.v.x * 0.5 + 0.5) * vx
      const hy = fr.y + (-tmp.v.y * 0.5 + 0.5) * vy
      const hr = (0.62 * focal) / Math.max(0.5, z)
      if (s.heroOut < 0.001 || !rest.r) {
        // the split headline is laid out around the resting head, so it holds still while it blurs out
        rest.x = hx
        rest.y = hy + 0.55 * hr // eye level
        rest.r = hr
      }
      drawHeadline((1 - s.heroOut) * (loaded ? 1 : 0), hx, hy, hr, reduce ? 1 : clamp01((intro - 0.25) / 0.6))
      hcan.style.filter = s.heroOut > 0.002 ? "blur(" + (14 * s.heroOut).toFixed(2) + "px)" : "none"

      if (renderer && loaded) {
        renderer.setScissorTest(true)
        renderer.setViewport(0, 0, W, H)
        renderer.setScissor(0, 0, W, H)
        renderer.setClearColor(0x000000, 0)
        renderer.clear()
        renderer.setViewport(fr.x, H - fr.y - fr.h, fr.w, fr.h)
        renderer.setScissor(fr.x, H - fr.y - fr.h, fr.w, fr.h)
        renderer.render(scene3, camera)
      }
      root.dataset.u = uS.toFixed(3)
      root.dataset.pitch = (uniforms.uSize.value / z / 0.74).toFixed(2)
      const sec = uS < 1.2 ? "" : uS < 3.1 ? "work" : uS < 5.9 ? "process" : "build"
      if (root.dataset.sec !== sec) {
        root.dataset.sec = sec
        root.querySelectorAll<HTMLElement>("a[data-sec]").forEach((a) => {
          if (a.dataset.sec === sec) a.setAttribute("aria-current", "location")
          else a.removeAttribute("aria-current")
        })
      }
      tmp.v.set(0, 0.42, 0).applyMatrix4(s.burst > 0.5 ? uniforms.uB.value : uniforms.uA.value).project(camera)
      root.dataset.head = Math.round(fr.x + (tmp.v.x * 0.5 + 0.5) * vx) + "," + Math.round(fr.y + (-tmp.v.y * 0.5 + 0.5) * vy) + "," + Math.round(hr)
    }

    resize()
    const ro = new ResizeObserver(resize)
    ro.observe(stage)
    const io = new IntersectionObserver((es) => {
      visible = es[0]?.isIntersecting ?? true
      last = performance.now()
    })
    io.observe(track)
    raf = requestAnimationFrame(loop)

    return () => {
      disposed = true
      cancelAnimationFrame(raf)
      ro.disconnect()
      io.disconnect()
      stage.removeEventListener("pointermove", onMove)
      stage.removeEventListener("pointerleave", onLeave)
      window.clearInterval(typingRef.current.timer)
      window.clearTimeout(readyTimer)
      typingRef.current.on = false
      geometry.dispose()
      material.dispose()
      renderer?.dispose()
    }
  }, [headline, points, assetBase, startTyping])

  React.useEffect(() => {
    // closed, the menu is out of the tab order and the accessibility tree (React 18 has no inert prop)
    menuRef.current?.toggleAttribute("inert", !menu)
    if (!menu) return
    const first = menuRef.current?.querySelector("a")
    const t = window.setTimeout(() => first?.focus({ preventScroll: true }), 60)
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return
      setMenu(false)
      menuBtnRef.current?.focus({ preventScroll: true })
    }
    const onDown = (e: PointerEvent) => {
      const n = e.target as Node
      if (menuRef.current?.contains(n) || menuBtnRef.current?.contains(n)) return
      setMenu(false)
    }
    document.addEventListener("keydown", onKey)
    document.addEventListener("pointerdown", onDown)
    return () => {
      window.clearTimeout(t)
      document.removeEventListener("keydown", onKey)
      document.removeEventListener("pointerdown", onDown)
    }
  }, [menu])

  const goto = (u: number) => (e: React.MouseEvent) => {
    e.preventDefault()
    const t = trackRef.current
    if (!t) return
    const top = t.getBoundingClientRect().top + window.scrollY
    window.scrollTo({ top: top + (u * t.clientHeight) / TRACK, behavior: "smooth" })
  }

  const bars = SHIPPED[range]
  const peak = Math.max(...bars)

  return (
    <div ref={rootRef} className={"pb-root" + (className ? " " + className : "")} style={style}>
      <style>{CSS}</style>
      <div ref={trackRef} className="pb-track" style={{ height: "calc(" + TRACK + " * " + height + ")" }}>
        <div ref={stageRef} className="pb-stage" style={{ height }}>
          <div className="pb-page" aria-hidden="true" />
          <div ref={clipRef} className="pb-clip">
            <div className="pb-ink" />
            <canvas ref={headRef} className="pb-headline" aria-hidden="true" />
            <canvas ref={glRef} className="pb-gl" aria-hidden="true" />
          </div>

          <header className="pb-nav">
            <nav className="pb-pill" aria-label="Main">
              <button ref={menuBtnRef} type="button" className="pb-grid" aria-label={menu ? "Close menu" : "Open menu"} aria-expanded={menu} aria-controls={menuId} onClick={() => setMenu((m) => !m)}>
                <span className="pb-dots" aria-hidden="true">
                  {Array.from({ length: 9 }, (_, i) => <i key={i} />)}
                </span>
              </button>
              <span className="pb-clock" aria-label="Local time">{clock}</span>
              <span className="pb-sep" />
              <span className="pb-status">
                <i />
                Kedhar is building
              </span>
              <span className="pb-sep pb-wide" />
              {SECTIONS.map((x) => (
                <a key={x.id} className="pb-link pb-wide" data-sec={x.id} href={"#" + x.id} onClick={goto(ANCHORS[x.id])}>{x.label}</a>
              ))}
              <a className="pb-cta" href={mailto}>Start a project</a>
            </nav>
            <div id={menuId} ref={menuRef} className="pb-menu" role="dialog" aria-modal="false" aria-label="Menu" data-open={menu ? "" : undefined}>
              <ol>
                {SECTIONS.map((x, i) => (
                  <li key={x.id} style={{ transitionDelay: menu ? 60 + i * 45 + "ms" : "0ms" }}>
                    <a data-sec={x.id} href={"#" + x.id} onClick={(e) => { setMenu(false); goto(ANCHORS[x.id])(e) }}>
                      <small>{"0" + (i + 1)}</small>
                      {x.label}
                      <span>{x.note}</span>
                    </a>
                  </li>
                ))}
              </ol>
              <div className="pb-menu-foot" style={{ transitionDelay: menu ? "200ms" : "0ms" }}>
                <a href={mailto}>{email}</a>
                <span>{clock} · Hyderabad</span>
              </div>
            </div>
          </header>

          <div ref={heroRef} className="pb-hero">
            <h1 className="pb-sr">{headline.replace(/\n/g, " ")}</h1>
            <div className="pb-badges">
              <span className="pb-chip"><i />Open for work</span>
              <span className="pb-meta">Folio 26 · Hyderabad, IN</span>
            </div>
            <p className="pb-tag">
              {name} designs interfaces
              <br />
              <span>that notice you back.</span>
            </p>
          </div>

          <div ref={frameRef} className="pb-frame" id="work">
            <div className="pb-ftitle">
              <span className="pb-chip"><i />Studio</span>
              <h2>
                Every project I run,
                <br />
                <span>in one calm room.</span>
              </h2>
            </div>
            <figure className="pb-card pb-photo pb-c1" data-card data-dx="-1.2" data-dy="-0.6">
              <img src={assetBase + projects[0].image} alt={projects[0].title} width={360} height={300} loading="lazy" />
              <figcaption><span>{projects[0].title}</span><span>{projects[0].count}</span></figcaption>
            </figure>
            <figure className="pb-card pb-photo pb-c2" data-card data-dx="-1" data-dy="0.7">
              <img src={assetBase + projects[1].image} alt={projects[1].title} width={300} height={250} loading="lazy" />
              <figcaption><span>{projects[1].title}</span><span>{projects[1].count}</span></figcaption>
            </figure>
            <a className="pb-card pb-add pb-c3" data-card data-dx="-1.5" data-dy="0.2" href={mailto}>
              Add a brief <b aria-hidden="true">+</b>
            </a>
            <div className="pb-card pb-tools pb-c4" data-card data-dx="1" data-dy="-0.9">
              <span>Prototype <Key k="⌘P" /></span>
              <span>Review <Key k="⌘R" /></span>
              <span>Later <Key k="L" /></span>
            </div>
            <div className="pb-card pb-focus pb-c5" data-card data-dx="1.4" data-dy="-0.2">
              <div className="pb-ch"><span>Shipped this week</span><em>+12%</em></div>
              <div className="pb-bars">
                {SHIPPED.Week.map((v, i) => (
                  <i key={i} className={i === 6 ? "pb-now" : ""} style={{ height: (v / 9) * 100 + "%" }} />
                ))}
              </div>
              <div className="pb-axis"><span>Thu</span><span>Now</span></div>
            </div>
            <div className="pb-card pb-compose pb-c6" data-card data-dx="0" data-dy="1.2">
              <span>{TYPED.slice(0, typed)}</span>
              <i className="pb-caret" aria-hidden="true" />
            </div>
            <div className="pb-card pb-toast pb-c7" data-card data-dx="1.2" data-dy="0.8">
              <b aria-hidden="true">
                <svg viewBox="0 0 12 12" width="10" height="10"><path d="M2.5 6.2l2.3 2.3 4.7-5" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>
              </b>
              Sent. Client 1 has the first draft.
            </div>
          </div>

          <div ref={memRef} className="pb-pane pb-right" id="process">
            <div className="pb-flow">
              <div className="pb-pills"><span className="pb-chip"><i />In the details</span><span className="pb-meta">Process</span></div>
              <h2 className="pb-h2">
                Kedhar keeps every detail.
                <br />
                <span>Nothing slips between calls.</span>
              </h2>
              <p className="pb-p">Briefs, feedback and the promises made to Client 1, Client 2 and Client 3, written down in one place you can read too.</p>
              <div className="pb-tags">
                {["Briefs", "Feedback", "Decisions", "Deadlines"].map((t) => <span key={t}>{t}</span>)}
              </div>
              <div className="pb-box">
                <div className="pb-ch">
                  <span>Components shipped</span>
                  <div className="pb-seg" role="tablist" aria-label="Range">
                    {(Object.keys(SHIPPED) as Range[]).map((r) => (
                      <button key={r} type="button" role="tab" aria-selected={range === r} className={range === r ? "pb-on" : ""} onClick={() => setRange(r)}>{r}</button>
                    ))}
                  </div>
                </div>
                <div className={"pb-bars pb-big" + (bars.length > 12 ? " pb-thin" : "")}>
                  {bars.map((v, i) => (
                    <i key={range + i} className={i === bars.length - 1 ? "pb-now" : ""} style={{ height: (v / peak) * 100 + "%", animationDelay: i * 18 + "ms" }} />
                  ))}
                </div>
                <div className="pb-foot">{range === "Day" ? "14 today" : range === "Week" ? "45 this week" : "164 this month"} · 3 waiting for review</div>
              </div>
              <div className="pb-box">
                <div className="pb-ch"><span>Where the work goes</span><span className="pb-badge">Open source</span></div>
                <div className="pb-meter"><i /></div>
                <div className="pb-legend"><span><i className="pb-dot" />In your repo · 100%</span><span><i className="pb-dot pb-off" />Locked away · 0%</span></div>
                <div className="pb-keys">
                  <a href={mailto}>Get the source <Key k="⌘D" /></a>
                  <a href={mailto}>Export <Key k="⌘E" /></a>
                </div>
              </div>
            </div>
          </div>

          <div ref={buildRef} className="pb-pane pb-left" id="build">
            <div className="pb-flow">
              <div className="pb-pills"><span className="pb-chip"><i className="pb-live" />Live</span><span className="pb-meta">Build</span></div>
              <h2 className="pb-h2">
                He builds it with you.
                <br />
                <span>And checks in before it ships.</span>
              </h2>
              <p className="pb-p">Interfaces, motion and agent tooling, built in the open with a review at every step. Project 01 and Project 02 started exactly like this.</p>
              <div className="pb-keys">
                <a href={mailto}>Send a brief <Key k="⌘B" /></a>
                <span>Reviews <Key k="⌘R" /></span>
                <span>Later <Key k="L" /></span>
              </div>
              <div className="pb-box">
                <div className="pb-ch"><span>Hours in the editor today</span><span className="pb-badge">6.4 h</span></div>
                <div className="pb-bars pb-hours">
                  {HOURS.map((v, i) => (
                    <i key={i} className={(i === HOURS.length - 1 ? "pb-now " : "") + (v ? "" : "pb-idle")} style={{ height: v ? (v / 9) * 100 + "%" : undefined }} />
                  ))}
                </div>
                <div className="pb-axis pb-axis5"><span>6 AM</span><span>10 AM</span><span>2 PM</span><span>6 PM</span><span>Now</span></div>
                <div className="pb-foot">212 components shipped this year · 3 in review</div>
              </div>
              <div className="pb-box">
                <div className="pb-ch"><span>Deep work</span><span className="pb-badge pb-lime">Needs you · 3</span></div>
                <div className="pb-big-n">78<small>%</small></div>
                <div className="pb-foot pb-tight">built while heads-down</div>
                <div className="pb-ticks" aria-hidden="true">
                  {Array.from({ length: 44 }, (_, i) => <i key={i} className={i >= 34 ? "pb-y" : ""} />)}
                </div>
                <div className="pb-foot">22% needed your call · reviews at 6 PM</div>
              </div>
            </div>
          </div>
        </div>
      </div>
      <footer className="pb-footer">
        <div className="pb-fmain">
          <div className="pb-fcall">
            <span className="pb-chip"><i />Taking briefs for 2026</span>
            <h2 className="pb-h2">
              Have something to build?
              <br />
              <span>{name} replies within a day.</span>
            </h2>
            <a className="pb-cta pb-fcta" href={mailto}>Start a project <b aria-hidden="true">→</b></a>
          </div>
          <nav className="pb-fcols" aria-label="Footer">
            <div>
              <h3>Sections</h3>
              {SECTIONS.map((x) => <a key={x.id} href={"#" + x.id} onClick={goto(ANCHORS[x.id])}>{x.label}</a>)}
            </div>
            <div>
              <h3>Contact</h3>
              <a href={mailto}>{email}</a>
              <span>Hyderabad, IN · {clock}</span>
              <span>Client 1 · Client 2 · Client 3</span>
            </div>
          </nav>
        </div>
        <div className="pb-fbar">
          <span>© 2026 {name}</span>
          <a href="#top" onClick={goto(0)}>Back to top <b aria-hidden="true">↑</b></a>
        </div>
      </footer>
    </div>
  )
}

const SANS = "Inter, ui-sans-serif, system-ui, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"

const CSS =
  ".pb-root{--pb-ink:#0a0a0c;--pb-page:#e4e3e9;--pb-text:#f1f0f4;--pb-mute:#8f8e98;--pb-card:rgba(40,40,46,.74);--pb-line:rgba(255,255,255,.08);--pb-lilac:#c7aaf3;--pb-lime:#e7ec3c;--pb-k:1;--pb-pull:0;" +
  "position:relative;width:100%;background:var(--pb-ink);color:var(--pb-text);font-family:" + SANS + ";-webkit-font-smoothing:antialiased;overflow-x:clip}" +
  ":where(.dark) .pb-root{--pb-page:#1b1b21}" +
  ".pb-root *{box-sizing:border-box}" +
  ".pb-root img{max-width:none;display:block}" +
  ".pb-root :where(a,button){color:inherit;text-decoration:none;font:inherit;background:none;border:0;padding:0;cursor:pointer}" +
  ".pb-root :where(h1,h2,h3,p,figure){margin:0}" +
  ".pb-sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}" +
  ".pb-track{position:relative}" +
  ".pb-stage{position:sticky;top:0;overflow:hidden;width:100%}" +
  ".pb-page{position:absolute;inset:0;background:var(--pb-page);opacity:var(--pb-pull)}" +
  ".pb-clip{position:absolute;inset:0}" +
  ".pb-ink{position:absolute;inset:0;background:radial-gradient(120% 90% at 50% 70%,#141418 0%,var(--pb-ink) 60%)}" +
  ".pb-headline,.pb-gl{position:absolute;inset:0;width:100%;height:100%;display:block}" +
  /* nav */
  ".pb-nav{position:absolute;top:calc(18px * var(--pb-k));left:0;right:0;display:flex;justify-content:center;z-index:5;pointer-events:none}" +
  ".pb-pill{pointer-events:auto;display:flex;align-items:center;gap:calc(14px * var(--pb-k));height:calc(46px * var(--pb-k));padding:0 calc(6px * var(--pb-k));border-radius:calc(14px * var(--pb-k));background:rgba(30,30,35,.82);border:1px solid var(--pb-line);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);font-size:calc(13px * var(--pb-k));white-space:nowrap}" +
  ".pb-grid{display:grid;place-items:center;width:calc(34px * var(--pb-k));height:calc(34px * var(--pb-k));border-radius:calc(9px * var(--pb-k));background:rgba(255,255,255,.07);color:#bdbcc6;transition:background .3s,color .3s}" +
  ".pb-grid[aria-expanded=true]{background:var(--pb-lime);color:#121208}" +
  ".pb-grid:focus-visible,.pb-root a:focus-visible,.pb-root button:focus-visible{outline:2px solid var(--pb-lilac);outline-offset:2px}" +
  /* the nine dots fold into a cross: the corners slide in to the centre line, the edges fade */
  ".pb-dots{position:relative;display:block;width:14px;height:14px}" +
  ".pb-dots i{position:absolute;width:2.6px;height:2.6px;border-radius:.7px;background:currentColor;transition:transform .45s cubic-bezier(.65,0,.35,1),opacity .3s}" +
  ".pb-dots i:nth-child(3n+1){left:.2px}.pb-dots i:nth-child(3n+2){left:5.7px}.pb-dots i:nth-child(3n){left:11.2px}" +
  ".pb-dots i:nth-child(-n+3){top:.2px}.pb-dots i:nth-child(n+4):nth-child(-n+6){top:5.7px}.pb-dots i:nth-child(n+7){top:11.2px}" +
  ".pb-grid[aria-expanded=true] .pb-dots i:nth-child(1){transform:translate(2.75px,2.75px)}" +
  ".pb-grid[aria-expanded=true] .pb-dots i:nth-child(3){transform:translate(-2.75px,2.75px)}" +
  ".pb-grid[aria-expanded=true] .pb-dots i:nth-child(7){transform:translate(2.75px,-2.75px)}" +
  ".pb-grid[aria-expanded=true] .pb-dots i:nth-child(9){transform:translate(-2.75px,-2.75px)}" +
  ".pb-grid[aria-expanded=true] .pb-dots i:nth-child(2n){opacity:0;transform:scale(.3)}" +
  /* menu: drops out of the pill, rows follow one beat apart */
  ".pb-menu{position:absolute;top:calc(54px * var(--pb-k));left:50%;width:min(calc(100% - 32px),calc(360px * var(--pb-k)));transform:translate(-50%,-8px) scale(.97);transform-origin:50% 0;opacity:0;visibility:hidden;pointer-events:auto;padding:calc(8px * var(--pb-k));border-radius:calc(16px * var(--pb-k));background:rgba(26,26,31,.92);border:1px solid var(--pb-line);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);box-shadow:0 24px 60px -20px rgba(0,0,0,.7);transition:transform .45s cubic-bezier(.2,.8,.2,1),opacity .3s,visibility 0s .45s}" +
  ".pb-menu[data-open]{transform:translate(-50%,0) scale(1);opacity:1;visibility:visible;transition:transform .45s cubic-bezier(.2,.8,.2,1),opacity .3s,visibility 0s}" +
  ".pb-menu ol{list-style:none;margin:0;padding:0}" +
  ".pb-menu li{opacity:0;transform:translateY(6px);transition:opacity .35s,transform .45s cubic-bezier(.2,.8,.2,1)}" +
  ".pb-menu[data-open] li,.pb-menu[data-open] .pb-menu-foot{opacity:1;transform:none}" +
  ".pb-menu li a{display:grid;grid-template-columns:calc(30px * var(--pb-k)) 1fr;align-items:baseline;column-gap:4px;padding:calc(12px * var(--pb-k)) calc(12px * var(--pb-k));border-radius:calc(10px * var(--pb-k));font-size:calc(22px * var(--pb-k));letter-spacing:-.01em;color:#f1f0f4;transition:background .25s}" +
  ".pb-menu li a small{font-size:calc(11px * var(--pb-k));color:var(--pb-mute);font-variant-numeric:tabular-nums}" +
  ".pb-menu li a span{grid-column:2;font-size:calc(12px * var(--pb-k));color:var(--pb-mute);letter-spacing:0;margin-top:2px}" +
  ".pb-menu li a[aria-current]{background:rgba(255,255,255,.06)}" +
  ".pb-menu li a[aria-current] small{color:var(--pb-lime)}" +
  ".pb-menu-foot{display:flex;justify-content:space-between;gap:12px;margin-top:calc(6px * var(--pb-k));padding:calc(12px * var(--pb-k)) calc(12px * var(--pb-k)) calc(6px * var(--pb-k));border-top:1px solid var(--pb-line);font-size:calc(12px * var(--pb-k));color:var(--pb-mute);opacity:0;transform:translateY(6px);transition:opacity .35s,transform .45s cubic-bezier(.2,.8,.2,1)}" +
  ".pb-menu-foot a{color:#e9e8ee}" +
  ".pb-clock{font-variant-numeric:tabular-nums;color:#e9e8ee}" +
  ".pb-sep{width:1px;height:calc(16px * var(--pb-k));background:var(--pb-line)}" +
  ".pb-status{display:inline-flex;align-items:center;gap:8px;color:#bcbbc5}" +
  ".pb-status i,.pb-chip i{width:6px;height:6px;border-radius:50%;background:#8fd9a8;box-shadow:0 0 0 3px rgba(143,217,168,.14);animation:pb-blink 2.4s ease-in-out infinite}" +
  ".pb-link{position:relative;color:#c9c8d1;transition:color .25s}" +
  ".pb-link::after{content:'';position:absolute;left:50%;bottom:calc(-9px * var(--pb-k));width:4px;height:4px;margin-left:-2px;border-radius:50%;background:var(--pb-lime);transform:scale(0);transition:transform .35s cubic-bezier(.2,.8,.2,1)}" +
  ".pb-link[aria-current]{color:#fff}" +
  ".pb-link[aria-current]::after{transform:scale(1)}" +
  ".pb-cta{display:inline-flex;align-items:center;height:calc(34px * var(--pb-k));padding:0 calc(15px * var(--pb-k));border-radius:calc(9px * var(--pb-k));background:var(--pb-lime);color:#121208;font-weight:600}" +
  ".pb-root[data-size=m] .pb-wide{display:none}" +
  ".pb-root[data-size=s] .pb-wide,.pb-root[data-size=s] .pb-status,.pb-root[data-size=s] .pb-sep{display:none}" +
  /* intro: the chrome arrives in beats once the points begin to gather */
  ".pb-pill,.pb-badges,.pb-tag{opacity:0;transform:translateY(10px);filter:blur(6px);transition:opacity .8s cubic-bezier(.2,.8,.2,1),transform .9s cubic-bezier(.2,.8,.2,1),filter .8s}" +
  ".pb-pill{transform:translateY(-10px)}" +
  ".pb-root[data-ready] .pb-pill,.pb-root[data-ready] .pb-badges,.pb-root[data-ready] .pb-tag{opacity:1;transform:none;filter:none}" +
  ".pb-root[data-ready] .pb-pill{transition-delay:.35s}" +
  ".pb-root[data-ready] .pb-badges{transition-delay:.75s}" +
  ".pb-root[data-ready] .pb-tag{transition-delay:1.05s}" +
  /* hero */
  ".pb-hero{position:absolute;left:calc(40px * var(--pb-k));bottom:calc(40px * var(--pb-k));width:min(30%,calc(380px * var(--pb-k)));z-index:3}" +
  ".pb-badges,.pb-pills{display:flex;align-items:center;gap:12px;margin-bottom:calc(14px * var(--pb-k))}" +
  ".pb-chip{display:inline-flex;align-items:center;gap:8px;height:calc(28px * var(--pb-k));padding:0 calc(11px * var(--pb-k));border-radius:calc(8px * var(--pb-k));background:rgba(255,255,255,.08);border:1px solid var(--pb-line);font-size:calc(12px * var(--pb-k));color:#e6e5eb;white-space:nowrap}" +
  ".pb-meta{font-size:calc(12px * var(--pb-k));color:var(--pb-mute);white-space:nowrap}" +
  ".pb-tag{font-size:calc(22px * var(--pb-k));line-height:1.22;letter-spacing:-.01em;color:#f3f2f6}" +
  ".pb-tag span,.pb-h2 span,.pb-ftitle h2 span{color:var(--pb-mute)}" +
  ".pb-root[data-size=s] .pb-hero{left:16px;right:auto;bottom:22px;width:min(calc(100% - 32px),420px)}" +
  ".pb-root[data-size=s] .pb-tag{font-size:20px}" +
  /* frame scene */
  ".pb-frame{position:absolute;left:0;top:0;z-index:4;pointer-events:none}" +
  ".pb-frame>*{pointer-events:auto}" +
  ".pb-ftitle{position:absolute;left:0;right:0;top:calc(22px * var(--pb-k));display:flex;flex-direction:column;align-items:center;gap:calc(12px * var(--pb-k));text-align:center}" +
  ".pb-ftitle h2{font-size:calc(27px * var(--pb-k));line-height:1.22;font-weight:400;letter-spacing:-.015em;color:#f4f3f7}" +
  ".pb-card{position:absolute;border-radius:calc(16px * var(--pb-k));background:var(--pb-card);border:1px solid var(--pb-line);backdrop-filter:blur(16px);-webkit-backdrop-filter:blur(16px);box-shadow:0 24px 60px -20px rgba(10,10,20,.55);color:#ecebf1;font-size:calc(13px * var(--pb-k))}" +
  ".pb-photo{padding:calc(6px * var(--pb-k)) calc(6px * var(--pb-k)) 0}" +
  ".pb-photo img{width:100%;height:calc(100% - 30px * var(--pb-k));object-fit:cover;border-radius:calc(11px * var(--pb-k))}" +
  ".pb-photo figcaption{display:flex;justify-content:space-between;align-items:center;height:calc(30px * var(--pb-k));padding:0 calc(6px * var(--pb-k));color:#d7d6de}" +
  ".pb-c1{left:calc(-135px * var(--pb-k));top:calc(30px * var(--pb-k));width:calc(180px * var(--pb-k));height:calc(166px * var(--pb-k))}" +
  ".pb-c2{left:calc(-82px * var(--pb-k));top:calc(232px * var(--pb-k));width:calc(150px * var(--pb-k));height:calc(132px * var(--pb-k))}" +
  ".pb-add{left:calc(-235px * var(--pb-k));top:calc(214px * var(--pb-k));display:flex;align-items:center;gap:calc(10px * var(--pb-k));height:calc(42px * var(--pb-k));padding:0 calc(8px * var(--pb-k)) 0 calc(14px * var(--pb-k));white-space:nowrap}" +
  ".pb-add b{display:grid;place-items:center;width:calc(26px * var(--pb-k));height:calc(26px * var(--pb-k));border-radius:calc(7px * var(--pb-k));background:rgba(255,255,255,.1);font-weight:400}" +
  ".pb-tools{right:calc(-92px * var(--pb-k));top:calc(22px * var(--pb-k));display:flex;gap:calc(6px * var(--pb-k));padding:calc(6px * var(--pb-k));white-space:nowrap}" +
  ".pb-tools span{display:inline-flex;align-items:center;gap:calc(8px * var(--pb-k));height:calc(30px * var(--pb-k));padding:0 calc(8px * var(--pb-k)) 0 calc(11px * var(--pb-k));border-radius:calc(9px * var(--pb-k));background:rgba(255,255,255,.06)}" +
  ".pb-key{display:inline-grid;place-items:center;min-width:calc(22px * var(--pb-k));height:calc(20px * var(--pb-k));padding:0 calc(5px * var(--pb-k));border-radius:calc(5px * var(--pb-k));background:rgba(255,255,255,.09);color:#b9b8c2;font-size:calc(11px * var(--pb-k))}" +
  ".pb-focus{right:calc(-196px * var(--pb-k));top:calc(86px * var(--pb-k));width:calc(250px * var(--pb-k));height:calc(168px * var(--pb-k));padding:calc(14px * var(--pb-k));display:flex;flex-direction:column;gap:calc(10px * var(--pb-k))}" +
  ".pb-ch{display:flex;justify-content:space-between;align-items:center;gap:12px;font-size:calc(13px * var(--pb-k));color:#ecebf1}" +
  ".pb-ch em{font-style:normal;color:var(--pb-mute);font-size:calc(12px * var(--pb-k))}" +
  ".pb-bars{flex:1;display:flex;align-items:flex-end;gap:calc(6px * var(--pb-k));min-height:0}" +
  ".pb-bars i{flex:1;background:var(--pb-lilac);border-radius:2px 2px 0 0;transform-origin:50% 100%;animation:pb-grow .7s cubic-bezier(.2,.8,.2,1) both}" +
  ".pb-bars i.pb-now{background:var(--pb-lime)}" +
  ".pb-axis{display:flex;justify-content:space-between;font-size:calc(11px * var(--pb-k));color:var(--pb-mute)}" +
  ".pb-compose{left:calc(50% - 270px * var(--pb-k));bottom:calc(-34px * var(--pb-k));width:calc(540px * var(--pb-k));height:calc(58px * var(--pb-k));display:flex;align-items:center;padding:0 calc(18px * var(--pb-k));font-size:calc(14px * var(--pb-k));color:#f1f0f4;white-space:nowrap;overflow:hidden}" +
  ".pb-caret{display:inline-block;width:1.5px;height:1.1em;margin-left:2px;background:#f1f0f4;animation:pb-blink 1s steps(1) infinite}" +
  ".pb-toast{right:calc(-120px * var(--pb-k));bottom:calc(34px * var(--pb-k));display:flex;align-items:center;gap:calc(10px * var(--pb-k));height:calc(44px * var(--pb-k));padding:0 calc(16px * var(--pb-k)) 0 calc(10px * var(--pb-k));border-radius:calc(13px * var(--pb-k));white-space:nowrap}" +
  ".pb-toast b{display:grid;place-items:center;width:calc(22px * var(--pb-k));height:calc(22px * var(--pb-k));border-radius:50%;background:var(--pb-lilac);color:#1b1430}" +
  /* phone layout of the frame scene */
  ".pb-root[data-size=s] .pb-ftitle h2{font-size:18px}" +
  ".pb-root[data-size=s] .pb-c1{left:0;top:-128px;width:112px;height:112px}" +
  ".pb-root[data-size=s] .pb-c2{left:0;top:auto;bottom:-152px;width:112px;height:104px}" +
  ".pb-root[data-size=s] .pb-add{left:124px;top:auto;bottom:-152px;height:36px}" +
  ".pb-root[data-size=s] .pb-tools{display:none}" +
  ".pb-root[data-size=s] .pb-focus{right:0;top:-128px;width:calc(100% - 124px);height:112px;padding:10px;gap:6px}" +
  ".pb-root[data-size=s] .pb-compose{left:12px;right:12px;width:auto;bottom:-26px;height:48px;font-size:12px;padding:0 12px}" +
  ".pb-root[data-size=s] .pb-toast{right:0;bottom:-104px;height:38px;font-size:12px}" +
  /* panes */
  ".pb-pane{position:absolute;top:calc(90px * var(--pb-k));bottom:0;z-index:3;overflow:hidden;-webkit-mask-image:linear-gradient(180deg,transparent 0,#000 calc(28px * var(--pb-k)),#000 calc(100% - 28px * var(--pb-k)),transparent 100%);mask-image:linear-gradient(180deg,transparent 0,#000 calc(28px * var(--pb-k)),#000 calc(100% - 28px * var(--pb-k)),transparent 100%)}" +
  ".pb-right{left:54%;right:calc(40px * var(--pb-k))}" +
  ".pb-left{left:calc(40px * var(--pb-k));right:54%}" +
  ".pb-flow{position:absolute;left:0;right:0;top:0;display:flex;flex-direction:column;gap:calc(18px * var(--pb-k));padding-bottom:calc(28px * var(--pb-k))}" +
  ".pb-flow .pb-pills{margin:0}" +
  ".pb-h2{font-size:calc(30px * var(--pb-k));line-height:1.22;font-weight:400;letter-spacing:-.018em;color:#f4f3f7;text-wrap:balance}" +
  ".pb-p{max-width:calc(440px * var(--pb-k));font-size:calc(15px * var(--pb-k));line-height:1.55;color:#a9a8b2}" +
  ".pb-tags,.pb-keys{display:flex;flex-wrap:wrap;gap:calc(8px * var(--pb-k))}" +
  ".pb-tags span,.pb-keys>*{display:inline-flex;align-items:center;gap:calc(8px * var(--pb-k));height:calc(34px * var(--pb-k));padding:0 calc(12px * var(--pb-k));border-radius:calc(9px * var(--pb-k));background:rgba(255,255,255,.07);border:1px solid var(--pb-line);font-size:calc(13px * var(--pb-k));color:#dedde4;white-space:nowrap}" +
  ".pb-keys>*{padding-right:calc(6px * var(--pb-k))}" +
  ".pb-box{display:flex;flex-direction:column;gap:calc(12px * var(--pb-k));padding:calc(18px * var(--pb-k));border-radius:calc(18px * var(--pb-k));background:rgba(28,28,33,.86);border:1px solid var(--pb-line)}" +
  ".pb-seg{display:flex;gap:2px;padding:3px;border-radius:calc(9px * var(--pb-k));background:rgba(255,255,255,.05)}" +
  ".pb-seg button{height:calc(28px * var(--pb-k));padding:0 calc(12px * var(--pb-k));border-radius:calc(7px * var(--pb-k));font-size:calc(12px * var(--pb-k));color:var(--pb-mute);transition:background .3s,color .3s}" +
  ".pb-seg button.pb-on{background:rgba(255,255,255,.1);color:#f1f0f4}" +
  ".pb-big{height:calc(116px * var(--pb-k));flex:none}" +
  ".pb-thin{gap:calc(3px * var(--pb-k))}" +
  ".pb-hours{height:calc(100px * var(--pb-k));flex:none;gap:calc(4px * var(--pb-k))}" +
  ".pb-hours i.pb-idle{height:calc(9px * var(--pb-k));background:rgba(255,255,255,.07)}" +
  ".pb-axis5 span{flex:1;text-align:center}.pb-axis5 span:first-child{text-align:left}.pb-axis5 span:last-child{text-align:right}" +
  ".pb-foot{font-size:calc(12px * var(--pb-k));color:var(--pb-mute)}" +
  ".pb-tight{margin-top:calc(-12px * var(--pb-k))}" +
  ".pb-badge{display:inline-flex;align-items:center;height:calc(26px * var(--pb-k));padding:0 calc(10px * var(--pb-k));border-radius:calc(8px * var(--pb-k));background:rgba(255,255,255,.08);font-size:calc(12px * var(--pb-k));color:#d5d4dc;white-space:nowrap}" +
  ".pb-lime{color:var(--pb-lime)}" +
  ".pb-meter{height:calc(22px * var(--pb-k));border-radius:99px;background:rgba(255,255,255,.06);overflow:hidden}" +
  ".pb-meter i{display:block;height:100%;width:100%;border-radius:99px;background:var(--pb-lilac)}" +
  ".pb-legend{display:flex;flex-wrap:wrap;gap:calc(8px * var(--pb-k)) calc(22px * var(--pb-k));font-size:calc(12px * var(--pb-k));color:#c2c1ca}" +
  ".pb-legend span{display:inline-flex;align-items:center;gap:7px}" +
  ".pb-dot{width:7px;height:7px;border-radius:50%;background:var(--pb-lilac)}.pb-dot.pb-off{background:#4a4952}" +
  ".pb-big-n{font-size:calc(34px * var(--pb-k));line-height:1;color:#f4f3f7}.pb-big-n small{font-size:.45em;color:var(--pb-mute);margin-left:2px}" +
  ".pb-ticks{display:flex;justify-content:space-between;height:calc(26px * var(--pb-k))}" +
  ".pb-ticks i{width:2px;border-radius:1px;background:var(--pb-lilac);opacity:.85}.pb-ticks i.pb-y{background:var(--pb-lime)}" +
  ".pb-chip i.pb-live{background:var(--pb-lime);box-shadow:0 0 0 3px rgba(231,236,60,.14)}" +
  ".pb-root[data-size=s] .pb-pane{top:53%;left:16px;right:16px}" +
  ".pb-root[data-short] .pb-pane{bottom:56px}" +
  ".pb-root[data-size=m] .pb-add{left:calc(-110px * var(--pb-k));top:calc(378px * var(--pb-k))}" +
  ".pb-root[data-size=m] .pb-tools{top:calc(-58px * var(--pb-k))}" +
  ".pb-root[data-size=s] .pb-h2{font-size:22px}" +
  /* footer */
  ".pb-footer{position:relative;padding:calc(72px * var(--pb-k)) calc(40px * var(--pb-k)) calc(28px * var(--pb-k));border-top:1px solid var(--pb-line);background:radial-gradient(70% 120% at 0% 0%,rgba(199,170,243,.07),transparent 60%),var(--pb-ink);font-size:calc(13px * var(--pb-k));color:var(--pb-mute)}" +
  ".pb-fmain{display:grid;grid-template-columns:minmax(0,1.3fr) minmax(0,1fr);gap:calc(48px * var(--pb-k));align-items:end}" +
  ".pb-fcall{display:flex;flex-direction:column;align-items:flex-start;gap:calc(20px * var(--pb-k))}" +
  ".pb-fcall .pb-h2{font-size:calc(40px * var(--pb-k))}" +
  ".pb-fcta{height:calc(46px * var(--pb-k));padding:0 calc(20px * var(--pb-k));border-radius:calc(12px * var(--pb-k));gap:10px;font-size:calc(15px * var(--pb-k))}" +
  ".pb-fcta b{display:inline-block;transition:transform .35s cubic-bezier(.2,.8,.2,1)}" +
  ".pb-fcols{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:calc(24px * var(--pb-k))}" +
  ".pb-fcols div{display:flex;flex-direction:column;align-items:flex-start;gap:calc(10px * var(--pb-k));min-width:0}" +
  ".pb-fcols h3{font-size:calc(11px * var(--pb-k));font-weight:500;letter-spacing:.02em;color:var(--pb-mute);margin-bottom:calc(4px * var(--pb-k))}" +
  ".pb-fcols a{color:#f1f0f4;overflow-wrap:anywhere;transition:color .25s}" +
  ".pb-fbar{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-top:calc(64px * var(--pb-k));padding-top:calc(20px * var(--pb-k));border-top:1px solid var(--pb-line)}" +
  ".pb-fbar a{color:#e9e8ee}" +
  ".pb-fbar a b{display:inline-block;transition:transform .35s cubic-bezier(.2,.8,.2,1)}" +
  ".pb-root[data-size=s] .pb-footer,.pb-root[data-size=m] .pb-footer{padding:48px 16px 72px}" +
  ".pb-root[data-size=s] .pb-fmain{grid-template-columns:1fr;gap:40px}" +
  ".pb-root[data-size=s] .pb-fcall .pb-h2{font-size:28px}" +
  /* the bar's right end sits in 21st's preview-button corner on small frames, so it stacks to the left there */
  ".pb-root[data-size=s] .pb-fbar,.pb-root[data-size=m] .pb-fbar{flex-direction:column;align-items:flex-start;margin-top:40px}" +
  "@keyframes pb-blink{0%,100%{opacity:1}50%{opacity:.35}}" +
  "@keyframes pb-grow{from{transform:scaleY(.04)}to{transform:scaleY(1)}}" +
  "@media (hover:hover) and (pointer:fine){.pb-link:hover{color:#fff}.pb-cta:hover{filter:brightness(1.06)}.pb-fcta:hover b{transform:translateX(4px)}.pb-fbar a:hover b{transform:translateY(-3px)}.pb-fcols a:hover{color:var(--pb-lime)}.pb-menu li a:hover{background:rgba(255,255,255,.06)}.pb-grid:hover{color:#fff}.pb-tags span:hover,.pb-keys>*:hover{background:rgba(255,255,255,.12)}.pb-seg button:hover{color:#f1f0f4}}" +
  "@media (prefers-reduced-motion:reduce){.pb-bars i,.pb-status i,.pb-chip i,.pb-caret{animation:none}.pb-pill,.pb-badges,.pb-tag,.pb-menu,.pb-menu li,.pb-menu-foot,.pb-dots i{transition:none;filter:none}}"
