# VoiceOps

A local voice agent for service operations. The implemented speech loop connects a browser
microphone to recognition, a local language model, and synthesized speech over WebRTC.
Phase two adds interruptions, correction state, stale-response protection, and audio evaluation.
Phase three adds local service tools, PostgreSQL availability, reviewed proposals, and confirmed
demo bookings with persistent receipts. Phase four lets you reschedule or cancel a saved visit
and recover the outcome when a confirmation is interrupted. Phase five adds conversation
replay and handoff to a local operator who can reply by text.

[Watch the 90-second portfolio demo](https://github.com/ArpitThakur7/VoiceOps/releases/tag/voiceops-portfolio-v1)
or [inspect the call's transcript and database outcome](evaluations/portfolio-evidence.json).

## Held-out voice benchmark

The December 5 candidate passed **20/20** of the original frozen calls and **4/4**
operator transfers, with **zero unauthorized booking changes** in the database audit.
The candidate uses the original failures as regression cases. Four additional spoken
phrasings also passed, including both indirect transfers and both requests to wait.
[Additional call results](evaluations/paraphrase-results-v2.json).

| Synthetic WebRTC measure | Original | Updated |
| --- | ---: | ---: |
| Completed workflows | 17/20 | 20/20 |
| Completed requested transfers | 2/4 | 4/4 |
| Median caller-end to decoded reply | 5.41 s | 4.20 s |
| P95 caller-end to decoded reply | 6.94 s | 6.73 s |

The baseline had 21 timed replies and the update had 19 because two missed handoffs
now transfer silently. On the 18 matched spoken turns from cases that passed in both
runs, median latency was 5.34 s originally and 4.30 s on the update. The initial
sub-4-second median target remains open. Both runs used the same local machine and
model configuration. [Case-level comparison](evaluations/candidate-v2.json) ·
[Before and after the deferred-consent fix](evaluations/replay-withhold-thinking.md).

### Original baseline

VoiceOps completed **17 of 20 calls** on the first scored run of the frozen English test
set on 4 December 2026. Both authorized bookings matched the reviewed slot, appliance and
area in PostgreSQL.

| Measure | Baseline |
| --- | ---: |
| Workflow completion | 17/20 (85%) |
| Unauthorized booking changes | 0 across 20 audited calls |
| Completed operator handoffs | 2/4 requested |
| Median time to first reply audio | 5.41 s |
| 95th percentile time to first reply audio | 6.94 s |

Two indirect requests for a person missed the handoff. In the third failed call, the caller
wanted to ask their flatmate first. The agent prepared another confirmable proposal. The
database recorded no booking for that call. [Read the failed-call replay](evaluations/replay-withhold-thinking.md).

The baseline used Windows 11, an i7-13700HX, 16 GB RAM and an RTX 4050 Laptop GPU with
6 GB VRAM. One synthetic Kokoro voice made the calls through local WebRTC, Whisper and Qwen.
Latency covers 21 spoken replies, measured from the end of caller audio to the first decoded
reply audio. The two successful transfers continued by text. The runner resumed after nine
completed calls and repeated one interrupted, unscored call after checking it had made no
booking change. The agent stayed at revision `cc8cbc4` throughout.

With the local app running and idle, run the full suite from the project root:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
```

The results include observations from one synthetic voice. Physical microphone and speaker
latency remain unmeasured. [Scoring and reproduction](evaluations/README.md) ·
[Per-case measurements](evaluations/baseline-v1.json).

## Real-microphone trials

The [physical microphone protocol](evaluations/microphone-trials.md) covers a laptop microphone
and a headset, with separate scores for recognition, decisions and audible playback.

## Turn timing in Replay

Open a saved conversation in Replay and choose a turn under **Turn timing**. New sessions
record the final speech segment, recognition, workflow decision and first synthesized audio.
Browsers that expose received audio levels also report a receiver acknowledgment. Its value
includes polling and the return trip. Older calls can be replayed with their original events.

## Stack

- React and TypeScript browser client
- FastAPI and Pipecat 1.17.0
- faster-whisper small.en on CPU
- Qwen3-4B Q4_K_M through llama.cpp on the NVIDIA GPU
- Kokoro ONNX speech synthesis on CPU
- Silero voice activity detection
- PostgreSQL 18 and Psycopg 3.3.9 for the local demo booking workflow

The app supports one active English voice conversation and a persistent operator inbox.
Phase six measures held-out speech and workflow outcomes. Dependencies and model
assets run locally. Initial setup needs internet access to download them.

## Run on this computer

The project, environment, models, and runtime are installed at
`C:\Users\admin\Desktop\VoiceOps`. Open PowerShell and run:

```powershell
cd C:\Users\admin\Desktop\VoiceOps
.\start.ps1
```

The launcher loads Qwen, starts the application, and opens
[the local interface](http://127.0.0.1:8080). Click **Start conversation**, allow microphone
access for this local page, and describe an appliance problem. Use headphones initially to
reduce speaker feedback. If playback is blocked, click **Enable audio**. **End conversation**
releases the microphone and session; Ctrl+C in the terminal stops both servers.

No paid model API or cloud subscription is required. Models run on this computer after setup.
The internal API key is generated by the launcher; you do not need to obtain one.

## Try replay and operator handoff

1. Ask for dryer availability, then say **“I want to speak to a person.”** You can also click
   **Request an operator**. The microphone and agent pause. Write a follow-up in **Your operator conversation**.
2. Open **Operator inbox** in another tab of the local app. Select the waiting conversation,
   read the request and booking state, then click **Take over**. Messages appear in both tabs.
   The operator can resolve the conversation when finished. Text exchange survives ending the call.
3. Open **Conversation replay**, choose a call and step through its events. Each entry shows the
   elapsed time and turn number. The replay includes generated text, tool outcomes and booking receipts.

The inbox uses one local demo identity. The operator is the person using the second tab.
See the [Phase 5 guide](docs/phase5.md) for storage details and verification.

## Make a demo booking

1. Start a conversation and say **"Check dishwasher availability in Central."**
2. Say **"Prepare the first slot"**, or choose a displayed slot in the booking panel.
3. Review the appliance, date/time, area, fee and policy on screen.
4. Say exactly **"Confirm booking"**, or press **Confirm demo booking**.
5. The saved receipt appears in the panel and under **Saved demo bookings** after reconnecting.

The agent can also read service policies and fees. Central and North are fictional coverage
areas. Every visit is a demo: **no payment is collected and no technician is dispatched**.
A plain "yes" does not confirm. Any other spoken turn invalidates the previous proposal, so
select a slot again after changing details or asking a question. Proposals expire after five minutes.
See [Phase 3 setup, confirmation rules and verification](docs/phase3.md).

## Change a saved visit

Start a conversation and say **“List my bookings.”** Choose the number for the active future
visit you want to change. You can also open **Saved demo bookings** and use the controls beside
the matching booking reference.

| Action | Request | Review and confirm |
| --- | --- | --- |
| Reschedule | Say **“Reschedule booking one”** or click **Reschedule** on the intended visit. | Choose a replacement slot, review both times, then say **“Confirm reschedule”** or click the matching button. |
| Cancel | Say **“Cancel booking one”** or click **Review cancellation** on the intended visit. | Review the appointment being cancelled, then say **“Confirm cancellation”** or click the matching button. |

The booking reference stays the same after a move. If another request takes the replacement
slot, your original appointment stays booked. Cancellation releases the slot and marks the
visit **Cancelled** in history.

If you lose a confirmation response, choose **Check status** in the confirmation panel.
VoiceOps resumes accepted requests after a restart. **Recover now** retries the same accepted
operation. See the [Phase 4 recovery guide](docs/phase4.md).

## Set up another Windows computer

The tested configuration is Python 3.13.2, Node 24.22.1, 16 GB RAM, and an NVIDIA RTX 4050
Laptop GPU with 6 GB VRAM and a working NVIDIA driver. This launcher targets Windows x64
with NVIDIA CUDA; other operating systems and CPU-only LLM operation are not configured.
Install the free PostgreSQL 18 Windows binaries before setup; the project creates its own cluster
on port 55432. The existing PostgreSQL system database is not used or changed.

```powershell
git clone https://github.com/ArpitThakur7/VoiceOps.git
cd VoiceOps
.\setup.ps1
.\start.ps1
```

The repository is currently private, so cloning requires authorized GitHub access. Setup
installs the Python and npm lockfiles, downloads several GB of model/runtime assets, and builds
the frontend. Internet access is required for setup; stop VoiceOps before rerunning setup.
Model downloads and binaries stay out of Git. See [model sources](docs/model-sources.md).

If PowerShell prevents script execution, run the installed app directly:

```powershell
.\.venv\Scripts\python.exe scripts\run.py
```

## Verify

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
```

With the app running and no active conversation, run this in a second terminal:

```powershell
.\.venv\Scripts\python.exe scripts\smoke_voice.py
```

This sends synthesized speech over WebRTC through the real local models, checks the transcript,
reply and received audio, rejects a second concurrent session, and verifies session cleanup.
Synthetic input, received audio and a JSON report are written to ignored `runtime/checks/`.
It does not test your physical microphone, browser audio permissions, or acoustic echo.

For Phase 2's repeated interruption, correction, and reconnect evaluation:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_conversation.py --repeats 3
```

Run `npm test` inside `apps/web` for the client event-handling checks. Detailed methodology,
current measurements, and limitations are in [the Phase 2 report](docs/phase2-evaluation.md).

For the full Phase 3 speech-to-booking check (saves **one demo booking** per successful run):

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_booking.py
```

It checks spoken lookup, slot selection, appliance correction, rejected ambiguous consent,
explicit confirmation, duplicate receipt handling and persistence across reconnects. Reports and
synthetic audio fixtures stay in ignored `runtime/booking-evaluation/`.

To exercise recovery after a process exits, run the following from the project root. The
script creates its own PostgreSQL schema and writes its results to `runtime/recovery-evaluation/report.json`.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_recovery.py
```

With the app running and the voice session free, the following command exercises spoken
booking, rescheduling, and cancellation. A successful run leaves one cancelled dryer visit
in local demo history and writes its report to `runtime/change-evaluation/report.json`.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_changes.py
```

## Interrupt and correct the agent

While the agent is speaking, say something like: **"Sorry, I meant my dishwasher, not my
washing machine."** The old speech is cancelled, the interrupted reply is labelled in the
transcript, and the next answer uses the correction. The appliance shown above the transcript
is a rule-based interpretation of explicit English mentions; correct it if needed.

The activity panel shows turn and interruption counts plus server timing events. A new session
starts with empty conversation state. No paid service or additional model is needed for Phase 2.

## Current boundaries

- One English conversation at a time, at most 10 minutes; idle sessions expire after 90 seconds.
- Buffered utterance transcription, a bounded model/tool decision, and chunked speech output.
- The pipeline keeps up to 10 recent messages and 7,000 characters. The booking agent sends up
  to six recent messages (3,600 characters total) alongside the system instruction and current booking details.
- VoiceOps saves caller transcripts, generated responses, interruptions, tool outcomes and
  confirmation receipts in the local PostgreSQL database. Microphone audio is processed in memory.
  Default pipeline logging excludes verbose prompt/transcript logs. Synthetic checks save fixtures.
- Demo service data, proposals, bookings and confirmation operations persist in the local PostgreSQL cluster.
  This is a single local demo identity, without real customer details or multi-user authentication.
- App and model servers listen on loopback only, on ports 8080 and 8081. Remote deployment,
  authentication for multiple users and production load testing are later work.
- Voice start requires about 180 ms of detected speech. The turn policy waits for both a quiet
  interval and finalized Whisper transcription, with a 10-second watchdog for stalled turns.
- Appliance state covers a small English vocabulary, aliases, simple preceding negation, and
  ambiguity. It is not general language understanding or verified customer data.

The historical Phase 2 development run stopped old decoded audio within 644 ms of the interrupting
input starting. Six corrected/follow-up replies had a median input-end to decoded-audio time
of 3.654 seconds. These small synthetic measurements are not production benchmarks or evidence
of a speedup over Phase 1's different test inputs. Human microphone/playback verification is pending.
Phase 3's real booking scenario and interruption regression also pass; current measurements and
the change to buffered tool decisions are documented in [the Phase 3 report](docs/phase3.md).

## Troubleshooting and development

Read `runtime/logs/backend.log` and `runtime/logs/llama.log` for startup errors. If the UI says
models are unavailable, run setup with a working network and restart. Keep ports 8080/8081
available. Model loading may take a few seconds when starting a conversation.
The database needs port 55432. If it is unavailable, check `runtime/postgres/server.log` and the
PostgreSQL binary path described in the Phase 3 guide. After a timeout or restart, check the
operation's status first. A completed operation has a saved receipt. A failed change shows the
reason so you can refresh the booking and review a new proposal.

For frontend changes, run `npm run dev` inside `apps/web` while the launcher runs; Vite proxies
`/api` to port 8080. Run `npm run build` to update the frontend served by the launcher.

See [progress](docs/progress.md) for verified milestones and [architecture](docs/architecture.md)
for the pipeline and next phases. Completed sections are committed separately for review.
