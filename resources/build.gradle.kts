import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// Shared Compose Multiplatform resources (strings, drawables, fonts, raw files). Kept in a leaf
// module with `packageOfResClass = "homesafe.shared.generated.resources"` so imports stay unchanged
// while the ~47k LOC of generated Res accessors compile once and stay cached across Kotlin edits.
plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.androidMultiplatformLibrary)
    alias(libs.plugins.composeMultiplatform)
    alias(libs.plugins.composeCompiler)
}

kotlin {
    iosArm64()
    iosSimulatorArm64()
    jvm("desktop")

    android {
        namespace = "com.meticulouscreations.homesafe.resources"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()

        compilerOptions {
            jvmTarget = JvmTarget.JVM_11
        }
        androidResources {
            enable = true
        }
    }

    sourceSets {
        commonMain.dependencies {
            implementation(libs.compose.runtime)
            api(libs.compose.components.resources)
        }
    }
}

compose.resources {
    publicResClass = true
    packageOfResClass = "homesafe.shared.generated.resources"
}
