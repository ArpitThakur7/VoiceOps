import test from "node:test";
import assert from "node:assert/strict";
import { mergeOperations, trackOperation, trackedOperations, forgetOperation } from "../src/recovery.ts";

test("a late pending poll cannot undo a durable success or failure", () => {
  const success = { id: "one", status: "succeeded", result: { booking_id: "saved" } };
  assert.deepEqual(mergeOperations([success], [{ id: "one", status: "pending" }]), [success]);
  const failure = { id: "two", status: "failed", error_message: "slot taken" };
  assert.deepEqual(mergeOperations([failure], [{ id: "two", status: "unknown" }]), [failure]);
});

test("recovery progresses from uncertain to accepted to a terminal result", () => {
  let state = mergeOperations([], [{ id: "one", status: "unknown" }]);
  state = mergeOperations(state, [{ id: "one", status: "pending", attempts: 2 }]);
  state = mergeOperations(state, [{ id: "one", status: "pending", attempts: 1 }]);
  assert.equal(state[0].attempts, 2);
  state = mergeOperations(state, [{ id: "one", status: "succeeded", result: { booking_id: "same-booking" } }]);
  assert.equal(state[0].result.booking_id, "same-booking");
});

test("only operation IDs are persisted for reconciliation after page reload", () => {
  const memory = new Map();
  globalThis.localStorage = { getItem: key => memory.get(key) ?? null, setItem: (key, value) => memory.set(key, value) };
  const id = "004b1093-e2c4-4251-aabe-de1eb63bcc20";
  trackOperation(id); trackOperation(id);
  assert.deepEqual(trackedOperations(), [id]);
  assert.deepEqual(JSON.parse([...memory.values()][0]), [id]);
  forgetOperation(id);
  assert.deepEqual(trackedOperations(), []);
});
