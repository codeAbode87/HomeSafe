package com.meticulouscreations.homesafe.ui.screens

/**
 * Test-only login values for the "Autofill test credentials" button, supplied by the debug
 * build from a gitignored local properties file (never present in a release build — see
 * androidApp/build.gradle.kts). Lets a developer fill the login form on an emulator without
 * ever typing or displaying the real values anywhere else.
 */
data class DebugAutofillCredentials(
    val serverUrl: String,
    val username: String,
    val password: String,
)
