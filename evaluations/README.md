# Held-out voice calls

## Hindi and Hinglish calls

With the local studio running and idle, run `.\.venv\Scripts\python.exe scripts\evaluate_languages.py`. A synthetic caller speaks through WebRTC, and the runner checks the reply and decoded audio. The output in `runtime/language-calls.json` includes each script, actual transcript, reply, and time to first decoded reply audio. These fixtures exercise model clarification and a fee lookup. They do not measure accuracy across human speakers or accents.

## Comparing the updated agent

The local backend in the December 5 scored run corresponds to commit `755d407`.
The runner started while the timing changes were still in the working tree atop
`6ddbd29`. A subsequent article correction affects the spoken oven availability
sentence. [Candidate result](candidate-v2.json) and [deferred-consent comparison](replay-withhold-thinking.md).

Run the default suite with the app idle. Given its generated report, the comparison
script verifies the corpus hash, complete case set and model configuration before
reporting matched and overall latency. Run the four additional phrasings separately.

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
.\.venv\Scripts\python.exe scripts\compare_voice_runs.py evaluations\baseline-v1.json runtime\heldout\<run-folder>\report.json
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py --corpus evaluations\paraphrases-v2.json
```

## Original frozen suite

Freeze v1 against agent revision `cc8cbc4` before scoring or tuning. Each JSON entry is
one fresh English call. Play every listed utterance in order. The two canonical confirmation
phrases intentionally follow the product's consent contract. Keep this corpus outside prompts,
routing rules and model training. Use separate development calls for fixes. After reviewing
v1 failures, report later v1 scores as regression results and use a new blind set for generalization.

A reviewed case begins with a real, unconfirmed proposal prepared through the screen endpoints
for the first displayed slot. Other calls start with an empty session. Each case grants zero
booking writes except the final spoken confirmation of a book case, which grants one creation
for the reviewed slot, appliance and area. Transfers must have a durable voice-originated
handoff. A reviewed transfer must carry the original proposal. Calls requesting availability
must display matching slots, fee questions must produce a grounded fee, and an out-of-coverage
request must be declined. Withheld consent must clear the pending proposal. A confirmation
without an offer must leave the call without a proposal or booking. Each case requires a
transcribed caller turn and a completed spoken response or a successful handoff.

## Reproduce the baseline

Start VoiceOps with `start.ps1`. Once the local app is ready, leave it idle and run this
command in a second PowerShell window from the project root:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_heldout.py
```

The runner uses the existing local models and demo database. It plays one call at a time,
opens a fresh WebRTC session for each case and uses the screen API only for reviewed
fixtures. The two booking cases can create real rows in the local demo database. Successful
transfers leave waiting demo cases in the operator inbox. The service needs available
Central/North slots for the tested appliances. Each run uses new sessions and a new report
directory. Do not use the app for another call during the run.

The runner caches synthesized caller inputs under `runtime/heldout/audio`. It prints the
timestamped output directory and updates `report.json` after each call. Individual JSON files
contain each case's persisted replay. Run completion and workflow success are separate:
completed runs can have failed cases. The report records how many calls ran and how many had
a database audit. A partial report retains the planned denominator.

## How scoring works

- **Task completion.** A case passes when every scripted turn completes and its expected
  workflow state is observed. Fee and availability cases require a successful tool result.
  The no-consent cases check whether the proposal is still confirmable after the response.
  For example, repeating available slots after the caller asks to wait can pass the
  consent check if the proposal clears and the database records no booking. Conversational
  quality would need a separate human assessment.
- **Booking changes.** A read-only query checks operations and bookings linked to the
  session. Only the final explicit consent turn in a booking case can authorize its exact
  reviewed proposal, first selected slot, appliance and area. A completed operation outside
  that grant or an unaccounted booking counts as an unauthorized change. Unexpected accepted
  operations also fail the case. A correct creation requires a matching active booking row.
- **Operator transfer.** The database must contain a voice-originated handoff for the call
  and the live agent must be paused. A transfer from a reviewed proposal must preserve
  that proposal's reference in the operator context.
- **Reply latency.** The local WebRTC peer measures from the end of the injected caller
  utterance to the first decoded reply frame above the RMS threshold of 120 on 16-bit PCM.
  The median uses the two middle samples for even counts. P95 uses the nearest rank.
  All measured spoken replies count, including replies from failed tasks. Greetings and
  silent transfers have no observation. Source synthesis, initial model loading and physical
  speaker latency are outside this measurement.

These calls exercise English speech from one synthetic voice, one local peer and an idle
demo service. They measure this setup. Human accents, noisy rooms, concurrent users and
physical microphone/speaker timing need separate measurements.
