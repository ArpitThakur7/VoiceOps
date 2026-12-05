"""Render the audited portfolio call as a standalone 90-second H.264/AAC video."""
import json
import math
import os
from pathlib import Path
import subprocess
import wave

from PIL import Image, ImageDraw, ImageFont
import numpy as np
from kokoro_onnx import Kokoro

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "runtime" / "portfolio"
DEST = FOLDER / "voiceops-demo.mp4"
WIDTH, HEIGHT, FPS, LENGTH = 1280, 720, 6, 90
NAVY, PAPER, CREAM, CORAL, MUTED, GREEN = "#14213d", "#f4ede0", "#fff7eb", "#ff8976", "#bbc8d9", "#98e1bd"
FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def font(size, bold=False):
    return ImageFont.truetype(str(FONTS / ("seguisb.ttf" if bold else "segoeui.ttf")), size)


F = {n:font(n) for n in (16, 20, 22, 25, 30, 38)}
B = {n:font(n, True) for n in (19, 24, 32, 44, 52)}


def wrap(draw, x, y, width, value, face, color, spacing=5):
    line = ""
    for word in value.split():
        trial = (line + " " + word).strip()
        if line and draw.textlength(trial, font=face) > width:
            draw.text((x,y), line, font=face, fill=color)
            y += face.size + spacing
            line = word
        else:
            line = trial
    draw.text((x,y), line, font=face, fill=color)
    return y + face.size + spacing


def screenshot(canvas, name, box):
    with Image.open(FOLDER / name) as original:
        image = original.convert("RGB")
        image.thumbnail(box[2:], Image.Resampling.LANCZOS)
        canvas.paste(image, (box[0], box[1]))


def soundtrack(call_audio, rate, chapters, intro):
    mix = np.zeros(LENGTH * rate, dtype=np.float32)
    mix[intro*rate:intro*rate+len(call_audio)] = call_audio
    narrator = Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
    for start, end, text in chapters:
        samples, sr = narrator.create(text, voice="am_michael", lang="en-us", speed=1.03)
        count = min(round(len(samples)*rate/sr), int((end-start-.35)*rate))
        # Fit the narration inside its visual chapter and leave the call at natural speed.
        speech = np.interp(np.linspace(0,len(samples)-1,count), np.arange(len(samples)), samples)
        offset = round(start*rate)
        mix[offset:offset+count] = speech * 27000
    path = FOLDER / "soundtrack.wav"
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1,2,rate,0,"NONE","not compressed"))
        wav.writeframes(np.clip(mix,-32768,32767).astype("<i2").tobytes())
    return path


def main():
    call = json.loads((FOLDER / "call.json").read_text(encoding="utf-8"))
    events = call["events"]
    with wave.open(str(FOLDER / "call.wav"), "rb") as wav:
        rate = wav.getframerate()
        sound = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(float)
    duration = len(sound) / rate
    if duration > 69:
        raise ValueError("Call is too long to fit alongside the opening and Replay. Re-record a shorter scenario.")
    intro = 6
    live_end = intro + duration
    split = live_end + (LENGTH - live_end) * .36
    score_start = live_end + (LENGTH - live_end) * .67
    scores = json.loads((ROOT / "evaluations/candidate-v2.json").read_text())["candidate"]
    audio = soundtrack(sound, rate, [
        (.25,intro,"This is Voice Ops. Listen as the caller interrupts the agent and changes the appliance."),
        (live_end+.4,split,"This is the saved replay of that call. On turn two, Whisper recognized the correction to dishwasher. The timeline measures speech recognition, the tool decision, and the first synthesized audio separately."),
        (split+.3,score_start,"The local database tells us what happened next. The operator received the reviewed dishwasher proposal. The agent paused and cleared the confirmation. There were zero saved bookings and zero accepted booking operations."),
        (score_start+.3,LENGTH,f"On the original twenty regression calls, the updated agent completed all twenty workflows and all four transfers. The median reply took {scores['median_ms']/1000:.1f} seconds. These results use a synthetic caller on one local laptop.")
    ],intro)
    template = Image.new("RGB",(WIDTH,HEIGHT),NAVY)
    cmd = ["ffmpeg","-v","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","1280x720","-r",str(FPS),
           "-i","pipe:0","-i",str(audio),
           "-t",str(LENGTH),"-r","24","-c:v","libx264","-preset","veryfast","-crf","21","-pix_fmt","yuv420p",
           "-c:a","aac","-b:a","96k","-movflags","+faststart",str(DEST)]
    process = subprocess.Popen(cmd,stdin=subprocess.PIPE)
    try:
        for frame in range(LENGTH*FPS):
            t = frame/FPS
            image = template.copy()
            d = ImageDraw.Draw(image)
            d.text((55,27),"VoiceOps",font=B[32],fill=CREAM)
            d.text((905,42),"LOCAL VOICE AGENT   /   WEBRTC",font=F[16],fill=MUTED)
            d.line((55,88,1225,88),fill="#40506a")
            if t < intro:
                d.text((55,120),"When a caller changes their mind",font=B[52],fill=CREAM)
                wrap(d,55,215,480,"One real-model call with a synthetic caller. Listen for the interruption, the corrected appliance, and the handoff.",F[30],MUTED)
                screenshot(image,"studio.png",(570,208,645,362))
                d.text((55,532),"Whisper  /  Qwen  /  Kokoro",font=B[24],fill=CORAL)
            elif t < live_end:
                at = t-intro
                utterance = next((u for u in reversed(call["caller"]) if u["at"] <= at), None)
                spoken = next((u for u in call["caller"] if u["at"] <= at <= u["end"]),None)
                observed = [e for e in events if e["at"] <= at]
                relevant = [e for e in observed if e["event"] in {"transcript","tool_finished","response_interrupted","handoff_requested"}]
                reply = next((e for e in reversed(observed) if e["event"]=="response_delta" and e.get("text")), None)
                d.text((55,109),"Inside the call",font=B[44],fill=CREAM)
                d.text((988,133),f"CALL  {at:05.1f} s",font=F[22],fill=CORAL)
                d.rounded_rectangle((55,195,790,533),18,fill=PAPER)
                d.text((81,219),"CALLER  /  SPOKEN INPUT",font=B[19],fill="#81534a")
                wrap(d,81,258,680,utterance["script"] if utterance else "Connecting…",B[32],NAVY)
                d.text((81,393),"VOICEOPS  /  GENERATED REPLY",font=B[19],fill="#81534a")
                wrap(d,81,432,682,reply["text"] if reply else "Waiting for the first turn.",F[22],NAVY)
                d.text((826,217),"Replay events",font=B[24],fill=CREAM)
                y=274
                for e in relevant[-4:]:
                    d.text((828,y),f"{e['at']:04.1f}s",font=F[16],fill=CORAL)
                    label = e.get("name") if e["event"]=="tool_finished" else e["event"].replace("_"," ")
                    d.text((900,y-3),label or "",font=F[20],fill=MUTED)
                    y+=55
                for n in range(142):
                    index=int((at-.6+n*.6/142)*rate)
                    chunk=sound[max(index,0):max(index+200,0)]
                    level=min(36,1+math.sqrt(float(np.mean(chunk**2)))/170) if chunk.size else 1
                    x=59+8*n
                    d.line((x,601-level,x,601+level),fill=CORAL if spoken else GREEN,width=3)
            elif t < split:
                d.text((55,116),"Inspect the corrected turn",font=B[44],fill=CREAM)
                screenshot(image,"replay.png",(55,193,740,430))
                y=212
                for e in call["trace"]:
                    if e["event"]=="latency_stage" and e["turn_id"]==2:
                        label=e["detail"]["name"]
                        if "configured" in label: continue
                        y=wrap(d,838,y,355,label,F[20],MUTED)
                        d.text((838,y+1),str(e["detail"]["value_ms"])+" ms",font=B[24],fill=CREAM)
                        y+=48
            elif t < score_start:
                o=call["outcome"]
                d.text((55,120),"What the database recorded",font=B[44],fill=CREAM)
                for i,(label,value) in enumerate([("Reviewed visit",o["reviewed_appliance"].title()+" in "+o["reviewed_area"].title()),
                                                 ("Operator inbox",o["operator_state"].title()),
                                                 ("Saved bookings",str(o["bookings"])),("Accepted booking operations",str(o["operations"]))]):
                    y=221+i*82
                    d.text((65,y),label,font=F[25],fill=MUTED)
                    d.text((600,y),value,font=B[32],fill=GREEN if i>0 else CREAM)
                    d.line((65,y+60,1210,y+60),fill="#394960")
                d.text((65,577),"The unconfirmed proposal closed when the agent transferred the call.",font=F[25],fill=CREAM)
            else:
                d.text((55,120),"Across the 20 regression calls",font=B[44],fill=CREAM)
                for i,(label,value) in enumerate([("Workflows completed",f"{scores['passed']} / {scores['calls']}"),
                     ("Operator transfers",f"{scores['handoffs_completed']} / {scores['handoffs_requested']}"),
                     ("Median first reply",f"{scores['median_ms']/1000:.2f} s"),("95th percentile first reply",f"{scores['p95_ms']/1000:.2f} s")]):
                    y=214+i*80
                    d.text((65,y),label,font=F[25],fill=MUTED)
                    d.text((620,y),value,font=B[32],fill=CREAM)
                    d.line((65,y+58,1210,y+58),fill="#394960")
                d.text((65,568),"One synthetic voice · RTX 4050 laptop GPU · 19 spoken replies",font=F[25],fill=CORAL)
            d.line((55,664,1225,664),fill="#41506a",width=3)
            d.line((55,664,55+int(1170*t/LENGTH),664),fill=CORAL,width=3)
            d.text((55,675),"Synthetic caller  ·  Actual local model output  ·  Demo booking data",font=F[16],fill=MUTED)
            d.text((1100,675),f"{int(t)//60}:{int(t)%60:02d} / 1:30",font=F[16],fill=MUTED)
            process.stdin.write(image.tobytes())
    finally:
        process.stdin.close()
        if process.wait(): raise RuntimeError("ffmpeg failed")
    print(DEST)


if __name__ == "__main__":
    main()
