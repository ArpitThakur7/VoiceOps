import { useCallback, useEffect, useState } from "react";
import type { BookingState, Receipt, VoiceConnection, Slot } from "./voice";
import { fetchJson } from "./http";
import { OperationPanel } from "./OperationPanel";

const appliances = ["dishwasher", "washing machine", "refrigerator", "microwave", "oven", "dryer"];
function when(slot: Slot) {
  return new Intl.DateTimeFormat("en-IN", {
    weekday: "short", day: "numeric", month: "short", year: "numeric",
    hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata",
  }).format(new Date(slot.starts_at)) + " IST";
}
function price(slot: Slot) {
  return new Intl.NumberFormat("en-IN", { style: "currency", currency: slot.currency, maximumFractionDigits: 0 }).format(slot.fee_paise / 100);
}

export function BookingPanel({ booking, appliance, connection, active, speechPending }: {
  booking: BookingState; appliance: string | null; connection: VoiceConnection | null;
  active: boolean; speechPending: boolean;
}) {
  const [selection, setSelection] = useState("dishwasher");
  const [area, setArea] = useState("central");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [history, setHistory] = useState<Receipt[]>([]);
  const [historyError, setHistoryError] = useState("");
  const [recovering, setRecovering] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { if (appliance) setSelection(appliance); }, [appliance]);
  useEffect(() => setArea(booking.area), [booking.area]);
  useEffect(() => {
    const expiresAt = booking.proposal?.expires_at;
    if (!expiresAt) return;
    const current = Date.now();
    const remaining = Date.parse(expiresAt) - current;
    setNow(current);
    if (remaining <= 0) return;
    const timer = window.setTimeout(() => setNow(Date.now()), remaining + 50);
    return () => window.clearTimeout(timer);
  }, [booking.proposal?.proposal_id, booking.proposal?.expires_at]);
  const refreshHistory = useCallback(async () => {
    try {
      const data = await fetchJson<{ bookings: Receipt[] }>(
        "/api/bookings",
        { signal: AbortSignal.timeout(8000) },
        "Saved bookings are unavailable. Check the local database and refresh.",
      );
      setHistory(data.bookings);
      setHistoryError("");
    } catch (failure) { setHistoryError(failure instanceof Error ? failure.message : "Could not load saved bookings."); }
  }, []);
  useEffect(() => { void refreshHistory(); }, [booking.receipt?.booking_id, booking.receipt?.booking_revision, refreshHistory]);
  async function action(kind: "tools" | "confirm" | "changes", body: unknown) {
    if (!connection || busy) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await connection.bookingAction(kind, body);
      const message = result.receipt ? "Change saved. Your updated receipt is below." :
        result.operation?.status === "pending" ? "Confirmation accepted. Check its recovery status below." :
        "The outcome is unknown. Check confirmation status before retrying.";
      setNotice(result.message ?? message);
      if (kind === "confirm") await refreshHistory();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The request failed. Check its status and try again.");
      await refreshHistory();
    } finally { setBusy(false); }
  }
  const disabled = !active || speechPending || busy || recovering;
  const proposal = booking.proposal;
  const expired = !!proposal && Date.parse(proposal.expires_at) <= now;
  const changedSelection = !!proposal && (proposal.appliance !== selection || proposal.area !== area);
  const confirmLabel = proposal?.kind === "cancel" ? "Confirm cancellation" : proposal?.kind === "reschedule" ? "Confirm reschedule" : "Confirm demo booking";
  const confirmPhrase = proposal?.kind === "cancel" ? "Confirm cancellation" : proposal?.kind === "reschedule" ? "Confirm reschedule" : "Confirm booking";
  return <section id="bookings" className="booking-panel" aria-label="Demo service booking">
    <div className="booking-heading"><h2>Manage demo appointments</h2></div>
    <p className="booking-intro">Local demo customer · No payment or technician dispatch. All appointment times are in India Standard Time.</p>
    <div className="booking-grid">
      <div className="booking-options">
        <div className="booking-fields">
          <label>Appliance<select value={selection} onChange={e => setSelection(e.target.value)} disabled={disabled}>
            {appliances.map(value => <option value={value} key={value}>{value}</option>)}</select></label>
          <label>Demo area<select value={area} onChange={e => setArea(e.target.value)} disabled={disabled}>
            <option value="central">Central</option><option value="north">North</option><option value="south">South (outside coverage)</option>
          </select></label>
        </div>
        <div className="booking-actions">
          <button className="secondary" disabled={disabled} onClick={() => void action("tools", { name: "lookup_service", arguments: { appliance: selection, area } })}>Service & policy</button>
          <button className="secondary" disabled={disabled} onClick={() => void action("tools", { name: "check_availability", arguments: { appliance: selection, area } })}>{busy ? "Working…" : "Check availability"}</button>
        </div>
        {!active && <p className="booking-hint">Start a conversation to check slots and prepare a proposal.</p>}
        {speechPending && <p className="booking-hint">Finishing your spoken request. Previous proposals cannot be confirmed while details change.</p>}
        {recovering && <p className="booking-notice" role="status">An earlier confirmation is being resolved. Wait for its outcome before making another change.</p>}
        {booking.mode === "reschedule" && booking.selected_booking && <p className="booking-notice">Rescheduling {booking.selected_booking.service}. Your original time, {when(booking.selected_booking)}, stays booked until the replacement succeeds.</p>}
        {error && <div className="error" role="alert">{error}</div>}
        {notice && <p className="booking-notice" role="status">{notice}</p>}
        <div className="slot-list">{booking.slots.map((slot, index) => <button className="slot-option" key={slot.slot_id} disabled={disabled}
          onClick={() => void action("tools", { name: "prepare_booking", arguments: { slot_number: index + 1 } })}>
          <span className="slot-number">0{index + 1}</span><span><strong>{when(slot)}</strong><small>{slot.service} · {slot.duration_minutes} min · {price(slot)}</small></span><span aria-hidden="true">↗</span>
        </button>)}</div>
        {booking.slots.length > 0 && <p className="booking-hint">Choose a slot to review. Availability is checked again when you confirm.</p>}
      </div>
      <div className="proposal-card" aria-live="polite">
        {proposal ? <>
          {proposal.brief && <details><summary>Case details for the technician</summary>
            <p>{proposal.brief.model_id} · {proposal.brief.question}</p>
            <p>Reported tried: {proposal.brief.attempted.map(item=>item.step_text).join(" ") || "None recorded"}</p>
          </details>}
          <span className="eyebrow">{proposal.kind === "cancel" ? "REVIEW CANCELLATION" : proposal.kind === "reschedule" ? "REVIEW RESCHEDULE" : "REVIEW BEFORE SAVING"}</span><h3>{proposal.service}</h3>
          <dl><div><dt>Appointment</dt><dd>{when(proposal)}</dd></div><div><dt>Area</dt><dd>{proposal.area}</dd></div>
            {proposal.kind === "reschedule" && proposal.previous_starts_at && <div><dt>Original time</dt><dd>{when({ ...proposal, starts_at: proposal.previous_starts_at })}</dd></div>}
            <div><dt>Duration</dt><dd>{proposal.duration_minutes} minutes</dd></div><div><dt>{proposal.kind === "cancel" ? "Cancellation fee" : "Demo visit fee"}</dt><dd>{proposal.kind === "cancel" ? "₹0" : price(proposal)}</dd></div></dl>
          <p>{proposal.policy}</p><p className="booking-hint">{expired ? "This proposal has expired. Choose a slot again." : "Expires in five minutes. Changing the request requires a new proposal."}</p>
          {changedSelection && <p className="booking-hint">Your selection changed. Check availability and review a new proposal.</p>}
          <button className={proposal.kind === "cancel" ? "end-call confirm-change" : "start-call"} disabled={disabled || expired || changedSelection} onClick={() => void action("confirm", { proposal_id: proposal.proposal_id, revision: proposal.revision })}>{confirmLabel}</button>
          <p className="booking-hint">Or say exactly: “{confirmPhrase}.”</p>
        </> : booking.receipt ? <>
          <span className="receipt-status">✓ {booking.receipt.status === "cancelled" ? "Cancellation saved" : booking.receipt.action === "reschedule" ? "Reschedule saved" : "Booking saved"}</span><h3>{booking.receipt.service}</h3>
          <p>{when(booking.receipt)} · {booking.receipt.area} · {price(booking.receipt)}</p>
          <span className="eyebrow">BOOKING REFERENCE</span><code>{booking.receipt.booking_id}</code>
          <p className="booking-hint">This is a demo booking. No payment was taken.</p>
        </> : <div className="proposal-empty"><span className="proposal-icon" aria-hidden="true">◷</span><h3>Your proposal will appear here.</h3>
          <p>Ask “Check dishwasher availability in Central,” then choose a time. Nothing is booked until you confirm.</p></div>}
      </div>
    </div>
    <details className="saved-bookings"><summary>Saved demo bookings <span>{history.length} most recent</span></summary>
      <button className="secondary" onClick={() => void refreshHistory()}>Refresh saved bookings</button>
      {historyError && <p role="alert">{historyError}</p>}
      {!historyError && !history.length && <p>No demo bookings have been saved yet.</p>}
      {history.map((receipt, index) => <article key={receipt.booking_id}><strong>{index + 1}. {receipt.service} <span className={`booking-status ${receipt.status}`}>{receipt.status === "cancelled" ? "Cancelled" : "Active"}</span></strong><span>{when(receipt)} · {receipt.area} · {price(receipt)}</span><code>{receipt.booking_id}</code>
        <div className="booking-actions">
          <button className="secondary" disabled={disabled || receipt.status !== "active" || Date.parse(receipt.starts_at) <= Date.now()} onClick={() => void action("changes", { booking_id: receipt.booking_id, booking_revision: receipt.booking_revision, intent: "reschedule" })}>Reschedule</button>
          <button className="secondary" disabled={disabled || receipt.status !== "active" || Date.parse(receipt.starts_at) <= Date.now()} onClick={() => void action("changes", { booking_id: receipt.booking_id, booking_revision: receipt.booking_revision, intent: "cancel" })}>Review cancellation</button>
        </div></article>)}
    </details>
    <OperationPanel current={booking.operation} onSettled={refreshHistory} onPending={setRecovering} />
  </section>;
}
