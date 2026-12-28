"""Antigravity Stop lifecycle hook: sends reply to resident Silero TTS server.

Pure Python stdlib only — fast startup, never imports torch.
Falls back to detached worker.py if the local HTTP server cannot be reached.
Always outputs strictly {"decision": "stop"} on stdout and exits 0.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
PID_PATH = BASE_DIR / "worker.pid"
STATE_PATH = BASE_DIR / "last_spoken.json"
PENDING_PATH = BASE_DIR / "pending.txt"
LOG_PATH = BASE_DIR / "tts.log"
VENV_PYTHON = BASE_DIR.parent / ".venv" / "Scripts" / "python.exe"
SERVER_SCRIPT = BASE_DIR / "server.py"
WORKER_SCRIPT = BASE_DIR / "worker.py"

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


def log(msg: str) -> None:
    try:
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"[{ts}] [hook] {msg}\n")
    except Exception:
        pass


def find_full_content(transcript_path: Path, step_index: object) -> str | None:
    full_path = transcript_path.with_name("transcript_full.jsonl")
    if not full_path.is_file():
        return None
    try:
        with full_path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                if rec.get("step_index") == step_index:
                    content = rec.get("content")
                    if isinstance(content, str) and content.strip():
                        return content
    except Exception as exc:
        log(f"Failed reading transcript_full.jsonl: {exc}")
    return None


def extract_last_model_reply(transcript_path_str: str) -> tuple[object, str] | None:
    if not transcript_path_str:
        return None
    transcript_path = Path(transcript_path_str)
    if not transcript_path.is_file():
        log(f"Transcript not found: {transcript_path}")
        return None

    lines = transcript_path.read_text(encoding="utf-8", errors="replace").splitlines()
    for line in reversed(lines):
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if entry.get("type") == "USER_INPUT":
            break
        if entry.get("source") == "MODEL" and entry.get("type") == "PLANNER_RESPONSE":
            content = entry.get("content")
            if isinstance(content, str) and content.strip():
                step_index = entry.get("step_index")
                truncated_fields = entry.get("truncated_fields") or []
                if "content" in truncated_fields:
                    full = find_full_content(transcript_path, step_index)
                    if full:
                        content = full
                return step_index, content
    return None


def stop_previous_worker() -> None:
    if not PID_PATH.is_file():
        return
    try:
        raw = PID_PATH.read_text(encoding="utf-8").strip()
        if not raw.isdigit():
            PID_PATH.unlink(missing_ok=True)
            return
        pid = int(raw)
        if pid <= 0 or pid == os.getpid():
            return
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/F"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            timeout=3,
        )
    except Exception as exc:
        log(f"Could not stop previous worker: {exc}")


def post_speak(port: int, text: str, timeout: float = 1.5) -> dict:
    body = json.dumps({"text": text}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/speak",
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def check_health(port: int, timeout: float = 0.5) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def start_server_detached() -> int:
    proc = subprocess.Popen(
        [str(VENV_PYTHON), str(SERVER_SCRIPT)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
    )
    return proc.pid


def send_via_server(port: int, text: str) -> tuple[bool, str]:
    try:
        res = post_speak(port, text, timeout=1.5)
        return True, f"server /speak ok gen={res.get('gen')}"
    except (urllib.error.URLError, TimeoutError, OSError):
        pass

    pid = start_server_detached()
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if check_health(port, timeout=0.3) is not None:
            try:
                res = post_speak(port, text, timeout=1.5)
                return True, f"started server pid={pid} and sent /speak gen={res.get('gen')}"
            except Exception as exc:
                return False, f"server started pid={pid} but /speak failed: {exc}"
        time.sleep(0.1)
    return False, f"server pid={pid} did not answer /health in 4.0s"


def run_hook() -> None:
    raw_in = sys.stdin.buffer.read().decode("utf-8", errors="replace").strip()
    if not raw_in:
        return
    payload = json.loads(raw_in)

    cfg: dict = {}
    if CONFIG_PATH.is_file():
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not cfg.get("enabled", True):
            return

    reason = payload.get("terminationReason", "")
    if reason not in ("NO_TOOL_CALL", ""):
        log(f"Skipping terminationReason={reason!r}")
        return

    conversation_id = payload.get("conversationId", "")
    transcript_path = payload.get("transcriptPath", "")

    found = extract_last_model_reply(transcript_path)
    if not found:
        log("No model reply found in current turn.")
        return

    step_index, content = found

    # Deduplicate by (conversationId, stepIndex).
    if STATE_PATH.is_file():
        try:
            prev = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if prev.get("conversationId") == conversation_id and prev.get("stepIndex") == step_index:
                log(f"Duplicate reply skipped ({conversation_id}:{step_index})")
                return
        except Exception:
            pass

    STATE_PATH.write_text(
        json.dumps({"conversationId": conversation_id, "stepIndex": step_index}, ensure_ascii=False),
        encoding="utf-8",
    )

    port = int(cfg.get("server_port", 18765))
    preview = content.replace("\n", " ").strip()[:80]

    ok, detail = send_via_server(port, content)
    if ok:
        log(f"{detail} for {conversation_id}:{step_index} ({len(content)} chars): {preview!r}")
        return

    log(f"{detail}; falling back to worker.py")
    stop_previous_worker()
    PENDING_PATH.write_text(content, encoding="utf-8")

    proc = subprocess.Popen(
        [str(VENV_PYTHON), str(WORKER_SCRIPT), "--text-file", str(PENDING_PATH)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
    )
    log(f"Spawned fallback worker pid={proc.pid} for {conversation_id}:{step_index} ({len(content)} chars): {preview!r}")


def main() -> int:
    try:
        run_hook()
    except Exception as exc:
        log(f"Hook error: {exc!r}")
    finally:
        sys.stdout.write('{"decision": "stop"}\n')
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
