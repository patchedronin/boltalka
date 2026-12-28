"""Local HTTPS server turning an Android phone into an offline Wi-Fi mic for PC clipboard."""

from __future__ import annotations

import argparse
import io
import json
import os
import ssl
import sys
import threading
import time
import traceback
import urllib.request
import uuid
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
INDEX_PATH = BASE_DIR / "index.html"
CERT_PATH = BASE_DIR / "cert.pem"
KEY_PATH = BASE_DIR / "key.pem"
TMP_DIR = BASE_DIR / "tmp"
LOG_PATH = BASE_DIR / "mic.log"

MAX_UPLOAD_BYTES = 25 * 1024 * 1024

if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from cert_util import detect_lan_ips, ensure_cert  # noqa: E402
from clipboard import set_clipboard_text  # noqa: E402


def log(msg: str) -> None:
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def load_config() -> dict:
    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


class ASRState:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.model_name = str(cfg.get("model", "gigaam-v3-e2e-ctc"))
        self.quantization = cfg.get("quantization", "int8")
        self.use_vad_over_sec = float(cfg.get("use_vad_over_sec", 20.0))
        self.tts_port = int(cfg.get("tts_server_port", 18765))

        self.model_ready = threading.Event()
        self.asr_lock = threading.Lock()
        self.model: object | None = None
        self.vad: object | None = None
        self.model_error: str | None = None
        self.load_ms: int = 0
        self.httpd: ThreadingHTTPServer | None = None

    def load_model_bg(self) -> None:
        try:
            t0 = time.perf_counter()
            import onnx_asr

            kwargs: dict = {}
            if self.quantization:
                kwargs["quantization"] = self.quantization
            log(f"Loading ASR model '{self.model_name}' (quantization={self.quantization})...")
            model = onnx_asr.load_model(self.model_name, **kwargs)

            vad = None
            try:
                vad = onnx_asr.load_vad("silero")
            except Exception as exc:
                log(f"Warning: Silero VAD failed to load ({exc}); continuing without VAD.")

            self.model = model
            self.vad = vad
            self.load_ms = int((time.perf_counter() - t0) * 1000)
            log(f"ASR ready in {self.load_ms} ms (model={self.model_name}, vad={'yes' if vad else 'no'})")
        except Exception:
            self.model_error = traceback.format_exc()
            log(f"ASR load failed:\n{self.model_error}")
        finally:
            self.model_ready.set()

    def transcribe_wav_bytes(self, wav_bytes: bytes) -> dict:
        if not self.model_ready.wait(timeout=60):
            raise TimeoutError("ASR model is still loading")
        if self.model is None or self.model_error:
            raise RuntimeError(self.model_error or "ASR model unavailable")

        # Validate WAV header before writing temp file.
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            ch = wf.getnchannels()
            sw = wf.getsampwidth()
            sr = wf.getframerate()
            nframes = wf.getnframes()
        if ch != 1 or sw != 2:
            raise ValueError(f"Expected mono 16-bit PCM WAV, got ch={ch}, sampwidth={sw}")
        duration_s = nframes / float(sr) if sr > 0 else 0.0
        if duration_s < 0.15:
            return {"ok": True, "text": "", "copied": False, "duration_s": round(duration_s, 2), "asr_ms": 0}

        TMP_DIR.mkdir(parents=True, exist_ok=True)
        wav_path = TMP_DIR / f"rec_{os.getpid()}_{uuid.uuid4().hex}.wav"
        try:
            wav_path.write_bytes(wav_bytes)
            t0 = time.perf_counter()
            with self.asr_lock:
                if duration_s > self.use_vad_over_sec and self.vad is not None:
                    segments = self.model.with_vad(self.vad).recognize(str(wav_path))  # type: ignore[attr-defined]
                    parts: list[str] = []
                    for seg in segments:
                        seg_txt = getattr(seg, "text", str(seg)).strip()
                        if seg_txt:
                            parts.append(seg_txt)
                    text = " ".join(parts).strip()
                else:
                    res = self.model.recognize(str(wav_path))  # type: ignore[attr-defined]
                    text = res.strip() if isinstance(res, str) else str(res).strip()
            asr_ms = int((time.perf_counter() - t0) * 1000)
        finally:
            wav_path.unlink(missing_ok=True)

        copied = False
        if text:
            set_clipboard_text(text)
            copied = True
            log(f"Transcribed ({duration_s:.2f}s audio in {asr_ms} ms) -> clipboard: {text!r}")
        else:
            log(f"Transcribed empty ({duration_s:.2f}s audio in {asr_ms} ms)")

        return {
            "ok": True,
            "text": text,
            "copied": copied,
            "duration_s": round(duration_s, 2),
            "asr_ms": asr_ms,
        }

    def stop_tts(self) -> bool:
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{self.tts_port}/stop",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=1.0):
                return True
        except Exception:
            return False

    def request_shutdown(self) -> None:
        if self.httpd is not None:
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()


def make_handler(state: ASRState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, code: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/" or self.path.startswith("/?"):
                html = INDEX_PATH.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(html)
                return

            if self.path == "/health":
                if state.model_error:
                    self._send_json(500, {"status": "error", "model": state.model_name, "error": state.model_error})
                elif state.model_ready.is_set() and state.model is not None:
                    self._send_json(
                        200,
                        {"status": "ready", "model": state.model_name, "load_ms": state.load_ms},
                    )
                else:
                    self._send_json(200, {"status": "loading", "model": state.model_name, "load_ms": 0})
                return

            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > MAX_UPLOAD_BYTES:
                self._send_json(413, {"ok": False, "error": "Payload too large"})
                return
            raw = self.rfile.read(length) if length > 0 else b""

            if self.path == "/transcribe":
                if not raw:
                    self._send_json(400, {"ok": False, "error": "Empty audio payload"})
                    return
                try:
                    result = state.transcribe_wav_bytes(raw)
                    self._send_json(200, result)
                except ValueError as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                except Exception as exc:
                    log(f"/transcribe error: {exc}")
                    self._send_json(500, {"ok": False, "error": str(exc)})
                return

            if self.path == "/copy":
                try:
                    data = json.loads(raw.decode("utf-8"))
                    text = data.get("text", "")
                    if not isinstance(text, str):
                        raise ValueError("text must be string")
                    set_clipboard_text(text)
                    self._send_json(200, {"ok": True})
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                return

            if self.path == "/tts-stop":
                stopped = state.stop_tts()
                self._send_json(200, {"ok": True, "tts_stopped": stopped})
                return

            if self.path == "/shutdown":
                log("Shutting down via /shutdown")
                self._send_json(200, {"ok": True})
                state.request_shutdown()
                return

            self._send_json(404, {"ok": False, "error": "not found"})

    return Handler


def print_banner(ips: list[str], port: int, show_qr: bool) -> None:
    primary = ips[0] if ips else "127.0.0.1"
    url = f"https://{primary}:{port}"
    print("=" * 60, flush=True)
    print("  Болталка — Wi-Fi микрофон (Android -> Буфер обмена ПК)", flush=True)
    print(f"  Открой в Chrome на телефоне: {url}", flush=True)
    if len(ips) > 1:
        print("  Другие адреса: " + ", ".join(f"https://{ip}:{port}" for ip in ips[1:]), flush=True)
    print("  При первом открытии: «Дополнительно» -> «Перейти на сайт»", flush=True)
    print("=" * 60, flush=True)
    if show_qr:
        try:
            import qrcode

            qr = qrcode.QRCode(border=1)
            qr.add_data(url)
            qr.make(fit=True)
            qr.print_ascii(invert=True)
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="Android Wi-Fi microphone HTTPS server")
    parser.add_argument("--port", type=int, default=None, help="Override listen port")
    parser.add_argument("--no-qr", action="store_true", help="Do not print ASCII QR code")
    args = parser.parse_args()

    cfg = load_config()
    host = str(cfg.get("host", "0.0.0.0"))
    port = args.port if args.port is not None else int(cfg.get("port", 8443))

    ips = detect_lan_ips()
    ensure_cert(CERT_PATH, KEY_PATH, ips)

    state = ASRState(cfg)
    httpd = ThreadingHTTPServer((host, port), make_handler(state))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(certfile=str(CERT_PATH), keyfile=str(KEY_PATH))
    httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
    state.httpd = httpd

    print_banner(ips, port, show_qr=not args.no_qr)
    log(f"HTTPS listening on https://{host}:{port}")

    loader = threading.Thread(target=state.load_model_bg, daemon=True)
    loader.start()

    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        try:
            httpd.server_close()
        except Exception:
            pass
        log("Mic server stopped cleanly.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
