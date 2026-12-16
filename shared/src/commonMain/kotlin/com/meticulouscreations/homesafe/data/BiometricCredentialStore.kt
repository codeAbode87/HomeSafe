package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.PlatformContext

/** Builds the platform's [BiometricCredentialStore]. See the class doc for the security model per platform. */
expect fun createBiometricCredentialStore(context: PlatformContext): BiometricCredentialStore
