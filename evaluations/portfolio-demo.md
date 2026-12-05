# VoiceOps in 90 seconds

The [portfolio video](https://github.com/ArpitThakur7/VoiceOps/releases/download/voiceops-portfolio-v1/voiceops-demo.mp4) plays without a model installation. The repository and its release assets use the repository's existing access settings.

[Inspect the recorded transcript, tool decisions and database outcome](portfolio-evidence.json).

A synthetic caller asks about an oven, interrupts the actual reply, changes the appliance to a dishwasher, and asks for a person. The capture also prepares the displayed slot through the screen tool before transfer. The final cards show the corrected turn and the state read back from PostgreSQL. The agent and caller use local Kokoro speech. Captions distinguish scripted caller audio from generated reply text, which may include speech interrupted before playback.

## Recreate on the tested Windows setup

Start the updated app, wait for System online and end any active call. From the repository root:

```powershell
.\.venv\Scripts\python.exe scripts\portfolio_call.py
```

This runs real local inference, opens an operator case, and checks that the reviewed proposal closed with no saved booking or accepted operation. The script saves a mono WAV of the input and decoded output plus its evidence JSON in `runtime/portfolio`.

Save a screenshot of the VoiceOps home screen as `runtime/portfolio/studio.png`. In Replay, select the session ID printed by the script, choose Turn 2 and save a screenshot of the Replay panel as `runtime/portfolio/replay.png`. With FFmpeg on PATH and Pillow installed in the project Python environment, render the MP4:

```powershell
.\.venv\Scripts\python.exe scripts\render_portfolio.py
```

The render uses the recorded audio, actual event timestamps and database outcomes. It preserves the call's timing and adds the intro and replay views around it. The standalone file appears at `runtime/portfolio/voiceops-demo.mp4`.
