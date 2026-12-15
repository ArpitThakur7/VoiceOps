import { useCallback, useEffect, useRef, useState } from "react";
import type { Operation } from "./voice";
import { fetchJson } from "./http";
import { forgetOperation, mergeOperations, trackOperation, trackedOperations } from "./recovery";

const labels = {
  pending: "Accepted · recovering", succeeded: "Completed", failed: "Could not complete",
  unknown: "Checking outcome", not_recorded: "No acceptance record found",
};

export function OperationPanel({ current, onSettled, onPending }: {
  current: Operation | null; onSettled: () => Promise<void>; onPending: (pending: boolean) => void;
}) {
  const [operations, setOperations] = useState<Operation[]>([]);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState<string | null>(null);
  const seen = useRef(new Set<string>());
  const mounted = useRef(true);
  const refresh = useCallback(async () => {
    try {
      const data = await fetchJson<{ operations: Operation[] }>(
        "/api/operations",
        { signal: AbortSignal.timeout(8000) },
        "Operation status is unavailable. Outcomes are unverified until the database reconnects.",
      );
      const incoming: Operation[] = data.operations;
      for (const id of trackedOperations()) {
        if (incoming.some(operation => operation.id === id)) continue;
        const detail = await fetch(`/api/operations/${id}`, { signal: AbortSignal.timeout(5000) });
        const hasJson = (detail.headers.get("content-type") || "").includes("json");
        if (detail.ok && hasJson) incoming.push((await detail.json()).operation);
        else incoming.push({ id, status: detail.status === 404 ? "not_recorded" : "unknown" });
      }
      if (!mounted.current) return;
      setOperations(previous => mergeOperations(previous, incoming));
      setError("");
      let changed = false;
      for (const operation of incoming) {
        if (["succeeded", "failed"].includes(operation.status)) {
          forgetOperation(operation.id);
          if (!seen.current.has(operation.id)) { seen.current.add(operation.id); changed = true; }
        }
      }
      if (changed) await onSettled();
    } catch (failure) {
      if (mounted.current) setError(failure instanceof Error ? failure.message : "Cannot verify operation status.");
    }
  }, [onSettled]);
  useEffect(() => {
    mounted.current = true;
    void refresh();
    const timer = setInterval(() => void refresh(), 5000);
    return () => { mounted.current = false; clearInterval(timer); };
  }, [refresh]);
  useEffect(() => {
    if (!current) return;
    if (current.status === "unknown" || current.status === "pending") trackOperation(current.id);
    setOperations(previous => mergeOperations(previous, [current]));
  }, [current]);
  useEffect(() => onPending(operations.some(operation => operation.status === "pending" || operation.status === "unknown")), [operations, onPending]);
  async function retry(id: string) {
    setRetrying(id);
    try {
      const { operation } = await fetchJson<{ operation: Operation }>(
        `/api/operations/${id}/retry`,
        { method: "POST", signal: AbortSignal.timeout(15_000) },
        "Recovery is still waiting for the database.",
      );
      setOperations(previous => mergeOperations(previous, [operation]));
      await refresh();
    } catch (failure) { setError(failure instanceof Error ? failure.message : "Cannot verify recovery yet."); }
    finally { setRetrying(null); }
  }
  return <section className="operation-panel" aria-label="Confirmation recovery">
    <div className="operation-heading"><h3>Confirmation status</h3>
      <button className="secondary" onClick={() => void refresh()}>Check status</button></div>
    <p className="booking-hint">Accepted requests resume automatically after a restart. Recovering an existing request does not create another booking.</p>
    {error && <p className="error" role="alert">{error}</p>}
    {!operations.length && !error && <p className="booking-hint">Your confirmed requests will appear here.</p>}
    {operations.slice(0, 8).map(operation => <article className="operation-row" key={operation.id}>
      <div><strong>{operation.kind === "cancel" ? "Cancellation" : operation.kind === "reschedule" ? "Reschedule" : operation.kind === "book" ? "Booking" : "Confirmation"}</strong>
        <span className={`operation-state ${operation.status}`}>{labels[operation.status]}</span>
        <code>{operation.id}</code>
        {operation.error_message && operation.status !== "succeeded" && <p>{operation.error_message}</p>}
        {operation.status === "not_recorded" && <p>No accepted request is visible. Check again or review a proposal and confirm; nothing will be executed by this status check.</p>}
      </div>
      {operation.status === "pending" && <button className="secondary" disabled={retrying !== null} onClick={() => void retry(operation.id)}>{retrying === operation.id ? "Checking…" : "Recover now"}</button>}
    </article>)}
  </section>;
}
