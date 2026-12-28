"""Offline Silero TTS v5 worker (fallback / WAV export mode)."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import queue
import sys
import threading
import time
import traceback
import wave
import winsound
from pathlib import Path

import numpy as np
import torch

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
PID_PATH = BASE_DIR / "worker.pid"
LOG_PATH = BASE_DIR / "tts.log"
TMP_DIR = BASE_DIR / "tmp"

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from text_prep import prepare_chunks  # noqa: E402
from voice_fx import apply_warm_eq, build_ssml  # noqa: E402


def log(msg: str) -> None:
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] [worker:{os.getpid()}] {msg}\n")
    except Exception:
        pass


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_pid() -> None:
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")


def cleanup_pid() -> None:
    try:
        if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_PATH.unlink(missing_ok=True)
    except Exception:
        pass


def tensor_to_pcm16(audio_tensor: torch.Tensor, sample_rate: int = 48000, eq_mode: str | None = None) -> np.ndarray:
    arr = audio_tensor.detach().cpu().numpy().astype(np.float32)
    if eq_mode:
        arr = apply_warm_eq(arr, sample_rate, eq_mode)
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * 32767.0).astype(np.int16)


def write_wav(path: Path, pcm16: np.ndarray, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())


def detect_homo_support(model: object) -> bool:
    try:
        sig = inspect.signature(model.apply_tts)  # type: ignore[attr-defined]
        params = sig.parameters
        if "put_stress_homo" in params and "put_yo_homo" in params:
            return True
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return True
        return False
    except Exception:
        return True


def synthesize_chunk(
    model: object,
    text: str,
    speaker: str,
    sample_rate: int,
    use_homo: bool,
    ssml_rate: str | None = None,
    ssml_pitch: str | None = None,
    eq_mode: str | None = None,
) -> tuple[np.ndarray, bool]:
    ssml = build_ssml(text, ssml_rate, ssml_pitch)
    if ssml is not None:
        try:
            audio = model.apply_tts(  # type: ignore[attr-defined]
                ssml_text=ssml,
                speaker=speaker,
                sample_rate=sample_rate,
                put_accent=True,
                put_yo=True,
            )
            return tensor_to_pcm16(audio, sample_rate, eq_mode), use_homo
        except (ValueError, TypeError) as exc:
            log(f"SSML synthesis failed, falling back to plain text: {exc}")

    if use_homo:
        try:
            audio = model.apply_tts(  # type: ignore[attr-defined]
                text=text,
                speaker=speaker,
                sample_rate=sample_rate,
                put_accent=True,
                put_yo=True,
                put_stress_homo=True,
                put_yo_homo=True,
            )
            return tensor_to_pcm16(audio, sample_rate, eq_mode), True
        except TypeError as exc:
            log(f"apply_tts homo flags unsupported, falling back: {exc}")
            use_homo = False

    audio = model.apply_tts(  # type: ignore[attr-defined]
        text=text,
        speaker=speaker,
        sample_rate=sample_rate,
        put_accent=True,
        put_yo=True,
    )
    return tensor_to_pcm16(audio, sample_rate, eq_mode), False


def cleanup_own_tmp_files() -> None:
    try:
        if not TMP_DIR.exists():
            return
        prefix = f"chunk_{os.getpid()}_"
        for p in TMP_DIR.glob(f"{prefix}*.wav"):
            p.unlink(missing_ok=True)
    except Exception:
        pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Silero TTS v5 offline worker")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--text", type=str, help="Text to synthesize")
    group.add_argument("--text-file", type=str, help="Path to UTF-8 text file")
    parser.add_argument("--speaker", type=str, default=None, help="Override speaker name")
    parser.add_argument("--out-wav", type=str, default=None, help="Write single combined WAV without playback")
    parser.add_argument("--no-play", action="store_true", help="Synthesize without audio playback")
    parser.add_argument("--raw", action="store_true", help="Skip Markdown preprocessing")
    args = parser.parse_args()

    track_pid = not args.out_wav and not args.no_play
    if track_pid:
        write_pid()
    try:
        cfg = load_config()
        speaker = args.speaker or cfg.get("speaker", "xenia")
        sample_rate = int(cfg.get("sample_rate", 48000))
        threads = int(cfg.get("threads", 8))
        max_chars_total = int(cfg.get("max_chars_total", 4000))
        max_chunk_chars = int(cfg.get("max_chunk_chars", 240))
        first_chunk_chars_val = cfg.get("first_chunk_chars", 110)
        first_chunk_chars = int(first_chunk_chars_val) if first_chunk_chars_val is not None else None
        skip_code_blocks = bool(cfg.get("skip_code_blocks", True))
        want_homo = bool(cfg.get("use_homographs", False))
        ssml_rate = cfg.get("ssml_rate")
        ssml_pitch = cfg.get("ssml_pitch")
        eq_mode = cfg.get("eq")
        raw_model = cfg.get("model_path", "models/v5_ru.pt")
        model_path = Path(raw_model)
        if not model_path.is_absolute():
            model_path = BASE_DIR.parent / model_path

        if args.text_file:
            raw_text = Path(args.text_file).read_text(encoding="utf-8")
        else:
            raw_text = args.text or ""

        if args.raw:
            chunks = [raw_text.strip()] if raw_text.strip() else []
        else:
            chunks = prepare_chunks(
                raw_text,
                max_chars_total=max_chars_total,
                max_chunk_chars=max_chunk_chars,
                skip_code_blocks=skip_code_blocks,
                first_chunk_chars=first_chunk_chars,
            )

        if not chunks:
            log("No speakable Cyrillic chunks found; exiting.")
            return 0

        if not model_path.is_file():
            log(f"Model file missing: {model_path}")
            return 1

        torch.set_num_threads(threads)
        t0 = time.perf_counter()
        model = torch.package.PackageImporter(str(model_path)).load_pickle("tts_models", "model")
        model.to(torch.device("cpu"))
        use_homo = want_homo and detect_homo_support(model)
        load_ms = int((time.perf_counter() - t0) * 1000)
        log(f"Loaded {model_path.name} in {load_ms} ms (speaker={speaker}, sr={sample_rate}, threads={threads}, chunks={len(chunks)}, homo={use_homo})")

        # Mode 1: Combined WAV output (no playback)
        if args.out_wav:
            pcm_parts: list[np.ndarray] = []
            silence = np.zeros(int(sample_rate * 0.15), dtype=np.int16)
            for idx, chunk in enumerate(chunks):
                try:
                    pcm, use_homo = synthesize_chunk(
                        model, chunk, speaker, sample_rate, use_homo,
                        ssml_rate=ssml_rate, ssml_pitch=ssml_pitch, eq_mode=eq_mode,
                    )
                    if pcm_parts:
                        pcm_parts.append(silence)
                    pcm_parts.append(pcm)
                except Exception as exc:
                    log(f"Chunk {idx} synthesis failed: {exc}")
            if not pcm_parts:
                log("All chunks failed during WAV export.")
                return 1
            combined = np.concatenate(pcm_parts)
            out_path = Path(args.out_wav)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            write_wav(out_path, combined, sample_rate)
            dur = len(combined) / float(sample_rate)
            log(f"Wrote {out_path} ({dur:.2f}s, peak={int(np.max(np.abs(combined)))})")
            return 0

        # Mode 2: Streaming synthesis + playback
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        q: queue.Queue[Path | None] = queue.Queue(maxsize=2)
        sentinel: Path | None = None

        def producer() -> None:
            nonlocal use_homo
            try:
                for idx, chunk in enumerate(chunks):
                    try:
                        pcm, use_homo = synthesize_chunk(
                        model, chunk, speaker, sample_rate, use_homo,
                        ssml_rate=ssml_rate, ssml_pitch=ssml_pitch, eq_mode=eq_mode,
                    )
                        wav_path = TMP_DIR / f"chunk_{os.getpid()}_{idx}.wav"
                        write_wav(wav_path, pcm, sample_rate)
                        q.put(wav_path)
                    except Exception as exc:
                        log(f"Chunk {idx} failed: {exc}")
            finally:
                q.put(sentinel)

        thread = threading.Thread(target=producer, daemon=True)
        thread.start()

        played = 0
        while True:
            item = q.get()
            if item is None:
                break
            try:
                if not args.no_play:
                    winsound.PlaySound(str(item), winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                played += 1
            except Exception as exc:
                log(f"Playback failed for {item.name}: {exc}")
            finally:
                item.unlink(missing_ok=True)

        thread.join(timeout=2.0)
        log(f"Finished speaking {played}/{len(chunks)} chunks.")
        return 0
    except Exception:
        log(f"Fatal worker error:\n{traceback.format_exc()}")
        return 1
    finally:
        cleanup_own_tmp_files()
        if track_pid:
            cleanup_pid()


if __name__ == "__main__":
    raise SystemExit(main())
