import * as React from "react"
import {
  AlertTriangle,
  Check,
  Cpu,
  Eye,
  Languages,
  Layers,
  Mic,
  Monitor,
  Pause,
  Play,
  Radio,
  RefreshCw,
  Send,
  ShieldAlert,
  ShieldCheck,
  Sliders,
  Smartphone,
  Sparkles,
  Square,
  Terminal,
  Volume2,
  VolumeX,
  Wifi,
  WifiOff,
  X,
} from "lucide-react"

import GlyphMoundVoiceInput, { type GlyphMoundVariant } from "@/components/ui/glyph-mound-voice-input"
import {
  PARTICLE_AGENT_STATES,
  ParticleAgent,
  type ParticleAgentState,
} from "@/components/ui/particle-agent"
import PointBustTemplate from "@/components/ui/point-bust-template"
import { ThinkingPill } from "@/components/ui/thinking-pill"
import { cn } from "@/lib/utils"

type ViewMode = "console" | "showcase"
type PresetLanguage = "hinglish" | "en" | "hi"
type AgentMode = "dry-run" | "guide" | "drive"
type WsStatus = "offline" | "connecting" | "connected"
type HostPlatform = "windows" | "macos" | "linux"

interface ProtocolEnvelope<T extends Record<string, unknown> = Record<string, unknown>> {
  type: string
  id: string
  session: string | null
  ts: number
  data: T
}

interface PendingConfirm {
  confirmId: string
  cmdId: string | null
  summary: string
  remainingS: number
}

interface ActivityEntry {
  id: string
  time: string
  kind: "user" | "agent" | "protocol" | "link" | "error"
  title: string
  detail: string
}

const DEFAULT_BRAIN_URL =
  import.meta.env.VITE_BLUEAIR_WS_URL || "ws://127.0.0.1:8765/v1/session"
const DEFAULT_API_BASE_URL =
  import.meta.env.VITE_BLUEAIR_API_URL ||
  "https://soqgylafkwrrvlvuwbhw.supabase.co/functions/v1/blueair-relay"
const COOL_AURORA = ["#0b5f8a", "#139fb8", "#2f7cf2", "#5a4cf0", "#3b1fa8"]
const VOICE_SAMPLE_RATE = 24000
const MEDIA_HEADER_BYTES = 13
const MEDIA_KIND_VOICE_OUT = 3

const GUIDE_VERBS = new Set([
  "say",
  "done",
  "note",
  "task",
  "wait",
  "inspect",
  "point",
  "box",
  "circle",
  "ellipse",
  "line",
  "arrow",
  "stroke",
  "step",
  "label",
  "card",
  "text",
  "pen",
  "marker",
  "erase",
  "clear",
  "answer",
])

const MODE_META: Record<
  AgentMode,
  { label: string; summary: string; badgeClass: string }
> = {
  "dry-run": {
    label: "Dry-Run",
    summary: "Plans actions safely without touching real mouse or keyboard.",
    badgeClass: "border-sky-500/35 bg-sky-500/15 text-sky-300",
  },
  guide: {
    label: "Guide",
    summary: "Explains and overlays visual pointers without posting input.",
    badgeClass: "border-violet-500/35 bg-violet-500/15 text-violet-300",
  },
  drive: {
    label: "Drive",
    summary: "Full host mouse/keyboard control (requires explicit consent).",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  },
}

const PHRASES: Record<
  PresetLanguage,
  {
    label: string
    phrase: string
    placeholder: string
    listening: string
    quickCommands: string[]
  }
> = {
  hinglish: {
    label: "Hinglish",
    phrase: "Phone pe WhatsApp kholo, neeche scroll\u00a0karo aur PC pe notes save\u00a0kardo.",
    placeholder: "Boliye ya hotkey dabayein…",
    listening: "Sun raha hoon…",
    quickCommands: [
      "Phone pe WhatsApp kholo",
      "Neeche scroll karo",
      "PC pe Chrome kholo",
      "Ruko band karo",
    ],
  },
  en: {
    label: "English",
    phrase: "Open Spotify on\u00a0PC, scroll down twice, and summarize unread messages.",
    placeholder: "Tap the key and speak",
    listening: "Listening…",
    quickCommands: [
      "Open Notepad and draft a quick note",
      "Scroll down",
      "Send clipboard to phone",
      "Stop",
    ],
  },
  hi: {
    label: "हिन्दी",
    phrase: "पीसी पर ब्राउज़र खोलो, नीचे स्क्रॉल\u00a0करो और स्क्रीन पढ़कर\u00a0बताओ।",
    placeholder: "बोलने के लिए माइक दबाएं…",
    listening: "सुन रहा हूँ…",
    quickCommands: [
      "फोन पर व्हाट्सएप खोलो",
      "नीचे स्क्रॉल करो",
      "पीसी पर क्रोम खोलो",
      "रुको बंद करो",
    ],
  },
}

function detectPlatform(): HostPlatform {
  if (typeof navigator === "undefined") return "windows"
  const ua = `${navigator.platform ?? ""} ${navigator.userAgent ?? ""}`.toLowerCase()
  if (ua.includes("mac")) return "macos"
  if (ua.includes("linux") && !ua.includes("android")) return "linux"
  return "windows"
}

function formatClockTime(): string {
  const now = new Date()
  return now.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" })
}

function mapBrainLabelToAgentState(label: string): ParticleAgentState {
  switch (label.trim().toLowerCase()) {
    case "listening":
      return "listening"
    case "thinking":
      return "thinking"
    case "working":
      return "streaming"
    case "waiting for you":
      return "review"
    case "paused":
    case "idle":
      return "idle"
    default:
      return "listening"
  }
}

function simulateOfflinePreview(text: string, mode: AgentMode): {
  kind: ActivityEntry["kind"]
  title: string
  detail: string
  nextState: ParticleAgentState
  isDone: boolean
} {
  const lower = text.toLowerCase()
  const isStopPhrase =
    /\b(stop|ruko|ruk jao|band karo|band kar|roko|mat karo|cancel karo)\b/.test(lower) ||
    text.includes("रुको") ||
    text.includes("रोको") ||
    text.includes("बंद करो")
  if (isStopPhrase) {
    return {
      kind: "protocol",
      title: "Offline Preview · Instant Stop Phrase",
      detail: `Detected trilingual stop phrase ("${text}"). In live sessions this triggers barge-in + task cancel.`,
      nextState: "idle",
      isDone: false,
    }
  }
  const isPhoneTarget =
    /\b(phone pe|on phone|on my phone|android)\b/.test(lower) || text.includes("फोन पर")
  if (isPhoneTarget) {
    return {
      kind: "link",
      title: "Offline Preview · Blue Air Link -> Android",
      detail: `Routed cross-device command to paired Android device over Blue Air Link (/v1/link) in ${mode} mode.`,
      nextState: "speaking",
      isDone: true,
    }
  }
  return {
    kind: "agent",
    title: `Offline Preview · ${MODE_META[mode].label} Planner`,
    detail: `Parsed "${text}" for local execution (${mode} safety policy). Connect Brain at ${DEFAULT_BRAIN_URL} for live runs.`,
    nextState: "speaking",
    isDone: true,
  }
}

export default function App() {
  const [viewMode, setViewMode] = React.useState<ViewMode>("console")
  const [agentState, setAgentState] = React.useState<ParticleAgentState>("listening")
  const [doneFlash, setDoneFlash] = React.useState(false)
  const [pillActive, setPillActive] = React.useState(true)
  const [moundVariant, setMoundVariant] = React.useState<GlyphMoundVariant>("glyph")
  const [moundAutoPlay, setMoundAutoPlay] = React.useState(true)
  const [lang, setLang] = React.useState<PresetLanguage>("hinglish")
  const [commandInput, setCommandInput] = React.useState("")

  // Voice loudness simulation + live TTS RMS level
  const [manualLoudness, setManualLoudness] = React.useState(false)
  const [simulatedLevel, setSimulatedLevel] = React.useState(0.55)
  const [liveVoiceLevel, setLiveVoiceLevel] = React.useState<number | null>(null)
  const [voiceMuted, setVoiceMuted] = React.useState(false)

  // Mode + explicit Drive consent gate
  const [mode, setMode] = React.useState<AgentMode>("dry-run")
  const [driveConsent, setDriveConsent] = React.useState(false)
  const [driveModalOpen, setDriveModalOpen] = React.useState(false)

  // Brain WebSocket & Cloud Relay state
  const [serverMode, setServerMode] = React.useState<"cloud" | "lan" | "local">(() => {
    if (typeof window === "undefined") return "cloud"
    const saved = window.localStorage.getItem("blueair.server_mode")
    return saved === "local" || saved === "lan" || saved === "cloud" ? saved : "cloud"
  })
  const [brainUrl, setBrainUrl] = React.useState(() => {
    if (typeof window === "undefined") return DEFAULT_BRAIN_URL
    return window.localStorage.getItem("blueair.brain_url") || DEFAULT_BRAIN_URL
  })
  const [apiBaseUrl, setApiBaseUrl] = React.useState(() => {
    if (typeof window === "undefined") return DEFAULT_API_BASE_URL
    return window.localStorage.getItem("blueair.api_base_url") || DEFAULT_API_BASE_URL
  })
  const [cloudStatus, setCloudStatus] = React.useState<string>("Check Cloud")
  const [wsStatus, setWsStatus] = React.useState<WsStatus>("offline")
  const [sessionId, setSessionId] = React.useState<string | null>(null)
  const [brainInfo, setBrainInfo] = React.useState<string>("Offline Preview")
  const [pendingConfirm, setPendingConfirm] = React.useState<PendingConfirm | null>(null)
  const [activity, setActivity] = React.useState<ActivityEntry[]>([
    {
      id: "init-1",
      time: formatClockTime(),
      kind: "protocol",
      title: "Studio Ready (Offline Preview)",
      detail: `All 3D/WebGL components work offline. Start Blue Air Brain and click Connect to attach ${DEFAULT_BRAIN_URL}.`,
    },
  ])

  const wsRef = React.useRef<WebSocket | null>(null)
  const seqRef = React.useRef(0)
  const startClockRef = React.useRef(typeof performance !== "undefined" ? performance.now() : 0)
  const sessionIdRef = React.useRef<string | null>(null)
  const modeRef = React.useRef<AgentMode>(mode)
  const driveConsentRef = React.useRef<boolean>(driveConsent)
  const voiceMutedRef = React.useRef<boolean>(voiceMuted)
  const doneTimerRef = React.useRef<number | null>(null)
  const audioCtxRef = React.useRef<AudioContext | null>(null)
  const nextAudioTimeRef = React.useRef<number>(0)
  const activeSourcesRef = React.useRef<Set<AudioBufferSourceNode>>(new Set())

  sessionIdRef.current = sessionId
  modeRef.current = mode
  driveConsentRef.current = driveConsent
  voiceMutedRef.current = voiceMuted

  const appendLog = React.useCallback(
    (kind: ActivityEntry["kind"], title: string, detail: string) => {
      seqRef.current += 1
      const entry: ActivityEntry = {
        id: `log-${seqRef.current}`,
        time: formatClockTime(),
        kind,
        title,
        detail,
      }
      setActivity((prev) => [entry, ...prev].slice(0, 24))
    },
    [],
  )

  const triggerDoneFlash = React.useCallback(() => {
    setDoneFlash(true)
    if (doneTimerRef.current !== null) {
      window.clearTimeout(doneTimerRef.current)
    }
    doneTimerRef.current = window.setTimeout(() => {
      setDoneFlash(false)
      doneTimerRef.current = null
    }, 2200)
  }, [])

  const stopAudioPlayback = React.useCallback(() => {
    for (const src of activeSourcesRef.current) {
      try {
        src.stop()
      } catch {
        // Source may already be stopped.
      }
    }
    activeSourcesRef.current.clear()
    if (audioCtxRef.current) {
      nextAudioTimeRef.current = audioCtxRef.current.currentTime
    }
    setLiveVoiceLevel(null)
  }, [])

  const playVoiceOutChunk = React.useCallback((buffer: ArrayBuffer, byteOffset: number) => {
    const availableBytes = buffer.byteLength - byteOffset
    if (availableBytes < 2) return
    const sampleCount = Math.floor(availableBytes / 2)
    const view = new DataView(buffer, byteOffset, sampleCount * 2)
    const floats = new Float32Array(sampleCount)
    let sumSq = 0
    for (let i = 0; i < sampleCount; i += 1) {
      const sample = view.getInt16(i * 2, true) / 32768
      floats[i] = sample
      sumSq += sample * sample
    }
    const rms = Math.min(1, Math.sqrt(sumSq / sampleCount) * 3.2)
    setLiveVoiceLevel(rms)
    setAgentState("voice")

    if (voiceMutedRef.current) return
    const AudioCtx =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext
    if (!AudioCtx) return
    if (!audioCtxRef.current) {
      audioCtxRef.current = new AudioCtx({ sampleRate: VOICE_SAMPLE_RATE })
      nextAudioTimeRef.current = audioCtxRef.current.currentTime
    }
    const ctx = audioCtxRef.current
    if (ctx.state === "suspended") {
      void ctx.resume()
    }
    const audioBuffer = ctx.createBuffer(1, sampleCount, VOICE_SAMPLE_RATE)
    audioBuffer.getChannelData(0).set(floats)
    const source = ctx.createBufferSource()
    source.buffer = audioBuffer
    source.connect(ctx.destination)
    const startAt = Math.max(ctx.currentTime + 0.01, nextAudioTimeRef.current)
    nextAudioTimeRef.current = startAt + audioBuffer.duration
    activeSourcesRef.current.add(source)
    source.onended = () => {
      activeSourcesRef.current.delete(source)
      if (activeSourcesRef.current.size === 0) {
        setLiveVoiceLevel(null)
      }
    }
    source.start(startAt)
  }, [])

  const nowTs = React.useCallback(() => {
    const elapsed = (performance.now() - startClockRef.current) / 1000
    return Math.max(0, Number(elapsed.toFixed(4)))
  }, [])

  const sendEnvelope = React.useCallback(
    <T extends Record<string, unknown>>(type: string, data: T): boolean => {
      const ws = wsRef.current
      if (!ws || ws.readyState !== WebSocket.OPEN) return false
      seqRef.current += 1
      const envelope: ProtocolEnvelope<T> = {
        type,
        id: `web_${seqRef.current}`,
        session: sessionIdRef.current,
        ts: nowTs(),
        data,
      }
      ws.send(JSON.stringify(envelope))
      return true
    },
    [nowTs],
  )

  const checkCloudHealth = React.useCallback(async () => {
    const base = (apiBaseUrl.trim() || DEFAULT_API_BASE_URL).replace(/\/+$/, "")
    try {
      window.localStorage.setItem("blueair.api_base_url", base)
      window.localStorage.setItem("blueair.brain_url", brainUrl.trim() || DEFAULT_BRAIN_URL)
      window.localStorage.setItem("blueair.server_mode", serverMode)
    } catch {
      // ignore storage errors in restricted contexts
    }
    setCloudStatus("Checking…")
    try {
      const resp = await fetch(`${base}/health`)
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = (await resp.json()) as { service?: string; version?: string }
      const label = `${data.service || "blueair-relay"} v${data.version || "0.3.0"}`
      setCloudStatus(`Online · v${data.version || "0.3.0"}`)
      appendLog("link", "Cloud Relay Online", `Verified ${base}/health (${label}).`)
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err)
      setCloudStatus("Offline")
      appendLog("error", "Cloud Relay Check Failed", `${base}/health: ${msg}`)
    }
  }, [apiBaseUrl, appendLog, brainUrl, serverMode])

  React.useEffect(() => {
    try {
      window.localStorage.setItem("blueair.brain_url", brainUrl)
      window.localStorage.setItem("blueair.api_base_url", apiBaseUrl)
      window.localStorage.setItem("blueair.server_mode", serverMode)
    } catch {
      // ignore storage errors
    }
  }, [apiBaseUrl, brainUrl, serverMode])

  const disconnectBrain = React.useCallback(
    (reason = "Disconnected from Brain WebSocket.") => {
      const ws = wsRef.current
      wsRef.current = null
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close(1000, "client_disconnect")
      }
      stopAudioPlayback()
      setWsStatus("offline")
      setSessionId(null)
      setPendingConfirm(null)
      setBrainInfo("Offline Preview")
      appendLog("protocol", "WebSocket Offline", reason)
    },
    [appendLog, stopAudioPlayback],
  )

  const connectBrain = React.useCallback(
    (targetMode: AgentMode, targetConsent: boolean) => {
      const existing = wsRef.current
      if (existing && (existing.readyState === WebSocket.OPEN || existing.readyState === WebSocket.CONNECTING)) {
        wsRef.current = null
        existing.close(1000, "reconnect_mode")
      }

      const trimmedUrl = brainUrl.trim() || DEFAULT_BRAIN_URL
      setWsStatus("connecting")
      setBrainInfo("Connecting…")
      setPendingConfirm(null)

      let ws: WebSocket
      try {
        ws = new WebSocket(trimmedUrl)
      } catch (err) {
        const message = err instanceof Error ? err.message : "Invalid WebSocket URL"
        setWsStatus("offline")
        setBrainInfo("Offline Preview")
        appendLog("error", "WebSocket URL Rejected", `${message} — staying in Offline Preview.`)
        return
      }

      ws.binaryType = "arraybuffer"
      wsRef.current = ws

      ws.onopen = () => {
        if (wsRef.current !== ws) return
        setWsStatus("connected")
        setMoundAutoPlay(false)
        seqRef.current += 1
        const createEnvelope: ProtocolEnvelope = {
          type: "session.create",
          id: `web_${seqRef.current}`,
          session: null,
          ts: nowTs(),
          data: {
            client: "blueair-web/0.3",
            displays: [
              {
                id: 1,
                width_pt: Math.max(320, Math.round(window.innerWidth || 1280)),
                height_pt: Math.max(240, Math.round(window.innerHeight || 800)),
                scale: Math.max(1, window.devicePixelRatio || 1),
                origin: [0, 0],
              },
            ],
            modes: ["dry-run", "guide", "drive"],
            mode: targetMode,
            input_backend: targetMode === "drive" ? "web-consent" : "dry-run",
            capabilities: ["voice.out"],
            drive_consent: targetMode === "drive" && targetConsent,
            confirmations: true,
            platform: detectPlatform(),
          },
        }
        ws.send(JSON.stringify(createEnvelope))
        appendLog(
          "protocol",
          "session.create Sent",
          `Connected to ${trimmedUrl} in ${MODE_META[targetMode].label} mode.`,
        )
      }

      ws.onmessage = (event: MessageEvent) => {
        if (wsRef.current !== ws) return
        if (event.data instanceof ArrayBuffer) {
          if (event.data.byteLength > MEDIA_HEADER_BYTES) {
            const header = new DataView(event.data, 0, MEDIA_HEADER_BYTES)
            const kind = header.getUint8(0)
            if (kind === MEDIA_KIND_VOICE_OUT) {
              playVoiceOutChunk(event.data, MEDIA_HEADER_BYTES)
            }
          }
          return
        }
        if (typeof event.data !== "string") return

        let parsed: ProtocolEnvelope<Record<string, unknown>>
        try {
          parsed = JSON.parse(event.data) as ProtocolEnvelope<Record<string, unknown>>
        } catch {
          return
        }
        const data = parsed.data ?? {}
        switch (parsed.type) {
          case "session.created": {
            const sid = typeof data.session === "string" ? data.session : parsed.session
            const brainName = typeof data.brain === "string" ? data.brain : "blueair"
            const provider = typeof data.provider === "string" ? data.provider : "local"
            setSessionId(sid ?? null)
            setBrainInfo(`${brainName} · ${provider}`)
            appendLog(
              "protocol",
              "session.created",
              `Session ${sid ?? "active"} (${brainName}, provider=${provider}).`,
            )
            break
          }
          case "computer.label.updated": {
            const label = typeof data.label === "string" ? data.label : "Listening"
            setAgentState(mapBrainLabelToAgentState(label))
            setDoneFlash(false)
            break
          }
          case "say": {
            const text = typeof data.text === "string" ? data.text : ""
            if (text) {
              setAgentState("speaking")
              appendLog("agent", "Blue Air", text)
            }
            break
          }
          case "task.updated": {
            const state = typeof data.state === "string" ? data.state : "active"
            const title = typeof data.title === "string" ? data.title : "Task"
            if (state === "done") {
              triggerDoneFlash()
              setAgentState("listening")
            } else if (state === "stopped") {
              setAgentState("idle")
            }
            appendLog("protocol", `task.updated (${state})`, title)
            break
          }
          case "confirm.request": {
            const confirmId = typeof data.confirm_id === "string" ? data.confirm_id : ""
            if (!confirmId) break
            const summary = typeof data.summary === "string" ? data.summary : "Confirm action"
            const countdown = typeof data.countdown_s === "number" ? data.countdown_s : 60
            const cmdId = typeof data.cmd_id === "string" ? data.cmd_id : null
            setPendingConfirm({
              confirmId,
              cmdId,
              summary,
              remainingS: Math.max(1, Math.round(countdown)),
            })
            appendLog("protocol", "confirm.request", summary)
            break
          }
          case "computer.commands": {
            const cmds = Array.isArray(data.cmds) ? data.cmds : []
            const at = nowTs()
            const results = cmds.map((rawItem) => {
              const item = (rawItem ?? {}) as Record<string, unknown>
              const cmdId = typeof item.cmd_id === "string" ? item.cmd_id : ""
              const line = typeof item.line === "string" ? item.line : ""
              const verb = line.trim().split(/\s+/)[0]?.toLowerCase() ?? ""
              const activeMode = modeRef.current
              if (activeMode === "dry-run") {
                return {
                  cmd_id: cmdId,
                  ok: true,
                  at,
                  observed: { via: "dry-run", planned: [line] },
                }
              }
              if (activeMode === "guide") {
                if (GUIDE_VERBS.has(verb)) {
                  return { cmd_id: cmdId, ok: true, at, observed: { via: "overlay" } }
                }
                return { cmd_id: cmdId, ok: false, at, error: "guide_mode" }
              }
              return {
                cmd_id: cmdId,
                ok: false,
                at,
                error: "bad_command",
              }
            })
            if (results.length > 0) {
              sendEnvelope("computer.command.results", { results })
              const summaryLines = cmds
                .map((c) => ((c as Record<string, unknown>)?.line as string) ?? "")
                .filter(Boolean)
                .join(" | ")
              appendLog(
                "protocol",
                `computer.commands (${modeRef.current})`,
                summaryLines || `${results.length} command(s) acknowledged.`,
              )
            }
            break
          }
          case "error": {
            const code = typeof data.code === "string" ? data.code : "error"
            const message = typeof data.message === "string" ? data.message : "Brain error"
            setAgentState("error")
            appendLog("error", `Brain Error (${code})`, message)
            break
          }
          default:
            break
        }
      }

      ws.onerror = () => {
        if (wsRef.current !== ws) return
        appendLog(
          "error",
          "Brain Unreachable (Offline Preview Active)",
          `Could not reach ${trimmedUrl}. Continuing smoothly in Offline Preview mode.`,
        )
      }

      ws.onclose = (ev: CloseEvent) => {
        if (wsRef.current !== ws) return
        wsRef.current = null
        stopAudioPlayback()
        setWsStatus("offline")
        setSessionId(null)
        setPendingConfirm(null)
        setBrainInfo("Offline Preview")
        if (ev.code !== 1000) {
          appendLog(
            "protocol",
            "Offline Preview Active",
            `WebSocket closed (${ev.code}${ev.reason ? `: ${ev.reason}` : ""}).`,
          )
        }
      }
    },
    [appendLog, brainUrl, nowTs, playVoiceOutChunk, sendEnvelope, stopAudioPlayback, triggerDoneFlash],
  )

  // Countdown tick for confirm.request dialog
  const activeConfirmId = pendingConfirm?.confirmId ?? null
  React.useEffect(() => {
    if (!activeConfirmId) return
    const timer = window.setInterval(() => {
      setPendingConfirm((prev) => {
        if (!prev) return null
        if (prev.remainingS <= 1) return null
        return { ...prev, remainingS: prev.remainingS - 1 }
      })
    }, 1000)
    return () => window.clearInterval(timer)
  }, [activeConfirmId])

  // Escape key cancels Drive consent modal cleanly
  React.useEffect(() => {
    if (!driveModalOpen) return
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setDriveModalOpen(false)
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [driveModalOpen])

  // Cleanup WebSocket + Web Audio on unmount
  React.useEffect(() => {
    return () => {
      if (doneTimerRef.current !== null) {
        window.clearTimeout(doneTimerRef.current)
      }
      const ws = wsRef.current
      wsRef.current = null
      if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
        ws.close(1000, "unmount")
      }
      stopAudioPlayback()
      if (audioCtxRef.current) {
        void audioCtxRef.current.close()
        audioCtxRef.current = null
      }
    }
  }, [stopAudioPlayback])

  const submitCommand = React.useCallback(
    (rawText: string, source: "typed" | "voice" = "typed") => {
      const text = rawText.trim()
      if (!text) return
      setDoneFlash(false)
      appendLog("user", source === "voice" ? "Voice Transcript" : "Command", text)

      if (wsStatus === "connected" && sendEnvelope("input.text.append", { text })) {
        setAgentState("thinking")
        return
      }

      const sim = simulateOfflinePreview(text, modeRef.current)
      setAgentState(sim.nextState)
      if (sim.isDone) triggerDoneFlash()
      appendLog(sim.kind, sim.title, sim.detail)
    },
    [appendLog, sendEnvelope, triggerDoneFlash, wsStatus],
  )

  const handleEmergencyStop = React.useCallback(() => {
    stopAudioPlayback()
    setPendingConfirm(null)
    setDoneFlash(false)
    setAgentState("idle")
    const sent = sendEnvelope("computer.input.nack", {
      scope: "escape",
      cmd_ids: [],
      released: [],
    })
    appendLog(
      "protocol",
      sent ? "STOP Sent (computer.input.nack)" : "STOP Triggered (Offline)",
      sent
        ? "Dispatched computer.input.nack (scope: escape) and halted voice playback."
        : "Halted local voice simulation and reset agent to Idle.",
    )
  }, [appendLog, sendEnvelope, stopAudioPlayback])

  const handleSelectMode = React.useCallback(
    (nextMode: AgentMode) => {
      if (nextMode === modeRef.current) return
      if (nextMode === "drive" && !driveConsentRef.current) {
        setDriveModalOpen(true)
        return
      }
      const nextConsent = nextMode === "drive" ? driveConsentRef.current : false
      setMode(nextMode)
      setDriveConsent(nextConsent)
      appendLog("protocol", `Mode -> ${MODE_META[nextMode].label}`, MODE_META[nextMode].summary)
      if (wsStatus !== "offline") {
        connectBrain(nextMode, nextConsent)
      }
    },
    [appendLog, connectBrain, wsStatus],
  )

  const confirmDriveConsent = React.useCallback(() => {
    setDriveModalOpen(false)
    setDriveConsent(true)
    setMode("drive")
    appendLog(
      "protocol",
      "Drive Consent Granted",
      "Explicit consent confirmed for Drive mode (HID control enabled on authorized brains).",
    )
    if (wsStatus !== "offline") {
      connectBrain("drive", true)
    }
  }, [appendLog, connectBrain, wsStatus])

  const replyConfirm = React.useCallback(
    (approved: boolean) => {
      if (!pendingConfirm) return
      sendEnvelope("confirm.reply", {
        confirm_id: pendingConfirm.confirmId,
        approved,
      })
      appendLog(
        "protocol",
        approved ? "confirm.reply (Approved)" : "confirm.reply (Denied)",
        pendingConfirm.summary,
      )
      setPendingConfirm(null)
    },
    [appendLog, pendingConfirm, sendEnvelope],
  )

  const phraseMeta = PHRASES[lang]
  const currentMeta =
    PARTICLE_AGENT_STATES.find((item) => item.id === agentState) ?? PARTICLE_AGENT_STATES[0]

  const pillLabel = doneFlash ? "Done" : currentMeta.label
  const pillDots =
    !doneFlash &&
    (agentState === "thinking" ||
      agentState === "listening" ||
      agentState === "research" ||
      agentState === "analyse")
  const pillShimmer =
    doneFlash ||
    agentState === "thinking" ||
    agentState === "voice" ||
    agentState === "speaking" ||
    agentState === "streaming"
  const pillSpeed =
    agentState === "thinking" ? 1.45 : agentState === "voice" || agentState === "speaking" ? 1.2 : 0.9

  const particleLevel =
    liveVoiceLevel !== null
      ? liveVoiceLevel
      : manualLoudness
        ? simulatedLevel
        : undefined

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="sticky top-0 z-30 border-b border-border bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="grid h-8 w-8 place-items-center rounded-lg bg-sky-500/15 text-sky-400 ring-1 ring-sky-500/30">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-sm font-semibold tracking-tight">Blue Air Studio</h1>
              <p className="text-xs text-muted-foreground">
                Trilingual Voice (EN / Hinglish / HI) · Windows ↔ Android Link
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={cn(
                "inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium",
                wsStatus === "connected"
                  ? "border-emerald-500/35 bg-emerald-500/15 text-emerald-300"
                  : wsStatus === "connecting"
                    ? "border-sky-500/35 bg-sky-500/15 text-sky-300"
                    : "border-border bg-muted/60 text-muted-foreground",
              )}
            >
              {wsStatus === "connected" ? (
                <Wifi className="h-3 w-3" />
              ) : (
                <WifiOff className="h-3 w-3" />
              )}
              <span>{wsStatus === "connected" ? "Brain Live" : wsStatus === "connecting" ? "Connecting" : "Offline Preview"}</span>
            </span>

            <span
              className={cn(
                "inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium",
                MODE_META[mode].badgeClass,
              )}
            >
              {mode === "drive" ? (
                <ShieldAlert className="h-3 w-3" />
              ) : (
                <ShieldCheck className="h-3 w-3" />
              )}
              {MODE_META[mode].label}
            </span>

            <div className="flex items-center gap-1.5 rounded-full border border-border bg-card/70 p-0.5">
              <button
                type="button"
                onClick={() => setViewMode("console")}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium transition-colors",
                  viewMode === "console"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Cpu className="h-3.5 w-3.5" />
                <span>Blue Air Console</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode("showcase")}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-3 py-1 text-xs font-medium transition-colors",
                  viewMode === "showcase"
                    ? "bg-primary text-primary-foreground"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <Layers className="h-3.5 w-3.5" />
                <span>Point Bust Showcase</span>
              </button>
            </div>
          </div>
        </div>
      </header>

      {viewMode === "showcase" ? (
        <PointBustTemplate headline="BLUE AIR" name="Blue Air" email="hello@example.com" />
      ) : (
        <main className="mx-auto grid max-w-6xl gap-6 px-4 py-6 lg:grid-cols-[1.15fr_1fr]">
          {/* Left Stage: ParticleAgent + ThinkingPill + Loudness */}
          <section className="flex flex-col overflow-hidden rounded-2xl border border-border bg-black">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 px-4 py-3">
              <div className="flex items-center gap-2 text-xs text-zinc-300">
                <Radio className="h-3.5 w-3.5 text-sky-400" />
                <span>
                  Particle Agent · {currentMeta.label}
                  {sessionId ? ` · ${sessionId}` : ""}
                </span>
              </div>
              <ThinkingPill
                width={186}
                height={42}
                label={pillLabel}
                dots={pillDots}
                shimmer={pillShimmer}
                active={pillActive}
                colors={COOL_AURORA}
                speed={pillSpeed}
              />
            </div>

            <ParticleAgent
              state={agentState}
              level={particleLevel}
              className="relative h-[400px] w-full"
            />

            <div className="space-y-4 border-t border-white/10 p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-medium text-zinc-300">Interactive Agent States</span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setVoiceMuted((m) => !m)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-2.5 py-1 text-[11px] text-zinc-200 hover:bg-white/10"
                  >
                    {voiceMuted ? <VolumeX className="h-3 w-3" /> : <Volume2 className="h-3 w-3" />}
                    {voiceMuted ? "Voice Muted" : "Voice Audio On"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setPillActive((v) => !v)}
                    className="inline-flex items-center gap-1.5 rounded-full border border-white/15 px-2.5 py-1 text-[11px] text-zinc-200 hover:bg-white/10"
                  >
                    {pillActive ? <Pause className="h-3 w-3" /> : <Play className="h-3 w-3" />}
                    {pillActive ? "Pause Pill" : "Resume Pill"}
                  </button>
                </div>
              </div>

              <div className="flex flex-wrap gap-1.5">
                {PARTICLE_AGENT_STATES.map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => {
                      setDoneFlash(false)
                      setAgentState(st.id)
                    }}
                    className={cn(
                      "rounded-full px-2.5 py-1 text-xs transition-colors",
                      agentState === st.id
                        ? "bg-sky-500 font-medium text-slate-950"
                        : "bg-white/5 text-zinc-300 hover:bg-white/10",
                    )}
                  >
                    {st.label}
                  </button>
                ))}
              </div>

              <div className="rounded-xl border border-white/10 bg-white/[0.03] p-3">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-1.5 text-zinc-300">
                    <Sliders className="h-3.5 w-3.5 text-sky-400" />
                    <span>Voice Loudness Simulation</span>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setManualLoudness((prev) => !prev)
                      if (agentState !== "voice") setAgentState("voice")
                    }}
                    className="rounded-full border border-white/15 px-2.5 py-0.5 text-[11px] text-zinc-200 hover:bg-white/10"
                  >
                    {manualLoudness ? "Manual Slider" : "Organic Wave"}
                  </button>
                </div>
                <div className="mt-2 flex items-center gap-3">
                  <input
                    type="range"
                    min={0}
                    max={100}
                    value={Math.round((liveVoiceLevel ?? simulatedLevel) * 100)}
                    onChange={(e) => {
                      setManualLoudness(true)
                      setSimulatedLevel(Number(e.target.value) / 100)
                      if (agentState !== "voice") setAgentState("voice")
                    }}
                    aria-label="Simulated voice loudness"
                    className="h-1.5 w-full cursor-pointer accent-sky-400"
                  />
                  <span className="w-10 text-right font-mono text-[11px] text-zinc-400">
                    {Math.round((liveVoiceLevel ?? simulatedLevel) * 100)}%
                  </span>
                </div>
                <p className="mt-2 text-xs text-zinc-400">{currentMeta.note}</p>
              </div>
            </div>
          </section>

          {/* Right Column: Brain WebSocket + Modes + Stop + GlyphMound + Timeline */}
          <section className="flex flex-col gap-5">
            {/* Brain WebSocket, Mode Selector & Emergency Stop */}
            <div className="rounded-2xl border border-border bg-card p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Terminal className="h-4 w-4 text-sky-400" />
                  <h2 className="text-sm font-semibold">Brain Session & Safety Control</h2>
                </div>
                <span className="text-[11px] text-muted-foreground">{brainInfo}</span>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <input
                  type="url"
                  value={brainUrl}
                  onChange={(e) => setBrainUrl(e.target.value)}
                  placeholder={DEFAULT_BRAIN_URL}
                  aria-label="Brain WebSocket URL"
                  className="min-w-0 flex-1 rounded-xl border border-border bg-background px-3 py-1.5 font-mono text-xs text-foreground outline-none focus:border-sky-500"
                />
                {wsStatus === "offline" ? (
                  <button
                    type="button"
                    onClick={() => connectBrain(mode, driveConsent)}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition-colors hover:bg-sky-400"
                  >
                    <Wifi className="h-3.5 w-3.5" />
                    Connect
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => disconnectBrain("User disconnected session.")}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-muted px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/80"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Disconnect
                  </button>
                )}
                <button
                  type="button"
                  onClick={handleEmergencyStop}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-rose-500 active:scale-[0.98]"
                >
                  <Square className="h-3 w-3 fill-current" />
                  STOP
                </button>
              </div>

              <div className="mt-2 flex flex-wrap items-center gap-2">
                <select
                  value={serverMode}
                  onChange={(e) => setServerMode(e.target.value as "cloud" | "lan" | "local")}
                  aria-label="Server Mode"
                  className="rounded-xl border border-border bg-background px-2.5 py-1.5 text-xs text-foreground outline-none focus:border-sky-500"
                >
                  <option value="cloud">Cloud</option>
                  <option value="lan">LAN</option>
                  <option value="local">Local</option>
                </select>
                <input
                  type="url"
                  value={apiBaseUrl}
                  onChange={(e) => setApiBaseUrl(e.target.value)}
                  placeholder={DEFAULT_API_BASE_URL}
                  aria-label="Cloud API Relay Base URL"
                  className="min-w-0 flex-1 rounded-xl border border-border bg-background px-3 py-1.5 font-mono text-xs text-foreground outline-none focus:border-sky-500"
                />
                <button
                  type="button"
                  onClick={() => void checkCloudHealth()}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-border bg-muted px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted/80"
                >
                  <Wifi className="h-3.5 w-3.5 text-emerald-400" />
                  {cloudStatus}
                </button>
              </div>

              {/* Mode Selector */}
              <div className="mt-3 grid grid-cols-3 gap-2">
                {(["dry-run", "guide", "drive"] as AgentMode[]).map((m) => {
                  const active = mode === m
                  return (
                    <button
                      key={m}
                      type="button"
                      onClick={() => handleSelectMode(m)}
                      className={cn(
                        "flex flex-col items-start rounded-xl border px-3 py-2 text-left transition-colors",
                        active
                          ? m === "drive"
                            ? "border-amber-500/60 bg-amber-500/15 text-amber-100"
                            : "border-sky-500/60 bg-sky-500/15 text-sky-100"
                          : "border-border bg-background/60 text-muted-foreground hover:text-foreground",
                      )}
                    >
                      <span className="flex items-center gap-1.5 text-xs font-semibold">
                        {m === "dry-run" && <Eye className="h-3.5 w-3.5" />}
                        {m === "guide" && <Sparkles className="h-3.5 w-3.5" />}
                        {m === "drive" && <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />}
                        {MODE_META[m].label}
                      </span>
                      <span className="mt-0.5 text-[10px] opacity-80">
                        {m === "drive" ? (driveConsent ? "Consented" : "Needs consent") : "Safe mode"}
                      </span>
                    </button>
                  )
                })}
              </div>

              {/* Command Input + Quick Presets */}
              <form
                className="mt-3 flex items-center gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  submitCommand(commandInput, "typed")
                  setCommandInput("")
                }}
              >
                <input
                  type="text"
                  value={commandInput}
                  onChange={(e) => setCommandInput(e.target.value)}
                  placeholder="Type English, Hinglish, or हिन्दी command…"
                  aria-label="Command text input"
                  className="min-w-0 flex-1 rounded-xl border border-border bg-background px-3 py-2 text-xs text-foreground outline-none focus:border-sky-500"
                />
                <button
                  type="submit"
                  className="inline-flex items-center gap-1.5 rounded-xl bg-primary px-3.5 py-2 text-xs font-medium text-primary-foreground transition-opacity hover:opacity-90"
                >
                  <Send className="h-3.5 w-3.5" />
                  Send
                </button>
              </form>

              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {phraseMeta.quickCommands.map((cmd) => (
                  <button
                    key={cmd}
                    type="button"
                    onClick={() => submitCommand(cmd, "typed")}
                    className="rounded-full border border-border bg-background/70 px-2.5 py-1 text-[11px] text-muted-foreground transition-colors hover:border-sky-500/40 hover:text-foreground"
                  >
                    {cmd}
                  </button>
                ))}
              </div>
            </div>

            {/* Glyph Mound Voice Dictation */}
            <div className="rounded-2xl border border-border bg-card p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-sm font-medium">
                  <Mic className="h-4 w-4 text-sky-400" />
                  <span>Glyph Mound Voice Dictation</span>
                </div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => setMoundAutoPlay((v) => !v)}
                    className={cn(
                      "rounded-full border px-2.5 py-1 text-xs transition-colors",
                      moundAutoPlay
                        ? "border-sky-500/40 bg-sky-500/15 text-sky-300"
                        : "border-border text-muted-foreground hover:text-foreground",
                    )}
                  >
                    {moundAutoPlay ? "Loop: On" : "Loop: Off"}
                  </button>
                  <button
                    type="button"
                    onClick={() => setMoundVariant((v) => (v === "glyph" ? "dots" : "glyph"))}
                    className="rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                  >
                    Style: {moundVariant}
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      setLang((prev) =>
                        prev === "hinglish" ? "en" : prev === "en" ? "hi" : "hinglish",
                      )
                    }
                    className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground hover:text-foreground"
                  >
                    <Languages className="h-3 w-3" />
                    {phraseMeta.label}
                  </button>
                </div>
              </div>

              <div className="overflow-hidden rounded-xl border border-white/10">
                <GlyphMoundVoiceInput
                  variant={moundVariant}
                  phrase={phraseMeta.phrase}
                  placeholder={phraseMeta.placeholder}
                  listeningLabel={phraseMeta.listening}
                  autoPlay={moundAutoPlay}
                  height={210}
                  onTranscript={(text) => {
                    if (moundAutoPlay && wsStatus === "connected") {
                      triggerDoneFlash()
                      appendLog("user", "Voice Preview (Loop)", text)
                      return
                    }
                    submitCommand(text, "voice")
                  }}
                />
              </div>
            </div>

            {/* Targets & Live Protocol Activity */}
            <div className="rounded-2xl border border-border bg-card p-4 text-xs">
              <div className="mb-3 grid gap-2.5 sm:grid-cols-2">
                <div className="rounded-xl border border-border bg-background/60 p-3">
                  <div className="flex items-center gap-2 font-medium">
                    <Monitor className="h-3.5 w-3.5 text-sky-400" />
                    <span>Windows Target</span>
                  </div>
                  <p className="mt-1 text-muted-foreground">
                    Overlay · Dry-Run / Guide / Drive · Esc×2 Kill
                  </p>
                </div>
                <div className="rounded-xl border border-border bg-background/60 p-3">
                  <div className="flex items-center gap-2 font-medium">
                    <Smartphone className="h-3.5 w-3.5 text-violet-400" />
                    <span>Android Target</span>
                  </div>
                  <p className="mt-1 text-muted-foreground">
                    MediaProjection · Accessibility · 6-PIN Link
                  </p>
                </div>
              </div>

              <div className="mb-2 flex items-center justify-between">
                <span className="font-medium text-muted-foreground">Session Activity</span>
                <button
                  type="button"
                  onClick={() => setActivity([])}
                  className="text-[11px] text-muted-foreground hover:text-foreground"
                >
                  Clear
                </button>
              </div>

              <div className="max-h-44 space-y-1.5 overflow-y-auto pr-1">
                {activity.length === 0 ? (
                  <p className="rounded-lg bg-muted/40 px-3 py-2 text-muted-foreground">
                    No events yet. Send a command or tap the Glyph Mound mic.
                  </p>
                ) : (
                  activity.map((item) => (
                    <div
                      key={item.id}
                      className={cn(
                        "rounded-lg border px-2.5 py-2",
                        item.kind === "error"
                          ? "border-rose-500/30 bg-rose-500/10 text-rose-200"
                          : item.kind === "link"
                            ? "border-violet-500/30 bg-violet-500/10 text-violet-100"
                            : item.kind === "user"
                              ? "border-sky-500/30 bg-sky-500/10 text-sky-100"
                              : "border-border bg-background/60 text-foreground",
                      )}
                    >
                      <div className="flex items-center justify-between gap-2 text-[11px]">
                        <span className="font-semibold">{item.title}</span>
                        <span className="font-mono text-[10px] opacity-70">{item.time}</span>
                      </div>
                      <p className="mt-0.5 text-[11px] opacity-90">{item.detail}</p>
                    </div>
                  ))
                )}
              </div>
            </div>
          </section>
        </main>
      )}

      {/* Explicit Drive Mode Consent Modal */}
      {driveModalOpen && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-black/75 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="drive-consent-title"
        >
          <div className="w-full max-w-md rounded-2xl border border-amber-500/40 bg-card p-5 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-amber-500/15 text-amber-400">
                <AlertTriangle className="h-5 w-5" />
              </div>
              <div>
                <h2 id="drive-consent-title" className="text-base font-semibold text-foreground">
                  Enable Drive Mode?
                </h2>
                <p className="mt-1 text-xs leading-relaxed text-muted-foreground">
                  Drive mode allows Blue Air to send real mouse clicks, scrolling, and keyboard
                  input on the connected machine (requires an authorized Brain session with{" "}
                  <code className="rounded bg-muted px-1 py-0.5 font-mono text-[11px]">
                    drive_allowed = true
                  </code>
                  ).
                </p>
                <p className="mt-2 text-xs leading-relaxed text-amber-200/90">
                  Use the red <strong>STOP</strong> button or press <strong>Esc twice</strong> on
                  Windows at any time to immediately cancel actions and TTS playback.
                </p>
              </div>
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDriveModalOpen(false)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-border px-3.5 py-2 text-xs font-medium text-foreground hover:bg-muted"
              >
                <X className="h-3.5 w-3.5" />
                Cancel (Stay Safe)
              </button>
              <button
                type="button"
                onClick={confirmDriveConsent}
                className="inline-flex items-center gap-1.5 rounded-xl bg-amber-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-amber-400"
              >
                <Check className="h-3.5 w-3.5" />
                I Understand, Enable Drive
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Confirm Request Modal from Brain */}
      {pendingConfirm && (
        <div
          className="fixed inset-0 z-50 grid place-items-center bg-black/75 p-4 backdrop-blur-sm"
          role="dialog"
          aria-modal="true"
          aria-labelledby="confirm-request-title"
        >
          <div className="w-full max-w-md rounded-2xl border border-sky-500/40 bg-card p-5 shadow-2xl">
            <div className="flex items-start justify-between gap-3">
              <div>
                <h2 id="confirm-request-title" className="text-base font-semibold text-foreground">
                  Action Confirmation Required
                </h2>
                <p className="mt-1 text-xs text-muted-foreground">
                  SafetyGate paused execution ({pendingConfirm.remainingS}s remaining).
                </p>
              </div>
              <span className="rounded-full bg-sky-500/15 px-2.5 py-0.5 font-mono text-xs text-sky-300">
                {pendingConfirm.remainingS}s
              </span>
            </div>

            <div className="mt-3 rounded-xl border border-border bg-background/80 p-3 font-mono text-xs text-foreground">
              {pendingConfirm.summary}
            </div>

            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => replyConfirm(false)}
                className="inline-flex items-center gap-1.5 rounded-xl border border-border px-3.5 py-2 text-xs font-medium text-foreground hover:bg-muted"
              >
                <X className="h-3.5 w-3.5" />
                Deny
              </button>
              <button
                type="button"
                onClick={() => replyConfirm(true)}
                className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500 px-3.5 py-2 text-xs font-semibold text-slate-950 hover:bg-sky-400"
              >
                <Check className="h-3.5 w-3.5" />
                Approve Action
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
