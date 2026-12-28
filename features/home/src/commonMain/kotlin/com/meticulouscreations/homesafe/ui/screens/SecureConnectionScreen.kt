package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawing
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.windowInsetsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material.icons.filled.ChevronRight
import androidx.compose.material.icons.filled.Dns
import androidx.compose.material.icons.filled.Fingerprint
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Science
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.tooling.preview.Preview
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.meticulouscreations.homesafe.domain.model.SavedCredentials
import com.meticulouscreations.homesafe.navigation.TopLevelRoute
import com.meticulouscreations.homesafe.navigation.hasPendingServerFreeAppLink
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.components.PulsingDot
import com.meticulouscreations.homesafe.ui.components.ReportFullyDrawnWhen
import com.meticulouscreations.homesafe.ui.handCursor
import com.meticulouscreations.homesafe.ui.preview.FrigatePreview
import com.meticulouscreations.homesafe.ui.theme.FrigateExtraColors
import com.meticulouscreations.homesafe.ui.theme.LocalFrigateExtraColors
import com.meticulouscreations.homesafe.viewmodel.ConnectUiState
import com.meticulouscreations.homesafe.viewmodel.SecureConnectionViewModel
import dev.zacsweers.metrox.viewmodel.metroViewModel
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.connection_all_apps
import homesafe.shared.generated.resources.connection_autofill_test_credentials
import homesafe.shared.generated.resources.connection_biometric_enable
import homesafe.shared.generated.resources.connection_biometric_enable_body
import homesafe.shared.generated.resources.connection_biometric_enable_title
import homesafe.shared.generated.resources.connection_biometric_not_now
import homesafe.shared.generated.resources.connection_biometric_update
import homesafe.shared.generated.resources.connection_biometric_update_body
import homesafe.shared.generated.resources.connection_biometric_update_title
import homesafe.shared.generated.resources.connection_brand_wordmark
import homesafe.shared.generated.resources.connection_connect
import homesafe.shared.generated.resources.connection_forget_saved_login
import homesafe.shared.generated.resources.connection_open_apps_hint
import homesafe.shared.generated.resources.connection_password_hide
import homesafe.shared.generated.resources.connection_password_placeholder
import homesafe.shared.generated.resources.connection_password_show
import homesafe.shared.generated.resources.connection_server_url_hint
import homesafe.shared.generated.resources.connection_server_url_label
import homesafe.shared.generated.resources.connection_server_url_placeholder
import homesafe.shared.generated.resources.connection_sign_in_with_biometrics
import homesafe.shared.generated.resources.connection_tailscale_active
import homesafe.shared.generated.resources.connection_username_placeholder
import kotlinx.coroutines.launch
import org.jetbrains.compose.resources.stringResource

/**
 * Handles on the sign-in form for tests: Compose UI tests find the fields by these, and on Android
 * (where MainActivity sets `testTagsAsResourceId`) UiAutomator and Android CLI journeys see them
 * as resource ids. The URL field may start filled in (the last server), so its placeholder text can't find it.
 */
const val SIGN_IN_SERVER_URL_TEST_TAG = "sign_in_server_url"
const val SIGN_IN_USERNAME_TEST_TAG = "sign_in_username"
const val SIGN_IN_PASSWORD_TEST_TAG = "sign_in_password"
const val SIGN_IN_CONNECT_TEST_TAG = "sign_in_connect"

/**
 * The sign-in form's server address: the most recent connection's ([stored]) until someone types
 * or fills one in, then what they entered, whatever the stored connection does after that. The
 * stored record loads from the database after the form is up, so it can arrive after the typing
 * has started; seeding the field again then would put the old address back over the new one.
 */
@Stable
internal class ServerUrlField(private val stored: () -> String?) {
    private var entered by mutableStateOf<String?>(null)

    val value: String get() = entered ?: stored().orEmpty()

    fun enter(url: String) {
        entered = url
    }
}

/** The link above the form that opens the apps' drawer, which needs no sign-in. */
const val SIGN_IN_APPS_TEST_TAG = "sign_in_apps"

/**
 * Sign-in to the camera server, and the way to everything that doesn't need it: Weather, Fitness
 * and Finance live in the shell's drawer, and they open from here as well (shortcuts above the
 * form, a link to the whole drawer beside them, and the menu button of the skeleton shown while
 * the server is being asked), so a
 * server that is slow to answer, or a Tailscale that isn't up yet, keeps nobody from them.
 * [onConnected] waits for an app opened that way to be closed: the shell doesn't take the screen
 * out from under it.
 */
@Composable
fun SecureConnectionScreen(
    onConnected: () -> Unit,
    debugAutofillCredentials: DebugAutofillCredentials? = null,
) {
    val viewModel: SecureConnectionViewModel = metroViewModel()
    val mostRecentConnection by viewModel.mostRecentConnection.collectAsStateWithLifecycle()
    val uiState by viewModel.uiState.collectAsStateWithLifecycle()
    val hasSavedBiometricCredentials by viewModel.hasSavedBiometricCredentials.collectAsStateWithLifecycle()
    // Empty on a first sign-in, with "Enter Server URL" showing: an example address in the field
    // reads as the real one, and signing in to it only fails on a host that isn't there.
    val serverUrlField = remember { ServerUrlField { mostRecentConnection?.serverUrl } }
    val serverUrl = serverUrlField.value
    var username by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var biometricSaveOffer by remember { mutableStateOf<SavedCredentials?>(null) }
    var biometricSaveAnswered by remember { mutableStateOf(false) }
    val extraColors = LocalFrigateExtraColors.current
    val coroutineScope = rememberCoroutineScope()
    // Busy for the form's purposes (fields locked) covers the biometric prompt too; the
    // skeleton below waits for an actual sign-in — Connect pressed, or the scan passed.
    val isConnecting = uiState is ConnectUiState.Connecting || uiState is ConnectUiState.AwaitingBiometrics
    // The drawer and the app opened from it, as the shell has them, before there is a shell.
    // No cameras under the apps yet, so none of them offers the hop to them.
    val apps = remember { ShellNavigation().apply { camerasReachable = false } }
    val appsUp = apps.drawerOpen || apps.appOpen
    // Any server-free app link (a weather or budget notification, a workout Live Activity, a
    // launcher or pinned home-screen shortcut) opens straight over the sign-in screen without
    // waiting on a camera-server sign-in that may not be possible or wanted right now. Taken here
    // first, the shell finds nothing left to open.
    // Sampled before the effects below take the link: they act on it (and clear it) as soon as they run.
    val launchedIntoApp = remember { hasPendingServerFreeAppLink() }
    LaunchedEffect(apps) { apps.openWeatherFromNotifications() }
    LaunchedEffect(apps) { apps.openFitnessFromLinks() }
    LaunchedEffect(apps) { apps.openFinanceFromNotifications() }
    LaunchedEffect(apps) { apps.openPackagesFromNotifications() }
    LaunchedEffect(apps) { apps.openAppsFromLinks() }

    // If biometric login is set up, prompt for it immediately on launch instead of making the
    // user tap the button first — unless the user launched straight into a server-free app like
    // Weather or Workout via a shortcut, notification or share, in which case don't interrupt it.
    // Keyed on Unit so it only fires once per screen entry.
    LaunchedEffect(Unit) {
        if (viewModel.biometricLoginAvailable && hasSavedBiometricCredentials && !launchedIntoApp) {
            viewModel.signInWithBiometrics()
        }
    }

    // A successful login either offers to save the credentials for next time, or proceeds
    // straight into the app. A typed password is offered even when a login is already saved:
    // the saved one may be stale (the server's password changed), and a biometric-gated store
    // can't be compared against without a prompt, so the offer is the way to keep it current.
    // A biometric login is what's saved by definition, so there is nothing to offer.
    // Neither happens over an app opened from the drawer: it is being used, and closing it is
    // what lets the sign-in that finished behind it carry on.
    LaunchedEffect(uiState, appsUp, biometricSaveAnswered) {
        val state = uiState
        // Asked of [apps] itself: a notification's tap may have opened one since the last composition,
        // which then runs this again when it closes.
        if (state is ConnectUiState.Success && !apps.drawerOpen && !apps.appOpen) {
            if (viewModel.biometricLoginAvailable && !state.viaBiometrics && !biometricSaveAnswered) {
                biometricSaveOffer = state.credentials
            } else {
                // From here on the links are the shell's: this screen is still up while it dissolves.
                apps.handOver()
                onConnected()
            }
        }
    }

    // Cold start lands here, so this form is the first meaningful frame for time-to-fully-drawn.
    ReportFullyDrawnWhen { true }

    biometricSaveOffer?.let { credentials ->
        BiometricSaveOfferDialog(
            biometricDisplayName = stringResource(viewModel.biometricDisplayName),
            replacesSavedLogin = hasSavedBiometricCredentials,
            onSave = {
                biometricSaveOffer = null
                coroutineScope.launch {
                    viewModel.saveBiometricCredentials(credentials)
                    biometricSaveAnswered = true
                }
            },
            onDismiss = {
                biometricSaveOffer = null
                biometricSaveAnswered = true
            },
        )
    }

    // While the server is authenticating, the form gives way to the shell as it is about to
    // look, with the home page's loading skeleton in it — a promise of what comes next rather
    // than a spinner in a button. Not while the biometric prompt is up: the user hasn't
    // committed to signing in yet. The keyboard goes first so the skeleton has the whole screen.
    val showSkeleton = uiState is ConnectUiState.Connecting || uiState is ConnectUiState.Success
    val keyboard = LocalSoftwareKeyboardController.current
    LaunchedEffect(showSkeleton) {
        if (showSkeleton) keyboard?.hide()
    }
    Box(Modifier.fillMaxSize()) {
        AnimatedContent(
            targetState = showSkeleton,
            // Under the drawer or an app the form is out of reach for screen readers too.
            modifier = if (appsUp) Modifier.clearAndSetSemantics {} else Modifier,
            transitionSpec = {
                // A plain dissolve. Mid-beat both sides are half-transparent, which is fine only
                // because the root paints the app's own background underneath (see App.kt);
                // over the platform window it flashed white.
                fadeIn(tween(NAV_TRANSITION_MS, easing = LinearEasing)) togetherWith
                    fadeOut(tween(NAV_TRANSITION_MS, easing = LinearEasing))
            },
            label = "sign-in",
        ) { skeleton ->
            if (skeleton) {
                ShellSkeleton(onMenu = { apps.drawerOpen = true })
                return@AnimatedContent
            }

            // Background under the system bars; the form itself inside them, lifted above the keyboard
            // (the Activity is adjustResize, so the IME inset is real), and scrollable for when the
            // keyboard leaves less room than the form needs.
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(MaterialTheme.colorScheme.background)
                    .safeDrawingPadding()
                    .imePadding()
                    .padding(24.dp),
                contentAlignment = Alignment.Center,
            ) {
                Column(
                    modifier = Modifier
                        .widthIn(max = 420.dp)
                        .verticalScroll(rememberScrollState()),
                    horizontalAlignment = Alignment.CenterHorizontally,
                    verticalArrangement = Arrangement.spacedBy(48.dp),
                ) {
                    // Header
                    Column(
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        Text(
                            text = stringResource(Res.string.connection_brand_wordmark),
                            style = MaterialTheme.typography.displayLarge.copy(letterSpacing = 0.025.em),
                            color = extraColors.textPrimary,
                            textAlign = TextAlign.Center,
                        )
                        Row(
                            modifier = Modifier
                                .background(MaterialTheme.colorScheme.surface, CircleShape)
                                .border(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.2f), CircleShape)
                                .padding(horizontal = 12.dp, vertical = 6.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            PulsingDot(color = MaterialTheme.colorScheme.secondary, pulsing = false)
                            Text(
                                text = stringResource(Res.string.connection_tailscale_active),
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.secondary,
                            )
                        }
                    }

                    // Above the fields, not under the buttons: on launch with a saved login,
                    // Android's biometric sheet covers the bottom half of the screen, and the
                    // apps that need no sign-in should be a tap away right then.
                    SignInAppShortcuts(
                        onOpen = { app, origin -> apps.openApp(app, origin, TopLevelRoute.Home) },
                        onAllApps = { apps.drawerOpen = true },
                    )

                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        // Server URL input
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(
                                text = stringResource(Res.string.connection_server_url_label),
                                style = MaterialTheme.typography.labelMedium,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.padding(start = 16.dp),
                            )
                            ConnectionTextField(
                                value = serverUrl,
                                onValueChange = serverUrlField::enter,
                                placeholder = stringResource(Res.string.connection_server_url_placeholder),
                                leadingIcon = Icons.Filled.Dns,
                                extraColors = extraColors,
                                enabled = !isConnecting,
                                field = ConnectionField.SERVER_URL,
                                modifier = Modifier.testTag(SIGN_IN_SERVER_URL_TEST_TAG),
                            )
                            Text(
                                text = stringResource(Res.string.connection_server_url_hint),
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.tertiaryContainer,
                                modifier = Modifier.padding(start = 16.dp),
                            )
                        }

                        // Username input
                        ConnectionTextField(
                            value = username,
                            onValueChange = { username = it },
                            placeholder = stringResource(Res.string.connection_username_placeholder),
                            leadingIcon = Icons.Filled.Person,
                            extraColors = extraColors,
                            enabled = !isConnecting,
                            field = ConnectionField.USERNAME,
                            modifier = Modifier.testTag(SIGN_IN_USERNAME_TEST_TAG),
                        )

                        // Password input
                        ConnectionTextField(
                            value = password,
                            onValueChange = { password = it },
                            placeholder = stringResource(Res.string.connection_password_placeholder),
                            leadingIcon = Icons.Filled.Lock,
                            extraColors = extraColors,
                            enabled = !isConnecting,
                            field = ConnectionField.PASSWORD,
                            modifier = Modifier.testTag(SIGN_IN_PASSWORD_TEST_TAG),
                            // The keyboard's Done is the Connect button.
                            onDone = { if (!isConnecting) viewModel.connect(serverUrl, username, password) },
                        )

                        if (uiState is ConnectUiState.Error) {
                            Text(
                                text = (uiState as ConnectUiState.Error).message.resolve(),
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.error,
                                modifier = Modifier.padding(start = 16.dp),
                            )
                        }

                        // Debug-only affordance: fills the form from a gitignored local properties
                        // file so a developer never has to type or paste real credentials for
                        // emulator testing. Absent entirely in release builds (see App()'s caller).
                        if (debugAutofillCredentials != null) {
                            TextButton(
                                onClick = {
                                    if (debugAutofillCredentials.serverUrl.isNotBlank()) {
                                        serverUrlField.enter(debugAutofillCredentials.serverUrl)
                                    }
                                    username = debugAutofillCredentials.username
                                    password = debugAutofillCredentials.password
                                },
                                enabled = !isConnecting,
                            ) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Icon(
                                        Icons.Filled.Science,
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp),
                                    )
                                    Text(
                                        stringResource(Res.string.connection_autofill_test_credentials),
                                        style = MaterialTheme.typography.labelMedium,
                                    )
                                }
                            }
                        }
                    }

                    Column(
                        modifier = Modifier.fillMaxWidth(),
                        verticalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        // Connect button
                        Button(
                            onClick = { viewModel.connect(serverUrl, username, password) },
                            enabled = !isConnecting,
                            modifier = Modifier
                                .testTag(SIGN_IN_CONNECT_TEST_TAG)
                                .fillMaxWidth()
                                .height(56.dp),
                            shape = RoundedCornerShape(12.dp),
                            colors = ButtonDefaults.buttonColors(
                                containerColor = MaterialTheme.colorScheme.primaryContainer,
                                contentColor = MaterialTheme.colorScheme.onPrimaryContainer,
                            ),
                        ) {
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                            ) {
                                Text(stringResource(Res.string.connection_connect), style = MaterialTheme.typography.labelLarge)
                                Icon(Icons.AutoMirrored.Filled.ArrowForward, contentDescription = null)
                            }
                        }

                        if (viewModel.biometricLoginAvailable && hasSavedBiometricCredentials) {
                            OutlinedButton(
                                onClick = { viewModel.signInWithBiometrics() },
                                enabled = !isConnecting,
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(56.dp),
                                shape = RoundedCornerShape(12.dp),
                                border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.4f)),
                                colors = ButtonDefaults.outlinedButtonColors(
                                    contentColor = extraColors.textPrimary,
                                ),
                            ) {
                                Row(
                                    verticalAlignment = Alignment.CenterVertically,
                                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                                ) {
                                    Icon(Icons.Filled.Fingerprint, contentDescription = null)
                                    Text(
                                        stringResource(Res.string.connection_sign_in_with_biometrics, stringResource(viewModel.biometricDisplayName)),
                                        style = MaterialTheme.typography.labelLarge,
                                    )
                                }
                            }

                            TextButton(
                                onClick = { viewModel.forgetBiometricCredentials() },
                                enabled = !isConnecting,
                            ) {
                                Text(
                                    text = stringResource(Res.string.connection_forget_saved_login),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                    }
                }
            }
        }

        // Over the form and the skeleton alike, and clear of a cutout at the window's sides as the
        // shell's own overlays are.
        Box(Modifier.fillMaxSize().windowInsetsPadding(WindowInsets.safeDrawing.only(WindowInsetsSides.Horizontal))) {
            LocalShellApps.current(apps, TopLevelRoute.Home)
        }
    }
}

/**
 * The apps that don't need the server, one tap each, with a link to the drawer they live in
 * (which adds their glance cards). Sits above the sign-in form.
 */
@Composable
private fun SignInAppShortcuts(
    onOpen: (InnerApp, Offset) -> Unit,
    onAllApps: () -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(modifier = modifier.fillMaxWidth()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(start = 4.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = stringResource(Res.string.connection_open_apps_hint),
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            TextButton(onClick = onAllApps, modifier = Modifier.handCursor().testTag(SIGN_IN_APPS_TEST_TAG)) {
                Text(stringResource(Res.string.connection_all_apps), style = MaterialTheme.typography.labelLarge)
                Icon(Icons.Filled.ChevronRight, contentDescription = null, modifier = Modifier.size(18.dp))
            }
        }
        DrawerQuickStrip(onOpen = onOpen, modifier = Modifier.padding(top = 4.dp))
    }
}

@Composable
private fun BiometricSaveOfferDialog(
    biometricDisplayName: String,
    /** A login is already saved; this offer replaces it with the one that just worked. */
    replacesSavedLogin: Boolean,
    onSave: () -> Unit,
    onDismiss: () -> Unit,
) {
    val extraColors = LocalFrigateExtraColors.current
    val title = if (replacesSavedLogin) {
        stringResource(Res.string.connection_biometric_update_title, biometricDisplayName)
    } else {
        stringResource(Res.string.connection_biometric_enable_title, biometricDisplayName)
    }
    val body = if (replacesSavedLogin) {
        stringResource(Res.string.connection_biometric_update_body, biometricDisplayName)
    } else {
        stringResource(Res.string.connection_biometric_enable_body, biometricDisplayName)
    }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = MaterialTheme.colorScheme.surface,
        titleContentColor = extraColors.textPrimary,
        textContentColor = MaterialTheme.colorScheme.onSurfaceVariant,
        title = { Text(title, style = MaterialTheme.typography.headlineSmall) },
        text = { Text(body, style = MaterialTheme.typography.bodyMedium) },
        confirmButton = {
            Button(
                onClick = onSave,
                colors = ButtonDefaults.buttonColors(
                    containerColor = MaterialTheme.colorScheme.primaryContainer,
                    contentColor = MaterialTheme.colorScheme.onPrimaryContainer,
                ),
            ) {
                Text(
                    stringResource(if (replacesSavedLogin) Res.string.connection_biometric_update else Res.string.connection_biometric_enable),
                    style = MaterialTheme.typography.labelLarge,
                )
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) {
                Text(
                    stringResource(Res.string.connection_biometric_not_now),
                    style = MaterialTheme.typography.labelLarge,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        },
    )
}

/** Which of the sign-in form's fields: what keyboard it brings up, and what its action key does. */
private enum class ConnectionField { SERVER_URL, USERNAME, PASSWORD }

/**
 * One of the sign-in form's fields. The server URL gets the URL keyboard and the username no
 * autocorrect, and both go on to the next field; the password field hides what is typed behind
 * an eye that shows it, and its Done runs [onDone].
 */
@Composable
private fun ConnectionTextField(
    value: String,
    onValueChange: (String) -> Unit,
    placeholder: String,
    leadingIcon: ImageVector,
    extraColors: FrigateExtraColors,
    enabled: Boolean,
    field: ConnectionField,
    modifier: Modifier = Modifier,
    onDone: () -> Unit = {},
) {
    val password = field == ConnectionField.PASSWORD
    var revealed by remember { mutableStateOf(false) }
    val keyboardOptions = when (field) {
        ConnectionField.SERVER_URL -> KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next)
        ConnectionField.USERNAME -> KeyboardOptions(autoCorrectEnabled = false, imeAction = ImeAction.Next)
        ConnectionField.PASSWORD -> KeyboardOptions(autoCorrectEnabled = false, keyboardType = KeyboardType.Password, imeAction = ImeAction.Done)
    }
    OutlinedTextField(
        value = value,
        onValueChange = onValueChange,
        modifier = modifier.fillMaxWidth(),
        enabled = enabled,
        placeholder = { Text(placeholder) },
        leadingIcon = {
            Icon(
                imageVector = leadingIcon,
                contentDescription = null,
                tint = MaterialTheme.colorScheme.tertiaryContainer,
            )
        },
        trailingIcon = if (password) {
            {
                IconButton(onClick = { revealed = !revealed }, enabled = enabled) {
                    Icon(
                        imageVector = if (revealed) Icons.Filled.VisibilityOff else Icons.Filled.Visibility,
                        contentDescription = stringResource(if (revealed) Res.string.connection_password_hide else Res.string.connection_password_show),
                    )
                }
            }
        } else {
            null
        },
        visualTransformation = if (password && !revealed) PasswordVisualTransformation() else VisualTransformation.None,
        keyboardOptions = keyboardOptions,
        keyboardActions = KeyboardActions(onDone = { onDone() }),
        singleLine = true,
        shape = RoundedCornerShape(12.dp),
        textStyle = MaterialTheme.typography.bodyMedium,
        colors = OutlinedTextFieldDefaults.colors(
            focusedContainerColor = MaterialTheme.colorScheme.surface,
            unfocusedContainerColor = MaterialTheme.colorScheme.surface,
            focusedBorderColor = MaterialTheme.colorScheme.primary,
            unfocusedBorderColor = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.3f),
            focusedLeadingIconColor = MaterialTheme.colorScheme.primary,
            unfocusedLeadingIconColor = MaterialTheme.colorScheme.tertiaryContainer,
            focusedTextColor = extraColors.textPrimary,
            unfocusedTextColor = extraColors.textPrimary,
        ),
    )
}

/** The sign-in form's three fields as they first come up, the password hidden behind its eye. */
@Preview(name = "Sign-in fields", widthDp = 412)
@Composable
private fun ConnectionTextFieldsPreview() {
    FrigatePreview {
        Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            val extraColors = LocalFrigateExtraColors.current
            ConnectionTextField(
                value = "http://frigate.local:8971",
                onValueChange = {},
                placeholder = stringResource(Res.string.connection_server_url_placeholder),
                leadingIcon = Icons.Filled.Dns,
                extraColors = extraColors,
                enabled = true,
                field = ConnectionField.SERVER_URL,
            )
            ConnectionTextField(
                value = "sarah",
                onValueChange = {},
                placeholder = stringResource(Res.string.connection_username_placeholder),
                leadingIcon = Icons.Filled.Person,
                extraColors = extraColors,
                enabled = true,
                field = ConnectionField.USERNAME,
            )
            ConnectionTextField(
                value = "correct horse",
                onValueChange = {},
                placeholder = stringResource(Res.string.connection_password_placeholder),
                leadingIcon = Icons.Filled.Lock,
                extraColors = extraColors,
                enabled = true,
                field = ConnectionField.PASSWORD,
            )
        }
    }
}

/** The shortcuts above the sign-in form: what is reachable before any sign-in. */
@Preview(name = "Sign-in app shortcuts", widthDp = 412)
@Preview(name = "Sign-in app shortcuts, in Spanish", widthDp = 412, locale = "es")
@Composable
private fun SignInAppShortcutsPreview() {
    FrigatePreview {
        Box(Modifier.background(MaterialTheme.colorScheme.background).padding(24.dp)) {
            SignInAppShortcuts(onOpen = { _, _ -> }, onAllApps = {})
        }
    }
}
