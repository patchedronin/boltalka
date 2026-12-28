package dev.boltalka.voiceime;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.security.cert.X509Certificate;

import javax.net.ssl.HostnameVerifier;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.SSLSocketFactory;
import javax.net.ssl.TrustManager;
import javax.net.ssl.X509TrustManager;

/**
 * Minimal HTTP/HTTPS client to send text to the local Boltalka PC server
 * (POST /copy, GET /health). Uses a per-connection trust manager for the
 * PC server's local self-signed certificate (never alters global SSL defaults).
 */
public final class PcClient {

    public static final String PREFS = "boltalka_ime_prefs";
    public static final String KEY_PC_URL = "pc_url";
    public static final String DEFAULT_PC_URL = "https://192.168.1.100:8443";

    private static volatile SSLSocketFactory localSslFactory;
    private static final HostnameVerifier LOCAL_HOSTNAME_VERIFIER = (hostname, session) -> true;

    private PcClient() {
    }

    public static String normalizeUrl(String raw) {
        String s = raw == null ? "" : raw.trim();
        if (s.isEmpty()) return DEFAULT_PC_URL;
        if (!s.startsWith("http://") && !s.startsWith("https://")) {
            s = "https://" + s;
        }
        while (s.endsWith("/")) {
            s = s.substring(0, s.length() - 1);
        }
        return s;
    }

    public static String getPcUrl(Context ctx) {
        SharedPreferences sp = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
        return normalizeUrl(sp.getString(KEY_PC_URL, DEFAULT_PC_URL));
    }

    public static void setPcUrl(Context ctx, String url) {
        String normalized = normalizeUrl(url);
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
                .edit()
                .putString(KEY_PC_URL, normalized)
                .apply();
    }

    private static SSLSocketFactory getLocalSslFactory() throws Exception {
        SSLSocketFactory cached = localSslFactory;
        if (cached != null) return cached;
        synchronized (PcClient.class) {
            if (localSslFactory != null) return localSslFactory;
            TrustManager[] trustAll = new TrustManager[]{
                    new X509TrustManager() {
                        @Override
                        public void checkClientTrusted(X509Certificate[] chain, String authType) {
                        }

                        @Override
                        public void checkServerTrusted(X509Certificate[] chain, String authType) {
                        }

                        @Override
                        public X509Certificate[] getAcceptedIssuers() {
                            return new X509Certificate[0];
                        }
                    }
            };
            SSLContext sc = SSLContext.getInstance("TLS");
            sc.init(null, trustAll, new SecureRandom());
            localSslFactory = sc.getSocketFactory();
            return localSslFactory;
        }
    }

    private static HttpURLConnection openConnection(String fullUrl, int connectMs, int readMs) throws Exception {
        HttpURLConnection conn = (HttpURLConnection) new URL(fullUrl).openConnection();
        conn.setConnectTimeout(connectMs);
        conn.setReadTimeout(readMs);
        conn.setUseCaches(false);
        if (conn instanceof HttpsURLConnection) {
            HttpsURLConnection https = (HttpsURLConnection) conn;
            https.setSSLSocketFactory(getLocalSslFactory());
            https.setHostnameVerifier(LOCAL_HOSTNAME_VERIFIER);
        }
        return conn;
    }

    private static String readAll(InputStream in) throws Exception {
        if (in == null) return "";
        ByteArrayOutputStream bos = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int r;
        while ((r = in.read(buf)) > 0) {
            bos.write(buf, 0, r);
        }
        return bos.toString(StandardCharsets.UTF_8.name());
    }

    public static boolean sendToClipboard(String baseUrl, String text) throws Exception {
        String url = normalizeUrl(baseUrl) + "/copy";
        byte[] body = new JSONObject().put("text", text).toString().getBytes(StandardCharsets.UTF_8);
        HttpURLConnection conn = openConnection(url, 3000, 3000);
        try {
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            conn.setRequestProperty("Content-Length", String.valueOf(body.length));
            try (OutputStream out = conn.getOutputStream()) {
                out.write(body);
                out.flush();
            }
            int code = conn.getResponseCode();
            readAll(code >= 400 ? conn.getErrorStream() : conn.getInputStream());
            return code == 200;
        } finally {
            conn.disconnect();
        }
    }

    public static boolean stopTts(String baseUrl) throws Exception {
        String url = normalizeUrl(baseUrl) + "/tts-stop";
        byte[] body = "{}".getBytes(StandardCharsets.UTF_8);
        HttpURLConnection conn = openConnection(url, 2500, 2500);
        try {
            conn.setRequestMethod("POST");
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            conn.setRequestProperty("Content-Length", String.valueOf(body.length));
            try (OutputStream out = conn.getOutputStream()) {
                out.write(body);
                out.flush();
            }
            int code = conn.getResponseCode();
            readAll(code >= 400 ? conn.getErrorStream() : conn.getInputStream());
            return code == 200;
        } finally {
            conn.disconnect();
        }
    }

    public static String checkHealth(String baseUrl) throws Exception {
        String url = normalizeUrl(baseUrl) + "/health";
        HttpURLConnection conn = openConnection(url, 2500, 2500);
        try {
            conn.setRequestMethod("GET");
            int code = conn.getResponseCode();
            String body = readAll(code >= 400 ? conn.getErrorStream() : conn.getInputStream());
            if (code != 200) {
                throw new IllegalStateException("HTTP " + code);
            }
            JSONObject obj = new JSONObject(body);
            return obj.optString("status", "ok") + " (" + obj.optString("model", "pc") + ")";
        } finally {
            conn.disconnect();
        }
    }
}
