"""Build, align, sign, and verify dev.boltalka.voiceime APK without Gradle."""

from __future__ import annotations

import os
import shutil
import subprocess
import zipfile
from pathlib import Path

PROJ = Path(__file__).resolve().parent
ROOT = PROJ.parent
BUILD = PROJ / "build"

VERIFIER_APK = ROOT / "tinyasr-verifier-v1.2.apk"
MODEL_SRC = ROOT / "en-ru-uk.tzf"

JNILIB_DST = PROJ / "jniLibs" / "arm64-v8a" / "libtinyasr_jni.so"
ASSETS_DIR = PROJ / "assets"
KEYSTORE = ROOT / "boltalka-debug.jks"
OUT_APK = ROOT / "boltalka-voice-ime.apk"


def find_sdk() -> Path:
    for env in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        val = os.environ.get(env)
        if val and Path(val).is_dir():
            return Path(val)
    default_win = Path.home() / "AppData" / "Local" / "Android" / "Sdk"
    if default_win.is_dir():
        return default_win
    raise FileNotFoundError(
        "Android SDK не найден. Укажи ANDROID_HOME или установи Android SDK в %LOCALAPPDATA%\\Android\\Sdk."
    )


def find_newest_dir(parent: Path, prefix: str = "") -> Path:
    candidates = [
        p for p in parent.iterdir()
        if p.is_dir() and (not prefix or p.name.startswith(prefix))
    ]
    if not candidates:
        raise FileNotFoundError(f"Не найдены компоненты в {parent}")
    return sorted(candidates, key=lambda p: p.name)[-1]


def find_jdk_tool(name: str) -> Path:
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        cand = Path(java_home) / "bin" / name
        if cand.is_file():
            return cand
    found = shutil.which(name)
    if found:
        return Path(found)
    # Fallback: common Adoptium installation path on Windows
    adoptium = Path(r"C:\Program Files\Eclipse Adoptium")
    if adoptium.is_dir():
        for jdk in sorted(adoptium.iterdir(), reverse=True):
            cand = jdk / "bin" / name
            if cand.is_file():
                return cand
    raise FileNotFoundError(f"Не найдена утилита JDK: {name}. Установи JDK 17+ или задай JAVA_HOME.")


def run(cmd: list[str]) -> None:
    print(">>", " ".join(cmd), flush=True)
    res = subprocess.run(cmd, cwd=str(PROJ), capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.stdout:
        print(res.stdout.strip())
    if res.stderr:
        print(res.stderr.strip())
    if res.returncode != 0:
        raise RuntimeError(f"Command failed (exit {res.returncode}): {cmd[0]}")


def main() -> None:
    if not VERIFIER_APK.is_file():
        raise FileNotFoundError(
            f"Не найден {VERIFIER_APK.name}. Скачай из релизов ampl0/tinyasr-verifier (v1.2) "
            f"и положи в {ROOT}"
        )
    if not MODEL_SRC.is_file():
        raise FileNotFoundError(
            f"Не найден {MODEL_SRC.name}. Скачай и распакуй models/en-ru-uk.tzf.gz "
            f"из TelegramMessenger/TinyASR (Hugging Face) в {ROOT}"
        )

    sdk = find_sdk()
    platform_dir = find_newest_dir(sdk / "platforms", "android-")
    build_tools = find_newest_dir(sdk / "build-tools")
    android_jar = platform_dir / "android.jar"
    aapt2 = build_tools / "aapt2.exe"
    d8 = build_tools / "d8.bat"
    zipalign = build_tools / "zipalign.exe"
    apksigner = build_tools / "apksigner.bat"
    javac = find_jdk_tool("javac.exe" if os.name == "nt" else "javac")
    keytool = find_jdk_tool("keytool.exe" if os.name == "nt" else "keytool")

    # 0. Prepare native lib & assets
    JNILIB_DST.parent.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(VERIFIER_APK, "r") as zf:
        so_data = zf.read("lib/arm64-v8a/libtinyasr_jni.so")
        JNILIB_DST.write_bytes(so_data)
        vad_data = zf.read("assets/silero_vad.onnx")
        (ASSETS_DIR / "silero_vad.onnx").write_bytes(vad_data)
    print(f"Extracted libtinyasr_jni.so ({len(so_data):,} bytes)")
    print(f"Extracted Silero VAD v5 silero_vad.onnx ({len(vad_data):,} bytes)")

    dst_model = ASSETS_DIR / MODEL_SRC.name
    if not dst_model.is_file() or dst_model.stat().st_size != MODEL_SRC.stat().st_size:
        shutil.copy2(MODEL_SRC, dst_model)
    print(f"Asset ready: {dst_model.name} ({dst_model.stat().st_size:,} bytes)")

    if BUILD.exists():
        shutil.rmtree(BUILD)
    for sub in ("gen", "classes", "dex"):
        (BUILD / sub).mkdir(parents=True, exist_ok=True)

    # 1. aapt2 compile
    run([str(aapt2), "compile", "--dir", "res", "-o", str(BUILD / "res.zip")])

    # 2. aapt2 link
    run([
        str(aapt2), "link",
        "-I", str(android_jar),
        "--manifest", "AndroidManifest.xml",
        "-A", "assets",
        "-0", "tzf",
        "-0", "onnx",
        "--java", str(BUILD / "gen"),
        "-o", str(BUILD / "res.apk"),
        str(BUILD / "res.zip"),
    ])

    # 3. javac
    java_files = sorted(str(p) for p in (PROJ / "src").rglob("*.java"))
    java_files += sorted(str(p) for p in (BUILD / "gen").rglob("*.java"))
    run([
        str(javac), "--release", "11", "-encoding", "UTF-8",
        "-cp", str(android_jar),
        "-d", str(BUILD / "classes"),
        *java_files,
    ])

    # 4. d8
    class_files = sorted(str(p) for p in (BUILD / "classes").rglob("*.class"))
    run([
        str(d8), "--min-api", "26",
        "--lib", str(android_jar),
        "--output", str(BUILD / "dex"),
        *class_files,
    ])

    # 5. Assemble unsigned APK (classes.dex deflated, libtinyasr_jni.so STORED)
    unsigned_apk = BUILD / "unsigned.apk"
    with zipfile.ZipFile(BUILD / "res.apk", "r") as zin, zipfile.ZipFile(unsigned_apk, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            zi = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            if item.filename.endswith((".tzf", ".onnx")):
                zi.compress_type = zipfile.ZIP_STORED
            else:
                zi.compress_type = item.compress_type
            zout.writestr(zi, data)

        dex_path = BUILD / "dex" / "classes.dex"
        zi_dex = zipfile.ZipInfo("classes.dex")
        zi_dex.compress_type = zipfile.ZIP_DEFLATED
        zout.writestr(zi_dex, dex_path.read_bytes())

        zi_so = zipfile.ZipInfo("lib/arm64-v8a/libtinyasr_jni.so")
        zi_so.compress_type = zipfile.ZIP_STORED
        zout.writestr(zi_so, JNILIB_DST.read_bytes())

    # 6. zipalign
    aligned_apk = BUILD / "aligned.apk"
    run([str(zipalign), "-p", "-f", "4", str(unsigned_apk), str(aligned_apk)])

    # 7. Debug keystore
    if not KEYSTORE.is_file():
        run([
            str(keytool), "-genkeypair", "-v",
            "-keystore", str(KEYSTORE),
            "-alias", "boltalka",
            "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
            "-storepass", "boltalka", "-keypass", "boltalka",
            "-dname", "CN=Boltalka, O=Local, C=RU",
        ])

    # 8. Sign
    run([
        str(apksigner), "sign",
        "--ks", str(KEYSTORE),
        "--ks-pass", "pass:boltalka",
        "--key-pass", "pass:boltalka",
        "--ks-key-alias", "boltalka",
        "--out", str(OUT_APK),
        str(aligned_apk),
    ])

    # 9. Verify
    run([str(apksigner), "verify", "--verbose", str(OUT_APK)])
    print(f"SUCCESS: {OUT_APK} ({OUT_APK.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
