import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// Subset of Material Icons Extended actually used by HomeSafe (166 icons vs 11,105 in the full
// artifact), keeping the same androidx.compose.material.icons.* extension properties so call sites
// stay unchanged while dropping 34 MB of Android AAR / 301 MB of iOS native cache from every build.
plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.androidMultiplatformLibrary)
}

kotlin {
    iosArm64()
    iosSimulatorArm64()
    jvm("desktop")

    android {
        namespace = "com.meticulouscreations.homesafe.icons"
        compileSdk = libs.versions.android.compileSdk.get().toInt()
        minSdk = libs.versions.android.minSdk.get().toInt()

        compilerOptions {
            jvmTarget = JvmTarget.JVM_11
        }
    }

    sourceSets {
        commonMain.dependencies {
            api(libs.compose.icons.core)
            implementation(libs.compose.ui)
        }
    }
}
