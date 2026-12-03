import { useEffect, useRef, useState } from "react";
import { VoiceConnection, type VoiceEvent } from "./voice";
import { emptySession, reduceSession } from "./session";
import { BookingPanel } from "./BookingPanel";
import { ReplayPanel } from "./ReplayPanel";
import { HandoffRoom, OperatorQueue } from "./OperatorPanel";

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

function Waveform({
  stream,
  active,
}: {
  stream: MediaStream | null;
  active: boolean;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const element = canvas.current!;
    const context = element.getContext("2d")!;
    const audioContext = stream ? new AudioContext() : null;
    const analyser = audioContext?.createAnalyser();
    if (analyser && audioContext && stream) {
      analyser.fftSize = 128;
      audioContext.createMediaStreamSource(stream).connect(analyser);
    }
    const values = new Uint8Array(64);
    let animation = 0;
    function draw() {
      context.clearRect(0, 0, 480, 140);
      analyser?.getByteFrequencyData(values);
      for (let i = 0; i < 48; i++) {
        const height = active && analyser ? Math.max(5, values[i] / 2) : 4;
        context.fillStyle = active ? "#c9f36b" : "#52605a";
        context.beginPath();
        context.roundRect(i * 10 + 2, (140 - height) / 2, 4, height, 2);
        context.fill();
      }
      animation = requestAnimationFrame(draw);
    }
    draw();
    return () => {
      cancelAnimationFrame(animation);
      void audioContext?.close();
    };
  }, [stream, active]);
  return (
    <canvas
      ref={canvas}
      width={480}
      height={140}
      aria-label="Microphone audio level"
    />
  );
}

export function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [phase, setPhase] = useState("idle");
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
  const endOfMessages = useRef<HTMLDivElement>(null);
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
    endOfMessages.current?.scrollIntoView({ block: "nearest" });
  }, [messages]);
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
    setEvents([]);
    setHandoffQuestion("");
    setSeconds(0);
    setPhase("connecting");
    setBlockedAudio(false);
    const current = new VoiceConnection((event) => {
      if (connection.current !== current) return;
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
      await current.connect();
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
  const models = status?.models ?? modelNames;
  return (
    <div className="shell">
      <aside className="sidebar">
        <a className="brand" href="/" aria-label="VoiceOps home">
          <span className="brand-mark">v</span>VoiceOps
          <span className="brand-period">.</span>
        </a>
        <div className="workspace-label">LOCAL WORKSPACE</div>
        <div className="nav-current">
          Voice session <span>●</span>
        </div>
        <div className="sidebar-bottom">
          <span
            className="connection-indicator"
            data-ready={Boolean(status?.ready)}
          />
          {status?.ready ? "Local workspace ready" : "Waiting for local services"}
          <p>Audio is processed on this computer.</p>
        </div>
      </aside>
      <main>
        <header>
          <div>
            <span className="eyebrow">VOICE PLAYGROUND</span>
            <h1>Let’s talk.</h1>
          </div>
          <div className="local-pill">On-device inference</div>
        </header>
        <div className="workspace">
          <section className="voice-panel" aria-label="Voice controls">
            <div className="panel-top">
              <span>LIVE SESSION</span>
              <time>
                {String(Math.floor(seconds / 60)).padStart(2, "0")}:
                {String(seconds % 60).padStart(2, "0")}
              </time>
            </div>
            <div className="voice-center">
              <div
                className={"orb " + (phase === "speaking" ? "speaking" : "")}
              >
                <span>vo</span>
              </div>
              <h2>{paused ? "Voice agent paused." : heading}</h2>
              <p>
                {paused ? "Continue by text in Your operator conversation." : "Tell me about an appliance problem. You can interrupt or correct me as we talk."}
              </p>
              <Waveform stream={stream} active={active && !muted} />
            </div>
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
                  <button className="end-call" onClick={() => void stop()}>
                    End session
                  </button>
                </>
              ) : (
                <button
                  className="start-call"
                  disabled={!status?.ready || status.busy}
                  onClick={() => void start()}
                >
                  {status?.busy
                    ? "Another session is active"
                    : "Start conversation"}
                </button>
              )}
            </div>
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
          </section>
          <section
            className="transcript-panel"
            aria-label="Conversation transcript"
          >
            <div className="panel-top">
              <span>CONVERSATION</span>
              <span className="subtle">English{session.appliance ? ` · ${session.appliance}` : ""}</span>
            </div>
            <div className="messages" aria-live="polite">
              {messages.length ? (
                messages.map((message) => (
                  <div key={message.id} className={"message " + message.role}>
                    <div className="message-label">
                      {message.role === "user" ? "YOU" : "VOICEOPS"}
                    </div>
                    <p>{message.text}</p>
                    {message.status === "interrupted" && (
                      <small className="interrupted-label">
                        Interrupted · remaining speech cancelled
                      </small>
                    )}
                  </div>
                ))
              ) : (
                <div className="empty">
                  <div className="empty-lines">
                    <i />
                    <i />
                    <i />
                  </div>
                  <h3>A little space for conversation.</h3>
                  <p>
                    Your words and the agent’s generated responses appear here
                    as you talk.
                  </p>
                </div>
              )}
              <div ref={endOfMessages} />
            </div>
            <div className="transcript-footer">
              Generated text · interrupted replies may not have fully played.
            </div>
          </section>
        </div>
        <BookingPanel booking={session.booking} appliance={session.appliance} connection={connection.current}
          active={active && !paused && phase !== "connecting"} speechPending={session.speechPending} />
        {callerTicket && <section className="booking-panel"><h2>Your operator conversation</h2>
          <HandoffRoom key={callerTicket} id={callerTicket} role="caller" /></section>}
        <OperatorQueue />
        <ReplayPanel />
        <section className="model-strip" aria-label="Local pipeline">
          <div>
            <span>SPEECH TO TEXT</span>
            <strong>{models.stt}</strong>
            <small>CPU · buffered transcription</small>
          </div>
          <b>›</b>
          <div>
            <span>LANGUAGE MODEL</span>
            <strong>{models.llm}</strong>
            <small>GPU · validated tool selection</small>
          </div>
          <b>›</b>
          <div>
            <span>TEXT TO SPEECH</span>
            <strong>{models.tts}</strong>
            <small>CPU · generated audio</small>
          </div>
        </section>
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
          VoiceOps <span>Conversation replay and operator handoff · Phase 5</span>
        </footer>
      </main>
    </div>
  );
}
