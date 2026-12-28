package dev.boltalka.voiceime;

import android.Manifest;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.inputmethodservice.InputMethodService;
import android.media.AudioFormat;
import android.media.AudioRecord;
import android.media.MediaRecorder;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.KeyEvent;
import android.view.MotionEvent;
import android.view.View;
import android.view.inputmethod.ExtractedText;
import android.view.inputmethod.ExtractedTextRequest;
import android.view.inputmethod.InputConnection;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import dev.tinyasr.app.TinyAsr;

/**
 * Offline TinyASR voice keyboard strictly locked to RU (or EN when toggled),
 * with optional direct send-to-PC-clipboard over LAN HTTPS (separate network thread).
 */
public class DictationIme extends InputMethodService {

    private static final String TAG = "BoltalkaIME";
    private static final String KEY_LANG = "active_lang";
    private static final String KEY_PC_MODE = "pc_auto_send";
    private static final int RATE = 16000;
    private static final int CHUNK = 1600; // 100 ms
    private static final String MODEL_ASSET = "en-ru-uk.tzf";
    private static final String VAD_ASSET = "silero_vad.onnx";

    private Button btnSwitch;
    private Button btnLang;
    private Button btnPcMode;
    private Button btnBackspace;
    private Button btnMic;
    private Button btnComma;
    private Button btnDot;
    private Button btnSpace;
    private Button btnStopTts;
    private Button btnSendPc;
    private Button btnEnter;
    private TextView tvStatus;

    private final Handler ui = new Handler(Looper.getMainLooper());
    private ExecutorService engineExec;
    private ExecutorService netExec;

    // Accessed ONLY on engineExec thread.
    private long modelsHandle = 0;
    private long activeSession = 0;
    private final StringBuilder sessionText = new StringBuilder();
    private String loadedLangsSummary = "";

    private volatile boolean engineReady = false;
    private volatile boolean speaking = false;
    private volatile boolean finishing = false;
    private volatile String activeLang = "ru";
    private volatile boolean pcMode = false;
    private Thread recordThread;

    private String flashStatusText = null;
    private int flashStatusColor = Color.parseColor("#B8C2D6");
    private final Runnable clearFlashRunnable = () -> {
        flashStatusText = null;
        updateUiState();
    };

    private int backspaceTicks = 0;

    private final Runnable backspaceRepeater = new Runnable() {
        @Override
        public void run() {
            backspaceTicks++;
            long delayMs;
            if (backspaceTicks <= 6) {
                performBackspace();
                delayMs = 45;
            } else if (backspaceTicks <= 14) {
                performWordBackspace(1);
                delayMs = 65;
            } else {
                performWordBackspace(2);
                delayMs = 55;
            }
            ui.postDelayed(this, delayMs);
        }
    };

    private static GradientDrawable rounded(int color, float radiusDp, Context ctx) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(radiusDp * ctx.getResources().getDisplayMetrics().density);
        return d;
    }

    @Override
    public void onCreate() {
        super.onCreate();
        SharedPreferences sp = getSharedPreferences(PcClient.PREFS, MODE_PRIVATE);
        String saved = sp.getString(KEY_LANG, "ru");
        activeLang = ("en".equals(saved)) ? "en" : "ru";
        pcMode = sp.getBoolean(KEY_PC_MODE, false);

        engineExec = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "tinyasr-engine");
            t.setPriority(Thread.MAX_PRIORITY - 1);
            return t;
        });
        netExec = Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "boltalka-pc-net");
            t.setDaemon(true);
            return t;
        });
    }

    @Override
    public View onCreateInputView() {
        View v = getLayoutInflater().inflate(R.layout.ime_keyboard, null);
        btnSwitch = v.findViewById(R.id.btnSwitch);
        btnLang = v.findViewById(R.id.btnLang);
        btnPcMode = v.findViewById(R.id.btnPcMode);
        btnBackspace = v.findViewById(R.id.btnBackspace);
        btnMic = v.findViewById(R.id.btnMic);
        btnComma = v.findViewById(R.id.btnComma);
        btnDot = v.findViewById(R.id.btnDot);
        btnSpace = v.findViewById(R.id.btnSpace);
        btnStopTts = v.findViewById(R.id.btnStopTts);
        btnSendPc = v.findViewById(R.id.btnSendPc);
        btnEnter = v.findViewById(R.id.btnEnter);
        tvStatus = v.findViewById(R.id.tvStatus);

        int keyBg = Color.parseColor("#232938");
        btnSwitch.setBackground(rounded(keyBg, 10, this));
        btnBackspace.setBackground(rounded(keyBg, 10, this));
        btnComma.setBackground(rounded(keyBg, 10, this));
        btnDot.setBackground(rounded(keyBg, 10, this));
        btnSpace.setBackground(rounded(keyBg, 10, this));
        btnStopTts.setBackground(rounded(Color.parseColor("#92400E"), 10, this));
        btnSendPc.setBackground(rounded(Color.parseColor("#5B21B6"), 10, this));
        btnEnter.setBackground(rounded(Color.parseColor("#2B3548"), 10, this));

        btnSwitch.setOnClickListener(view -> switchKeyboard());
        btnLang.setOnClickListener(view -> toggleLang());
        btnPcMode.setOnClickListener(view -> togglePcMode());
        btnMic.setOnClickListener(view -> toggleMic());
        btnComma.setOnClickListener(view -> commitLiteral(", "));
        btnDot.setOnClickListener(view -> commitLiteral(". "));
        btnSpace.setOnClickListener(view -> commitLiteral(" "));
        btnStopTts.setOnClickListener(view -> stopPcTts());
        btnSendPc.setOnClickListener(view -> sendCurrentFieldToPc());
        btnEnter.setOnClickListener(view -> sendEnter());

        btnBackspace.setOnTouchListener((view, ev) -> {
            switch (ev.getActionMasked()) {
                case MotionEvent.ACTION_DOWN:
                    backspaceTicks = 0;
                    performBackspace();
                    ui.removeCallbacks(backspaceRepeater);
                    ui.postDelayed(backspaceRepeater, 250);
                    return true;
                case MotionEvent.ACTION_UP:
                case MotionEvent.ACTION_CANCEL:
                    ui.removeCallbacks(backspaceRepeater);
                    return true;
            }
            return false;
        });

        updateUiState();
        initEngineAsync();
        return v;
    }

    private void flashStatus(String text, String colorHex, long durationMs) {
        ui.post(() -> {
            flashStatusText = text;
            flashStatusColor = Color.parseColor(colorHex);
            ui.removeCallbacks(clearFlashRunnable);
            if (tvStatus != null) {
                tvStatus.setText(flashStatusText);
                tvStatus.setTextColor(flashStatusColor);
            }
            if (durationMs > 0) {
                ui.postDelayed(clearFlashRunnable, durationMs);
            }
        });
    }

    private void updateUiState() {
        if (btnLang == null || btnPcMode == null || btnMic == null || tvStatus == null) return;
        String upper = activeLang.toUpperCase();
        btnLang.setText(upper);
        int langColor = "ru".equals(activeLang)
                ? Color.parseColor("#1F6F43")
                : Color.parseColor("#2563EB");
        btnLang.setBackground(rounded(langColor, 10, this));

        int pcColor = pcMode
                ? Color.parseColor("#7C3AED")
                : Color.parseColor("#232938");
        btnPcMode.setBackground(rounded(pcColor, 10, this));
        btnPcMode.setTextColor(pcMode ? Color.WHITE : Color.parseColor("#94A3B8"));

        String statusDefault;
        if (!engineReady) {
            btnMic.setEnabled(false);
            btnMic.setText("Загрузка модели…");
            btnMic.setBackground(rounded(Color.parseColor("#334155"), 14, this));
            statusDefault = "Загрузка…";
        } else if (speaking) {
            btnMic.setEnabled(true);
            btnMic.setText("⏹ Стоп (" + upper + (pcMode ? " → ПК)" : ")"));
            btnMic.setBackground(rounded(Color.parseColor("#DC2626"), 14, this));
            statusDefault = "Слушаю… · " + upper + (pcMode ? " → ПК" : "");
        } else if (finishing) {
            btnMic.setEnabled(false);
            btnMic.setText("Завершаю…");
            btnMic.setBackground(rounded(Color.parseColor("#475569"), 14, this));
            statusDefault = "Обработка…";
        } else {
            btnMic.setEnabled(true);
            btnMic.setText("🎙 Говорить (" + upper + (pcMode ? " → ПК)" : ")"));
            btnMic.setBackground(rounded(Color.parseColor("#2563EB"), 14, this));
            statusDefault = "Готов · " + upper + (pcMode ? " → ПК" : "");
        }

        if (flashStatusText != null) {
            tvStatus.setText(flashStatusText);
            tvStatus.setTextColor(flashStatusColor);
        } else {
            tvStatus.setText(statusDefault);
            tvStatus.setTextColor(Color.parseColor("#B8C2D6"));
        }
    }

    private void initEngineAsync() {
        if (engineReady) {
            updateUiState();
            return;
        }
        engineExec.execute(() -> {
            if (modelsHandle != 0) {
                engineReady = true;
                ui.post(this::updateUiState);
                return;
            }
            try {
                File modelFile = new File(getFilesDir(), MODEL_ASSET);
                File vadFile = new File(getFilesDir(), VAD_ASSET);
                copyAssetIfNeeded(MODEL_ASSET, modelFile);
                copyAssetIfNeeded(VAD_ASSET, vadFile);

                try {
                    int cores = TinyAsr.nativePinFast();
                    Log.i(TAG, "nativePinFast cores=" + cores);
                } catch (Throwable t) {
                    Log.w(TAG, "nativePinFast skipped: " + t.getMessage());
                }

                long h = TinyAsr.nativeLoadPaths(modelFile.getAbsolutePath(), vadFile.getAbsolutePath(), 0);
                if (h == 0) {
                    Log.e(TAG, "nativeLoadPaths returned 0");
                    ui.post(() -> {
                        if (tvStatus != null) tvStatus.setText("Ошибка загрузки");
                        if (btnMic != null) btnMic.setText("Не удалось загрузить модель");
                    });
                    return;
                }
                modelsHandle = h;
                int n = TinyAsr.nativeLangCount(h);
                StringBuilder sb = new StringBuilder();
                for (int i = 0; i < n; i++) {
                    if (sb.length() > 0) sb.append(',');
                    sb.append(TinyAsr.nativeLang(h, i));
                }
                loadedLangsSummary = sb.toString();
                engineReady = true;
                Log.i(TAG, "loaded langs=" + loadedLangsSummary + " active=" + activeLang + " chunkMs=" + TinyAsr.nativeChunkMs(h));
                ui.post(this::updateUiState);
            } catch (Throwable t) {
                Log.e(TAG, "initEngine failed", t);
                ui.post(() -> {
                    if (tvStatus != null) tvStatus.setText("Ошибка движка");
                    if (btnMic != null) btnMic.setText("Ошибка: " + t.getClass().getSimpleName());
                });
            }
        });
    }

    private void copyAssetIfNeeded(String assetName, File dst) throws Exception {
        long expectedLen = -1;
        try {
            try (android.content.res.AssetFileDescriptor afd = getAssets().openFd(assetName)) {
                expectedLen = afd.getLength();
            }
        } catch (Throwable ignored) {
        }
        if (dst.isFile() && dst.length() > 0 && (expectedLen <= 0 || dst.length() == expectedLen)) {
            return;
        }
        File tmp = new File(dst.getParentFile(), assetName + ".tmp");
        try (InputStream in = getAssets().open(assetName);
             FileOutputStream out = new FileOutputStream(tmp)) {
            byte[] buf = new byte[65536];
            int r;
            while ((r = in.read(buf)) > 0) {
                out.write(buf, 0, r);
            }
            out.flush();
        }
        if (!tmp.renameTo(dst)) {
            throw new IllegalStateException("Failed to rename " + tmp + " -> " + dst);
        }
        Log.i(TAG, "Extracted asset " + assetName + " (" + dst.length() + " bytes)");
    }

    private void toggleLang() {
        if (speaking || finishing) {
            stopSpeaking();
        }
        activeLang = "ru".equals(activeLang) ? "en" : "ru";
        getSharedPreferences(PcClient.PREFS, MODE_PRIVATE).edit().putString(KEY_LANG, activeLang).apply();
        Log.i(TAG, "Switched activeLang=" + activeLang);
        updateUiState();
    }

    private void togglePcMode() {
        pcMode = !pcMode;
        getSharedPreferences(PcClient.PREFS, MODE_PRIVATE).edit().putBoolean(KEY_PC_MODE, pcMode).apply();
        Log.i(TAG, "Switched pcMode=" + pcMode);
        flashStatus(pcMode ? "Авто-отправка на ПК: ВКЛ" : "Авто-отправка на ПК: ВЫКЛ",
                pcMode ? "#C4B5FD" : "#CBD5E1", 1500);
        updateUiState();
    }

    private void sendCurrentFieldToPc() {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) {
            flashStatus("Нет поля ввода", "#FCA5A5", 2000);
            return;
        }
        ic.finishComposingText();
        String text = "";
        try {
            ExtractedText et = ic.getExtractedText(new ExtractedTextRequest(), 0);
            if (et != null && et.text != null) {
                text = et.text.toString();
            }
        } catch (Throwable ignored) {
        }
        if (text.isEmpty()) {
            CharSequence before = ic.getTextBeforeCursor(4000, 0);
            CharSequence after = ic.getTextAfterCursor(4000, 0);
            StringBuilder sb = new StringBuilder();
            if (before != null) sb.append(before);
            if (after != null) sb.append(after);
            text = sb.toString();
        }
        text = text.trim();
        if (text.isEmpty()) {
            flashStatus("Поле пустое", "#FDE68A", 1800);
            return;
        }
        sendTextToPc(text);
    }

    private void stopPcTts() {
        final String url = PcClient.getPcUrl(this);
        netExec.execute(() -> {
            try {
                boolean ok = PcClient.stopTts(url);
                if (ok) {
                    Log.i(TAG, "Stopped PC TTS (" + url + ")");
                    flashStatus("🔇 Озвучка стоп", "#FDE68A", 1800);
                } else {
                    Log.w(TAG, "PC /tts-stop returned non-200");
                    flashStatus("Ошибка ПК", "#FCA5A5", 2000);
                }
            } catch (Throwable t) {
                Log.w(TAG, "Stop PC TTS failed: " + t.getMessage());
                flashStatus("Нет связи с ПК", "#FCA5A5", 2000);
            }
        });
    }

    private void sendTextToPc(final String text) {
        if (text == null || text.trim().isEmpty()) return;
        final String payload = text.trim();
        final String url = PcClient.getPcUrl(this);
        flashStatus("Отправка на ПК…", "#CBD5E1", 0);
        netExec.execute(() -> {
            try {
                boolean ok = PcClient.sendToClipboard(url, payload);
                if (ok) {
                    Log.i(TAG, "Sent to PC (" + url + ", " + payload.length() + " chars)");
                    flashStatus("✓ В буфере ПК", "#86EFAC", 2500);
                } else {
                    Log.w(TAG, "PC /copy returned non-200");
                    flashStatus("Ошибка ПК", "#FCA5A5", 2500);
                }
            } catch (Throwable t) {
                Log.w(TAG, "Send to PC failed: " + t.getMessage());
                flashStatus("Нет связи с ПК", "#FCA5A5", 2500);
            }
        });
    }

    private void toggleMic() {
        if (!engineReady || finishing) return;
        if (speaking) {
            stopSpeaking();
        } else {
            startSpeaking();
        }
    }

    private void startSpeaking() {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            flashStatus("Нет доступа к микрофону", "#FCA5A5", 2500);
            return;
        }
        final String lang = activeLang;
        speaking = true;
        finishing = false;
        updateUiState();

        // Start session strictly locked to single language on engineExec.
        engineExec.execute(() -> {
            sessionText.setLength(0);
            if (modelsHandle == 0) return;
            if (activeSession != 0) {
                try { TinyAsr.nativeSessionFree(activeSession); } catch (Throwable ignored) {}
                activeSession = 0;
            }
            long s = TinyAsr.nativeSessionNew(modelsHandle, lang, lang, 0);
            activeSession = s;
            Log.i(TAG, "session started handle=" + s + " locked_lang=" + lang);
            if (s == 0) {
                speaking = false;
                ui.post(this::updateUiState);
            }
        });

        recordThread = new Thread(() -> {
            int minBuf = AudioRecord.getMinBufferSize(
                    RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT);
            AudioRecord rec = null;
            try {
                rec = new AudioRecord(
                        MediaRecorder.AudioSource.MIC,
                        RATE,
                        AudioFormat.CHANNEL_IN_MONO,
                        AudioFormat.ENCODING_PCM_16BIT,
                        Math.max(minBuf, 8192));
                if (rec.getState() != AudioRecord.STATE_INITIALIZED) {
                    Log.e(TAG, "AudioRecord not initialized");
                    speaking = false;
                    ui.post(this::updateUiState);
                    return;
                }
                rec.startRecording();
                short[] buf = new short[CHUNK];
                while (speaking) {
                    int n = rec.read(buf, 0, CHUNK);
                    if (n <= 0) continue;
                    final float[] pcm = new float[n];
                    for (int i = 0; i < n; i++) {
                        pcm[i] = buf[i] / 32768.0f;
                    }
                    final int count = n;
                    engineExec.execute(() -> {
                        if (activeSession == 0) return;
                        try {
                            String json = TinyAsr.nativeSessionPush(activeSession, pcm, count);
                            if (json != null && !json.isEmpty()) {
                                applyEvents(json);
                            }
                        } catch (Throwable t) {
                            Log.e(TAG, "nativeSessionPush error", t);
                        }
                    });
                }
            } catch (Throwable t) {
                Log.e(TAG, "recordThread error", t);
            } finally {
                if (rec != null) {
                    try { rec.stop(); } catch (Throwable ignored) {}
                    try { rec.release(); } catch (Throwable ignored) {}
                }
                // Queue finish + free AFTER all pushed chunks have drained on engineExec.
                engineExec.execute(() -> {
                    long s = activeSession;
                    activeSession = 0;
                    if (s != 0) {
                        try {
                            String sl = TinyAsr.nativeSessionLang(s);
                            String fin = TinyAsr.nativeSessionFinish(s);
                            Log.i(TAG, "session finish lang=" + sl + " tail=" + (fin != null ? fin.length() : 0));
                            if (fin != null && !fin.isEmpty()) {
                                applyEvents(fin);
                            }
                        } catch (Throwable t) {
                            Log.e(TAG, "nativeSessionFinish error", t);
                        } finally {
                            try { TinyAsr.nativeSessionFree(s); } catch (Throwable ignored) {}
                        }
                    }
                    final String autoSend = (pcMode && sessionText.length() > 0)
                            ? sessionText.toString().trim()
                            : "";
                    sessionText.setLength(0);
                    ui.post(() -> {
                        InputConnection ic = getCurrentInputConnection();
                        if (ic != null) ic.finishComposingText();
                        finishing = false;
                        updateUiState();
                        if (!autoSend.isEmpty()) {
                            sendTextToPc(autoSend);
                        }
                    });
                });
            }
        }, "tinyasr-record");
        recordThread.start();
    }

    private void stopSpeaking() {
        if (!speaking) return;
        speaking = false;
        finishing = true;
        updateUiState();
    }

    private boolean needsLeadingSpace(InputConnection ic) {
        try {
            CharSequence before = ic.getTextBeforeCursor(1, 0);
            if (before == null || before.length() == 0) return false;
            char c = before.charAt(0);
            return !Character.isWhitespace(c)
                    && c != '(' && c != '[' && c != '{'
                    && c != '«' && c != '"' && c != '\'' && c != '\n';
        } catch (Throwable ignored) {
            return false;
        }
    }

    private void applyEvents(String json) {
        try {
            StringBuilder committed = new StringBuilder();
            StringBuilder partial = new StringBuilder();
            JSONArray arr = new JSONArray(json);
            for (int i = 0; i < arr.length(); i++) {
                JSONObject o = arr.optJSONObject(i);
                if (o == null) continue;
                String type = o.optString("type");
                if ("commit".equals(type)) {
                    JSONArray words = o.optJSONArray("words");
                    if (words != null) {
                        for (int k = 0; k < words.length(); k++) {
                            JSONObject w = words.optJSONObject(k);
                            if (w == null) continue;
                            String t = w.optString("text");
                            if (t == null || t.isEmpty()) continue;
                            if (committed.length() > 0 && !isPunctuationOnly(t)) {
                                committed.append(' ');
                            }
                            committed.append(t);
                        }
                    }
                } else if ("partial".equals(type)) {
                    partial.setLength(0);
                    JSONArray open = o.optJSONArray("open");
                    if (open != null) {
                        for (int k = 0; k < open.length(); k++) {
                            JSONObject w = open.optJSONObject(k);
                            if (w == null) continue;
                            String t = w.optString("text");
                            if (t == null || t.isEmpty()) continue;
                            if (partial.length() > 0 && !isPunctuationOnly(t)) {
                                partial.append(' ');
                            }
                            partial.append(t);
                        }
                    }
                }
            }

            final String commitStr = committed.toString();
            final String partialStr = partial.toString();
            if (commitStr.isEmpty() && partialStr.isEmpty()) return;

            if (!commitStr.isEmpty()) {
                if (sessionText.length() > 0 && !isPunctuationOnly(commitStr)) {
                    sessionText.append(' ');
                }
                sessionText.append(commitStr);
            }

            ui.post(() -> {
                InputConnection ic = getCurrentInputConnection();
                if (ic == null) return;
                if (!commitStr.isEmpty()) {
                    ic.setComposingText("", 1);
                    String out = commitStr;
                    if (!isPunctuationOnly(out) && needsLeadingSpace(ic)) {
                        out = " " + out;
                    }
                    ic.commitText(out, 1);
                } else {
                    String out = partialStr;
                    if (!isPunctuationOnly(out) && needsLeadingSpace(ic)) {
                        out = " " + out;
                    }
                    ic.setComposingText(out, 1);
                }
            });
        } catch (Throwable t) {
            Log.w(TAG, "applyEvents parse error: " + t.getMessage());
        }
    }

    private static boolean isPunctuationOnly(String s) {
        if (s.isEmpty()) return false;
        for (int i = 0; i < s.length(); i++) {
            if (Character.isLetterOrDigit(s.charAt(i))) return false;
        }
        return true;
    }

    private void switchKeyboard() {
        stopSpeaking();
        try {
            if (switchToPreviousInputMethod()) {
                return;
            }
        } catch (Throwable ignored) {
        }
        InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
        if (imm != null) imm.showInputMethodPicker();
    }

    private void commitLiteral(String text) {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) return;
        ic.finishComposingText();
        ic.commitText(text, 1);
    }

    private void performBackspace() {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) return;
        CharSequence sel = ic.getSelectedText(0);
        if (sel != null && sel.length() > 0) {
            ic.commitText("", 1);
        } else {
            ic.deleteSurroundingText(1, 0);
        }
    }

    private void performWordBackspace(int maxWords) {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) return;
        CharSequence sel = ic.getSelectedText(0);
        if (sel != null && sel.length() > 0) {
            ic.commitText("", 1);
            return;
        }
        CharSequence before = ic.getTextBeforeCursor(128, 0);
        if (before == null || before.length() == 0) {
            ic.deleteSurroundingText(1, 0);
            return;
        }
        int idx = before.length();
        for (int w = 0; w < maxWords && idx > 0; w++) {
            while (idx > 0 && Character.isWhitespace(before.charAt(idx - 1))) {
                idx--;
            }
            if (idx == 0) break;
            boolean isWordChar = Character.isLetterOrDigit(before.charAt(idx - 1));
            if (isWordChar) {
                while (idx > 0 && Character.isLetterOrDigit(before.charAt(idx - 1))) {
                    idx--;
                }
            } else {
                while (idx > 0 && !Character.isWhitespace(before.charAt(idx - 1))
                        && !Character.isLetterOrDigit(before.charAt(idx - 1))) {
                    idx--;
                }
            }
        }
        int deleteLen = before.length() - idx;
        if (deleteLen <= 0) deleteLen = 1;
        ic.deleteSurroundingText(deleteLen, 0);
    }

    private void sendEnter() {
        InputConnection ic = getCurrentInputConnection();
        if (ic == null) return;
        ic.finishComposingText();
        if (!sendDefaultEditorAction(true)) {
            sendDownUpKeyEvents(KeyEvent.KEYCODE_ENTER);
        }
    }

    @Override
    public void onFinishInput() {
        super.onFinishInput();
        ui.removeCallbacks(backspaceRepeater);
        if (speaking) stopSpeaking();
    }

    @Override
    public void onDestroy() {
        ui.removeCallbacks(backspaceRepeater);
        ui.removeCallbacks(clearFlashRunnable);
        speaking = false;
        if (engineExec != null) {
            engineExec.execute(() -> {
                if (activeSession != 0) {
                    try { TinyAsr.nativeSessionFree(activeSession); } catch (Throwable ignored) {}
                    activeSession = 0;
                }
                if (modelsHandle != 0) {
                    try { TinyAsr.nativeFree(modelsHandle); } catch (Throwable ignored) {}
                    modelsHandle = 0;
                }
            });
            engineExec.shutdown();
        }
        if (netExec != null) {
            netExec.shutdownNow();
        }
        super.onDestroy();
    }
}
