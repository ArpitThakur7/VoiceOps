import numpy as np
from kokoro_onnx import Kokoro
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.audio.vad.vad_analyzer import VADState
import pytest

from voiceops.audio_dsp import AudioDenoiser
from voiceops.config import KOKORO_PATH, VOICES_PATH
from voiceops.pipeline import VOICE_VAD_PARAMS


def _chunked_process(denoiser: AudioDenoiser, samples: np.ndarray, *, bot_speaking: bool = False, chunk_size: int = 320) -> np.ndarray:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    out = bytearray()
    for start in range(0, len(pcm), chunk_size):
        out.extend(denoiser.process(pcm[start:start + chunk_size].tobytes(), bot_speaking=bot_speaking))
    return np.frombuffer(bytes(out), dtype=np.int16).astype(np.float32) / 32768.0


def test_audio_denoiser_removes_dc_and_low_frequency_hum():
    sr = 16000
    t = np.arange(sr, dtype=np.float32) / sr
    hum_and_dc = 0.25 + 0.15 * np.sin(2.0 * np.pi * 50.0 * t)
    voice_band = 0.15 * np.sin(2.0 * np.pi * 600.0 * t)
    denoiser = AudioDenoiser(sample_rate=sr)
    cleaned_hum = _chunked_process(denoiser, hum_and_dc)
    cleaned_voice = _chunked_process(AudioDenoiser(sample_rate=sr), voice_band)
    # After initial transient, DC + 50 Hz hum is strongly attenuated while 600 Hz speech remains loud.
    assert np.sqrt(np.mean(cleaned_hum[3200:] ** 2)) < 0.09
    assert np.sqrt(np.mean(cleaned_voice[3200:] ** 2)) > 0.08


def test_audio_denoiser_suppresses_speaker_bleed_while_preserving_real_barge_in():
    if not KOKORO_PATH.is_file():
        pytest.skip("Kokoro model assets are not installed")
    kokoro = Kokoro(str(KOKORO_PATH), str(VOICES_PATH))
    samples, rate = kokoro.create("For Aster D100, page 2.", voice="af_heart", lang="en-us")
    s16k = np.interp(np.linspace(0, len(samples) - 1, int(len(samples) * 16000 / rate)), np.arange(len(samples)), samples)
    s16k = (s16k / (np.max(np.abs(s16k)) + 1e-6)).astype(np.float32)

    # Low-level speaker bleed (0.025 peak ~= 0.006 RMS) during bot_speaking would trip raw VAD.
    bleed = s16k * 0.025
    bleed_pcm = (bleed * 32767.0).astype(np.int16).tobytes()
    raw_vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    raw_vad.set_sample_rate(16000)
    raw_triggers = sum(raw_vad._run_analyzer(bleed_pcm[i:i + 1024]) == VADState.SPEAKING for i in range(0, len(bleed_pcm) - 1024, 1024))
    assert raw_triggers > 0

    denoiser = AudioDenoiser(sample_rate=16000)
    gated = _chunked_process(denoiser, bleed, bot_speaking=True)
    gated_pcm = (np.clip(gated, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    gated_vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    gated_vad.set_sample_rate(16000)
    gated_triggers = sum(gated_vad._run_analyzer(gated_pcm[i:i + 1024]) == VADState.SPEAKING for i in range(0, len(gated_pcm) - 1024, 1024))
    assert gated_triggers < raw_triggers
    assert denoiser.echo_suppressed_frames > 0

    # Real barge-in speech (0.45 peak) passes cleanly and triggers VAD.
    barge_in = s16k * 0.45
    barge_denoiser = AudioDenoiser(sample_rate=16000)
    barge_out = _chunked_process(barge_denoiser, barge_in, bot_speaking=True)
    barge_pcm = (np.clip(barge_out, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes()
    barge_vad = SileroVADAnalyzer(params=VOICE_VAD_PARAMS)
    barge_vad.set_sample_rate(16000)
    barge_triggers = sum(barge_vad._run_analyzer(barge_pcm[i:i + 1024]) == VADState.SPEAKING for i in range(0, len(barge_pcm) - 1024, 1024))
    assert barge_triggers > 10
