plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("com.chaquo.python")
}

android {
    namespace = "com.ryn.app"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.ryn.local"
        minSdk = 26
        targetSdk = 34
        versionCode = 1
        versionName = "1.0"

        ndk { abiFilters += listOf("arm64-v8a") }      // أغلب الجوالات الحديثة (مثل A52)
    }

    // llama-server (libllama_server.so) لازم ينفك لمجلد المكتبات عشان نقدر نشغّلو
    packaging { jniLibs { useLegacyPackaging = true } }

    buildTypes {
        release { isMinifyEnabled = false }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        pip {
            // مكتبات السيرفر المحلي. google-genai ما بتنبني لأندرويد، وبدالها shim/google/genai
            install("flask")
            install("beautifulsoup4")
            install("rich")
            install("pyyaml")
            install("requests")
            install("pypdf")
            install("Pillow")
            install("edge-tts")
            install("gTTS")
            install("flask-sock")
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
}
