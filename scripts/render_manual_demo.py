"""Render a verified WebRTC model-correction call and its actual manual citations."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import wave

from PIL import Image, ImageDraw

from render_portfolio import NAVY, PAPER, CREAM, CORAL, MUTED, font, wrap


def render(folder):
    stem = folder / "correction-playback"
    capture = json.loads(stem.with_suffix(".json").read_text(encoding="utf-8"))
    with wave.open(str(stem.with_suffix(".wav")), "rb") as wav:
        duration = wav.getnframes() / wav.getframerate()
    replies = [r for r in capture["responses"] if r["sources"]]
    if (len(replies) != 2 or not replies[0]["interrupted"] or
            [r["sources"][0]["model_id"] for r in replies] != ["Aster D100", "Aster D200"]):
        raise ValueError("The recording must contain the interrupted D100 and corrected D200 replies.")
    if not 0 < replies[0]["at"] < replies[1]["at"] < duration:
        raise ValueError("Response audio offsets are outside the recording.")
    interruptions = [e["at"] for e in capture["events"] if e["event"] == "response_interrupted"
                     and replies[0]["at"] <= e["at"] < replies[1]["at"]]
    if not interruptions:
        raise ValueError("No interruption was captured between the two cited replies.")
    target = folder / "voiceops-manual-support.mp4"
    fps = 8
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", "1280x720", "-r", str(fps), "-i", "pipe:0", "-i", str(stem.with_suffix(".wav")),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-shortest", "-movflags", "+faststart", str(target)]
    fonts = {size: font(size, size in (36, 48)) for size in (20, 24, 30, 36, 48)}
    with subprocess.Popen(args, stdin=subprocess.PIPE) as process:
        try:
            for index in range(math.ceil(duration * fps)):
                at = index / fps
                canvas = Image.new("RGB", (1280, 720), NAVY)
                draw = ImageDraw.Draw(canvas)
                draw.text((66, 45), "VoiceOps   /   Recorded call", font=fonts[24], fill=MUTED)
                draw.text((64, 94), "One error code, two dishwasher manuals", font=fonts[48], fill=CREAM)
                draw.text((66, 175), "Synthetic caller  ·  Local WebRTC audio  ·  Fictional Aster manuals",
                          font=fonts[20], fill=MUTED)
                caller = next((c for c in reversed(capture["caller"]) if c["at"] <= at), None)
                if caller:
                    draw.text((66, 235), "CALLER", font=fonts[20], fill=CORAL)
                    wrap(draw, 66, 276, 1140, caller["script"], fonts[30], CREAM)
                reply = next((r for r in reversed(replies) if r["at"] <= at), None)
                if reply:
                    source = reply["sources"][0]
                    draw.rounded_rectangle((60, 378, 1220, 623), radius=18, fill=PAPER)
                    label = "Interrupted reply" if reply is replies[0] and at >= interruptions[0] else "VoiceOps reply"
                    draw.text((88, 400), label, font=fonts[24], fill="#793e34")
                    draw.text((88, 446), source["section"], font=fonts[36], fill=NAVY)
                    wrap(draw, 88, 500, 1100, source["step_text"], fonts[24], NAVY)
                    draw.text((88, 580), f"{source['model_id']} manual   ·   Rev. {source['revision']}   ·   Page {source['page']}",
                              font=fonts[20], fill="#414c64")
                draw.rectangle((62, 666, 1218, 671), fill="#485574")
                draw.rectangle((62, 666, 62 + int(1156 * at / duration), 671), fill=CORAL)
                process.stdin.write(canvas.tobytes())
        finally:
            process.stdin.close()
        if process.wait():
            raise RuntimeError("FFmpeg failed while encoding the call.")
    print(target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_folder", type=Path)
    render(parser.parse_args().run_folder)
