import { useEffect, useRef, useState } from "react";
import { VoiceConnection, type VoiceEvent } from "./voice";
import { fetchJson } from "./http";
import { emptySession, reduceSession } from "./session";
import { BookingPanel } from "./BookingPanel";
import { ReplayPanel } from "./ReplayPanel";
import { ManualSources } from "./ManualSources";
import { CasePanel, LabelPhoto } from "./CasePanel";
import { KnowledgePanel } from "./KnowledgePanel";
import { HandoffRoom, OperatorQueue } from "./OperatorPanel";

import { VoiceVisual, type VisualStyle } from "./VoiceVisual";
import { Icon, Pipeline } from "./StudioGraphics";
import { StudioHeading, TurnProgress, emptyTurn, observeTurn, disperseRibbon, tilt3DProps } from "./StudioMotion";
import "./motion.css";

type Status = {
  ready: boolean;
  llm_ready: boolean;
  database_ready: boolean;
  cloud_demo?: boolean;
  multilingual_ready?: boolean;
  okf_documents?: number;
  rag_chunks?: number;
  rag_docs?: number;
  busy: boolean;
  missing_assets: string[];
  models: Record<string, string>;
};

const DEMO_SCENARIOS = [
  { label: "Aster D100 · E24", language: "en" as const, phrase: "My Aster D100 dishwasher shows E24." },
  { label: "Switch to D200", language: "en" as const, phrase: "Wait, it's the D200, not the D100." },
  { label: "Display unusual", language: "en" as const, phrase: "My Aster D100 display looks unusual." },
  { label: "Book Central", language: "en" as const, phrase: "Book a dishwasher visit in Central tomorrow." },
  { label: "Hinglish fee", language: "hinglish" as const, phrase: "Dishwasher service visit ki fee kitni hai?" },
];

async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard?.writeText(text);
    return true;
  } catch {
    return false;
  }
}
const modelNames = {
  stt: "Whisper small.en",
  llm: "Qwen3 4B · Q4_K_M",
  tts: "Kokoro 82M · af_heart",
};

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [moving, setMoving] = useState(true);
  const [visual, setVisual] = useState<VisualStyle>("core3d");
  const [turn, setTurn] = useState(emptyTurn);
  const field = useRef<HTMLDivElement>(null);
  const workspaceRef = useRef<HTMLDivElement>(null);
  const [section, setSection] = useState("studio");
  useEffect(() => {
    const sync = () => {
      const id = window.location.hash.slice(1) || "studio";
      setSection(id);
      const target = document.getElementById(id);
      if (target instanceof HTMLDetailsElement) target.open = true;
    };
    sync();
    window.addEventListener("hashchange", sync);
    return () => window.removeEventListener("hashchange", sync);
  }, []);
  const [phase, setPhase] = useState("idle");
  const [language, setLanguage] = useState<"en" | "hi" | "hinglish">("hinglish");
  const languageTouched = useRef(false);
  const [error, setError] = useState("");
  const [session, setSession] = useState(emptySession);
  const messages = session.messages;
  const [events, setEvents] = useState<VoiceEvent[]>([]);
  const [muted, setMuted] = useState(false);
  const [paused, setPaused] = useState(false);
  const [handoffQuestion, setHandoffQuestion] = useState("");
  const [callerTicket, setCallerTicket] = useState(() => {
    try { return localStorage.getItem("voiceops-caller-handoff") || ""; } catch { return ""; }
  });
  function rememberTicket(id: string) {
    setCallerTicket(id);
    try { localStorage.setItem("voiceops-caller-handoff", id); } catch { /* Current tab still has the ID. */ }
  }
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [remoteStream, setRemoteStream] = useState<MediaStream | null>(null);
  const [mics, setMics] = useState<{ deviceId: string; label: string }[]>([]);
  const [micId, setMicId] = useState("");
  const [micLevel, setMicLevel] = useState(0);
  const [peakMic, setPeakMic] = useState(0);
  const [healthOpen, setHealthOpen] = useState(false);
  const [scenarioCue, setScenarioCue] = useState("");
  const [copied, setCopied] = useState<"" | "scenario" | "transcript">("");
  const healthRef = useRef<HTMLDivElement>(null);
  const copyTimer = useRef<number | null>(null);
  const [seconds, setSeconds] = useState(0);
  const [blockedAudio, setBlockedAudio] = useState(false);
  const connection = useRef<VoiceConnection | null>(null);
  const transcriptList = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);
  const active = phase !== "idle";

  function handleMicLevel(level: number) {
    setMicLevel(level);
    if (level > 0) setPeakMic(prev => (level > prev ? level : prev));
  }

  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!media?.enumerateDevices) return;
    let cancelled = false;
    const syncDevices = () => {
      void media.enumerateDevices()
        .then((devices) => {
          if (cancelled) return;
          setMics(
            devices
              .filter((d) => d.kind === "audioinput" && d.deviceId)
              .map((d) => ({ deviceId: d.deviceId, label: d.label })),
          );
        })
        .catch(() => {});
    };
    syncDevices();
    media.addEventListener?.("devicechange", syncDevices);
    return () => {
      cancelled = true;
      media.removeEventListener?.("devicechange", syncDevices);
    };
  }, [stream]);

  function markCopied(kind: "scenario" | "transcript") {
    if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
    setCopied(kind);
    copyTimer.current = window.setTimeout(() => setCopied(""), 1800);
  }

  async function pickScenario(phrase: string, nextLang?: "en" | "hi" | "hinglish") {
    if (!active && nextLang && (nextLang === "en" || status?.multilingual_ready !== false)) {
      languageTouched.current = true;
      setLanguage(nextLang);
    }
    setScenarioCue(phrase);
    if (await copyText(phrase)) markCopied("scenario");
  }

  async function copyTranscript() {
    if (!messages.length) return;
    const formatted = messages
      .map(message => `${message.role === "user" ? "YOU" : "VOICEOPS"}: ${message.text}`)
      .join("\n\n");
    if (await copyText(formatted)) markCopied("transcript");
  }

  async function refresh() {
    try {
      const nextStatus = await fetchJson<Status>("/api/status", { signal: AbortSignal.timeout(4000) }, "Status unavailable.");
      setStatus(nextStatus);
      if (!languageTouched.current && nextStatus.multilingual_ready === false) {
        setLanguage("en");
      }
    } catch {
      setStatus(null);
    }
  }
  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 5000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setSeconds((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [active]);
  useEffect(() => {
    if (!active || paused) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target && (target.matches("input, textarea, select, button, a, summary") || target.isContentEditable)) return;
      if (event.key.toLowerCase() === "m") {
        setMuted((prev) => {
          const next = !prev;
          connection.current?.mute(next);
          return next;
        });
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [active, paused]);
  useEffect(() => {
    if (!healthOpen) return;
    const onPointer = (event: MouseEvent) => {
      if (healthRef.current && !healthRef.current.contains(event.target as Node)) setHealthOpen(false);
    };
    const onEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") setHealthOpen(false);
    };
    window.addEventListener("mousedown", onPointer);
    window.addEventListener("keydown", onEscape);
    return () => {
      window.removeEventListener("mousedown", onPointer);
      window.removeEventListener("keydown", onEscape);
    };
  }, [healthOpen]);
  useEffect(
    () => () => {
      if (copyTimer.current !== null) window.clearTimeout(copyTimer.current);
      void connection.current?.close();
    },
    [],
  );

  async function stop() {
    const current = connection.current;
    connection.current = null;
    await current?.close();
    setStream(null);
    setRemoteStream(null);
    setMicLevel(0);
    setPeakMic(0);
    setPhase("idle");
    setMuted(false);
    setPaused(false);
    void refresh();
  }

  async function start() {
    if (connection.current) return;
    setError("");
    setSession(emptySession());
    setFollowing(true);
    setTurn(emptyTurn);
    setEvents([]);
    setHandoffQuestion("");
    setSeconds(0);
    setMicLevel(0);
    setPeakMic(0);
    setPhase("connecting");
    setBlockedAudio(false);
    const current = new VoiceConnection((event) => {
      if (connection.current !== current) return;
      setTurn(previous => observeTurn(previous, event));
      if (event.event === "agent_paused" || event.event === "handoff_requested" || event.booking?.agent_paused) {
        current.pauseForOperator();
        setPaused(true);
      }
      if (event.event === "handoff_requested" && event.session_id) rememberTicket(event.session_id);
      else if (event.booking?.handoff) rememberTicket(event.booking.handoff);
      setSession((previous) => reduceSession(previous, event));
      if (event.event !== "response_delta" && event.event !== "booking_sync")
        setEvents((previous) => [...previous, event].slice(-30));
      switch (event.event) {
        case "ready":
          setPhase("listening");
          break;
        case "user_started":
          setPhase("listening");
          break;
        case "user_stopped":
          setPhase("thinking");
          break;
        case "response_started":
          setPhase((prev) => (prev === "speaking" ? prev : "thinking"));
          break;
        case "bot_started":
          setPhase("speaking");
          break;
        case "bot_stopped":
          setPhase("listening");
          break;
        case "response_interrupted":
          setPhase("listening");
          break;
        case "playback_blocked":
          setBlockedAudio(true);
          break;
        case "connection_lost":
          setError(event.message ?? "Connection ended.");
          void stop();
          break;
        case "error":
        case "booking_error":
          setError(event.message ?? "The pipeline reported an error.");
          break;
      }
    }, setStream, setRemoteStream);
    connection.current = current;
    try {
      await current.connect(language, micId || undefined);
    } catch (failure) {
      if (connection.current === current) {
        setError(
          failure instanceof Error
            ? failure.message
            : "Microphone connection failed.",
        );
        await stop();
      }
    }
  }

  const heading = {
    idle: "Ready when you are.",
    connecting: "Connecting your voice…",
    listening: "I’m listening.",
    thinking: "Finding the words…",
    speaking: "VoiceOps is speaking.",
  }[phase];
  const defaults = {
    ...(status?.models ?? modelNames),
    ...(status?.rag_chunks
      ? { rag: `${status.cloud_demo ? "OKF BM25" : "LanceDB + E5"} (${status.rag_chunks.toLocaleString()})` }
      : {}),
  };
  const models =
    language === "en"
      ? defaults
      : language === "hinglish"
        ? { ...defaults, stt: "Whisper small · bilingual", tts: "Kokoro 82M · EN + HI" }
        : { ...defaults, stt: "Whisper small · multilingual", tts: "Kokoro 82M · hf_alpha" };
  const displayPhase = paused ? "paused" : muted && phase === "listening" ? "muted" : phase;
  const preparingVoice =
    active &&
    !paused &&
    session.responseId !== null &&
    !session.interrupted.includes(session.responseId) &&
    !messages.some((message) => message.id === "r" + session.responseId);
  useEffect(() => {
    const list = transcriptList.current;
    if (following && list) list.scrollTop = list.scrollHeight;
  }, [messages, following, preparingVoice]);
  return (
    <div className="shell" data-motion={moving ? "on" : "off"}>
      <div className="studio-sky" aria-hidden="true"><div className="horizon-light" />
        <div className="light-tunnel"><i/><i/><i/><i/><i/></div></div>
      <a className="skip" href="#studio">Skip to voice studio</a>
      <header className="topbar"><div className="topbar-inner">
        <a className="brand" href="#studio"><span className="brand-mark"><Icon name="wave" size={24}/></span>VoiceOps</a>
        <nav aria-label="Workspace">
          {([["studio","Studio","wave"],["bookings","Bookings","calendar"],["inbox","Operator inbox","inbox"],["knowledge","Knowledge","layers"],["replay","Replay","history"]] as const)
            .map(([id,label,icon]) => <a key={id} href={"#"+id} aria-current={section === id ? "location" : undefined}
              onClick={() => { const target = document.getElementById(id); if (target instanceof HTMLDetailsElement) target.open = true; }}>
              <Icon name={icon} size={16}/>{label}</a>)}
        </nav>
        <div className="status-wrap" ref={healthRef}>
          <button
            type="button"
            className="system-status"
            data-ready={Boolean(status?.ready)}
            data-cloud={Boolean(status?.cloud_demo && !status?.ready)}
            aria-expanded={healthOpen}
            aria-controls="system-health-popover"
            onClick={() => setHealthOpen(open => !open)}
          >
            <i/>{status?.ready ? "System online" : status?.cloud_demo ? "Cloud preview" : status ? "Services starting" : "Awaiting services"}
          </button>
          {healthOpen && (
            <div id="system-health-popover" className="health-popover" role="region" aria-label="Local service health">
              <div className="health-head">
                <strong>{status?.cloud_demo ? "Cloud preview status" : "Local runtime health"}</strong>
                <button type="button" className="health-refresh" onClick={() => void refresh()}>Refresh</button>
              </div>
              {status ? (
                <dl className="health-list">
                  {([
                    ["Speech (EN STT + Kokoro)", status.missing_assets.length === 0, status.missing_assets.length === 0 ? "Ready" : status.cloud_demo ? "Local only" : "Missing"],
                    ["Multilingual (HI / Hinglish)", Boolean(status.multilingual_ready), status.multilingual_ready ? "Ready" : status.cloud_demo ? "Local only" : "Not installed"],
                    ["Local LLM (Qwen3 4B)", status.llm_ready, status.llm_ready ? "Online" : status.cloud_demo ? "Local GPU" : "Offline"],
                    ["Database (PostgreSQL)", status.database_ready, status.database_ready ? "Connected" : status.cloud_demo ? "Cloud Demo" : "Unavailable"],
                    ["OKF Knowledge Bundle", (status.okf_documents ?? 0) > 0, `${status.okf_documents ?? 0} docs`],
                    [status.cloud_demo ? "RAG Engine (OKF BM25)" : "Vector RAG DB (LanceDB)", (status.rag_chunks ?? 0) > 0, `${(status.rag_chunks ?? 0).toLocaleString()} chunks`],
                  ] as const).map(([label, ok, text]) => (
                    <div key={label} data-ok={ok}>
                      <dt>{label}</dt>
                      <dd><i/>{text}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="health-empty">Backend not reachable. Start services with <code>start.ps1</code>.</p>
              )}
            </div>
          )}
        </div>
      </div></header>
      <main id="studio">
        <StudioHeading />
        <div className="workspace" ref={workspaceRef}>
          <section className="voice-panel" aria-label="Voice controls">
            <div className="panel-top"><span className="panel-name"><Icon name="wave"/> Session console</span>
              <time><Icon name="clock" size={14}/>{String(Math.floor(seconds / 60)).padStart(2, "0")}:{String(seconds % 60).padStart(2, "0")}</time></div>
            <div className="signal-field" ref={field} data-phase={displayPhase}>
              <span className="mode-tag"><i/>{displayPhase === "idle" ? "STANDBY" : displayPhase.toUpperCase()}</span>
              <VoiceVisual stream={muted || paused ? null : stream} remoteStream={paused ? null : remoteStream} phase={displayPhase} moving={moving} visual={visual} onMicLevel={handleMicLevel} energyTarget={workspaceRef} models={models}/>
              <div className="visual-picker" role="group" aria-label="Waveform style">
                {(["core3d", "orbit", "ribbon", "aurora"] as const).map(style => <button type="button" key={style}
                  aria-pressed={visual === style} onClick={() => setVisual(style)}>
                  {style === "core3d" ? "3D Core" : style === "orbit" ? "Orbit" : style === "ribbon" ? "Ribbon" : "Aurora"}
                </button>)}
              </div>
              <button type="button" className="motion-toggle" aria-label={moving ? "Pause animation" : "Resume animation"}
                title={moving ? "Pause animation" : "Resume animation"} onClick={() => setMoving(!moving)}>
                <Icon name={moving ? "pause" : "play"} size={13}/></button>
            </div>
            <div className="console-body"><h2>{paused ? "Voice agent paused." : displayPhase === "muted" ? "Microphone muted." : !active && status?.busy ? "Another call is active." : heading}</h2>
              <p>{paused ? "Continue by text in Your operator conversation." : active
                ? "Ask about your appliance or a service visit."
                : "Try “My Aster D100 dishwasher shows E24” to explore a fictional demo manual."}</p>
              {active && <TurnProgress turn={turn} />}
              {active && !paused && phase !== "connecting" && (
                <div className="mic-meter" aria-label="Live microphone input">
                  <span className="mic-meter-label">{muted ? "Mic muted" : "Mic input"}</span>
                  <div className="mic-meter-track" aria-hidden="true">
                    <span className="mic-meter-fill" style={{ width: `${muted ? 0 : micLevel}%` }} />
                  </div>
                  <span className="mono">{muted ? "OFF" : `${micLevel}%`}</span>
                </div>
              )}
              {active && !muted && !paused && phase !== "connecting" && seconds >= 5 && peakMic < 2 && (
                <div className="setup-note">
                  No microphone audio detected yet. Check browser mic permission or end and switch Microphone below.
                </div>
              )}
            {error && (
              <div className="error" role="alert">
                {error}
              </div>
            )}
            {blockedAudio && (
              <button
                className="secondary"
                onClick={() =>
                  void connection.current
                    ?.enableAudio()
                    .then(() => setBlockedAudio(false))
                    .catch(() =>
                      setError("Audio playback is blocked by the browser."),
                    )
                }
              >
                Enable audio
              </button>
            )}
            <div className="call-controls">
              {!active && <label>Call language <select value={language} onChange={e => { languageTouched.current = true; setLanguage(e.target.value as typeof language); }}>
                <option value="hinglish">Auto · English + Hindi / Hinglish</option>
                <option value="en">English only</option>
                <option value="hi">हिन्दी · Hindi only</option>
              </select></label>}
              {!active && mics.length > 0 && <label>Microphone <select className="mic-select" value={micId} onChange={e => setMicId(e.target.value)}>
                <option value="">System default</option>
                {mics.map((mic, i) => (
                  <option key={mic.deviceId || i} value={mic.deviceId}>
                    {mic.label || `Microphone ${i + 1}`}
                  </option>
                ))}
              </select></label>}
              {active ? (
                <>
                  <button
                    className="secondary"
                    disabled={paused}
                    onClick={() => {
                      connection.current?.mute(!muted);
                      setMuted(!muted);
                    }}
                  >
                    {muted ? "Unmute mic (M)" : "Mute mic (M)"}
                  </button>
                  <button className="end-call" onClick={() => { if (moving) disperseRibbon(field.current); void stop(); }}>
                    End session
                  </button>
                </>
              ) : (
                <button
                  className="start-call"
                  disabled={!status?.ready || status.busy || (language !== "en" && status?.multilingual_ready === false)}
                  onClick={() => void start()}
                >
                  <Icon name="mic" size={17}/>{status?.busy
                    ? "Another session is active"
                    : "Start conversation"}
                </button>
              )}
            </div>
            <div className="scenario-strip" aria-label="Quick demo prompts">
              <span className="scenario-heading">Try a prompt</span>
              <div className="scenario-chips">
                {DEMO_SCENARIOS.map((item) => {
                  const unavailable = item.language !== "en" && status?.multilingual_ready === false;
                  return (
                    <button
                      key={item.label}
                      type="button"
                      className="scenario-chip"
                      aria-pressed={scenarioCue === item.phrase}
                      disabled={unavailable}
                      title={unavailable ? "Install multilingual Whisper with setup.ps1 -Multilingual" : item.phrase}
                      onClick={() => void pickScenario(item.phrase, item.language)}
                    >
                      {item.label}
                    </button>
                  );
                })}
              </div>
              {scenarioCue && (
                <div className="scenario-cue">
                  <span>Say aloud: “{scenarioCue}”</span>
                  {copied === "scenario" && <small className="copied-pill">Copied</small>}
                </div>
              )}
            </div>
            {status?.ready && language !== "en" && status.multilingual_ready === false && (
              <div className="setup-note">
                Hindi / Hinglish Whisper model is not installed. Run <code>setup.ps1 -Multilingual</code> or select English.
              </div>
            )}
            {active && phase !== "connecting" && !paused && connection.current && <LabelPhoto connection={connection.current}/>}
            {active && phase !== "connecting" && !session.booking?.handoff && <div className="handoff-request">
              <label>Question for the operator (optional)<input className="operator-input" value={handoffQuestion}
                maxLength={1000} onChange={e => setHandoffQuestion(e.target.value)} /></label>
              <button className="secondary"
              onClick={async () => {
                try {
                  const result = await connection.current?.bookingAction("handoff", { question: handoffQuestion });
                  if (result?.session_id) rememberTicket(result.session_id);
                } catch (failure) { setError(failure instanceof Error ? failure.message : "Handoff failed."); }
              }}>Request an operator</button></div>}
            <p className="control-note">
              {paused ? "You can end the voice session and continue messaging." : active
                ? "Use headphones for the clearest conversation."
                : <>
                    Microphone audio stays on-device. Transcripts and actions are saved locally.
                    {language === "en" && status?.multilingual_ready !== false && (
                      <> Speaking Hindi or Hinglish?{" "}
                        <button type="button" className="inline-link" onClick={() => { languageTouched.current = true; setLanguage("hinglish"); }}>
                          Switch to Hinglish
                        </button>.
                      </>
                    )}
                  </>}
            </p>
            {!status?.ready && (
              <div className="setup-note">
                {!status
                  ? "Start the backend with start.ps1."
                  : status.cloud_demo
                    ? "Cloud preview running on Render Free tier: explore the interactive 3D Studio, OKF Knowledge Vault, RAG search, and OTLP Replay below. Live microphone WebRTC speech requires local Whisper + Qwen3 + Kokoro models."
                  : status.missing_assets.length
                    ? "Model files are downloading or missing. Run setup.ps1."
                    : !status.database_ready ? "Waiting for the local database. Restart with start.ps1."
                    : "Waiting for the local language model to start."}
                <button onClick={() => void refresh()}>Check again</button>
              </div>
            )}
            </div>
          </section>
          <section
            className="transcript-panel tilt-surface"
            data-speaking={active && !paused && displayPhase === "speaking"}
            aria-label="Conversation transcript"
            {...tilt3DProps(2.1)}
          >
            <div className="panel-top">
              <span className="panel-name"><Icon name="chat"/> Live transcript</span>
              <span className="subtle">{{en: "English", hi: "हिन्दी", hinglish: "EN · HI Hinglish"}[language]}{session.appliance ? ` · ${session.appliance}` : ""}</span>
            </div>
            <div className="messages" aria-live="polite" ref={transcriptList} tabIndex={0}
              role="region" aria-label="Transcript messages"
              onScroll={event => {
                const list = event.currentTarget;
                setFollowing(list.scrollHeight - list.scrollTop - list.clientHeight < 24);
              }}>
              {messages.length || preparingVoice ? (
                <>
                  {messages.map((message) => {
                    const isWriting = active && !paused && message.status === "generating" && message.id === "r" + session.responseId;
                    const isSpeakingNow = isWriting && displayPhase === "speaking";
                    return (
                      <div
                        key={message.id}
                        className={"message " + message.role}
                        data-writing={isWriting}
                        data-speaking={isSpeakingNow}
                        data-status={message.status}
                      >
                        <div className="message-label">
                          <span>{message.role === "user" ? "YOU" : "VOICEOPS"}</span>
                          {isWriting && (
                            <>
                              <span className="voice-eq" aria-hidden="true"><i/><i/><i/><i/></span>
                              <span className="voice-tag">{isSpeakingNow ? "Speaking live" : "Streaming"}</span>
                            </>
                          )}
                          {message.status === "interrupted" && (
                            <span className="voice-tag interrupted">Cut mid-speech</span>
                          )}
                        </div>
                        <p>
                          {message.role === "assistant" && message.chunks?.length
                            ? message.chunks.map((chunk, idx) => (
                                <span
                                  key={chunk.id}
                                  className="spoken-word"
                                  data-latest={isWriting && idx === message.chunks!.length - 1}
                                >
                                  {chunk.text}
                                </span>
                              ))
                            : message.text}
                          {isWriting && <span className="speaking-caret" aria-hidden="true" />}
                        </p>
                        <ManualSources sources={message.sources} />
                        {message.status === "interrupted" && (
                          <small className="interrupted-label">
                            Interrupted · remaining speech cancelled
                          </small>
                        )}
                      </div>
                    );
                  })}
                  {preparingVoice && (
                    <div className="message assistant message-preparing">
                      <div className="message-label">
                        <span>VOICEOPS</span>
                        <span className="voice-eq thinking" aria-hidden="true"><i/><i/><i/><i/></span>
                        <span className="voice-tag">Preparing voice</span>
                      </div>
                      <div className="preparing-wave" aria-hidden="true">
                        <span /><span /><span />
                      </div>
                    </div>
                  )}
                </>
              ) : (
                <div className="empty">
                  <div className="transcript-art" aria-hidden="true"><i/><i/><i/></div>
                  <h3>Waiting for a conversation</h3>
                  <p>Your transcript appears here once the session starts.</p>
                </div>
              )}
            </div>
            {Object.keys(session.stages).length > 0 && (
              <div className="stage-telemetry" aria-label="Latest turn latency stages">
                <span className="mono">{session.stageTurn > 0 ? `TURN ${session.stageTurn}` : "TURN"}</span>
                {Object.entries(session.stages).map(([name, value]) => (
                  <span key={name} className="telemetry-pill">{name}: <strong>{value} ms</strong></span>
                ))}
              </div>
            )}
            <div className="transcript-footer">
              <span className="mono">{messages.length} {messages.length === 1 ? "MESSAGE" : "MESSAGES"}</span>
              <div className="transcript-actions">
                {messages.length > 0 && (
                  <button type="button" className="jump-to-latest" onClick={() => void copyTranscript()}>
                    {copied === "transcript" ? "Copied ✓" : "Copy transcript"}
                  </button>
                )}
                {following ? <span>Generated transcript</span> :
                  <button type="button" className="jump-to-latest" onClick={() => {
                    transcriptList.current?.focus({ preventScroll: true });
                    setFollowing(true);
                  }}>Jump to latest ↓</button>}
              </div>
            </div>
          </section>
        </div>
        <Pipeline models={models} />
        <BookingPanel booking={session.booking} appliance={session.appliance} connection={connection.current}
          active={active && !paused && phase !== "connecting"} speechPending={session.speechPending} />
        {callerTicket && <section className="booking-panel"><h2>Your operator conversation</h2>
          <HandoffRoom key={callerTicket} id={callerTicket} role="caller" /></section>}
        <OperatorQueue />
        <CasePanel connection={active && !paused && phase !== "connecting" ? connection.current : null}/>
        <KnowledgePanel onSelectPrompt={(phrase) => void pickScenario(phrase, "en")} />
        <ReplayPanel />
        <details className="activity">
          <summary>
            Pipeline activity <span>{events.length} recent events</span>
          </summary>
          <div>
            <p>
              Turns: {session.revision} · Interruptions: {session.interruptions}
            </p>
            {Object.entries(session.metrics).map(([name, value]) => (
              <p key={name}>
                {name.replaceAll("_", " ")}: {value} ms
              </p>
            ))}
            {events.length ? (
              events.map((event, i) => (
                <p key={i}>
                  <time>{((event.elapsed_ms ?? 0) / 1000).toFixed(1)}s</time>
                  {event.event.replaceAll("_", " ")}{event.name ? ` · ${event.name}` : ""}{event.outcome ? ` · ${event.outcome}` : ""}
                </p>
              ))
            ) : (
              <p>Events appear when a conversation starts.</p>
            )}
          </div>
        </details>
        <footer>
          VoiceOps <span>Local voice workspace</span>
        </footer>
      </main>
    </div>
  );
}
