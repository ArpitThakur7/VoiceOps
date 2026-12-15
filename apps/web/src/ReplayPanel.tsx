import { useEffect, useState } from "react";
import { ManualSources } from "./ManualSources";
import {
  buildWaterfall,
  isShowcaseRequested,
  type Entry,
  type Recording,
  type SavedSession,
} from "./replayUtils";

async function readJson<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  const contentType = response.headers.get("content-type") || "";
  if (!response.ok || !contentType.includes("json")) {
    throw new Error("Could not load saved conversations. Check the local server and refresh.");
  }
  return response.json();
}

function showcaseUrl(relPath: string): string {
  const base = import.meta.env.BASE_URL || "/";
  return `${base.endsWith("/") ? base : base + "/"}${relPath}`;
}

async function fetchSessionList(forceShowcase: boolean, signal: AbortSignal): Promise<{
  sessions: SavedSession[];
  showcase: boolean;
}> {
  if (forceShowcase) {
    const data = await readJson<{ sessions: SavedSession[] }>(showcaseUrl("showcase/index.json"), signal);
    return { sessions: data.sessions, showcase: true };
  }
  try {
    const data = await readJson<{ sessions: SavedSession[] }>("/api/history", signal);
    return { sessions: data.sessions, showcase: false };
  } catch (liveErr) {
    try {
      const data = await readJson<{ sessions: SavedSession[] }>(showcaseUrl("showcase/index.json"), signal);
      return { sessions: data.sessions, showcase: true };
    } catch {
      throw liveErr;
    }
  }
}

function description(entry: Entry) {
  const d = entry.detail;
  switch (entry.event) {
    case "latency_stage": return [d.name, d.value_ms + " ms"];
    case "transcript": return ["Caller", d.text];
    case "response_finished": return ["VoiceOps reply", d.text];
    case "response_interrupted": return ["Reply interrupted", d.generated_text || "Interrupted before text was generated."];
    case "tool_started": return ["Tool requested", [d.name, d.source].filter(Boolean).join(" · ")];
    case "tool_finished": return ["Tool result", [d.name, d.outcome, d.message].filter(Boolean).join(" · ")];
    case "operation_status": return ["Confirmation", [d.action, d.status].filter(Boolean).join(" · ")];
    case "session_started": return ["Conversation started", ""];
    case "session_ended": return ["Conversation ended", ""];
    default: return [entry.event.replaceAll("_", " "), d.message || d.text];
  }
}

export function ReplayPanel() {
  const forceShowcase = typeof window !== "undefined" && isShowcaseRequested(
    window.location.search,
    import.meta.env.VITE_SHOWCASE,
  );
  const [open, setOpen] = useState(forceShowcase);
  const [refresh, setRefresh] = useState(0);
  const [sessions, setSessions] = useState<SavedSession[]>([]);
  const [showcase, setShowcase] = useState(forceShowcase);
  const [selected, setSelected] = useState("");
  const [recording, setRecording] = useState<Recording | null>(null);
  const [cursor, setCursor] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [listError, setListError] = useState("");
  const [readError, setReadError] = useState("");
  const [loading, setLoading] = useState(false);
  const [copyNote, setCopyNote] = useState("");

  useEffect(() => {
    if (!open) return;
    const abort = new AbortController();
    setListError("");
    setLoading(true);
    fetchSessionList(forceShowcase, abort.signal)
      .then(({ sessions, showcase: isDemo }) => {
        if (abort.signal.aborted) return;
        setShowcase(isDemo);
        setSessions(sessions);
        setSelected(id => sessions.some(s => s.id === id) ? id : sessions[0]?.id ?? "");
      })
      .catch(e => { if (!abort.signal.aborted) setListError(e.message); })
      .finally(() => { if (!abort.signal.aborted) setLoading(false); });
    return () => abort.abort();
  }, [open, refresh, forceShowcase]);

  useEffect(() => {
    setPlaying(false);
    if (!open || !selected) return;
    const abort = new AbortController();
    setReadError("");
    setRecording(null);
    setCopyNote("");
    setCursor(0);
    const url = showcase ? showcaseUrl(`showcase/${selected}.json`) : `/api/history/${selected}`;
    readJson<Recording>(url, abort.signal)
      .then(data => { if (!abort.signal.aborted) setRecording(data); })
      .catch(e => { if (!abort.signal.aborted) setReadError(e.message); });
    return () => abort.abort();
  }, [open, selected, refresh, showcase]);

  const entries = recording?.id === selected ? recording.events : [];
  const last = entries.length - 1;
  useEffect(() => {
    if (!playing) return;
    if (cursor >= last) { setPlaying(false); return; }
    const timer = window.setTimeout(() => setCursor(cursor + 1), 1400);
    return () => clearTimeout(timer);
  }, [playing, cursor, last]);

  function step(index: number) { setPlaying(false); setCursor(index); }
  const entry = entries[cursor];
  const [title, body] = entry ? description(entry) : [];
  const waterfall = entry ? buildWaterfall(entries, entry.turn_id) : { bars: [], totalMs: 0, pipelineMs: 0 };
  const traceHref = selected
    ? (showcase ? showcaseUrl(`showcase/${selected}.otel.json`) : `/api/history/${selected}/trace`)
    : "";

  return <details id="replay" className="booking-panel replay" open={open} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>Conversation replay {showcase ? <span>Read-only showcase</span> : null}</summary>
    {open && <>
      {showcase && <p className="booking-notice">Showing bundled read-only showcase traces with OpenTelemetry latency waterfalls.</p>}
      <div className="operation-heading">
        <label htmlFor="history-session">{showcase ? "Showcase conversation" : "Saved conversation"}</label>
        <button className="secondary" onClick={() => setRefresh(n => n + 1)}>Refresh history</button>
      </div>
      {(listError || readError) && <p role="alert" className="error">{listError || readError}</p>}
      {sessions.length ? <select id="history-session" value={selected} onChange={e => setSelected(e.target.value)}>
        {sessions.map(s => <option value={s.id} key={s.id}>{s.label || `${new Date(s.started_at).toLocaleString()} · ${s.id.slice(0, 8)}`}</option>)}
      </select> : !listError && <p className="booking-hint">{loading ? "Loading history…" : "No saved conversations yet."}</p>}
      {entry && <article className="replay-entry">
        <small>Event {cursor + 1} of {entries.length} · {(entry.elapsed_ms / 1000).toFixed(1)}s · Turn {entry.turn_id}</small>
        <h3>{title}</h3>{body && <p>{body}</p>}
        <ManualSources key={entry.sequence} sources={entry.detail.sources} />
        {entry.detail.receipt && <p>Booking {entry.detail.receipt.booking_id} · revision {entry.detail.receipt.booking_revision} · {entry.detail.receipt.status}</p>}
        {(entry.detail.operation_id || entry.detail.proposal_id) && <small>Reference {entry.detail.operation_id ?? entry.detail.proposal_id}</small>}
      </article>}
      {recording?.id === selected && <div className="booking-actions">
        <button className="secondary" onClick={async () => {
          try { await navigator.clipboard.writeText(selected); setCopyNote("Session ID copied."); }
          catch { setCopyNote(selected); }
        }}>Copy session ID</button>
        {traceHref && <a className="secondary" href={traceHref} download={`${selected}.otel.json`}>Export OTel trace</a>}
        <span role="status">{copyNote}</span>
      </div>}
      {entry && <section className="turn-timings" aria-label="Turn latency breakdown">
        <label>Turn timing <select aria-label="Choose a replay turn" value={entry.turn_id}
          onChange={e => step(entries.findIndex(item => item.turn_id === Number(e.target.value)))}>
          {Array.from(new Set(entries.map(item => item.turn_id))).map(id =>
            <option key={id} value={id}>{id === 0 ? "Greeting" : "Turn " + id}</option>)}
        </select></label>
        {waterfall.bars.length > 0 ? <>
          <p className="waterfall-summary">Measured turn pipeline: <strong>{waterfall.pipelineMs} ms</strong></p>
          <div className="waterfall" role="region" aria-label="Turn latency waterfall">
            {waterfall.bars.map(bar => <div className="waterfall-row" key={bar.sequence}>
              <span className="waterfall-label">{bar.name}</span>
              <div className="waterfall-track" aria-hidden="true">
                <span
                  className={`waterfall-bar ${bar.kind}`}
                  style={{ left: `${bar.offsetPct.toFixed(1)}%`, width: `${bar.widthPct.toFixed(1)}%` }}
                />
              </div>
              <span className="waterfall-ms">{bar.valueMs} ms</span>
            </div>)}
          </div>
          <dl>{waterfall.bars.map(bar =>
            <div key={bar.sequence}><dt>{bar.name}</dt><dd>{bar.valueMs} ms</dd></div>)}</dl>
        </> : <p>No stage measurements for this turn.</p>}
        {entries.some(e => e.turn_id === entry.turn_id && e.detail.name === "Audio output to receiver acknowledgment") &&
          <p>Receiver timing includes the acknowledgment trip. Speaker playback is measured separately.</p>}
      </section>}
      {recording?.id === selected && !recording.ended_at &&
        <p className="booking-hint">No end marker recorded. Refresh history to check for more events.</p>}
      {recording?.id === selected && !entries.length && <p className="booking-hint">No events saved for this conversation yet.</p>}
      {entries.length > 0 && <div className="booking-actions">
        <button className="secondary" disabled={cursor <= 0} onClick={() => step(cursor - 1)}>Previous event</button>
        <button className="secondary" disabled={last === 0} onClick={() => {
          if (!playing && cursor === last) setCursor(0);
          setPlaying(!playing);
        }}>{playing ? "Pause replay" : "Play replay"}</button>
        <button className="secondary" disabled={cursor >= last} onClick={() => step(cursor + 1)}>Next event</button>
      </div>}
    </>}
  </details>;
}
