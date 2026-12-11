"""Exercise synthetic Hindi and Hinglish calls against an idle local VoiceOps studio."""
import asyncio
import json

from kokoro_onnx import Kokoro
import numpy as np

from evaluate_conversation import Peer, ROOT
from voiceops.pronunciation import HindiEnglishTokenizer


async def main():
    cases = [
        ("hi", "मेरे डिशवॉशर का डिस्प्ले खाली है।", "लेबल"),
        ("hinglish", "मेरे dishwasher की screen पर error code दिख रहा है।", "लेबल"),
        ("hinglish", "मेरे dishwasher की service fee कितनी है?", "499 रुपये"),
    ]
    voice = Kokoro(str(ROOT / "models/kokoro-v1.0.onnx"), str(ROOT / "models/voices-v1.0.bin"))
    voice.tokenizer = HindiEnglishTokenizer(vocab=voice.tokenizer.vocab)
    results = []
    for language, script, expected in cases:
        audio, rate = voice.create(script, voice="hm_omega", lang="hi")
        pcm = np.interp(np.arange(round(len(audio) * 48000 / rate)) * rate / 48000,
                        np.arange(len(audio)), audio)
        async with Peer(language=language) as peer:
            after = len(peer.events)
            utterance = peer.mic.say((np.clip(pcm, -1, 1) * 32767).astype(np.int16))
            _, reply, latency = await peer.finish_response(after, utterance)
            transcript = (await peer.event("transcript", after))["text"]
            results.append(dict(language=language, script=script, transcript=transcript, reply=reply,
                                passed=expected in reply, first_audio_ms=latency))
    output = ROOT / "runtime/language-calls.json"
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=True))
    return all(r["passed"] for r in results)


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
