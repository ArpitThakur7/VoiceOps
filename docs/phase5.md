# Phase 5 — conversation replay and operator handoff

## Try the workflow

Start VoiceOps with `start.ps1` and open the local app in two tabs. Use one as the caller and
one as the operator. Only the caller tab needs microphone permission.

1. Start a call. Say **“Check dryer availability in Central”** and **“Prepare the first slot.”**
2. Say **“I want to speak to a person.”** Alternatively, enter an optional question on screen
   and press **Request an operator**. The agent pauses and the browser mutes the voice connection.
   The open proposal closes. Previously accepted operations retain their outcome and recovery path.
3. In the second tab, open **Operator inbox**, select the waiting call, review the request,
   booking state at transfer and follow-up, then press **Take over**.
4. Send messages between **Your operator conversation** and the operator inbox. You may end
   the voice session or reload the caller tab during the exchange. The operator can press
   **Resolve conversation** to close the text thread. Start a new voice session for a new request.
5. In **Conversation replay**, choose the call by start time and session reference. Use
   **Previous event**, **Next event**, or **Play replay**. The time shown is elapsed call time.
   Automatic playback advances one event every 1.4 seconds. Refresh to load newer events.

## Storage and recovery

PostgreSQL keeps the session header and selected events keyed by session ID and sequence.
Events retain caller text, generated response text, interruption information, tool activity
and the confirmation results observed during the call. Generated text may extend beyond the
words the caller actually heard. Timeline replay uses two GET endpoints and runs entirely on
the loaded snapshot. Replaying a confirmation never submits a booking command.

The session recorder batches writes off the speech loop, retries transient errors and flushes
on normal session close. A hard process exit or a prolonged database outage can leave a partial
archive. An absent end marker is visible in replay. Use the Phase 4 operation ledger for the
authoritative result of a booking confirmation.

A handoff is keyed by session ID. Opening it and invalidating outstanding proposals share a
database transaction. Once paused, the agent refuses additional booking tools and confirmations.
A failed handoff write leaves the agent paused while the caller retries the request on screen.
The operator sees a snapshot of the request, follow-up, proposed change, selected booking and
last known confirmation state. Review **Confirmation status** for subsequent recovery updates.

The caller can write while waiting. The operator claims the thread before replying and can
resolve it after follow-up. PostgreSQL serializes these transitions. Repeated sends with the
same message ID and body return success once the original message has committed. Resolved
threads retain their messages and reject new ones. Reloading the caller tab recovers its most
recent handoff ID from browser storage. The inbox and replay show the latest 50 entries each,
with open operator cases listed ahead of resolved ones.

The app stores transcripts and messages locally until the database is removed. The live
microphone is processed in memory. Handoff uses text and a shared, loopback-only demo identity.
A human must open the inbox and take over. Deployment across authenticated customer and
operator accounts is outside this phase.

## Verification

Run from the project root while the app is idle:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_handoff.py
```

The evaluation synthesizes the caller's speech, sends it over WebRTC, prepares a demo booking
proposal and requests an operator by voice. It checks the blocked confirmation, ends the call,
exchanges text, retries both messages, resolves the case and replays its timeline. It leaves
one resolved sample case in local history. Its report is in `runtime/handoff-evaluation/report.json`.

Backend regression tests in `tests/test_timeline.py` and `tests/test_handoffs.py` cover ordering,
interrupted output, replay, proposal invalidation, preservation of a confirmed booking,
claim/resolve transitions and duplicate message delivery. Physical microphone and speaker
playback remain manual checks.
