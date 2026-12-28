"""Control utility for boltalka offline Silero TTS."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import winsound
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
from voice_fx import PRESETS  # noqa: E402

CONFIG_PATH = BASE_DIR / "config.json"
PID_PATH = BASE_DIR / "worker.pid"
SERVER_PID_PATH = BASE_DIR / "server.pid"
PENDING_PATH = BASE_DIR / "pending.txt"
VENV_PYTHON = BASE_DIR.parent / ".venv" / "Scripts" / "python.exe"
SERVER_SCRIPT = BASE_DIR / "server.py"
WORKER_SCRIPT = BASE_DIR / "worker.py"

VALID_SPEAKERS = ("aidar", "baya", "kseniya", "xenia", "eugene")
CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def get_port(cfg: dict | None = None) -> int:
    if cfg is None:
        cfg = load_config()
    return int(cfg.get("server_port", 18765))


def server_get_health(port: int, timeout: float = 0.8) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def server_post(port: int, endpoint: str, payload: dict | None = None, timeout: float = 1.5) -> dict | None:
    body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{endpoint}",
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def kill_pid_file(pid_path: Path) -> bool:
    if not pid_path.is_file():
        return False
    killed = False
    raw = pid_path.read_text(encoding="utf-8").strip()
    if raw.isdigit():
        pid = int(raw)
        if pid > 0 and pid != os.getpid():
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
            )
            killed = res.returncode == 0
    pid_path.unlink(missing_ok=True)
    return killed


def stop_worker() -> bool:
    killed = kill_pid_file(PID_PATH)
    try:
        winsound.PlaySound(None, winsound.SND_PURGE)
    except Exception:
        pass
    return killed


def ensure_server(port: int, wait_sec: float = 6.0) -> dict | None:
    health = server_get_health(port, timeout=0.5)
    if health is not None:
        return health
    subprocess.Popen(
        [str(VENV_PYTHON), str(SERVER_SCRIPT)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
    )
    deadline = time.monotonic() + wait_sec
    while time.monotonic() < deadline:
        health = server_get_health(port, timeout=0.5)
        if health is not None:
            return health
        time.sleep(0.1)
    return None


def stop_server(port: int) -> bool:
    resp = server_post(port, "/shutdown", timeout=1.5)
    if resp is not None:
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if server_get_health(port, timeout=0.3) is None:
                return True
            time.sleep(0.1)
    return kill_pid_file(SERVER_PID_PATH)


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: ctl.py <on|off|stop|start|stop-server|voice <name>|style <normal|velvet|deep>|audition|say [--wait] <text...>|status>")
        return 1

    cmd = sys.argv[1].lower()
    if cmd == "on":
        cfg = load_config()
        cfg["enabled"] = True
        save_config(cfg)
        print("TTS enabled.")
        return 0

    if cmd == "off":
        cfg = load_config()
        cfg["enabled"] = False
        save_config(cfg)
        port = get_port(cfg)
        stop_server(port)
        stop_worker()
        print("TTS disabled and server stopped.")
        return 0

    if cmd == "stop":
        port = get_port()
        srv_ok = server_post(port, "/stop", timeout=1.0) is not None
        killed = stop_worker()
        if srv_ok:
            print("Stopped active playback (server kept warm).")
        elif killed:
            print("Stopped active worker.")
        else:
            print("Nothing playing.")
        return 0

    if cmd == "start":
        port = get_port()
        health = ensure_server(port, wait_sec=10.0)
        if health is None:
            print(f"Failed to start TTS server on port {port}.")
            return 1
        print(f"TTS server active on 127.0.0.1:{port}: {json.dumps(health, ensure_ascii=False)}")
        return 0

    if cmd == "stop-server":
        port = get_port()
        stopped = stop_server(port)
        stop_worker()
        print("TTS server stopped." if stopped else "TTS server was not running.")
        return 0

    if cmd == "style":
        if len(sys.argv) < 3:
            print(f"Available styles: {', '.join(PRESETS.keys())}")
            return 1
        style = sys.argv[2].lower()
        if style not in PRESETS:
            print(f"Unknown style '{style}'. Available: {', '.join(PRESETS.keys())}")
            return 1
        cfg = load_config()
        cfg["style"] = style
        cfg.update(PRESETS[style])
        save_config(cfg)
        print(f"Style set to '{style}': speaker={cfg['speaker']}, rate={cfg['ssml_rate']}, pitch={cfg['ssml_pitch']}, eq={cfg['eq']}")
        return 0

    if cmd == "audition":
        samples = [
            ("baya", "velvet", "Привет… это голос Бая, мягкий и тёплый."),
            ("kseniya", "deep", "Привет… это голос Ксения, более глубокий и томный."),
            ("xenia", "velvet", "Привет… это голос Ксения пять, бархатный режим."),
        ]
        cfg = load_config()
        orig = dict(cfg)
        try:
            for spk, st, phrase in samples:
                tmp_cfg = dict(cfg)
                tmp_cfg["style"] = st
                tmp_cfg.update(PRESETS[st])
                tmp_cfg["speaker"] = spk
                save_config(tmp_cfg)
                PENDING_PATH.write_text(phrase, encoding="utf-8")
                print(f"Playing audition: speaker={spk}, style={st}")
                subprocess.run([str(VENV_PYTHON), str(WORKER_SCRIPT), "--text-file", str(PENDING_PATH)])
        finally:
            save_config(orig)
        return 0

    if cmd == "voice":
        if len(sys.argv) < 3:
            print(f"Available voices: {', '.join(VALID_SPEAKERS)}")
            return 1
        voice = sys.argv[2].lower()
        if voice not in VALID_SPEAKERS:
            print(f"Unknown voice '{voice}'. Available: {', '.join(VALID_SPEAKERS)}")
            return 1
        cfg = load_config()
        cfg["speaker"] = voice
        save_config(cfg)
        print(f"Speaker set to '{voice}' (takes effect on next reply).")
        return 0

    if cmd == "say":
        args = sys.argv[2:]
        wait = False
        if args and args[0] == "--wait":
            wait = True
            args = args[1:]
        text = " ".join(args).strip()
        if not text:
            print("Usage: ctl.py say [--wait] <text...>")
            return 1
        if wait:
            stop_worker()
            PENDING_PATH.write_text(text, encoding="utf-8")
            res = subprocess.run([str(VENV_PYTHON), str(WORKER_SCRIPT), "--text-file", str(PENDING_PATH)])
            return res.returncode

        port = get_port()
        res = server_post(port, "/speak", {"text": text}, timeout=1.5)
        if res is None:
            health = ensure_server(port, wait_sec=6.0)
            if health is not None:
                res = server_post(port, "/speak", {"text": text}, timeout=1.5)
        if res is not None:
            print(f"Queued on resident server (gen={res.get('gen')}).")
            return 0

        stop_worker()
        PENDING_PATH.write_text(text, encoding="utf-8")
        proc = subprocess.Popen(
            [str(VENV_PYTHON), str(WORKER_SCRIPT), "--text-file", str(PENDING_PATH)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        )
        print(f"Speaking via fallback worker (pid={proc.pid}).")
        return 0

    if cmd == "status":
        cfg = load_config()
        port = get_port(cfg)
        health = server_get_health(port, timeout=0.6)
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        print(f"server: {json.dumps(health, ensure_ascii=False) if health else 'not running'}")
        return 0

    print(f"Unknown command: {cmd}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
