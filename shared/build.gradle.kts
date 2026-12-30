import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.androidMultiplatformLibrary)
    alias(libs.plugins.composeMultiplatform)
    alias(libs.plugins.composeCompiler)
    alias(libs.plugins.metro)
    alias(libs.plugins.kotlinxSerialization)
    // Here for the runtime library it adds, which Tandoor's model names too. The stability check
    // is scripts/ci/tandoor_stability_native.py's, not this plugin's (docs/tandoor-android.md).
    alias(libs.plugins.composeStabilityAnalyzer)
}

kotlin {
    compilerOptions {
        freeCompilerArgs.add("-Xexpect-actual-classes")
    }

    // The iOS framework is :app's, which builds on this module and the features.
    iosArm64()
    iosSimulatorArm64()
    // The Mac app (:desktopApp): the same Compose UI on the JVM, drawn with Skia as on iOS.
    jvm("desktop")

    android {
        namespace = "com.meticulouscreations.homesafe.shared"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()

        compilerOptions {
            jvmTarget = JvmTarget.JVM_11
        }
        androidResources {
            enable = true
        }
        withHostTest {}
        withDeviceTestBuilder {
            sourceSetTreeName = "test"
        }.configure {
            instrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        }
    }

    sourceSets {
        commonMain.dependencies {
            implementation(libs.compose.runtime)
            implementation(libs.compose.foundation)
            implementation(libs.compose.material3)
            implementation(project(":icons"))
            implementation(libs.compose.ui)
            api(project(":core-data"))
            implementation(libs.compose.uiToolingPreview)
            implementation(libs.navigationevent.compose)
            implementation(libs.androidx.lifecycle.viewmodelCompose)
            implementation(libs.androidx.lifecycle.runtimeCompose)
            // `api`, not `implementation`: AppGraph (in :app) extends MetroX's ViewModelGraph, and
            // the feature modules' view models are contributed to it.
            api(libs.metrox.viewmodel.compose)
            implementation(libs.navigation3.ui)
            implementation(libs.ktor.client.core)
            implementation(libs.ktor.client.contentNegotiation)
            implementation(libs.ktor.serialization.kotlinxJson)
            implementation(libs.kotlinx.serialization.json)
            implementation(libs.kotlinx.datetime)
            implementation(libs.coil.compose)
            implementation(libs.coil.network.ktor3)
        }
        commonTest.dependencies {
            implementation(libs.kotlin.test)
            implementation(libs.kotlinx.coroutinesTest)
            implementation(libs.ktor.client.mock)
            implementation(libs.compose.uiTest)
        }
        androidMain.dependencies {
            implementation(libs.sqlite.bundled)
            implementation(libs.androidx.activity.compose) // ReportDrawnWhen, for time-to-fully-drawn
            implementation(libs.ktor.client.okhttp)
            // The push token is this device's identity to the relay (PushTokenProvider.android.kt).
            implementation(project.dependencies.platform(libs.firebase.bom))
            implementation(libs.firebase.messaging)
            // The home geofence and the one-shot fix that sets it (GeofenceMonitor.android.kt).
            implementation(libs.play.services.location)
            implementation(libs.media3.exoplayer)
            implementation(libs.media3.exoplayer.hls)
            // Live view over WebRTC (WebRtcPeer.android.kt); Media3 stays for HLS and recordings.
            implementation(libs.stream.webrtc.android)
            implementation(libs.androidx.biometric)
            implementation(libs.androidx.fragment)
            // The weather app's periodic background check (WeatherNotifier.android.kt).
            implementation(libs.androidx.work.runtime)
            // Steps, sleep and runs from the band, by way of Google Health (HealthSource.android.kt).
            implementation(libs.androidx.health.connect)
        }
        // Code that draws with Skia directly (the timeline's liquid-glass lens) is iOS's and the
        // desktop's, since Android has AGSL instead. It is compiled into each Skia target rather
        // than into a shared source set, whose metadata compilation doesn't see the Skia API.
        listOf("iosArm64Main", "iosSimulatorArm64Main", "desktopMain").forEach { name ->
            getByName(name).kotlin.srcDir("src/skiaMain/kotlin")
        }

        // Compose UI tests cannot live in commonTest: commonTest feeds androidHostTest, and
        // runComposeUiTest needs a real Android instrumentation host. src/uiTest/kotlin is compiled
        // into the targets that can host them: the iOS simulator and a real Android runtime
        // (androidDeviceTest is in the "test" source set tree, see withDeviceTestBuilder, so it
        // already inherits commonTest's dependencies including compose ui-test). The ones that
        // need a feature module or the whole app are in :app's uiTest. Shared by srcDir rather
        // than a dependsOn edge, because adding one by hand switches off KGP's default hierarchy.
        getByName("iosSimulatorArm64Test").kotlin.srcDir("src/uiTest/kotlin")
        getByName("androidDeviceTest").kotlin.srcDir("src/uiTest/kotlin")

        // The Room schemas the migration tests rebuild old databases from, packed into the test APK
        // as Java resources (androidDeviceTest's data/ExportedSchemas.kt reads them).
        getByName("androidDeviceTest").resources.srcDir(isolated.rootProject.projectDirectory.dir("database/schemas"))

        getByName("androidDeviceTest").dependencies {
            // Merges an androidx.activity.ComponentActivity entry into the test APK's manifest.
            // Without it runComposeUiTest has no activity to host the composition and dies at
            // launch rather than at compile time.
            implementation(libs.compose.uiTestManifest)
            // Older transitive Espresso calls InputManager.getInstance(), removed on recent Android.
            implementation(libs.androidx.espresso.core)
            // InstrumentationRegistry, for the context the device tests build with.
            implementation(libs.androidx.testExt.junit)
        }

        iosMain.dependencies {
            implementation(libs.sqlite.bundled)
            implementation(libs.ktor.client.darwin)
        }
        getByName("desktopTest").dependencies {
            // The video engine's tests play real clips: FFmpeg's natives and Skia for the machine they run on,
            // which the library modules leave to the app.
            val arm = System.getProperty("os.arch").let { it == "aarch64" || it == "arm64" }
            val os = System.getProperty("os.name").lowercase()
            val bytedeco = when {
                "mac" in os -> if (arm) "macosx-arm64" else "macosx-x86_64"
                "win" in os -> "windows-x86_64"
                else -> if (arm) "linux-arm64" else "linux-x86_64"
            }
            val skiko = when {
                "mac" in os -> if (arm) "macos-arm64" else "macos-x64"
                "win" in os -> "windows-x64"
                else -> if (arm) "linux-arm64" else "linux-x64"
            }
            runtimeOnly(project.dependencies.variantOf(libs.ffmpeg) { classifier(bytedeco) })
            runtimeOnly(project.dependencies.variantOf(libs.javacpp) { classifier(bytedeco) })
            implementation("org.jetbrains.compose.desktop:desktop-jvm-$skiko:" + libs.versions.composeMultiplatform.get())
        }
        getByName("desktopMain").dependencies {
            api(libs.compose.desktop)
            // Dispatchers.Main is the AWT event thread.
            api(libs.kotlinx.coroutinesSwing)
            implementation(libs.sqlite.bundled)
            implementation(libs.ktor.client.okhttp)
            // FFmpeg's Java API; the native libraries for the OS the app is packaged for are
            // :desktopApp's to add. JavaCV itself is added below, without what it drags in.
            implementation(libs.javacpp)
            implementation(libs.ffmpeg)
        }
    }
}

// A CI run's console is often the only evidence of why a test failed (and the integration
// journeys put the screen's semantics tree in their failure message), so print it in full.
tasks.withType<AbstractTestTask>().configureEach {
    testLogging {
        events(org.gradle.api.tasks.testing.logging.TestLogEvent.FAILED)
        exceptionFormat = org.gradle.api.tasks.testing.logging.TestExceptionFormat.FULL
    }
}
tasks.matching { it.name == "testAndroidHostTest" }.configureEach {
    // NotificationGlyphsTest reads these XML files directly. No merged Android resources needed.
    inputs.dir(layout.projectDirectory.dir("src/androidMain/res/drawable")).withPathSensitivity(PathSensitivity.RELATIVE)
    // Axiom's shadow recorder writes one witness file per Test task; parallel forks would race on it.
    (this as Test).maxParallelForks = if (providers.systemProperty("axiom.witness.dir").isPresent) {
        1
    } else {
        (Runtime.getRuntime().availableProcessors() / 2).coerceAtLeast(1)
    }
}

// Compose resources live in :resources so their generated Res accessors stay cached across :shared edits.
compose.resources {
    generateResClass = never
}

composeCompiler {
    // Third-party types the Compose compiler can't see into but that are immutable in practice
    // (kotlinx.datetime values, kotlin.time.Instant) are declared stable here rather than by
    // wrapping every parameter. Review the file before adding to it.
    stabilityConfigurationFiles.add(isolated.rootProject.projectDirectory.file("compose_stability_config.conf"))
    // -PcomposeCompilerReports=true: the Compose compiler's reports, in shared/build/compose_compiler/.
    if (providers.gradleProperty("composeCompilerReports").orNull == "true") {
        reportsDestination = layout.buildDirectory.dir("compose_compiler")
        metricsDestination = layout.buildDirectory.dir("compose_compiler")
    }
}

dependencies {
    androidRuntimeClasspath(libs.compose.uiTooling)

    // JavaCV's frame grabber alone: its POM brings OpenCV, Tesseract, JavaFX and a dozen others.
    add("desktopMainImplementation", libs.javacv.get().toString()) { (this as ExternalModuleDependency).isTransitive = false }
}

// No screen is needed: the desktop's tests here draw nothing.
tasks.matching { it.name == "desktopTest" }.configureEach { (this as Test).systemProperty("java.awt.headless", "true") }

apply(from = isolated.rootProject.projectDirectory.file("gradle/ios-test-klib.gradle.kts"))
