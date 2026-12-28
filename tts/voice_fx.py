"""SSML prosody and warm studio DSP post-processing for Silero TTS v5."""

from __future__ import annotations

import html
import math
import re

PRESETS: dict[str, dict[str, str | None]] = {
    "normal": {
        "speaker": "xenia",
        "ssml_rate": None,
        "ssml_pitch": None,
        "eq": None,
    },
    "velvet": {
        "speaker": "baya",
        "ssml_rate": "slow",
        "ssml_pitch": None,
        "eq": "warm",
    },
    "deep": {
        "speaker": "kseniya",
        "ssml_rate": "slow",
        "ssml_pitch": "low",
        "eq": "deep",
    },
}


def build_ssml(text: str, rate: str | None = None, pitch: str | None = None) -> str | None:
    """Wrap Russian text in Silero-compatible SSML prosody tags, or return None if plain."""
    if not rate and not pitch:
        return None
    escaped = html.escape(text.strip(), quote=False)
    # Soft natural pauses on dashes and ellipses.
    escaped = re.sub(r"\s*—\s*", ' — <break time="220ms"/>', escaped)
    escaped = re.sub(r"…", '…<break time="240ms"/>', escaped)

    attrs: list[str] = []
    if rate:
        attrs.append(f'rate="{rate}"')
    if pitch:
        attrs.append(f'pitch="{pitch}"')
    attr_str = " ".join(attrs)
    return f"<speak><prosody {attr_str}>{escaped}</prosody></speak>"


def _norm_sos(b0: float, b1: float, b2: float, a0: float, a1: float, a2: float) -> list[float]:
    return [b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0]


def _highpass_sos(f0: float, sr: int, q: float = 0.707) -> list[float]:
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    b0 = (1.0 + cos_w0) * 0.5
    b1 = -(1.0 + cos_w0)
    b2 = (1.0 + cos_w0) * 0.5
    a0 = 1.0 + alpha
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha
    return _norm_sos(b0, b1, b2, a0, a1, a2)


def _peaking_sos(f0: float, sr: int, db_gain: float, q: float = 1.4) -> list[float]:
    a_amp = 10.0 ** (db_gain / 40.0)
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * q)
    b0 = 1.0 + alpha * a_amp
    b1 = -2.0 * cos_w0
    b2 = 1.0 - alpha * a_amp
    a0 = 1.0 + alpha / a_amp
    a1 = -2.0 * cos_w0
    a2 = 1.0 - alpha / a_amp
    return _norm_sos(b0, b1, b2, a0, a1, a2)


def _lowshelf_sos(f0: float, sr: int, db_gain: float, slope: float = 1.0) -> list[float]:
    a_amp = 10.0 ** (db_gain / 40.0)
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = (sin_w0 * 0.5) * math.sqrt((a_amp + 1.0 / a_amp) * (1.0 / slope - 1.0) + 2.0)
    two_sqrt_a_alpha = 2.0 * math.sqrt(a_amp) * alpha
    b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha)
    b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
    b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha)
    a0 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha
    a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
    a2 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha
    return _norm_sos(b0, b1, b2, a0, a1, a2)


def _highshelf_sos(f0: float, sr: int, db_gain: float, slope: float = 1.0) -> list[float]:
    a_amp = 10.0 ** (db_gain / 40.0)
    w0 = 2.0 * math.pi * f0 / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = (sin_w0 * 0.5) * math.sqrt((a_amp + 1.0 / a_amp) * (1.0 / slope - 1.0) + 2.0)
    two_sqrt_a_alpha = 2.0 * math.sqrt(a_amp) * alpha
    b0 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha)
    b1 = -2.0 * a_amp * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
    b2 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha)
    a0 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + two_sqrt_a_alpha
    a1 = 2.0 * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
    a2 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - two_sqrt_a_alpha
    return _norm_sos(b0, b1, b2, a0, a1, a2)


def apply_warm_eq(audio_f32: object, sample_rate: int, mode: str | None) -> object:
    """Apply subtle warm proximity EQ + soft saturation + peak normalization."""
    if not mode or mode not in ("warm", "deep"):
        return audio_f32
    try:
        import numpy as np
        from scipy import signal

        x = np.asarray(audio_f32, dtype=np.float32)
        if x.size == 0 or not np.all(np.isfinite(x)):
            return audio_f32

        if mode == "warm":
            sos = np.asarray(
                [
                    _highpass_sos(105.0, sample_rate),
                    _peaking_sos(240.0, sample_rate, -2.5, q=1.1),
                    _peaking_sos(3200.0, sample_rate, +1.8, q=1.4),
                    _highshelf_sos(7500.0, sample_rate, +3.5),
                ],
                dtype=np.float64,
            )
            drive = 1.06
        else:  # "deep"
            sos = np.asarray(
                [
                    _highpass_sos(110.0, sample_rate),
                    _peaking_sos(220.0, sample_rate, -3.0, q=1.1),
                    _peaking_sos(3400.0, sample_rate, +2.2, q=1.3),
                    _highshelf_sos(8000.0, sample_rate, +3.2),
                ],
                dtype=np.float64,
            )
            drive = 1.08

        y = signal.sosfilt(sos, x.astype(np.float64)).astype(np.float32)
        if not np.all(np.isfinite(y)):
            return audio_f32

        y = np.tanh(y * drive) / drive
        peak = float(np.max(np.abs(y)))
        if peak > 1e-4:
            y = y * (0.90 / peak)
        return np.clip(y, -1.0, 1.0).astype(np.float32)
    except Exception:
        return audio_f32
