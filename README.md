# Болталка — офлайн голосовая связка (ПК + Android)

Полностью локальная, бесплатная и офлайновая система двустороннего голосового общения на русском языке для Windows + Android:

1. **Озвучка ответов Antigravity (Silero TTS v5)** — после каждого ответа ассистента локальный резидентный сервер сам убирает Markdown/код/IP-адреса/логи и мягким бархатным голосом **`velvet`** читает текст в колонки (старт ~2 сек, мгновенный стоп `< 100 мс`).
2. **Wi-Fi микрофон через браузер (`onnx-asr` + GigaAM v3 INT8)** — открываешь страницу на телефоне, диктуешь по-русски, текст с автоматической пунктуацией за ~0.5 сек улетает прямо в буфер обмена ПК (`Ctrl+V`).
3. **Android-клавиатура «Болталка RU» (Telegram TinyASR)** — отдельный APK со встроенными моделями (`en-ru-uk.tzf` + `Silero VAD v5`), строгой блокировкой **`RU` / `EN`** (без случайных прыжков на другие языки), авто-отправкой в буфер обмена ПК (**`ПК`**), отправкой поля в 1 клик (**`📤`**), мгновенным стопом озвучки (**`🔇`**) и ускоренным стиранием по удержанию **`⌫`**.

---

## Быстрый старт на ПК (Windows)

### Требования
- Windows 10/11
- Python **3.10–3.12** (рекомендуется 3.12)
- ~600 МБ свободного места под зависимости и кэш моделей (всё работает на **CPU**, видеокарта не нужна)

### 1. Клонировать и установить всё в 1 клик
```powershell
git clone https://github.com/patchedronin/boltalka.git
cd boltalka
.\setup.bat
```

`setup.bat` сам:
- создаст `.venv`;
- поставит CPU-версию `torch`, `numpy`, `scipy`, `num2words`, `onnx-asr[cpu,hub]`, `cryptography`, `qrcode`;
- скачает русскую модель **Silero TTS v5** в `models/v5_ru.pt` и кэширует **GigaAM v3 INT8 + Silero VAD**;
- покажет твой локальный IP (`https://<IP>:8443`) и точную команду для Брандмауэра Windows.

### 2. Открыть порт 8443 для домашней сети
В **PowerShell от имени администратора** (подставь свою подсеть из вывода `setup.bat`):
```powershell
netsh advfirewall firewall add rule name="Boltalka Mic 8443" dir=in action=allow protocol=TCP localport=8443 remoteip=192.168.1.0/24
```

### 3. Запустить сервер микрофона / приёма текста с телефона
Дважды кликни **`start_mic.bat`** — в консоли появится ссылка `https://<IP>:8443` и QR-код.

---

## Подключение Android-телефона

### Вариант А — готовая клавиатура «Болталка RU» (рекомендуется)
1. Скачай `boltalka-voice-ime-v1.3.apk` из раздела **[Releases](https://github.com/patchedronin/boltalka/releases/latest)** и установи на телефон (`arm64-v8a`, Android 8.0+).
   *(Или по ADB: `android\install_to_phone.bat IP:ПОРТ`.)*
2. Открой приложение **«Болталка RU»**, разреши микрофон.
3. В поле адреса ПК впиши `https://<IP_твоего_ПК>:8443` (который показал `setup.bat` / `start_mic.bat`) и нажми **«Сохранить и проверить связь с ПК»** — должно загореться **`Связь с ПК есть ✓`**.
4. Нажми **«1. Включить клавиатуру»** → **«2. Выбрать «Болталка RU»»**.

Кнопки клавиатуры:
- **`🌐`** — переключиться обратно на обычную клавиатуру
- **`RU` / `EN`** — строгая фиксация языка (запоминается)
- **`ПК`** — фиолетовый режим авто-отправки каждой надиктованной фразы прямо в буфер обмена ПК
- **`🎙 Говорить`** — нажать для старта / нажать для стопа
- **`⌫`** — быстрое стирание с ускорением при удержании (символ → слово → 2 слова)
- **`🔇`** — мгновенно заглушить озвучку Silero на ПК
- **`📤`** — отправить весь текст текущего поля ввода в буфер обмена ПК

### Вариант Б — без установки APK (через браузер)
1. Открой в Chrome на телефоне адрес из консоли `start_mic.bat` (обязательно с `https://`).
2. Один раз подтверди локальный самоподписанный сертификат (**Дополнительно → Перейти на сайт**).
3. Нажми **«Говорить»** — распознанный текст появится на экране и сразу попадёт в буфер обмена ПК.

---

## Управление озвучкой Silero TTS (Antigravity)

Если открыть папку репозитория как проект в **Antigravity**, автоматически подключится хук `.agents/hooks.json` и будет озвучивать ответы в фоне.

```powershell
# Статус, настройки и состояние резидентного сервера
.venv\Scripts\python.exe tts\ctl.py status

# Переключить стиль голоса (velvet — бархатный по умолчанию, deep — глубже, normal — обычный)
.venv\Scripts\python.exe tts\ctl.py style velvet
.venv\Scripts\python.exe tts\ctl.py style deep
.venv\Scripts\python.exe tts\ctl.py style normal

# Прослушать три голоса подряд (baya, kseniya, xenia)
.venv\Scripts\python.exe tts\ctl.py audition

# Сменить голос вручную (aidar, baya, kseniya, xenia, eugene)
.venv\Scripts\python.exe tts\ctl.py voice baya

# Мгновенно прервать речь / выключить / включить автоозвучку
.venv\Scripts\python.exe tts\ctl.py stop
.venv\Scripts\python.exe tts\ctl.py off
.venv\Scripts\python.exe tts\ctl.py on

# Перезапустить резидентный TTS-сервер
.venv\Scripts\python.exe tts\ctl.py stop-server
```

---

## Сборка APK из исходников (опционально)

Нужны JDK 17+, Android SDK (platform + build-tools), а также положить рядом в `android/`:
- `tinyasr-verifier-v1.2.apk` из релизов [ampl0/tinyasr-verifier](https://github.com/ampl0/tinyasr-verifier) (оттуда берутся `libtinyasr_jni.so` и `silero_vad.onnx` v5);
- распакованный `en-ru-uk.tzf` из [TelegramMessenger/TinyASR](https://huggingface.co/TelegramMessenger/TinyASR).

Запуск:
```powershell
.venv\Scripts\python.exe android\voiceime\build.py
```

Скрипт сам найдёт SDK/JDK, соберёт, выровняет, подпишет и проверит `android\boltalka-voice-ime.apk`.

---

## Структура проекта

- `setup.bat` / `setup.py` — установка зависимостей и загрузка моделей
- `start_mic.bat` — запуск локального HTTPS-сервера приёма голоса и текста
- `.agents/hooks.json` — хук `Stop` для автоматической озвучки ответов Antigravity
- `tts/` — резидентный сервер Silero TTS v5, умная очистка технического мусора (`text_prep.py`), эквалайзер и SSML-пресеты (`voice_fx.py`), утилита управления (`ctl.py`)
- `mic/` — HTTPS-сервер (`onnx-asr` GigaAM v3 INT8 + Silero VAD), мобильный веб-интерфейс, генерация TLS-сертификата с SAN и 64-битный хелпер буфера обмена Windows
- `android/voiceime/` — исходники и скрипт сборки Android-клавиатуры «Болталка RU» (без Gradle)

## Благодарности и лицензия

Проект распространяется под лицензией **GPL-3.0** ([LICENSE](LICENSE)) — в готовом APK используются нативная библиотека и языковая модель с лицензией GPL-3.0:

- [snakers4/silero-models](https://github.com/snakers4/silero-models) — русская модель Silero TTS v5
- [istupakov/onnx-asr](https://github.com/istupakov/onnx-asr) и GigaAM v3 — быстрое офлайн-распознавание речи на CPU
- [dkaraush/tinyasr](https://github.com/dkaraush/tinyasr) и [TelegramMessenger/TinyASR](https://huggingface.co/TelegramMessenger/TinyASR) — движок и русско-англо-украинская модель для Android
- [ampl0/tinyasr-verifier](https://github.com/ampl0/tinyasr-verifier) — предсобранный `libtinyasr_jni.so` и `Silero VAD v5`
