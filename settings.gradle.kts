rootProject.name = "HomeSafe"

pluginManagement {
    repositories {
        google {
            mavenContent {
                includeGroupAndSubgroups("androidx")
                includeGroupAndSubgroups("com.android")
                includeGroupAndSubgroups("com.google")
            }
        }
        mavenCentral()
        gradlePluginPortal()
    }
}

dependencyResolutionManagement {
    repositories {
        google {
            mavenContent {
                includeGroupAndSubgroups("androidx")
                includeGroupAndSubgroups("com.android")
                includeGroupAndSubgroups("com.google")
            }
        }
        mavenCentral()
    }
}

plugins {
    id("org.gradle.toolchains.foojay-resolver-convention") version "1.0.0"
}

include(":androidApp")
include(":app")
include(":desktopApp")
include(":baselineprofile")
include(":fake-frigate")
include(":core-model")
include(":core-data")
include(":database")
include(":icons")
include(":kit")
include(":resources")
include(":shared")
include(":testing")

// The drawer's apps, each a module of its own under features/ so an edit to one recompiles it
// and :app, not everything. Flat names (":finance", not ":features:finance"), so Gradle doesn't
// make an empty ":features" project to hold them.
listOf("finance", "weather", "fitness", "atlas", "packages", "charging", "car3d", "home").forEach { feature ->
    include(":$feature")
    project(":$feature").projectDir = file("features/$feature")
}

// An optional, authenticated Gradle HTTP cache. Missing secrets (forks, Dependabot) leave the
// existing local cache and setup-gradle untouched. Only the trusted main build gets a writer.
val cacheEndpoint = providers.environmentVariable("HOMESAFE_CACHE_URL").orNull
val cachePassword = providers.environmentVariable("HOMESAFE_CACHE_PASSWORD").orNull
if (!cacheEndpoint.isNullOrBlank() && !cachePassword.isNullOrBlank()) {
    val endpoint = uri(cacheEndpoint)
    require(endpoint.scheme == "https" && endpoint.host != null && endpoint.userInfo == null && endpoint.query == null && endpoint.fragment == null) {
        "HOMESAFE_CACHE_URL must be an HTTPS URL without credentials, query or fragment"
    }
    val writeCache = providers.environmentVariable("HOMESAFE_CACHE_PUSH").orNull == "true"
    buildCache {
        remote<HttpBuildCache> {
            url = endpoint
            isPush = writeCache
            credentials {
                username = if (writeCache) "writer" else "reader"
                password = cachePassword
            }
        }
    }
}
