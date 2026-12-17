import org.jetbrains.kotlin.gradle.dsl.JvmTarget

// Repositories, use cases and network clients need resource keys and annotations but no Compose compiler.
plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.androidMultiplatformLibrary)
    alias(libs.plugins.androidLint)
    alias(libs.plugins.metro)
    alias(libs.plugins.kotlinxSerialization)
}

kotlin {
    iosArm64()
    iosSimulatorArm64()
    jvm("desktop")

    android {
        namespace = "com.meticulouscreations.homesafe.core.data"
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
            api(project(":database"))
            api(project(":core-model"))
            implementation(libs.compose.runtime)
            implementation(libs.ktor.client.core)
            implementation(libs.ktor.client.contentNegotiation)
            implementation(libs.ktor.serialization.kotlinxJson)
            implementation(libs.kotlinx.serialization.json)
            implementation(libs.kotlinx.datetime)
            implementation(libs.cryptography.core)
            implementation(libs.cryptography.provider.optimal)
        }
        androidMain.dependencies {
            api(libs.androidx.tracing)
        }
        getByName("androidDeviceTest").dependencies {
            implementation(libs.androidx.test.runner)
        }
        commonTest.dependencies {
            implementation(libs.kotlin.test)
            implementation(libs.kotlinx.coroutinesTest)
            implementation(libs.ktor.client.mock)
        }
    }
}

tasks.withType<Test>().configureEach {
    // Axiom's shadow recorder writes one witness file per Test task; parallel forks would race on it.
    maxParallelForks = if (providers.systemProperty("axiom.witness.dir").isPresent) {
        1
    } else {
        (Runtime.getRuntime().availableProcessors() / 2).coerceAtLeast(1)
    }
}

lint {
    ignoreTestSources = true
}

apply(from = isolated.rootProject.projectDirectory.file("gradle/ios-test-klib.gradle.kts"))

tasks.matching { it.name == "connectedAndroidDeviceTest" }.configureEach {
    mustRunAfter(":core-model:connectedAndroidDeviceTest")
}
