# Karius Academic System (KAS) v2.3.0 — Quy tac R8 / ProGuard an toan cho Chaquopy & WebView JS Bridge

# Giu nguyen toan bo lop Chaquopy Python runtime
-keep class com.chaquo.python.** { *; }
-dontwarn com.chaquo.python.**

# Giu nguyen cau noi JavascriptInterface cua MainActivity
-keepattributes JavascriptInterface
-keepclassmembers class io.github.kariusnocr.kas.MainActivity$KasJsBridge {
    @android.webkit.JavascriptInterface <methods>;
}

# Giu nguyen cac thanh phan Manifest (Activity, Provider, JobService)
-keep class io.github.kariusnocr.kas.MainActivity { *; }
-keep class io.github.kariusnocr.kas.KasFileProvider { *; }
-keep class io.github.kariusnocr.kas.KasSyncJobService { *; }

# Giu nguyen stacktrace de doc cho nhat ki android_native.log
-keepattributes SourceFile,LineNumberTable
