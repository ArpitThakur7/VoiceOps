import type { VoiceEvent, BookingState, ManualSource } from "./voice";

export type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: "generated" | "generating" | "interrupted";
  sources?: ManualSource[];
};

export type SessionView = {
  messages: Message[];
  responseId: number | null;
  interrupted: number[];
  sequence: number;
  revision: number;
  interruptions: number;
  appliance: string | null;
  metrics: Record<string, number>;
  stages: Record<string, number>;
  stageTurn: number;
  booking: BookingState;
  speechPending: boolean;
};

export function emptySession(): SessionView {
  return {
    messages: [],
    responseId: null,
    interrupted: [],
    sequence: 0,
    revision: 0,
    interruptions: 0,
    appliance: null,
    metrics: {},
    stages: {},
    stageTurn: 0,
    booking: { version: -1, area: "central", slots: [], proposal: null, receipt: null,
      saved: [], selected_booking: null, mode: "book", operation: null },
    speechPending: false,
  };
}

export function reduceSession(
  previous: SessionView,
  event: VoiceEvent,
): SessionView {
  if (event.event === "booking_sync") {
    return event.booking && event.booking.version > previous.booking.version
      ? { ...previous, booking: event.booking } : previous;
  }
  if (!event.sequence || event.sequence <= previous.sequence) return previous;
  const state = { ...previous, sequence: event.sequence };
  const id = `r${event.response_id}`;
  switch (event.event) {
    case "booking_state":
      return event.booking && event.booking.version > state.booking.version
        ? { ...state, booking: event.booking } : state;
    case "user_started":
      return { ...state, speechPending: true };
    case "conversation_state":
      return {
        ...state,
        revision: event.revision ?? state.revision,
        interruptions: event.interruptions ?? state.interruptions,
        appliance: event.appliance === undefined ? state.appliance : event.appliance,
      };
    case "transcript":
      return {
        ...state,
        messages: [
          ...state.messages,
          {
            id: `u${event.turn_id}`,
            role: "user",
            text: event.text ?? "",
            status: "generated",
          },
        ],
      };
    case "response_started":
      return { ...state, responseId: event.response_id ?? null };
    case "response_interrupted":
      return {
        ...state,
        interrupted: [...state.interrupted, event.response_id!],
        messages: state.messages.map((message) =>
          message.id === id ? { ...message, status: "interrupted", sources: message.sources ?? event.sources } : message,
        ),
      };
    case "response_delta": {
      if (
        event.response_id !== state.responseId ||
        state.interrupted.includes(event.response_id!)
      )
        return state;
      const exists = state.messages.some((message) => message.id === id);
      return {
        ...state,
        messages: exists
          ? state.messages.map((message) =>
              message.id === id
                ? { ...message, text: message.text + (event.text ?? ""), sources: message.sources ?? event.sources }
                : message,
            )
          : [
              ...state.messages,
              {
                id,
                role: "assistant",
                text: event.text ?? "",
                status: "generating",
                sources: event.sources,
              },
            ],
      };
    }
    case "response_finished":
      return {
        ...state,
        speechPending: event.response_id === state.responseId && !state.interrupted.includes(event.response_id!)
          ? false : state.speechPending,
        messages: state.messages.map((message) =>
          message.id === id && event.response_id === state.responseId && message.status !== "interrupted"
            ? { ...message, status: "generated", sources: message.sources ?? event.sources }
            : message,
        ),
      };
    case "metric":
      return event.name && event.value_ms !== undefined
        ? {
            ...state,
            metrics: { ...state.metrics, [event.name]: event.value_ms },
          }
        : state;
    case "latency_stage": {
      if (!event.name || event.value_ms === undefined) return state;
      const turn = event.turn_id ?? state.stageTurn;
      if (turn < state.stageTurn) return state;
      const stages = turn > state.stageTurn ? {} : state.stages;
      return {
        ...state,
        stageTurn: turn,
        stages: { ...stages, [event.name]: event.value_ms },
      };
    }
    default:
      return state;
  }
}
