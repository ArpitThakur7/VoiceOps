"""Real-time numpy DSP denoising and echo-bleed barge-in gate for 16 kHz PCM."""
import math
import os

import numpy as np
from pipecat.frames.frames import InputAudioRawFrame
from pipecat.processors.frame_processor import FrameProcessor


class AudioDenoiser:
    """Zero-lookahead causal high-pass, adaptive noise-floor gate, and echo-bleed attenuator."""

    def __init__(
        self,
        sample_rate: int = 16000,
        *,
        hpf_hz: float = 75.0,
        echo_bleed_rms: float = 0.014,
        min_noise_gain: float = 0.25,
    ):
        self.sample_rate = sample_rate
        self.alpha = math.exp(-2.0 * math.pi * hpf_hz / max(1, sample_rate))
        self.echo_bleed_rms = echo_bleed_rms
        self.min_noise_gain = min_noise_gain
        self._x_prev = 0.0
        self._y_prev = 0.0
        self._noise_rms = 0.002
        self._gain = 1.0
        self._initialized = False
        self.frames_processed = 0
        self.echo_suppressed_frames = 0
        self.last_snr_db = 0.0

    def _highpass(self, samples: np.ndarray) -> np.ndarray:
        n = len(samples)
        if n == 0:
            return samples
        prev_inputs = np.empty(n, dtype=np.float32)
        prev_inputs[0] = self._x_prev
        if n > 1:
            prev_inputs[1:] = samples[:-1]
        diff = self.alpha * (samples - prev_inputs)
        # Exact causal IIR y[n] = alpha * y[n-1] + diff[n] in vectorized C numpy ops.
        powers = (self.alpha ** np.arange(n, dtype=np.float32))
        y = np.convolve(diff, powers)[:n].astype(np.float32)
        y += self._y_prev * (self.alpha ** np.arange(1, n + 1, dtype=np.float32))
        self._x_prev = float(samples[-1])
        self._y_prev = float(y[-1])
        return y

    def process(self, pcm_bytes: bytes, *, bot_speaking: bool = False) -> bytes:
        if not pcm_bytes:
            return pcm_bytes
        raw = np.frombuffer(pcm_bytes, dtype=np.int16).astype(np.float32) / 32768.0
        if len(raw) == 0:
            return pcm_bytes
        filtered = self._highpass(raw)
        rms = float(np.sqrt(np.mean(filtered * filtered)))
        self.frames_processed += 1

        if not self._initialized:
            self._noise_rms = max(1e-4, min(rms, 0.02))
            self._initialized = True
        elif not bot_speaking:
            if rms < self._noise_rms * 2.0:
                self._noise_rms = max(1e-4, 0.90 * self._noise_rms + 0.10 * rms)
            else:
                self._noise_rms = min(0.03, 0.995 * self._noise_rms + 0.005 * rms)

        snr_ratio = rms / max(self._noise_rms, 1e-4)
        self.last_snr_db = round(20.0 * math.log10(max(snr_ratio, 1e-3)), 2)

        if bot_speaking and rms < self.echo_bleed_rms:
            target_gain = 0.15
            self.echo_suppressed_frames += 1
        elif snr_ratio < 1.6:
            target_gain = self.min_noise_gain
        elif snr_ratio < 2.8:
            frac = (snr_ratio - 1.6) / 1.2
            target_gain = self.min_noise_gain + frac * (1.0 - self.min_noise_gain)
        else:
            target_gain = 1.0

        # Smooth gain envelope to prevent clicks across 10-20 ms frame edges.
        gains = np.linspace(self._gain, target_gain, len(filtered), dtype=np.float32)
        self._gain = target_gain
        cleaned = np.clip(filtered * gains, -1.0, 1.0)
        return (cleaned * 32767.0).astype(np.int16).tobytes()


class AudioDenoiserGate(FrameProcessor):
    """Apply real-time causal HPF, noise-floor attenuation, and speaker-bleed gating."""

    def __init__(self, dialogue, *, enabled: bool | None = None):
        super().__init__()
        self.dialogue = dialogue
        if enabled is None:
            enabled = os.environ.get("VOICEOPS_DSP_ENABLED", "1").strip().lower() not in {"0", "false", "no"}
        self.enabled = enabled
        self.denoiser: AudioDenoiser | None = None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if self.enabled and isinstance(frame, InputAudioRawFrame) and frame.num_channels == 1 and frame.audio:
            if self.denoiser is None or self.denoiser.sample_rate != frame.sample_rate:
                self.denoiser = AudioDenoiser(sample_rate=frame.sample_rate)
            cleaned = self.denoiser.process(frame.audio, bot_speaking=bool(getattr(self.dialogue, "bot_speaking", False)))
            frame = InputAudioRawFrame(audio=cleaned, sample_rate=frame.sample_rate, num_channels=frame.num_channels)
        await self.push_frame(frame, direction)
