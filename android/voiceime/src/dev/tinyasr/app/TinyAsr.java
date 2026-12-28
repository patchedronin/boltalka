package dev.tinyasr.app;

import java.nio.ByteBuffer;

/**
 * JNI bindings for libtinyasr_jni.so (must stay in package dev.tinyasr.app).
 * Every call for one models handle must execute on the same thread.
 */
public final class TinyAsr {

    static {
        System.loadLibrary("tinyasr_jni");
    }

    private TinyAsr() {
    }

    public static native int nativeVersion();

    public static native long nativeLoadPaths(String modelPath, String vadPath, int threads);

    public static native void nativeFree(long models);

    public static native int nativeChunkMs(long models);

    public static native int nativeLangCount(long models);

    public static native String nativeLang(long models, int index);

    public static native int nativePinFast();

    public static native void nativeSetThreads(long models, int threads);

    // --- streaming ---
    public static native long nativeSessionNew(long models, String langs, String startLang, int beam);

    public static native String nativeSessionPush(long session, float[] pcm, int n);

    public static native String nativeSessionFinish(long session);

    public static native String nativeSessionLang(long session);

    public static native void nativeSessionFree(long session);

    // --- whole file ---
    public static native long nativeFileNew(long models, float[] pcm, int n, String langs, int beam);

    public static native String nativeFileNext(long file);

    public static native String nativeFileLang(long file);

    public static native float nativeFileProgress(long file);

    public static native void nativeFileFree(long file);

    public static long load(String modelPath, String vadPath) {
        return nativeLoadPaths(modelPath, vadPath, 0);
    }

    public static long load(ByteBuffer model, ByteBuffer vad, int threads) {
        return nativeLoadPaths(null, null, threads);
    }
}
