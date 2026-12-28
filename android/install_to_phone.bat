@echo off
chcp 65001 >nul
set "DIR=%~dp0"
set "ADB="

where adb >nul 2>&1 && set "ADB=adb"
if not defined ADB if exist "%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe" (
    set "ADB=%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"
)
if not defined ADB (
    echo [!] Не найден adb.exe. Установи Android Platform Tools или добавь adb в PATH.
    pause
    exit /b 1
)

if not exist "%DIR%boltalka-voice-ime.apk" (
    echo [!] Не найден boltalka-voice-ime.apk рядом со скриптом.
    echo     Скачай его из GitHub Releases и положи в папку android\
    pause
    exit /b 1
)

if not "%~1"=="" (
    echo Подключение к %~1 ...
    "%ADB%" connect %~1
    if errorlevel 1 (
        echo [!] Не удалось подключиться к %~1
        pause
        exit /b 1
    )
)

echo Проверяю подключённые устройства...
"%ADB%" devices

echo.
echo [1/3] Установка boltalka-voice-ime.apk (Болталка RU)...
"%ADB%" install -r "%DIR%boltalka-voice-ime.apk"
if errorlevel 1 (
    echo [!] Ошибка установки APK.
    pause
    exit /b 1
)

echo [2/3] Выдача разрешения на микрофон и включение клавиатуры...
"%ADB%" shell pm grant dev.boltalka.voiceime android.permission.RECORD_AUDIO
timeout /t 1 /nobreak >nul
"%ADB%" shell ime enable dev.boltalka.voiceime/.DictationIme

echo [3/3] Запуск приложения...
"%ADB%" shell monkey -p dev.boltalka.voiceime -c android.intent.category.LAUNCHER 1 >nul 2>&1

echo.
echo Готово! На телефоне:
echo   1. В приложении «Болталка RU» укажи адрес ПК (например, https://192.168.1.50:8443)
echo      и нажми «Сохранить и проверить связь с ПК».
echo   2. Выбери клавиатуру «Болталка RU» в любом поле ввода.
echo.
pause
