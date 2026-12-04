plugins {
    // this is necessary to avoid the plugins to be loaded multiple times
    // in each subproject's classloader
    alias(libs.plugins.androidApplication) apply false
    alias(libs.plugins.androidMultiplatformLibrary) apply false
    alias(libs.plugins.composeMultiplatform) apply false
    alias(libs.plugins.composeCompiler) apply false
    alias(libs.plugins.kotlinJvm) apply false
    alias(libs.plugins.kotlinMultiplatform) apply false
    alias(libs.plugins.metro) apply false
    alias(libs.plugins.ksp) apply false
    alias(libs.plugins.androidxRoom) apply false
    alias(libs.plugins.kotlinxSerialization) apply false
    alias(libs.plugins.googleServices) apply false
    alias(libs.plugins.androidTest) apply false
    alias(libs.plugins.androidLint) apply false
    alias(libs.plugins.baselineprofile) apply false
    alias(libs.plugins.composeStabilityAnalyzer) apply false
    alias(libs.plugins.ktlint) apply false
    // Applied here, to the root project alone: see detekt {} below.
    alias(libs.plugins.detekt)
}

// detekt, as one task over every module's hand-written Kotlin: `./gradlew detekt`.
//
// It runs without type resolution, so it needs nothing compiled and no module's classpath, and one
// task with one configuration and one baseline does for the whole repository. That is also why the
// plugin is applied to the root project only: a task per module per source set would be a hundred
// tasks that each start the same analyser on a slice of the same files.
//
// The rules are detekt's defaults with config/detekt/detekt.yml on top. What was already in the
// code when the gate arrived is in config/detekt/baseline.xml, so the task fails on new findings
// only; `./gradlew detektBaseline` writes it again.
detekt {
    buildUponDefaultConfig = true
    parallel = true
    config.setFrom(layout.projectDirectory.file("config/detekt/detekt.yml"))
    baseline = layout.projectDirectory.file("config/detekt/baseline.xml").asFile
    basePath.set(layout.projectDirectory)
    // Every src/ directory of every module, found on disk rather than asked of the modules, so the
    // root project never reaches into another project's model (Isolated Projects forbids that).
    // Generated code lives under build/ and is never part of a src/ directory.
    source.setFrom(
        fileTree(layout.projectDirectory) {
            include("*/src/**/*.kt", "features/*/src/**/*.kt")
            exclude("**/build/**")
        },
    )
}
