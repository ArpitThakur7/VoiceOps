import { useEffect, useRef, useState } from "react";
import { VoiceConnection, type VoiceEvent } from "./voice";
import { emptySession, reduceSession } from "./session";
import { BookingPanel } from "./BookingPanel";
import { ReplayPanel } from "./ReplayPanel";
import { ManualSources } from "./ManualSources";
import { CasePanel, LabelPhoto } from "./CasePanel";
import { KnowledgePanel } from "./KnowledgePanel";
import { HandoffRoom, OperatorQueue } from "./OperatorPanel";

import { VoiceVisual } from "./VoiceVisual";
import { Icon, Pipeline } from "./StudioGraphics";
import { StudioHeading, TurnProgress, emptyTurn, observeTurn, disperseRibbon } from "./StudioMotion";
import "./motion.css";

type Status = {
  ready: boolean;
  llm_ready: boolean;
  database_ready: boolean;
  busy: boolean;
  missing_assets: string[];
  models: Record<string, string>;
};
const modelNames = {
  stt: "Whisper small.en",
  llm: "Qwen3 4B · Q4_K_M",
  tts: "Kokoro 82M · af_heart",
};

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [moving, setMoving] = useState(true);
  const [visual, setVisual] = useState<"ribbon" | "orbit">("ribbon");
  const [turn, setTurn] = useState(emptyTurn);
  const field = useRef<HTMLDivElement>(null);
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
  const [language, setLanguage] = useState<"en" | "hi" | "hinglish">("en");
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
  const [seconds, setSeconds] = useState(0);
  const [blockedAudio, setBlockedAudio] = useState(false);
  const connection = useRef<VoiceConnection | null>(null);
  const transcriptList = useRef<HTMLDivElement>(null);
  const [following, setFollowing] = useState(true);
  const active = phase !== "idle";

  async function refresh() {
    try {
      const response = await fetch("/api/status");
      if (!response.ok) throw new Error();
      setStatus(await response.json());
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
    const list = transcriptList.current;
    if (following && list) list.scrollTop = list.scrollHeight;
  }, [messages, following]);
  useEffect(
    () => () => {
      void connection.current?.close();
    },
    [],
  );

  async function stop() {
    const current = connection.current;
    connection.current = null;
    await current?.close();
    setStream(null);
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
    }, setStream);
    connection.current = current;
    try {
      await current.connect(language);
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
  const defaults = status?.models ?? modelNames;
  const models = language === "en" ? defaults : { ...defaults, stt: "Whisper small · multilingual", tts: "Kokoro 82M · hf_alpha" };
  const displayPhase = paused ? "paused" : muted && phase === "listening" ? "muted" : phase;
  return (
    <div className="shell" data-motion={moving ? "on" : "off"}>
      <div className="studio-sky" aria-hidden="true"><div className="horizon-light" />
        <div className="light-tunnel"><i/><i/><i/><i/><i/></div></div>
      <a className="skip" href="#studio">Skip to voice studio</a>
      <header className="topbar"><div className="topbar-inner">
        <a className="brand" href="#studio"><span className="brand-mark"><Icon name="wave" size={24}/></span>VoiceOps</a>
        <nav aria-label="Workspace">
          {([["studio","Studio","wave"],["bookings","Bookings","calendar"],["inbox","Operator inbox","inbox"],["replay","Replay","history"]] as const)
            .map(([id,label,icon]) => <a key={id} href={"#"+id} aria-current={section === id ? "location" : undefined}
              onClick={() => { const target = document.getElementById(id); if (target instanceof HTMLDetailsElement) target.open = true; }}>
              <Icon name={icon} size={16}/>{label}</a>)}
        </nav>
        <span className="system-status" data-ready={Boolean(status?.ready)}><i/>{status?.ready ? "System online" : status ? "Services starting" : "Awaiting services"}</span>
      </div></header>
      <main id="studio">
        <StudioHeading />
        <div className="workspace">
          <section className="voice-panel" aria-label="Voice controls">
            <div className="panel-top"><span className="panel-name"><Icon name="wave"/> Session console</span>
              <time><Icon name="clock" size={14}/>{String(Math.floor(seconds / 60)).padStart(2, "0")}:{String(seconds % 60).padStart(2, "0")}</time></div>
            <div className="signal-field" ref={field} data-phase={displayPhase}>
              <span className="mode-tag"><i/>{displayPhase === "idle" ? "STANDBY" : displayPhase.toUpperCase()}</span>
              <VoiceVisual stream={muted || paused ? null : stream} phase={displayPhase} moving={moving} visual={visual}/>
              <div className="visual-picker" role="group" aria-label="Waveform style">
                {(["ribbon", "orbit"] as const).map(style => <button type="button" key={style}
                  aria-pressed={visual === style} onClick={() => setVisual(style)}>
                  {style === "ribbon" ? "Ribbon" : "Orbit"}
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
              {!active && <label>Call language <select value={language} onChange={e => setLanguage(e.target.value as typeof language)}>
                <option value="en">English</option>
                <option value="hi">हिन्दी · Hindi</option>
                <option value="hinglish">Hinglish · Hindi + English</option>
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
                    {muted ? "Unmute microphone" : "Mute microphone"}
                  </button>
                  <button className="end-call" onClick={() => { if (moving) disperseRibbon(field.current); void stop(); }}>
                    End session
                  </button>
                </>
              ) : (
                <button
                  className="start-call"
                  disabled={!status?.ready || status.busy}
                  onClick={() => void start()}
                >
                  <Icon name="mic" size={17}/>{status?.busy
                    ? "Another session is active"
                    : "Start conversation"}
                </button>
              )}
            </div>
            {active && phase !== "connecting" && !paused && connection.current && <LabelPhoto connection={connection.current}/>}
            {active && phase !== "connecting" && !session.booking?.handoff && <div className="handoff-request">
              <label>Question for the operator (optional)<input className="operator-input" value={handoffQuestion}
                maxLength={1000} onChange={e => setHandoffQuestion(e.target.value)} /></label>
              <button className="secondary"
              onClick={async () => {
                try {
                  const result = await connection.current?.bookingAction("handoff", { question: handoffQuestion });
                  if (result) rememberTicket(result.session_id);
                } catch (failure) { setError(failure instanceof Error ? failure.message : "Handoff failed."); }
              }}>Request an operator</button></div>}
            <p className="control-note">
              {paused ? "You can end the voice session and continue messaging." : active
                ? "Use headphones for the clearest conversation."
                : "Microphone audio stays on-device. Transcripts and actions are saved locally."}
            </p>
            {!status?.ready && (
              <div className="setup-note">
                {!status
                  ? "Start the backend with start.ps1."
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
            className="transcript-panel"
            aria-label="Conversation transcript"
          >
            <div className="panel-top">
              <span className="panel-name"><Icon name="chat"/> Live transcript</span>
              <span className="subtle">{{en: "English", hi: "हिन्दी", hinglish: "Hinglish"}[language]}{session.appliance ? ` · ${session.appliance}` : ""}</span>
            </div>
            <div className="messages" aria-live="polite" ref={transcriptList} tabIndex={0}
              role="region" aria-label="Transcript messages"
              onScroll={event => {
                const list = event.currentTarget;
                setFollowing(list.scrollHeight - list.scrollTop - list.clientHeight < 24);
              }}>
              {messages.length ? (
                messages.map((message) => (
                  <div key={message.id} className={"message " + message.role}
                    data-writing={active && !paused && message.status === "generating" && message.id === "r" + session.responseId}>
                    <div className="message-label">
                      {message.role === "user" ? "YOU" : "VOICEOPS"}
                    </div>
                    <p>{message.text}</p>
                    <ManualSources sources={message.sources} />
                    {message.status === "interrupted" && (
                      <small className="interrupted-label">
                        Interrupted · remaining speech cancelled
                      </small>
                    )}
                  </div>
                ))
              ) : (
                <div className="empty">
                  <div className="transcript-art" aria-hidden="true"><i/><i/><i/></div>
                  <h3>Waiting for a conversation</h3>
                  <p>Your transcript appears here once the session starts.</p>
                </div>
              )}
            </div>
            <div className="transcript-footer">
              <span className="mono">{messages.length} {messages.length === 1 ? "MESSAGE" : "MESSAGES"}</span>
              {following ? <span>Generated transcript</span> :
                <button type="button" className="jump-to-latest" onClick={() => {
                  transcriptList.current?.focus({ preventScroll: true });
                  setFollowing(true);
                }}>Jump to latest ↓</button>}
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
        <KnowledgePanel />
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
