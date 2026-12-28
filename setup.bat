@echo off
chcp 65001 >nul
cd /d "%~dp0"

set "PY="
where py >nul 2>&1 && (
    py -3.12 -V >nul 2>&1 && set "PY=py -3.12"
)
if not defined PY (
    where python >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [!] Python не найден. Установи Python 3.12 с python.org и запусти setup.bat снова.
    pause
    exit /b 1
)

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [*] Создаю виртуальное окружение .venv ...
    %PY% -m venv "%~dp0.venv"
    if errorlevel 1 (
        echo [!] Не удалось создать .venv
        pause
        exit /b 1
    )
)

set "VPY=%~dp0.venv\Scripts\python.exe"

where uv >nul 2>&1
if %errorlevel%==0 (
    echo [*] Устанавливаю зависимости через uv ...
    uv pip install --python "%VPY%" --index-url https://download.pytorch.org/whl/cpu torch
    uv pip install --python "%VPY%" numpy scipy num2words "onnx-asr[cpu,hub]" cryptography qrcode
) else (
    echo [*] Устанавливаю зависимости через pip ...
    "%VPY%" -m pip install torch --index-url https://download.pytorch.org/whl/cpu
    "%VPY%" -m pip install numpy scipy num2words "onnx-asr[cpu,hub]" cryptography qrcode
)
if errorlevel 1 (
    echo [!] Ошибка установки зависимостей.
    pause
    exit /b 1
)

"%VPY%" -X utf8 "%~dp0setup.py"
pause
