import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Signing key for the Play Store: keystore/keystore.properties (never committed).
val keystore = Properties().apply {
    val file = rootDir.resolve("keystore/keystore.properties")
    if (file.exists()) file.inputStream().use { load(it) }
}

android {
    namespace = "com.joeldigitals.jdsmaps"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.joeldigitals.jdsmaps"
        minSdk = 26
        targetSdk = 36
        versionCode = 2
        versionName = "1.0.1"
    }
    buildFeatures { buildConfig = true }

    signingConfigs {
        if (keystore.isNotEmpty()) create("release") {
            storeFile = rootDir.resolve("keystore/" + keystore.getProperty("storeFile"))
            storePassword = keystore.getProperty("storePassword")
            keyAlias = keystore.getProperty("keyAlias")
            keyPassword = keystore.getProperty("keyPassword")
        }
    }
    buildTypes { release { signingConfig = signingConfigs.findByName("release") } }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
