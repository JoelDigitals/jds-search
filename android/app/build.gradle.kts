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
        versionCode = 3
        versionName = "1.0.0 BETA 1.0"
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
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("webapp"))
}

// Page and scripts are the ones of the website, so that both stay the same.
val webApp by tasks.registering(Sync::class) {
    val project = rootDir.parentFile
    from(project.resolve("static/js")) { include("jds.js", "maps.js", "maps-style.js", "voice.js") }
    from(project.resolve("static/css")) { include("style.css", "inter-*.woff2") }
    from(project.resolve("templates/partials")) { include("icons.html", "maps-bar.html", "maps-body.html") }
    into(layout.buildDirectory.dir("webapp/app"))
}
tasks.named("preBuild") { dependsOn(webApp) }

dependencies {
    // Routing without internet: https://github.com/abrensch/brouter (MIT)
    implementation(files("libs/brouter-1.7.11-ro.jar"))
}
