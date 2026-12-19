plugins {
    id("com.android.application")
    id("com.chaquo.python")
}

android {
    namespace = "com.pyrunner.app"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.pyrunner.app"
        minSdk = 24
        targetSdk = 35
        versionCode = 1
        versionName = "1.0"

        // Python 3.12 and newer are 64-bit only.
        ndk {
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    tasks.withType<JavaCompile>().configureEach {
        options.encoding = "UTF-8"
    }
}

chaquopy {
    defaultConfig {
        version = "3.12"
        // أضف حِزَمًا خارجية هنا إن احتجت، مثل: install("numpy")
        // pip { }
    }
}
