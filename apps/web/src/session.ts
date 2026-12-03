import type { VoiceEvent } from "./voice";

export type Message = {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: "generated" | "generating" | "interrupted";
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
  };
}

export function reduceSession(
  previous: SessionView,
  event: VoiceEvent,
): SessionView {
  if (!event.sequence || event.sequence <= previous.sequence) return previous;
  const state = { ...previous, sequence: event.sequence };
  const id = `r${event.response_id}`;
  switch (event.event) {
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
          message.id === id ? { ...message, status: "interrupted" } : message,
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
                ? { ...message, text: message.text + (event.text ?? "") }
                : message,
            )
          : [
              ...state.messages,
              {
                id,
                role: "assistant",
                text: event.text ?? "",
                status: "generating",
              },
            ],
      };
    }
    case "response_finished":
      return {
        ...state,
        messages: state.messages.map((message) =>
          message.id === id && message.status !== "interrupted"
            ? { ...message, status: "generated" }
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
    default:
      return state;
  }
}
