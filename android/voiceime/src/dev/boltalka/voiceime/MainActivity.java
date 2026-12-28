package dev.boltalka.voiceime;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.drawable.GradientDrawable;
import android.os.Bundle;
import android.provider.Settings;
import android.view.inputmethod.InputMethodManager;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;

public class MainActivity extends Activity {

    private static final int RQ_MIC = 101;
    private TextView tvPermStatus;
    private TextView tvPcStatus;
    private EditText etPcUrl;

    private GradientDrawable rounded(int color, float radiusDp) {
        GradientDrawable d = new GradientDrawable();
        d.setColor(color);
        d.setCornerRadius(radiusDp * getResources().getDisplayMetrics().density);
        return d;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);

        tvPermStatus = findViewById(R.id.tvPermStatus);
        tvPcStatus = findViewById(R.id.tvPcStatus);
        etPcUrl = findViewById(R.id.etPcUrl);
        Button btnSettings = findViewById(R.id.btnOpenSettings);
        Button btnPick = findViewById(R.id.btnPickIme);
        Button btnSaveTestPc = findViewById(R.id.btnSaveTestPc);
        EditText etTest = findViewById(R.id.etTest);

        btnSettings.setBackground(rounded(Color.parseColor("#2563EB"), 12));
        btnPick.setBackground(rounded(Color.parseColor("#1F6F43"), 12));
        btnSaveTestPc.setBackground(rounded(Color.parseColor("#7C3AED"), 12));
        etPcUrl.setBackground(rounded(Color.parseColor("#1A1E2A"), 10));
        etTest.setBackground(rounded(Color.parseColor("#1A1E2A"), 12));

        etPcUrl.setText(PcClient.getPcUrl(this));

        btnSettings.setOnClickListener(v ->
                startActivity(new Intent(Settings.ACTION_INPUT_METHOD_SETTINGS)));

        btnPick.setOnClickListener(v -> {
            InputMethodManager imm = (InputMethodManager) getSystemService(INPUT_METHOD_SERVICE);
            if (imm != null) imm.showInputMethodPicker();
        });

        btnSaveTestPc.setOnClickListener(v -> {
            String url = PcClient.normalizeUrl(etPcUrl.getText().toString());
            PcClient.setPcUrl(this, url);
            etPcUrl.setText(url);
            tvPcStatus.setText("Проверяю связь с " + url + "…");
            tvPcStatus.setTextColor(Color.parseColor("#CBD5E1"));
            new Thread(() -> {
                try {
                    String status = PcClient.checkHealth(url);
                    runOnUiThread(() -> {
                        tvPcStatus.setText("Связь с ПК есть ✓ (" + status + ")");
                        tvPcStatus.setTextColor(Color.parseColor("#86EFAC"));
                    });
                } catch (Throwable t) {
                    runOnUiThread(() -> {
                        tvPcStatus.setText("Нет связи с ПК: " + (t.getMessage() != null ? t.getMessage() : t.getClass().getSimpleName()));
                        tvPcStatus.setTextColor(Color.parseColor("#FCA5A5"));
                    });
                }
            }).start();
        });

        updatePermStatus();
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, RQ_MIC);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        updatePermStatus();
    }

    private void updatePermStatus() {
        boolean granted = checkSelfPermission(Manifest.permission.RECORD_AUDIO)
                == PackageManager.PERMISSION_GRANTED;
        tvPermStatus.setText(granted
                ? "Микрофон: разрешён ✓ (модель RU+EN встроена)"
                : "Микрофон: нет разрешения — нажми «Разрешить»");
        tvPermStatus.setTextColor(Color.parseColor(granted ? "#86EFAC" : "#FCA5A5"));
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        updatePermStatus();
    }
}
