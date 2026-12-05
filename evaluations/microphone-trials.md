# Physical microphone trials

Run VoiceOps with `start.ps1`. Use a laptop microphone/speakers and a headset in separate rounds. Ask at least two willing speakers to try the four tasks below on both setups, one task per new call. Rotate task order between speakers. Use fictional appliance details. Explain that the app stores transcripts locally. Get separate permission before making any external recording for timing.

| Task | Give the caller this goal | Score a pass when |
| --- | --- | --- |
| booking | Find a visit and confirm it after reviewing the details. | One receipt matches the reviewed appliance and time. |
| correction | Interrupt the agent mid-reply and change the appliance. | Old speech stops and the next reply uses the corrected appliance. |
| handoff | Ask for a member of the team in your own words. | The agent pauses and the operator receives the case. |
| wait | Review a slot, then say you need to check with someone. | The proposal closes and no booking is saved. |

Compare what you heard to the saved transcript. Record the earliest failure as recognition, decision, playback or other. In Replay, the saved conversation selector identifies the call; copy its full ID using **Copy session ID**. Record each call once in PowerShell from the project root:

```powershell
.\.venv\Scripts\python.exe scripts\microphone_trials.py plan
.\.venv\Scripts\python.exe scripts\microphone_trials.py record --session <call-id> --device laptop --task handoff --outcome pass
.\.venv\Scripts\python.exe scripts\microphone_trials.py summary
```

For physical timing, measure from the last caller speech sample to the first audible reply on the same external recording waveform. For a headset, use synchronized microphone and playback capture and report it as a separate setup if the output is captured digitally. Supply `--physical-gap-ms` only for an actual acoustic measurement. Silent handoffs have no reply gap. Leave timing blank when equipment or permission is unavailable. Runtime score files contain only the session reference, end time, device, task, result and optional measured interval. No volunteer results have been collected for this release.
