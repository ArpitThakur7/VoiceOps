import type { ManualSource, Receipt } from "./voice";

export type SavedSession = {
  id: string;
  label?: string;
  started_at: string;
  ended_at: string | null;
};

export type Entry = {
  sequence: number;
  elapsed_ms: number;
  turn_id: number;
  event: string;
  detail: {
    text?: string;
    generated_text?: string;
    message?: string;
    name?: string;
    status?: string;
    action?: string;
    outcome?: string;
    source?: string;
    receipt?: Receipt;
    operation_id?: string;
    proposal_id?: string;
    value_ms?: number;
    sources?: ManualSource[];
  };
};

export type Recording = SavedSession & { events: Entry[] };

export type StageKind = "silence" | "stt" | "llm" | "tts" | "ack" | "other";

export type WaterfallBar = {
  sequence: number;
  name: string;
  valueMs: number;
  offsetMs: number;
  offsetPct: number;
  widthPct: number;
  kind: StageKind;
};

export function classifyStage(name: string): StageKind {
  const lower = name.toLowerCase();
  if (lower.includes("threshold") || lower.includes("silence")) return "silence";
  if (lower.includes("whisper") || lower.includes("speech") || lower.includes("turn ready")) return "stt";
  if (lower.includes("decision") || lower.includes("tool") || lower.includes("reply text")) {
    return lower.includes("synthesized") ? "tts" : "llm";
  }
  if (lower.includes("synthesized") || lower.includes("audio output to")) {
    return lower.includes("acknowledgment") ? "ack" : "tts";
  }
  if (lower.includes("acknowledgment")) return "ack";
  return "other";
}

export function buildWaterfall(entries: Entry[], turnId: number): {
  bars: WaterfallBar[];
  totalMs: number;
  pipelineMs: number;
} {
  const stages = entries.filter(
    (entry) =>
      entry.turn_id === turnId &&
      entry.event === "latency_stage" &&
      typeof entry.detail?.name === "string" &&
      typeof entry.detail?.value_ms === "number",
  );
  if (!stages.length) return { bars: [], totalMs: 0, pipelineMs: 0 };

  let cursor = 0;
  let pipelineMs = 0;
  const raw = stages.map((entry) => {
    const name = entry.detail.name as string;
    const valueMs = Math.max(0, Number(entry.detail.value_ms) || 0);
    const kind = classifyStage(name);
    let offsetMs = 0;
    if (kind === "silence") {
      offsetMs = 0;
    } else if (kind === "ack") {
      offsetMs = cursor;
    } else {
      offsetMs = cursor;
      cursor += valueMs;
      pipelineMs += valueMs;
    }
    return { sequence: entry.sequence, name, valueMs, offsetMs, kind };
  });

  const maxEnd = Math.max(1, ...raw.map((row) => row.offsetMs + row.valueMs));
  const bars: WaterfallBar[] = raw.map((row) => ({
    ...row,
    offsetPct: Math.min(98, (row.offsetMs / maxEnd) * 100),
    widthPct: row.valueMs === 0 ? 1.5 : Math.max(2.5, (row.valueMs / maxEnd) * 100),
  }));
  return { bars, totalMs: maxEnd, pipelineMs };
}

export function isShowcaseRequested(search: string, envShowcase?: string): boolean {
  if (envShowcase === "1" || envShowcase === "true") return true;
  const params = new URLSearchParams(search);
  return params.get("demo") === "1" || params.get("showcase") === "1";
}
