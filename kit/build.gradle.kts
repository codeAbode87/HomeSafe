import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// Shared UI and map/chart/shader/lock primitives used by more than one drawer feature (:finance,
// :weather, :fitness, :atlas, :packages). Kept in a small module so all feature modules compile
// in parallel instead of forming a serial chain through :finance and :weather.
plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.androidMultiplatformLibrary)
    alias(libs.plugins.composeMultiplatform)
    alias(libs.plugins.composeCompiler)
    alias(libs.plugins.metro)
    alias(libs.plugins.kotlinxSerialization)
    alias(libs.plugins.composeStabilityAnalyzer)
}

kotlin {
    compilerOptions {
        freeCompilerArgs.add("-Xexpect-actual-classes")
    }

    iosArm64()
    iosSimulatorArm64()
    jvm("desktop")

    android {
        namespace = "com.meticulouscreations.homesafe.kit"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()

        compilerOptions {
            jvmTarget = JvmTarget.JVM_11
        }
    }

    sourceSets {
        commonMain.dependencies {
            implementation(project(":shared"))
            implementation(project(":icons"))
            implementation(libs.compose.runtime)
            implementation(libs.compose.foundation)
            implementation(libs.compose.material3)
            implementation(libs.compose.ui)
            implementation(libs.compose.uiToolingPreview)
            implementation(libs.androidx.lifecycle.viewmodelCompose)
            implementation(libs.androidx.lifecycle.runtimeCompose)
            implementation(libs.metrox.viewmodel.compose)
            implementation(libs.ktor.client.core)
            implementation(libs.kotlinx.datetime)
        }
        listOf("iosArm64Main", "iosSimulatorArm64Main", "desktopMain").forEach { name ->
            getByName(name).kotlin.srcDir("src/skiaMain/kotlin")
        }
    }
}

compose.resources {
    generateResClass = never
}

composeCompiler {
    stabilityConfigurationFiles.add(isolated.rootProject.projectDirectory.file("compose_stability_config.conf"))
    if (providers.gradleProperty("composeCompilerReports").orNull == "true") {
        reportsDestination = layout.buildDirectory.dir("compose_compiler")
        metricsDestination = layout.buildDirectory.dir("compose_compiler")
    }
}
