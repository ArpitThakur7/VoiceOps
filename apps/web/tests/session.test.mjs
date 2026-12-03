import test from "node:test";
import assert from "node:assert/strict";
import { emptySession, reduceSession } from "../src/session.ts";

const event = (sequence, name, response_id, text) => ({
  sequence,
  event: name,
  response_id,
  text,
  type: "voiceops",
});

test("late deltas cannot extend an interrupted reply or enter the corrected reply", () => {
  let state = emptySession();
  for (const item of [
    event(1, "response_started", 1),
    event(2, "response_delta", 1, "Old"),
    event(3, "response_interrupted", 1),
    event(4, "response_started", 2),
    event(5, "response_delta", 1, " stale"),
    event(6, "response_delta", 2, "Corrected"),
    event(7, "response_finished", 1),
  ])
    state = reduceSession(state, item);
  assert.deepEqual(
    state.messages.map((m) => [m.text, m.status]),
    [
      ["Old", "interrupted"],
      ["Corrected", "generating"],
    ],
  );
});

test("repeated or out-of-order data-channel events are ignored", () => {
  let state = reduceSession(emptySession(), event(4, "response_started", 2));
  state = reduceSession(state, event(5, "response_delta", 2, "Hello"));
  assert.equal(
    reduceSession(state, event(5, "response_delta", 2, "Hello")),
    state,
  );
  assert.equal(reduceSession(state, event(3, "response_started", 1)), state);
});

test("a new session clears old turns, cancellations and measurements", () => {
  let state = reduceSession(emptySession(), {
    ...event(1, "conversation_state"),
    revision: 5,
    interruptions: 2,
  });
  assert.equal(state.revision, 5);
  state = emptySession();
  assert.equal(state.revision, 0);
  assert.deepEqual(state.interrupted, []);
});
