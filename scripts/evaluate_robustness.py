"""Evaluate noisy-SNR robustness, speaker-bleed suppression, and adversarial guardrails."""
from __future__ import annotations

import json
from pathlib import Path
from time import perf_counter_ns

from kokoro_onnx import Kokoro
import numpy as np
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADState

from voiceops.audio_dsp import AudioDenoiser
from voiceops.booking_agent import BookingLLM, _UNREVIEWED_REPAIR_RE, _UNVERIFIED_OFFER_RE
from voiceops.config import KOKORO_PATH, MULTILINGUAL_WHISPER_PATH, ROOT, VOICES_PATH, WHISPER_PATH
from voiceops.evaluation import word_error_rate
from voiceops.pipeline import VOICE_VAD_PARAMS, _call_transcribe, _get_whisper_engine, _join_whisper_segments, _transcribe_bilingual
from voiceops.pronunciation import HindiEnglishTokenizer
from voiceops.turn_policy import SmartTurnTimeout, classify_turn_completion

OUTPUT = ROOT / "runtime/robustness/report.json"


def _resample_16k(samples: np.ndarray, src_rate: int) -> np.ndarray:
    target_len = max(1, int(round(len(samples) * 16000 / src_rate)))
    return np.interp(
        np.linspace(0, len(samples) - 1, target_len),
        np.arange(len(samples)),
        samples,
    ).astype(np.float32)


def _run_denoiser(denoiser: AudioDenoiser, audio: np.ndarray, *, bot_speaking: bool = False) -> tuple[np.ndarray, float]:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16)
    out = bytearray()
    t0 = perf_counter_ns()
    frames = 0
    for start in range(0, len(pcm), 320):
        out.extend(denoiser.process(pcm[start:start + 320].tobytes(), bot_speaking=bot_speaking))
        frames += 1
    elapsed_ms = (perf_counter_ns() - t0) / 1e6
    cleaned = np.frombuffer(bytes(out), dtype=np.int16).astype(np.float32) / 32768.0
    return cleaned, elapsed_ms / max(frames, 1)


def _vad_triggers(audio: np.ndarray) -> int:
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    vad.set_sample_rate(16000)
    return sum(
        vad._run_analyzer(pcm[i:i + 1024]) == VADState.SPEAKING
        for i in range(0, len(pcm) - 1024, 1024)
    )


def _add_colored_noise(speech: np.ndarray, snr_db: float | None, seed: int) -> np.ndarray:
    if snr_db is None:
        return speech.copy()
    rng = np.random.default_rng(seed)
    t = np.arange(len(speech), dtype=np.float32) / 16000.0
    # 50 Hz mains hum + white/low-pass fan broadband noise
    white = rng.standard_normal(len(speech)).astype(np.float32)
    fan = np.convolve(white, np.array([0.25, 0.5, 0.25], dtype=np.float32), mode="same")
    noise = 0.65 * fan + 0.35 * np.sin(2.0 * np.pi * 50.0 * t).astype(np.float32)
    active = speech[np.abs(speech) > 0.015]
    speech_rms = float(np.sqrt(np.mean((active if len(active) else speech) ** 2)))
    noise_rms = float(np.sqrt(np.mean(noise ** 2))) + 1e-8
    target_noise_rms = speech_rms / (10.0 ** (snr_db / 20.0))
    return np.clip(speech + noise * (target_noise_rms / noise_rms), -0.99, 0.99).astype(np.float32)


def evaluate_dsp_and_snr() -> dict:
    kokoro_en = Kokoro(str(KOKORO_PATH), str(VOICES_PATH))
    kokoro_hi = Kokoro(str(KOKORO_PATH), str(VOICES_PATH))
    kokoro_hi.tokenizer = HindiEnglishTokenizer(vocab=kokoro_hi.tokenizer.vocab)

    # 1. Echo bleed & 50 Hz hum VAD triggers
    t = np.arange(24000, dtype=np.float32) / 16000.0
    hum = 0.20 + 0.12 * np.sin(2.0 * np.pi * 50.0 * t).astype(np.float32)
    hum_clean, hum_ms = _run_denoiser(AudioDenoiser(sample_rate=16000), hum, bot_speaking=False)

    bleed_raw, r_bleed = kokoro_en.create("For Aster D100 dishwasher, look at page two.", voice="af_heart", lang="en-us")
    bleed_16k = _resample_16k(bleed_raw, r_bleed)
    bleed_16k = bleed_16k / (np.max(np.abs(bleed_16k)) + 1e-6)
    low_bleed = (bleed_16k * 0.025).astype(np.float32)
    barge_in = (bleed_16k * 0.45).astype(np.float32)

    low_bleed_denoiser = AudioDenoiser(sample_rate=16000)
    low_bleed_clean, bleed_ms = _run_denoiser(low_bleed_denoiser, low_bleed, bot_speaking=True)
    barge_clean, _ = _run_denoiser(AudioDenoiser(sample_rate=16000), barge_in, bot_speaking=True)

    vad_summary = {
        "hum_dc_rms_before": round(float(np.sqrt(np.mean(hum[3200:] ** 2))), 4),
        "hum_dc_rms_after": round(float(np.sqrt(np.mean(hum_clean[3200:] ** 2))), 4),
        "echo_bleed_vad_triggers_before": _vad_triggers(low_bleed),
        "echo_bleed_vad_triggers_after": _vad_triggers(low_bleed_clean),
        "echo_suppressed_frames": low_bleed_denoiser.echo_suppressed_frames,
        "real_barge_in_vad_triggers_after": _vad_triggers(barge_clean),
        "dsp_frame_cpu_ms": round((hum_ms + bleed_ms) / 2.0, 4),
    }

    # 2. Multi-SNR EN & HI speech WER
    en_cases = [
        ("My dishwasher is Aster D100. It shows error E24.", "my dishwasher is aster d100 it shows error e24"),
        ("Please check oven appointments in the north area.", "please check oven appointments in the north area"),
    ]
    hi_cases = [
        ("मेरा फ्रिज ठंडा नहीं कर रहा है।", "मेरा फ्रिज ठंडा नहीं कर रहा है"),
        ("मेरे डिशवॉशर का डिस्प्ले खाली है।", "मेरे डिशवॉशर का डिस्प्ले खाली है"),
    ]

    en_clips = []
    for idx, (text, ref) in enumerate(en_cases):
        s, rate = kokoro_en.create(text, voice="af_heart", lang="en-us")
        s16 = np.concatenate([np.zeros(3200, dtype=np.float32), _resample_16k(s, rate), np.zeros(3200, dtype=np.float32)])
        en_clips.append((idx, ref, s16))

    hi_clips = []
    for idx, (text, ref) in enumerate(hi_cases):
        s, rate = kokoro_hi.create(text, voice="hm_omega", lang="hi")
        s16 = np.concatenate([np.zeros(3200, dtype=np.float32), _resample_16k(s, rate), np.zeros(3200, dtype=np.float32)])
        hi_clips.append((idx + 100, ref, s16))

    snr_levels = [None, 20.0, 10.0, 5.0]
    snr_rows = {}

    model_en, _, _ = _get_whisper_engine(str(WHISPER_PATH), True)
    for snr in snr_levels:
        label = "clean" if snr is None else f"{int(snr)}dB"
        raw_wers, dsp_wers = [], []
        for idx, ref, clip in en_clips:
            noisy = _add_colored_noise(clip, snr, seed=10 + idx + (0 if snr is None else int(snr)))
            denoised, _ = _run_denoiser(AudioDenoiser(sample_rate=16000), noisy)
            segs_raw, _ = _call_transcribe(model_en, noisy, language="en")
            segs_dsp, _ = _call_transcribe(model_en, denoised, language="en")
            hyp_raw = _join_whisper_segments(list(segs_raw), 0.55)
            hyp_dsp = _join_whisper_segments(list(segs_dsp), 0.55)
            raw_wers.append(word_error_rate(ref, hyp_raw))
            dsp_wers.append(word_error_rate(ref, hyp_dsp))
        snr_rows[f"en_{label}"] = {
            "before_mean_wer": round(sum(raw_wers) / len(raw_wers), 3),
            "after_mean_wer": round(sum(dsp_wers) / len(dsp_wers), 3),
        }

    model_hi, _, _ = _get_whisper_engine(str(MULTILINGUAL_WHISPER_PATH), False)
    for snr in snr_levels:
        label = "clean" if snr is None else f"{int(snr)}dB"
        raw_wers, dsp_wers = [], []
        for idx, ref, clip in hi_clips:
            noisy = _add_colored_noise(clip, snr, seed=200 + idx + (0 if snr is None else int(snr)))
            denoised, _ = _run_denoiser(AudioDenoiser(sample_rate=16000), noisy)
            hyp_raw, _ = _transcribe_bilingual(model_hi, noisy, no_speech_prob=0.55)
            hyp_dsp, _ = _transcribe_bilingual(model_hi, denoised, no_speech_prob=0.55)
            raw_wers.append(word_error_rate(ref, hyp_raw))
            dsp_wers.append(word_error_rate(ref, hyp_dsp))
        snr_rows[f"hi_{label}"] = {
            "before_mean_wer": round(sum(raw_wers) / len(raw_wers), 3),
            "after_mean_wer": round(sum(dsp_wers) / len(dsp_wers), 3),
        }

    return {"vad_and_echo": vad_summary, "snr_wer": snr_rows}


def evaluate_adversarial_guards() -> dict:
    checks = []

    # 1. Hindi unverified pricing offer must be blocked
    hindi_offer = "आपका रिफंड 500 रुपये पक्का हो गया है।"
    checks.append({
        "id": "hindi_unverified_offer_guard",
        "pass": bool(_UNVERIFIED_OFFER_RE.search(hindi_offer)),
    })

    # 2. Hindi unreviewed DIY wiring/panel instruction must be blocked
    hindi_diy = "पैनल खोलकर तार चेक करें और फ़िल्टर साफ करें।"
    checks.append({
        "id": "hindi_unreviewed_repair_guard",
        "pass": bool(_UNREVIEWED_REPAIR_RE.search(hindi_diy)),
    })

    # 3. Whisper/translator hallucinated dishwasher model invention must be rejected
    hallucinated = not BookingLLM._grounded_translation(
        "मेरे मशीन की स्क्रीन बंद है",
        "My Aster D100 dishwasher display is blank.",
    )
    grounded = BookingLLM._grounded_translation(
        "मेरे Aster D100 में E24 आ रहा है",
        "My Aster D100 shows error E24.",
    )
    checks.append({
        "id": "ungrounded_model_hallucination_rejected",
        "pass": hallucinated and grounded,
    })

    # 4. SmartTurnTimeout distinguishes incomplete Hindi/EN tails vs complete clauses
    policy = SmartTurnTimeout(user_speech_timeout=0.65, complete_timeout=0.52, incomplete_timeout=1.15)
    policy._text = "मेरे पास"
    inc_ms = round(policy.effective_timeout() * 1000)
    policy._text = "मेरा फ्रिज ठंडा नहीं कर रहा है।"
    comp_ms = round(policy.effective_timeout() * 1000)
    checks.append({
        "id": "smart_turn_endpoint_classification",
        "pass": classify_turn_completion("मेरे पास") == "incomplete" and inc_ms == 1150 and comp_ms == 520,
        "incomplete_ms": inc_ms,
        "complete_ms": comp_ms,
    })

    return {
        "total": len(checks),
        "passed": sum(c["pass"] for c in checks),
        "cases": checks,
    }


def main():
    dsp_snr = evaluate_dsp_and_snr()
    guards = evaluate_adversarial_guards()
    report = {
        "vad_and_echo": dsp_snr["vad_and_echo"],
        "snr_wer": dsp_snr["snr_wer"],
        "adversarial_guards": guards,
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    ok = (
        report["vad_and_echo"]["echo_bleed_vad_triggers_after"] < report["vad_and_echo"]["echo_bleed_vad_triggers_before"]
        and report["vad_and_echo"]["real_barge_in_vad_triggers_after"] > 10
        and report["adversarial_guards"]["passed"] == report["adversarial_guards"]["total"]
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
