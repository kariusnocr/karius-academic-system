plugins {
    id("com.android.application")
    id("dev.flutter.flutter-gradle-plugin")
}

android {
    namespace = "io.github.kariusnocr.kas"
    // androidx.core:1.17.0 (pulled by pdfrx 3.4.2) requires compileSdk >= 36; targetSdk stays 35 (Android 15).
    compileSdk = 36
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        // Permanent Android applicationId — NEVER change (pinned release SHA-1 keystore).
        applicationId = "io.github.kariusnocr.kas"
        minSdk = 26
        targetSdk = 35
        versionCode = 40000
        versionName = "4.0.0-alpha.1"

        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    packaging {
        jniLibs {
            // Required for Android 15 (API 35) 16 KB ELF page-size alignment.
            useLegacyPackaging = false
        }
    }

    signingConfigs {
        create("kasRelease") {
            val ksPath = System.getenv("KAS_ANDROID_KEYSTORE_PATH")
            if (!ksPath.isNullOrBlank()) {
                storeFile = file(ksPath)
                storePassword = System.getenv("KAS_ANDROID_KEYSTORE_PASSWORD") ?: ""
                keyAlias = System.getenv("KAS_ANDROID_KEY_ALIAS") ?: ""
                keyPassword = System.getenv("KAS_ANDROID_KEY_PASSWORD") ?: ""
            }
        }
    }

    buildTypes {
        release {
            // Permanent SHA-1 keystore is injected strictly via CI env vars — never committed to Git.
            val hasReleaseKeystore = !System.getenv("KAS_ANDROID_KEYSTORE_PATH").isNullOrBlank()
            signingConfig = if (hasReleaseKeystore) {
                signingConfigs.getByName("kasRelease")
            } else {
                signingConfigs.getByName("debug")
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}
