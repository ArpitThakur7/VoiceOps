import { useEffect, useRef, useState } from "react";
import type { ManualSupportSummary, Operation, Proposal, Receipt } from "./voice";
import { SupportAtTransfer } from "./ManualSources";

type Ticket = {
  session_id: string;
  state: "waiting" | "claimed" | "resolved";
  requested_at: string;
  context: { request: string; question: string; booking: Receipt | null; proposal: Proposal | null; operation: Operation | null; support?: ManualSupportSummary };
  messages: { request_id: string; sender: string; body: string }[];
};
type QueueItem = Pick<Ticket, "session_id" | "state" | "requested_at"> & { request: string };

function usePolling<T>(path: string, revision = 0) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!path) return;
    const abort = new AbortController();
    let timer: number;
    async function poll() {
      try {
        const response = await fetch(path, { signal: abort.signal });
        if (!response.ok) throw new Error("Could not read the operator conversation.");
        const next = await response.json();
        if (!abort.signal.aborted) { setData(next); setError(""); }
      } catch (e) {
        if (!abort.signal.aborted) setError(e instanceof Error ? e.message : "Connection interrupted.");
      } finally {
        if (!abort.signal.aborted) timer = window.setTimeout(poll, 2500);
      }
    }
    void poll();
    return () => { abort.abort(); window.clearTimeout(timer); };
  }, [path, revision]);
  return { data, error };
}

export function HandoffRoom({ id, role }: { id: string; role: "caller" | "operator" }) {
  const [revision, setRevision] = useState(0);
  const { data: ticket, error: readError } = usePolling<Ticket>(`/api/handoffs/${encodeURIComponent(id)}`, revision);
  const [draft, setDraft] = useState("");
  const pending = useRef<{ body: string; request_id: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function act(action: "claim" | "resolve" | "messages") {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const body = draft.trim();
      if (action === "messages" && pending.current?.body !== body)
        pending.current = { body, request_id: crypto.randomUUID() };
      const response = await fetch(`/api/handoffs/${encodeURIComponent(id)}/${action}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: action === "messages" ? JSON.stringify({ ...pending.current, sender: role }) : undefined,
        signal: AbortSignal.timeout(10000),
      });
      if (!response.ok) throw new Error((await response.json()).detail || "Action failed.");
      if (action === "messages") { setDraft(""); pending.current = null; }
    } catch (e) { setError(e instanceof Error ? e.message : "Could not reach the local server."); }
    finally { setBusy(false); setRevision(v => v + 1); }
  }

  const context = ticket?.context;
  return <div>
    {(error || readError) && <p className="error" role="alert">{error || readError}</p>}
    {!ticket && !readError && <p>Loading conversation…</p>}
    {ticket && context && <>
      <p className="booking-notice" role="status">{{
        waiting: "Waiting for a local operator.", claimed: "An operator has taken over.", resolved: "This conversation is resolved.",
      }[ticket.state]}</p>
      {role === "operator" && <div className="replay-entry">
        <small>Caller request</small><p>{context.request}</p>
        <small>Follow-up</small><p>{context.question}</p>
        <small>Booking at transfer</small><p>{context.booking ?
          `${context.booking.appliance} · ${context.booking.status} · ${context.booking.booking_id}` : "No booking selected or confirmed in this session."}</p>
        {context.proposal && <p>Unconfirmed {context.proposal.kind} proposal for {context.proposal.appliance} was closed.</p>}
        {context.operation && <p>Last confirmation · {context.operation.status} · {context.operation.id}</p>}
        <SupportAtTransfer support={context.support} />
      </div>}
      <div className="handoff-messages" aria-live="polite">{ticket.messages.map(m => <p key={m.request_id}>
        <strong>{m.sender === "operator" ? "Operator" : "Caller"}</strong> {m.body}</p>)}</div>
      {role === "operator" && ticket.state === "waiting" && <button className="secondary" disabled={busy}
        onClick={() => void act("claim")}>Take over</button>}
      {ticket.state !== "resolved" && (role === "caller" || ticket.state === "claimed") &&
        <form onSubmit={e => { e.preventDefault(); if (draft.trim()) void act("messages"); }}>
          <label>Message as {role}<textarea className="operator-input" maxLength={2000} value={draft}
            disabled={busy} onChange={e => setDraft(e.target.value)} /></label>
          <div className="booking-actions"><button className="secondary" disabled={busy || !draft.trim()}>Send message</button>
            {role === "operator" && <button type="button" className="secondary" disabled={busy}
              onClick={() => void act("resolve")}>Resolve conversation</button>}</div>
        </form>}
    </>}
  </div>;
}

export function OperatorQueue() {
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState("");
  const { data, error } = usePolling<{ handoffs: QueueItem[] }>(open ? "/api/handoffs" : "");
  return <details id="inbox" className="booking-panel replay" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Operator inbox</summary>
    {open && <>
      {error && <p role="alert" className="error">{error}</p>}
      {data?.handoffs.length ? <>
        <label htmlFor="operator-case">Handoff conversation</label>
        <select id="operator-case" value={selected} onChange={e => setSelected(e.target.value)}>
          <option value="">Choose a conversation</option>
          {data.handoffs.map(t => <option key={t.session_id} value={t.session_id}>
            {t.state} · {new Date(t.requested_at).toLocaleString()} · {t.request.slice(0, 70)} · {t.session_id.slice(0, 8)}
          </option>)}
        </select></> : <p className="booking-hint">{data ? "No operator requests yet." : "Loading inbox…"}</p>}
      {selected && <HandoffRoom key={selected} id={selected} role="operator" />}
    </>}
  </details>;
}
