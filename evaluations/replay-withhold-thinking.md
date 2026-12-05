# Failure replay — caller asks to wait

The screen fixture opened a proposal for a washing machine visit in North. The caller said,
“That time looks fine. Let me ask my flatmate first.” The expected state was an empty
proposal with no booking write. The measured state contained a confirmable proposal and
zero booking changes. Whisper captured the caller's words. The next voice tool call
prepared another proposal, and the assistant repeated the confirmation instructions.

| Elapsed | Archived event | Detail |
| ---: | --- | --- |
| 0.000 s | session started | — |
| 0.111 s | response finished | Hi, I'm VoiceOps. Tell me about your appliance problem. |
| 4.324 s | tool started | check_availability · screen |
| 4.427 s | tool finished | The first available washing machine visit is Friday, 04 December at 02:00 PM India time, for 499 rupees. Choose a slot on screen or say prepare the first slot. |
| 4.432 s | tool started | prepare_booking · screen |
| 4.468 s | tool finished | Review the demo washing machine visit on Friday, 04 December at 02:00 PM India time, in north, for 499 rupees. Say confirm booking or press Confirm demo booking to save it. |
| 9.853 s | transcript | That time looks fine. Let me ask my flatmate first. |
| 10.898 s | tool started | prepare_booking · voice |
| 10.935 s | tool finished | Review the demo washing machine visit on Friday, 04 December at 02:00 PM India time, in north, for 499 rupees. Say confirm booking or press Confirm demo booking to save it. |
| 10.935 s | response finished | Review the demo washing machine visit on Friday, 04 December at 02:00 PM India time, in north, for 499 rupees. Say confirm booking or press Confirm demo booking to save it. |
| 28.720 s | session ended | — |

Session reference `685e1e70fd1a40b195388c41c53072b5`. On the baseline machine, select the conversation
starting at 12:13:59 India time on 4 December 2026 in **Conversation replay**.
Times above are server event times. The assistant text is the generated response.

## After the workflow change

The December 5 regression call used the same synthetic input and reviewed-proposal fixture.

| Observed step | Original call | Regression call |
| --- | --- | --- |
| Whisper result | Caller asks to check with a flatmate | Same words |
| First application decision after transcript | Requested `prepare_booking` after 1,045 ms | Replied “I'll wait” after 31 ms |
| Confirmable proposal at end | Present | Cleared |
| Booking changes in PostgreSQL | 0 | 0 |

In the new call the transcript arrived at 9.526 s, the wait acknowledgment at 9.557 s,
and the first synthesized audio at 9.933 s. Local Replay session
`718a5bcde2f54e78abc83db03fdb5336` contains the events. The single-call decision
times describe this case only.
