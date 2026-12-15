import test from "node:test";
import assert from "node:assert/strict";
import { emptySession, reduceSession } from "../src/session.ts";
import { buildWaterfall, classifyStage, isShowcaseRequested } from "../src/replayUtils.ts";
import { readJsonResponse } from "../src/http.ts";
import {
  PIPELINE_STAGES_3D,
  computeCardTilt,
  computeOrbitPoint,
  fibonacciSpherePoints,
  pickNearestNode,
  project3D,
  stepDrumRotation,
} from "../src/spatial3d.ts";

const event = (sequence, name, response_id, text) => ({
  sequence,
  event: name,
  response_id,
  text,
  type: "voiceops",
});

test("manual citations stay attached to the reply that used them across a model correction", () => {
  const oldSource = { passage_id: "delay-start", model_id: "Aster D100", page: 2 };
  const correctedSource = { passage_id: "rinse-aid", model_id: "Aster D200", page: 3 };
  let state = emptySession();
  for (const item of [
    event(1, "response_started", 1),
    { ...event(2, "response_delta", 1, "Delay"), sources: [oldSource] },
    event(3, "response_interrupted", 1),
    event(4, "response_started", 2),
    { ...event(5, "response_delta", 1, " timer"), sources: [oldSource] },
    event(6, "response_delta", 2, "Rinse aid"),
    { ...event(7, "response_finished", 1), sources: [oldSource] },
    { ...event(8, "response_finished", 2), sources: [correctedSource] },
  ]) state = reduceSession(state, item);
  assert.deepEqual(state.messages.map(m => [m.text, m.status, m.sources]), [
    ["Delay", "interrupted", [oldSource]], ["Rinse aid", "generated", [correctedSource]],
  ]);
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

test("an older HTTP booking poll cannot restore a replaced proposal", () => {
  const booking = { version: 3, area: "central", slots: [], proposal: null, receipt: null };
  let state = reduceSession(emptySession(), { ...event(1, "booking_state"), booking });
  state = reduceSession(state, { event: "booking_sync", booking: { ...booking, version: 2, proposal: { proposal_id: "old" } } });
  assert.equal(state.booking.proposal, null);
  assert.equal(state.booking.version, 3);
  state = reduceSession(state, { event: "booking_sync", booking: { ...booking, version: 4, receipt: { booking_id: "saved" } } });
  assert.equal(state.booking.receipt.booking_id, "saved");
});

test("confirmation stays blocked while a corrected spoken turn is pending", () => {
  let state = reduceSession(emptySession(), event(1, "response_started", 1));
  state = reduceSession(state, event(2, "user_started"));
  state = reduceSession(state, event(3, "response_interrupted", 1));
  state = reduceSession(state, event(4, "response_started", 2));
  state = reduceSession(state, event(5, "response_finished", 1));
  assert.equal(state.speechPending, true);
  state = reduceSession(state, event(6, "response_finished", 2));
  assert.equal(state.speechPending, false);
});

test("latency_stage tracks live turn timings and resets on newer turns", () => {
  let state = reduceSession(emptySession(), { ...event(1, "latency_stage"), turn_id: 1, name: "Speech detection", value_ms: 140 });
  state = reduceSession(state, { ...event(2, "latency_stage"), turn_id: 1, name: "Model first token", value_ms: 410 });
  assert.deepEqual(state.stages, { "Speech detection": 140, "Model first token": 410 });
  assert.equal(state.stageTurn, 1);

  state = reduceSession(state, { ...event(3, "latency_stage"), turn_id: 1, name: "Model first token", value_ms: 405 });
  assert.equal(state.stages["Model first token"], 405);

  // Stale stage events from an earlier turn must not clobber newer turn telemetry
  state = reduceSession(state, { ...event(4, "latency_stage"), turn_id: 2, name: "Speech detection", value_ms: 115 });
  assert.deepEqual(state.stages, { "Speech detection": 115 });
  state = reduceSession(state, { ...event(5, "latency_stage"), turn_id: 1, name: "Late turn 1", value_ms: 999 });
  assert.equal(state.stages["Late turn 1"], undefined);
});

test("response_delta assigns stable monotonic word chunks for spoken animation", () => {
  let state = reduceSession(emptySession(), event(1, "response_started", 1));
  state = reduceSession(state, event(2, "response_delta", 1, "Hi, "));
  state = reduceSession(state, event(3, "response_delta", 1, "I'm "));
  state = reduceSession(state, event(4, "response_delta", 1, "VoiceOps."));
  state = reduceSession(state, event(5, "response_finished", 1));
  const msg = state.messages[0];
  assert.equal(msg.text, "Hi, I'm VoiceOps.");
  assert.equal(msg.status, "generated");
  assert.deepEqual(msg.chunks, [
    { id: 1, text: "Hi, " },
    { id: 2, text: "I'm " },
    { id: 3, text: "VoiceOps." },
  ]);
});

test("buildWaterfall computes cascading stage offsets and showcase query flags", () => {
  const entries = [
    { sequence: 1, elapsed_ms: 100, turn_id: 1, event: "latency_stage", detail: { name: "Silence threshold (configured)", value_ms: 200 } },
    { sequence: 2, elapsed_ms: 400, turn_id: 1, event: "latency_stage", detail: { name: "Final speech segment to Whisper result", value_ms: 250 } },
    { sequence: 3, elapsed_ms: 900, turn_id: 1, event: "latency_stage", detail: { name: "Decision and tools to first reply text", value_ms: 500 } },
    { sequence: 4, elapsed_ms: 1150, turn_id: 1, event: "latency_stage", detail: { name: "Reply text to first synthesized audio", value_ms: 250 } },
    { sequence: 5, elapsed_ms: 1200, turn_id: 1, event: "latency_stage", detail: { name: "Audio output to receiver acknowledgment", value_ms: 50 } },
  ];
  const result = buildWaterfall(entries, 1);
  assert.equal(result.pipelineMs, 1000);
  assert.equal(result.totalMs, 1050);
  assert.deepEqual(result.bars.map((b) => [b.kind, b.offsetMs]), [
    ["silence", 0],
    ["stt", 0],
    ["llm", 250],
    ["tts", 750],
    ["ack", 1000],
  ]);
  assert.equal(classifyStage("Whisper result to turn ready"), "stt");
  assert.equal(isShowcaseRequested("?demo=1"), true);
  assert.equal(isShowcaseRequested(""), false);
  assert.equal(isShowcaseRequested("", "1"), true);
});

test("readJsonResponse rejects HTML fallbacks, handles plain-text errors, and preserves JSON details", async () => {
  const htmlOk = new Response("<!doctype html><html></html>", {
    status: 200,
    headers: { "content-type": "text/html" },
  });
  await assert.rejects(() => readJsonResponse(htmlOk, "Offline fallback"), /Offline fallback/);

  const badGateway = new Response("Bad Gateway", {
    status: 502,
    headers: { "content-type": "text/plain" },
  });
  await assert.rejects(() => readJsonResponse(badGateway, "Server failed"), /Server failed/);

  const conflict = new Response(JSON.stringify({ detail: "Session busy." }), {
    status: 409,
    headers: { "content-type": "application/json" },
  });
  await assert.rejects(() => readJsonResponse(conflict, "Fallback"), /Session busy\./);

  const ok = new Response(JSON.stringify({ ready: true }), {
    status: 200,
    headers: { "content-type": "application/json" },
  });
  assert.deepEqual(await readJsonResponse(ok, "Fallback"), { ready: true });
});

test("3D sphere geometry, perspective projection, and orbital pick helpers", () => {
  const vertices = fibonacciSpherePoints(144);
  assert.equal(vertices.length, 144);
  for (const v of vertices) {
    assert.ok(Math.abs(Math.hypot(v.x, v.y, v.z) - 1) < 1e-6);
  }

  const center = project3D({ x: 0, y: 0, z: 0 }, 0.4, 0.2, 4, 200, 120, 80);
  assert.equal(center.sx, 200);
  assert.equal(center.sy, 120);
  const front = project3D({ x: 0, y: 0, z: 1 }, 0, 0, 4, 200, 120, 80);
  const back = project3D({ x: 0, y: 0, z: -1 }, 0, 0, 4, 200, 120, 80);
  assert.ok(front.scale > back.scale);
  assert.ok(front.depth > back.depth);

  const satPoint = computeOrbitPoint(PIPELINE_STAGES_3D[0].orbit, 1.5, 1);
  assert.ok(Math.abs(Math.hypot(satPoint.x, satPoint.y, satPoint.z) - PIPELINE_STAGES_3D[0].orbit.radius) < 1e-6);

  const picked = pickNearestNode(
    [
      { key: "back", sx: 100, sy: 100, z: -0.5 },
      { key: "front", sx: 103, sy: 102, z: 0.9 },
    ],
    100,
    100,
    24,
  );
  assert.equal(picked?.key, "front");
  assert.equal(pickNearestNode([{ key: "far", sx: 200, sy: 200, z: 1 }], 0, 0, 24), null);

  assert.deepEqual(computeCardTilt(100, 50, 200, 100, 3), {
    rotateX: 0,
    rotateY: 0,
    glareX: 50,
    glareY: 50,
  });
  const cornerTilt = computeCardTilt(0, 0, 200, 100, 3);
  assert.deepEqual(cornerTilt, { rotateX: 3, rotateY: -3, glareX: 0, glareY: 0 });
  assert.deepEqual(computeCardTilt(10, 10, 0, 0, 3), {
    rotateX: 0,
    rotateY: 0,
    glareX: 50,
    glareY: 50,
  });

  assert.equal(stepDrumRotation(0, 5, 6), -1);
  assert.equal(stepDrumRotation(5, 0, 6), 1);
  assert.equal(stepDrumRotation(2, 4, 6), 2);
});
