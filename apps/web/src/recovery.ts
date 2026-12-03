import type { Operation } from "./voice";

const key = "voiceops.operation-ids.v1";
export function trackedOperations(): string[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(value) ? value.filter((id): id is string => typeof id === "string" && /^[a-f\d-]{36}$/i.test(id)).slice(-20) : [];
  } catch { return []; }
}
export function trackOperation(id: string) {
  try { localStorage.setItem(key, JSON.stringify([...new Set([...trackedOperations(), id])].slice(-20))); } catch { /* The server ledger remains durable. */ }
}
export function forgetOperation(id: string) {
  try { localStorage.setItem(key, JSON.stringify(trackedOperations().filter(value => value !== id))); } catch { /* Read-only storage. */ }
}
const rank = { unknown: 0, not_recorded: 0, pending: 1, succeeded: 2, failed: 2 };
export function mergeOperations(previous: Operation[], incoming: Operation[]): Operation[] {
  const merged = new Map(previous.map(operation => [operation.id, operation]));
  for (const operation of incoming) {
    const old = merged.get(operation.id);
    if (old && (rank[old.status] > rank[operation.status] || rank[old.status] === 2)) continue;
    if (old?.status === "pending" && operation.status === "pending" && (old.attempts ?? 0) > (operation.attempts ?? 0)) continue;
    merged.set(operation.id, operation);
  }
  const priority = (status: Operation["status"]) => status === "unknown" || status === "pending" ? 2 : status === "not_recorded" ? 1 : 0;
  return [...merged.values()].sort((a, b) => priority(b.status) - priority(a.status)
    || (b.accepted_at ?? "").localeCompare(a.accepted_at ?? "")).slice(0, 40);
}
