// Publish the test compilation, before native linking. Each suite keeps its own source sets,
// compiler plugins and access to its module's internal declarations. KGP outputs a directory
// containing a single unpacked test library. The linker needs the library itself.
val compileTests = tasks.named("compileTestKotlinIosSimulatorArm64")
val libraryName = "${project.name}_test"
configurations.consumable("iosSimulatorTestKlib") {
    attributes.attribute(Usage.USAGE_ATTRIBUTE, objects.named("homesafe-ios-simulator-tests"))
    outgoing.artifact(compileTests.map { it.outputs.files.singleFile.resolve(libraryName) }) {
        builtBy(compileTests)
    }
}
