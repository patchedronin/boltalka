"""One-time model downloader and LAN summary for Boltalka."""

from __future__ import annotations

import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MODELS_DIR = ROOT / "models"
SILERO_URL = "https://models.silero.ai/models/tts/ru/v5_ru.pt"
SILERO_PATH = MODELS_DIR / "v5_ru.pt"

sys.path.insert(0, str(ROOT / "mic"))
from cert_util import detect_lan_ips  # noqa: E402


def download_silero() -> None:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    if SILERO_PATH.is_file() and SILERO_PATH.stat().st_size > 50_000_000:
        print(f"[OK] Silero TTS v5 уже скачана: {SILERO_PATH} ({SILERO_PATH.stat().st_size:,} байт)")
        return
    print(f"[1/2] Скачиваю Silero TTS v5 -> {SILERO_PATH} ...")
    tmp = SILERO_PATH.with_suffix(".pt.part")
    req = urllib.request.Request(SILERO_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=120) as resp, tmp.open("wb") as f:
        total = int(resp.headers.get("Content-Length", "0") or 0)
        done = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total > 0:
                pct = done * 100 // total
                print(f"\r      {done // (1024*1024)} / {total // (1024*1024)} МБ ({pct}%)", end="", flush=True)
    print()
    tmp.replace(SILERO_PATH)
    print(f"[OK] Silero TTS v5 сохранена ({SILERO_PATH.stat().st_size:,} байт)")


def download_asr() -> None:
    print("[2/2] Скачиваю/проверяю GigaAM v3 INT8 и Silero VAD (onnx-asr)...")
    import onnx_asr

    onnx_asr.load_model("gigaam-v3-e2e-ctc", quantization="int8")
    onnx_asr.load_vad("silero")
    print("[OK] Модели GigaAM v3 INT8 и Silero VAD кэшированы.")


def print_next_steps() -> None:
    ips = detect_lan_ips()
    primary = ips[0] if ips else "192.168.x.x"
    parts = primary.split(".")
    subnet = ".".join(parts[:3]) + ".0/24" if len(parts) == 4 else "192.168.0.0/16"

    print("\n" + "=" * 62)
    print("  Установка Болталки завершена!")
    print("=" * 62)
    print(f"  Адрес этого ПК в локальной сети: https://{primary}:8443")
    print()
    print("  1. Открой порт 8443 (PowerShell от администратора):")
    print(
        f'     netsh advfirewall firewall add rule name="Boltalka Mic 8443" '
        f"dir=in action=allow protocol=TCP localport=8443 remoteip={subnet}"
    )
    print()
    print("  2. Запусти сервер приёма голоса с телефона:")
    print("     start_mic.bat")
    print()
    print("  3. На Android:")
    print("     - открой в браузере указанный выше https:// адрес (один раз прими сертификат), ИЛИ")
    print("     - установи APK «Болталка RU» из GitHub Releases и впиши этот адрес в приложении.")
    print("=" * 62)


def main() -> int:
    download_silero()
    download_asr()
    print_next_steps()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
