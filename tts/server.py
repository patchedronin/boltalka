"""Resident local HTTP server keeping Silero TTS v5 warm in RAM."""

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
PID_PATH = BASE_DIR / "server.pid"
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
            f.write(f"[{ts}] [server:{os.getpid()}] {msg}\n")
    except Exception:
        pass


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def tensor_to_pcm16(audio_tensor: object, sample_rate: int = 48000, eq_mode: str | None = None) -> object:
    import numpy as np

    arr = audio_tensor.detach().cpu().numpy().astype(np.float32)  # type: ignore[attr-defined]
    if eq_mode:
        arr = apply_warm_eq(arr, sample_rate, eq_mode)
    arr = np.clip(arr, -1.0, 1.0)
    return (arr * 32767.0).astype(np.int16)


def write_wav(path: Path, pcm16: object, sample_rate: int) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm16.tobytes())  # type: ignore[attr-defined]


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


def purge_audio() -> None:
    try:
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass


class TTSState:
    def __init__(self, port: int) -> None:
        self.port = port
        self.state_lock = threading.Lock()
        self.synth_lock = threading.Lock()
        self.model_ready = threading.Event()
        self.model: object | None = None
        self.model_error: str | None = None
        self.torch: object | None = None
        self.homo_supported: bool = False
        self.load_ms: int = 0
        self.current_gen: int = 0
        self.active_cancel: threading.Event = threading.Event()
        self.active_workers: int = 0
        self.last_activity: float = time.monotonic()
        self.shutting_down = False
        self.httpd: ThreadingHTTPServer | None = None

    def load_model_bg(self) -> None:
        try:
            cfg = load_config()
            threads = int(cfg.get("threads", 8))
            speaker = cfg.get("speaker", "xenia")
            sample_rate = int(cfg.get("sample_rate", 48000))
            raw_model = cfg.get("model_path", "models/v5_ru.pt")
            model_path = Path(raw_model)
            if not model_path.is_absolute():
                model_path = BASE_DIR.parent / model_path

            if not model_path.is_file():
                raise FileNotFoundError(f"Model file missing: {model_path}")

            t0 = time.perf_counter()
            import numpy  # noqa: F401
            import torch

            self.torch = torch
            torch.set_num_threads(threads)
            model = torch.package.PackageImporter(str(model_path)).load_pickle("tts_models", "model")
            model.to(torch.device("cpu"))
            homo_supported = detect_homo_support(model)

            # Warm up PyTorch/MKL caches with a tiny phrase.
            with self.synth_lock:
                model.apply_tts(  # type: ignore[attr-defined]
                    text="Привет.",
                    speaker=speaker,
                    sample_rate=sample_rate,
                    put_accent=True,
                    put_yo=True,
                )

            self.model = model
            self.homo_supported = homo_supported
            self.load_ms = int((time.perf_counter() - t0) * 1000)
            log(f"Ready: loaded+warmed {model_path.name} in {self.load_ms} ms (threads={threads}, sr={sample_rate}, homo_supported={homo_supported})")
        except Exception:
            self.model_error = traceback.format_exc()
            log(f"Model load failed:\n{self.model_error}")
        finally:
            self.model_ready.set()

    def is_cancelled(self, gen: int) -> bool:
        with self.state_lock:
            return self.shutting_down or gen != self.current_gen

    def next_gen(self) -> tuple[int, threading.Event]:
        with self.state_lock:
            self.current_gen += 1
            self.active_cancel.set()
            ev = threading.Event()
            self.active_cancel = ev
            self.last_activity = time.monotonic()
            return self.current_gen, ev

    def synthesize_chunk(
        self,
        text: str,
        speaker: str,
        sample_rate: int,
        use_homo: bool,
        ssml_rate: str | None = None,
        ssml_pitch: str | None = None,
        eq_mode: str | None = None,
    ) -> object:
        assert self.model is not None
        actual_homo = use_homo and self.homo_supported
        ssml = build_ssml(text, ssml_rate, ssml_pitch)
        with self.synth_lock:
            if ssml is not None:
                try:
                    audio = self.model.apply_tts(  # type: ignore[attr-defined]
                        ssml_text=ssml,
                        speaker=speaker,
                        sample_rate=sample_rate,
                        put_accent=True,
                        put_yo=True,
                    )
                    return tensor_to_pcm16(audio, sample_rate, eq_mode)
                except (ValueError, TypeError) as exc:
                    log(f"SSML synthesis failed, falling back to plain text: {exc}")

            if actual_homo:
                try:
                    audio = self.model.apply_tts(  # type: ignore[attr-defined]
                        text=text,
                        speaker=speaker,
                        sample_rate=sample_rate,
                        put_accent=True,
                        put_yo=True,
                        put_stress_homo=True,
                        put_yo_homo=True,
                    )
                    return tensor_to_pcm16(audio, sample_rate, eq_mode)
                except TypeError as exc:
                    log(f"apply_tts homo flags unsupported, falling back: {exc}")
                    self.homo_supported = False
            audio = self.model.apply_tts(  # type: ignore[attr-defined]
                text=text,
                speaker=speaker,
                sample_rate=sample_rate,
                put_accent=True,
                put_yo=True,
            )
            return tensor_to_pcm16(audio, sample_rate, eq_mode)

    def handle_speak(self, text: str, speaker_override: str | None = None, no_play: bool = False) -> int:
        my_gen, gen_cancel = self.next_gen()
        purge_audio()
        t = threading.Thread(
            target=self._run_speak,
            args=(my_gen, gen_cancel, text, speaker_override, no_play),
            daemon=True,
        )
        t.start()
        return my_gen

    def _run_speak(
        self,
        my_gen: int,
        gen_cancel: threading.Event,
        raw_text: str,
        speaker_override: str | None,
        no_play: bool,
    ) -> None:
        t_start = time.perf_counter()
        with self.state_lock:
            self.active_workers += 1
            self.last_activity = time.monotonic()
        try:
            if not self.model_ready.wait(timeout=60):
                log(f"gen={my_gen}: timed out waiting for model readiness")
                return
            if self.model is None or self.model_error:
                log(f"gen={my_gen}: model unavailable")
                return
            if self.is_cancelled(my_gen):
                return

            cfg = load_config()
            speaker = speaker_override or cfg.get("speaker", "xenia")
            sample_rate = int(cfg.get("sample_rate", 48000))
            threads = int(cfg.get("threads", 8))
            if self.torch is not None:
                self.torch.set_num_threads(threads)  # type: ignore[attr-defined]
            max_chars_total = int(cfg.get("max_chars_total", 4000))
            max_chunk_chars = int(cfg.get("max_chunk_chars", 240))
            first_chunk_chars_val = cfg.get("first_chunk_chars", 110)
            first_chunk_chars = int(first_chunk_chars_val) if first_chunk_chars_val is not None else None
            skip_code_blocks = bool(cfg.get("skip_code_blocks", True))
            use_homo = bool(cfg.get("use_homographs", False))
            ssml_rate = cfg.get("ssml_rate")
            ssml_pitch = cfg.get("ssml_pitch")
            eq_mode = cfg.get("eq")
            style_name = cfg.get("style", "normal")

            chunks = prepare_chunks(
                raw_text,
                max_chars_total=max_chars_total,
                max_chunk_chars=max_chunk_chars,
                skip_code_blocks=skip_code_blocks,
                first_chunk_chars=first_chunk_chars,
            )
            if not chunks:
                log(f"gen={my_gen}: no speakable chunks")
                return

            TMP_DIR.mkdir(parents=True, exist_ok=True)
            q: queue.Queue[tuple[Path, float] | None] = queue.Queue(maxsize=2)
            first_chunk_logged = False

            def producer() -> None:
                nonlocal first_chunk_logged
                try:
                    for idx, chunk in enumerate(chunks):
                        if self.is_cancelled(my_gen):
                            break
                        try:
                            t_c = time.perf_counter()
                            pcm = self.synthesize_chunk(
                                chunk,
                                speaker,
                                sample_rate,
                                use_homo,
                                ssml_rate=ssml_rate,
                                ssml_pitch=ssml_pitch,
                                eq_mode=eq_mode,
                            )
                            if self.is_cancelled(my_gen):
                                break
                            wav_path = TMP_DIR / f"srv_{os.getpid()}_{my_gen}_{idx}.wav"
                            write_wav(wav_path, pcm, sample_rate)
                            dur_s = len(pcm) / float(sample_rate)
                            if not first_chunk_logged:
                                first_chunk_logged = True
                                first_ms = int((time.perf_counter() - t_start) * 1000)
                                synth_ms = int((time.perf_counter() - t_c) * 1000)
                                log(
                                    f"gen={my_gen}: first_chunk_ms={first_ms} (synth_ms={synth_ms}, "
                                    f"chars={len(chunk)}, audio={dur_s:.2f}s, chunks={len(chunks)}, "
                                    f"speaker={speaker}, style={style_name}, sr={sample_rate}, homo={use_homo})"
                                )
                            while not self.is_cancelled(my_gen):
                                try:
                                    q.put((wav_path, dur_s), timeout=0.1)
                                    break
                                except queue.Full:
                                    continue
                            else:
                                try:
                                    wav_path.unlink(missing_ok=True)
                                except OSError:
                                    pass
                                break
                        except Exception as exc:
                            log(f"gen={my_gen}: chunk {idx} failed: {exc}")
                finally:
                    while True:
                        try:
                            q.put(None, timeout=0.1)
                            break
                        except queue.Full:
                            if self.is_cancelled(my_gen):
                                break

            prod = threading.Thread(target=producer, daemon=True)
            prod.start()

            played = 0
            cancelled = False
            while True:
                if self.is_cancelled(my_gen):
                    cancelled = True
                    break
                try:
                    item = q.get(timeout=0.1)
                except queue.Empty:
                    if not prod.is_alive():
                        break
                    continue
                if item is None:
                    break
                wav_path, dur_s = item
                try:
                    if self.is_cancelled(my_gen):
                        cancelled = True
                        break
                    if not no_play:
                        winsound.PlaySound(
                            str(wav_path),
                            winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                        )
                        if gen_cancel.wait(timeout=dur_s + 0.08):
                            purge_audio()
                            cancelled = True
                            break
                    played += 1
                except Exception as exc:
                    log(f"gen={my_gen}: playback failed for {wav_path.name}: {exc}")
                finally:
                    try:
                        wav_path.unlink(missing_ok=True)
                    except OSError:
                        pass

            # Drain any unplayed queued temp WAVs on cancellation.
            while True:
                try:
                    leftover = q.get_nowait()
                except queue.Empty:
                    break
                if leftover is not None:
                    try:
                        leftover[0].unlink(missing_ok=True)
                    except OSError:
                        pass

            prod.join(timeout=2.0)
            total_ms = int((time.perf_counter() - t_start) * 1000)
            if cancelled:
                log(f"gen={my_gen}: cancelled after {played}/{len(chunks)} chunks ({total_ms} ms)")
            else:
                log(f"gen={my_gen}: finished {played}/{len(chunks)} chunks ({total_ms} ms)")
        except Exception:
            log(f"gen={my_gen}: speak worker error:\n{traceback.format_exc()}")
        finally:
            cleanup_gen_tmp_files(my_gen)
            with self.state_lock:
                self.active_workers = max(0, self.active_workers - 1)
                self.last_activity = time.monotonic()

    def request_shutdown(self) -> None:
        with self.state_lock:
            if self.shutting_down:
                return
            self.shutting_down = True
            self.current_gen += 1
            self.active_cancel.set()
        purge_audio()
        if self.httpd is not None:
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    def idle_watcher(self) -> None:
        while True:
            time.sleep(30)
            with self.state_lock:
                if self.shutting_down:
                    return
                active = self.active_workers
                idle_for = time.monotonic() - self.last_activity
            try:
                idle_limit = int(load_config().get("idle_timeout_sec", 3600))
            except Exception:
                idle_limit = 3600
            if idle_limit > 0 and active == 0 and idle_for > idle_limit:
                log(f"Idle timeout reached ({int(idle_for)}s > {idle_limit}s); shutting down.")
                self.request_shutdown()
                return


def cleanup_gen_tmp_files(gen: int) -> None:
    try:
        if not TMP_DIR.exists():
            return
        prefix = f"srv_{os.getpid()}_{gen}_"
        for p in TMP_DIR.glob(f"{prefix}*.wav"):
            p.unlink(missing_ok=True)
    except Exception:
        pass


def cleanup_all_own_tmp_files() -> None:
    try:
        if not TMP_DIR.exists():
            return
        prefix = f"srv_{os.getpid()}_"
        for p in TMP_DIR.glob(f"{prefix}*.wav"):
            p.unlink(missing_ok=True)
    except Exception:
        pass


def write_pid() -> None:
    PID_PATH.write_text(str(os.getpid()), encoding="utf-8")


def cleanup_pid() -> None:
    try:
        if PID_PATH.exists() and PID_PATH.read_text(encoding="utf-8").strip() == str(os.getpid()):
            PID_PATH.unlink(missing_ok=True)
    except Exception:
        pass


def make_handler(state: TTSState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                try:
                    speaker = load_config().get("speaker", "xenia")
                except Exception:
                    speaker = "xenia"
                if state.model_error:
                    self._send_json(500, {"status": "error", "pid": os.getpid(), "error": state.model_error})
                elif state.model_ready.is_set() and state.model is not None:
                    self._send_json(
                        200,
                        {"status": "ready", "pid": os.getpid(), "speaker": speaker, "load_ms": state.load_ms},
                    )
                else:
                    self._send_json(200, {"status": "loading", "pid": os.getpid(), "speaker": speaker, "load_ms": 0})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length > 0 else b"{}"
            if self.path == "/speak":
                try:
                    data = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": f"bad json: {exc}"})
                    return
                text = data.get("text", "")
                if not isinstance(text, str):
                    self._send_json(400, {"ok": False, "error": "text must be string"})
                    return
                speaker = data.get("speaker")
                if speaker is not None and not isinstance(speaker, str):
                    speaker = None
                no_play = bool(data.get("no_play", False))
                gen = state.handle_speak(text, speaker_override=speaker, no_play=no_play)
                self._send_json(200, {"ok": True, "gen": gen})
                return

            if self.path == "/stop":
                state.next_gen()
                purge_audio()
                log("Stopped playback via /stop")
                self._send_json(200, {"ok": True})
                return

            if self.path == "/shutdown":
                log("Shutting down via /shutdown")
                self._send_json(200, {"ok": True})
                state.request_shutdown()
                return

            self._send_json(404, {"error": "not found"})

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Resident Silero TTS v5 HTTP server")
    parser.add_argument("--port", type=int, default=None, help="Override listen port")
    args = parser.parse_args()

    cfg = load_config()
    port = args.port if args.port is not None else int(cfg.get("server_port", 18765))
    state = TTSState(port=port)

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    except OSError as exc:
        log(f"Failed to bind 127.0.0.1:{port}: {exc}")
        return 1

    state.httpd = httpd
    if args.port is None:
        write_pid()
    log(f"Listening on http://127.0.0.1:{port}")

    loader = threading.Thread(target=state.load_model_bg, daemon=True)
    loader.start()
    watcher = threading.Thread(target=state.idle_watcher, daemon=True)
    watcher.start()

    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        purge_audio()
        try:
            httpd.server_close()
        except Exception:
            pass
        cleanup_all_own_tmp_files()
        if args.port is None:
            cleanup_pid()
        log("Server stopped cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
