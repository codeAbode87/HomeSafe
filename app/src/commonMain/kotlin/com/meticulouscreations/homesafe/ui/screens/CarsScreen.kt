package com.meticulouscreations.homesafe.ui.screens

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.layout.wrapContentSize
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.DirectionsCar
import androidx.compose.material.icons.filled.LocalParking
import androidx.compose.material.icons.filled.Navigation
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.ViewInAr
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.dropShadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.shadow.Shadow
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.DpOffset
import androidx.compose.ui.unit.dp
import androidx.lifecycle.ViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewModelScope
import com.meticulouscreations.homesafe.car3d.CarBackdrop
import com.meticulouscreations.homesafe.car3d.CarMapMarker
import com.meticulouscreations.homesafe.car3d.CarModel
import com.meticulouscreations.homesafe.car3d.CarPoster
import com.meticulouscreations.homesafe.car3d.CarViewer
import com.meticulouscreations.homesafe.car3d.carModelFor
import com.meticulouscreations.homesafe.charging.ui.ChargingLink
import com.meticulouscreations.homesafe.domain.model.CarLive
import com.meticulouscreations.homesafe.domain.model.HouseholdCar
import com.meticulouscreations.homesafe.maps.BaseMap
import com.meticulouscreations.homesafe.navigation.ShellCommand
import com.meticulouscreations.homesafe.navigation.ShellCommands
import com.meticulouscreations.homesafe.text.resolve
import com.meticulouscreations.homesafe.ui.WithTooltip
import com.meticulouscreations.homesafe.ui.handCursor
import com.meticulouscreations.homesafe.ui.rememberPredictiveBack
import com.meticulouscreations.homesafe.viewmodel.CarsUiState
import com.meticulouscreations.homesafe.viewmodel.CarsViewModel
import com.meticulouscreations.homesafe.weather.MapTilesViewModel
import com.meticulouscreations.homesafe.weather.data.MapTileSource
import com.meticulouscreations.homesafe.weather.domain.MeasureSystem
import com.meticulouscreations.homesafe.weather.domain.WeatherFormat
import com.meticulouscreations.homesafe.weather.domain.WeatherPreferencesRepository
import com.meticulouscreations.homesafe.weather.domain.WeatherUnits
import com.meticulouscreations.homesafe.weather.ui.radar.MapPin
import com.meticulouscreations.homesafe.weather.ui.radar.PinMap
import com.meticulouscreations.homesafe.weather.ui.radar.mapCredit
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.ContributesIntoMap
import dev.zacsweers.metro.Inject
import dev.zacsweers.metrox.viewmodel.ViewModelKey
import dev.zacsweers.metrox.viewmodel.metroViewModel
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.car_model_blue_performance
import homesafe.shared.generated.resources.car_model_red_long_range
import homesafe.shared.generated.resources.car_model_street
import homesafe.shared.generated.resources.car_model_studio
import homesafe.shared.generated.resources.common_back
import homesafe.shared.generated.resources.household_cars_3d_description
import homesafe.shared.generated.resources.household_cars_3d_hint
import homesafe.shared.generated.resources.household_cars_asleep
import homesafe.shared.generated.resources.household_cars_battery
import homesafe.shared.generated.resources.household_cars_battery_km
import homesafe.shared.generated.resources.household_cars_battery_miles
import homesafe.shared.generated.resources.household_cars_charged
import homesafe.shared.generated.resources.household_cars_charging
import homesafe.shared.generated.resources.household_cars_charging_costs
import homesafe.shared.generated.resources.household_cars_charging_full_in
import homesafe.shared.generated.resources.household_cars_duration_hours
import homesafe.shared.generated.resources.household_cars_duration_minutes
import homesafe.shared.generated.resources.household_cars_empty
import homesafe.shared.generated.resources.household_cars_inside
import homesafe.shared.generated.resources.household_cars_live
import homesafe.shared.generated.resources.household_cars_locked
import homesafe.shared.generated.resources.household_cars_map_description
import homesafe.shared.generated.resources.household_cars_move_by
import homesafe.shared.generated.resources.household_cars_move_now
import homesafe.shared.generated.resources.household_cars_no_places
import homesafe.shared.generated.resources.household_cars_plugged_in
import homesafe.shared.generated.resources.household_cars_select
import homesafe.shared.generated.resources.household_cars_sentry
import homesafe.shared.generated.resources.household_cars_show_all
import homesafe.shared.generated.resources.household_cars_title
import homesafe.shared.generated.resources.household_cars_trip
import homesafe.shared.generated.resources.household_cars_trip_no_eta
import homesafe.shared.generated.resources.household_cars_unlocked
import homesafe.shared.generated.resources.household_cars_view_3d
import homesafe.shared.generated.resources.parking_map_directions
import homesafe.shared.generated.resources.parking_rules_toggle
import homesafe.shared.generated.resources.settings_refresh
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import org.jetbrains.compose.resources.StringResource
import org.jetbrains.compose.resources.stringResource
import kotlin.math.roundToInt

/** The units the weather app writes in (Settings there), for a car's range and cabin temperature. */
@Inject
@ViewModelKey
@ContributesIntoMap(AppScope::class)
class CarUnitsViewModel(weather: WeatherPreferencesRepository) : ViewModel() {
    val units: StateFlow<WeatherUnits> = weather.observe()
        .map { it.units }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), WeatherUnits())
}

/**
 * The cars' map, from a Tesla's pill on Home: each of the household's Teslas on a street map
 * (whichever is picked in Settings), close in on them all, and under it a card per car saying
 * where it is, what the sign says where one is parked at the curb and by when it must move, how
 * long ago Tesla last saw it, and what a car that streams last said: battery, charging, the trip
 * it is on, locks, Sentry and the cabin's temperature. A tap on a card or a pin flies the map to
 * that car; Show all flies back out. Parking rules draws each watched street's curbs and their
 * signs on the map, and lists them under the cars, to check against the street's own
 * (ParkingRules.kt). Read again on every visit, and every couple of minutes while it is up.
 */
@Composable
fun CarsScreen(onBack: () -> Unit, modifier: Modifier = Modifier) {
    val viewModel: CarsViewModel = metroViewModel()
    val maps: MapTilesViewModel = metroViewModel()
    val unitsViewModel: CarUnitsViewModel = metroViewModel()
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val units by unitsViewModel.units.collectAsStateWithLifecycle()
    LaunchedEffect(viewModel) { viewModel.refresh() }
    CarsContent(state = state, tiles = maps.tiles, onBack = onBack, onRefresh = viewModel::refresh, modifier = modifier, units = units)
}

/**
 * The page itself, from [state]: what the previews draw. [rulesShown] is whether the watched
 * streets' parking rules start out drawn on the map (see ParkingRules.kt); they always are while
 * no car has a place to show.
 */
@Composable
fun CarsContent(
    state: CarsUiState,
    tiles: MapTileSource,
    onBack: () -> Unit,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    animated: Boolean = true,
    units: WeatherUnits = WeatherUnits(),
    rulesShown: Boolean = false,
) {
    // The car or curb the map is on; null shows them all. Kept while the page is: it's only a key.
    var focus by rememberSaveable { mutableStateOf<String?>(null) }
    var showRules by rememberSaveable { mutableStateOf(rulesShown) }
    val carPins = remember(state.cars) {
        state.cars.mapNotNull { car ->
            val latitude = car.latitude ?: return@mapNotNull null
            val longitude = car.longitude ?: return@mapNotNull null
            MapPin(car.id, latitude, longitude)
        }
    }
    val curbs = remember(state.streets) { curbSigns(state.streets) }
    val rules = curbs.isNotEmpty() && (showRules || carPins.isEmpty())
    // The cars after the curbs' labels, so they are drawn over them.
    val pins = remember(carPins, curbs, rules) { if (rules) curbPins(curbs) + carPins else carPins }
    val lines = if (rules) curbLines(curbs, state.nowEpochSeconds, focus) else emptyList()
    val baseMap by tiles.baseMap.collectAsStateWithLifecycle()
    // Only keep the id so an open driver view always sees the latest telemetry.
    var viewedCarId by rememberSaveable { mutableStateOf<String?>(null) }
    Box(modifier.fillMaxSize()) {
        // Hidden from screen readers while the viewer is over it, so they can't reach its controls.
        val behindViewer = state.cars.any { it.id == viewedCarId }
        Column(
            Modifier
                .fillMaxSize()
                .background(MaterialTheme.colorScheme.background)
                .then(if (behindViewer) Modifier.clearAndSetSemantics {} else Modifier),
        ) {
            CarsHeader(onBack = onBack, onRefresh = onRefresh)
            Box(Modifier.fillMaxWidth().weight(1f)) {
                if (pins.isNotEmpty()) {
                    val description = stringResource(Res.string.household_cars_map_description)
                    val following = state.cars.firstOrNull { it.id == focus && it.drivingNow(state.nowEpochSeconds) }
                    PinMap(
                        pins = pins,
                        // Re-centre only on a fresh fix of the car being followed. A parked pin can be panned away from.
                        fit = following?.lastSeen?.let { listOf(it.latitude to it.longitude) }.orEmpty(),
                        tiles = tiles,
                        focus = focus?.takeIf { key -> pins.any { it.key == key } },
                        animated = animated,
                        lines = lines,
                        modifier = Modifier.fillMaxSize().semantics { contentDescription = description }.testTag("cars_map"),
                    ) { pin ->
                        val car = state.cars.firstOrNull { it.id == pin.key }
                        if (car != null) {
                            val driving = car.drivingNow(state.nowEpochSeconds)
                            CarPin(
                                car = car,
                                selected = pin.key == focus,
                                driving = driving,
                                compact = rules && focus != pin.key,
                                animated = animated && !behindViewer,
                                labelAbove = carPins.any { it.latitude < pin.latitude } && !driving,
                                onClick = { focus = pin.key },
                            )
                        } else {
                            curbs.firstOrNull { it.key == pin.key }?.let { CurbLabel(it, state.nowEpochSeconds, selected = pin.key == focus, onClick = { focus = pin.key }) }
                        }
                    }
                    if (curbs.isNotEmpty() && carPins.isNotEmpty()) {
                        FilterChip(
                            selected = showRules,
                            onClick = { showRules = !showRules },
                            label = { Text(stringResource(Res.string.parking_rules_toggle)) },
                            leadingIcon = { Icon(Icons.Filled.LocalParking, contentDescription = null, modifier = Modifier.size(FilterChipDefaults.IconSize)) },
                            colors = FilterChipDefaults.filterChipColors(containerColor = MaterialTheme.colorScheme.surfaceContainerHigh),
                            modifier = Modifier.align(Alignment.TopStart).padding(12.dp).testTag("cars_parking_rules"),
                        )
                    }
                    if (focus != null) {
                        Surface(
                            shape = CircleShape,
                            color = MaterialTheme.colorScheme.surfaceContainerHigh,
                            tonalElevation = 4.dp,
                            modifier = Modifier.align(Alignment.TopEnd).padding(12.dp),
                        ) {
                            TextButton(onClick = { focus = null }, modifier = Modifier.testTag("cars_show_all")) {
                                Text(stringResource(Res.string.household_cars_show_all))
                            }
                        }
                    }
                } else if (!state.loaded) {
                    CircularProgressIndicator(Modifier.align(Alignment.Center))
                } else {
                    // No cars, or cars the server has no place for yet (it hasn't heard from Tesla since it started).
                    Text(
                        stringResource(if (state.cars.isEmpty()) Res.string.household_cars_empty else Res.string.household_cars_no_places),
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.align(Alignment.Center).widthIn(max = 360.dp).padding(24.dp),
                    )
                }
            }
            Column(
                Modifier
                    .fillMaxWidth()
                    // The cards end above the shell's floating nav: in a list this short, room to scroll
                    // clear of it would leave the second card half under it at rest.
                    .padding(bottom = bottomNavClearance())
                    .heightIn(max = 340.dp)
                    .verticalScroll(rememberScrollState())
                    .padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 12.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                // Google's map credits itself on the map; OpenStreetMap's contributors are named here.
                if (pins.isNotEmpty() && baseMap !is BaseMap.Google) {
                    Text(mapCredit(baseMap, null), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                state.error?.let { Text(it.resolve(), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error) }
                state.cars.forEach { car ->
                    CarCard(
                        car = car,
                        nowEpochSeconds = state.nowEpochSeconds,
                        units = units,
                        selected = car.id == focus,
                        onClick = { focus = if (focus == car.id || car.latitude == null) null else car.id },
                        onShowModel = { viewedCarId = car.id },
                    )
                }
                if (rules) CurbSignsList(curbs, state.nowEpochSeconds, focus, onSelect = { key -> focus = if (focus == key) null else key })
            }
        }
        state.cars.firstOrNull { it.id == viewedCarId }?.let { car ->
            CarModelPage(car, now = state.nowEpochSeconds, onClose = { viewedCarId = null }, modifier = Modifier.fillMaxSize())
        }
    }
}

@Composable
private fun CarsHeader(onBack: () -> Unit, onRefresh: () -> Unit) {
    Row(
        modifier = Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 8.dp, vertical = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        IconButton(onClick = onBack) {
            Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(Res.string.common_back), tint = MaterialTheme.colorScheme.primary)
        }
        Text(
            stringResource(Res.string.household_cars_title),
            style = MaterialTheme.typography.headlineSmall,
            color = MaterialTheme.colorScheme.onSurface,
            textAlign = TextAlign.Center,
            modifier = Modifier.weight(1f),
        )
        IconButton(onClick = onRefresh) {
            Icon(Icons.Filled.Refresh, contentDescription = stringResource(Res.string.settings_refresh), tint = MaterialTheme.colorScheme.primary)
        }
    }
}

private const val HEADING_TWEEN_MS = 480
private const val CHARGE_SEGMENTS = 16
private val CarLabelBackground = Color(0xEC121B29)
private val CameraSwitchBackground = Color(0xFF172334)
private val SelectedCameraBackground = Color(0xFFB2E9FF)

/** The model stays centred on the fix. Only a fresh drive gets headlights and direction cues. */
@Composable
private fun CarPin(car: HouseholdCar, selected: Boolean, driving: Boolean, compact: Boolean, animated: Boolean, labelAbove: Boolean, onClick: () -> Unit) {
    val due = car.parked?.moveByEpochSeconds != null
    val model = remember(car.id, car.name) { carModelFor(car.id, car.name) }
    val heading = car.lastSeen?.headingDegrees
    val angle = remember(car.id) { Animatable(heading ?: 0f) }
    LaunchedEffect(heading, animated, driving) {
        if (animated && driving && heading != null) {
            val delta = ((heading - angle.value) % 360f + 540f) % 360f - 180f
            angle.animateTo(angle.value + delta, tween(HEADING_TWEEN_MS))
        } else {
            angle.snapTo(heading ?: 0f)
        }
    }
    val accent = when {
        due -> Color(0xFFFFBD78)
        driving || selected -> Color(0xFF98E7FF)
        else -> Color.White
    }
    val diameter = when {
        compact -> 48.dp
        selected -> 88.dp
        else -> 72.dp
    }
    val labelShape = RoundedCornerShape(10.dp)
    Box(
        Modifier.size(52.dp).handCursor()
            .clickable(role = Role.Button, onClickLabel = stringResource(Res.string.household_cars_select), onClick = onClick)
            .semantics {
                contentDescription = car.name
                this.selected = selected
            },
        contentAlignment = Alignment.Center,
    ) {
        val marker = Modifier.wrapContentSize(unbounded = true).size(diameter)
        CarBeacon(heading?.let { angle.value }, driving, selected, due, marker)
        CarMapMarker(model, headingDegrees = angle.value, modifier = marker)
        if (compact) return@Box
        Row(
            Modifier.wrapContentSize(unbounded = true).offset(y = (diameter / 2 + 11.dp) * if (labelAbove) -1 else 1)
                .dropShadow(labelShape, Shadow(radius = 6.dp, color = Color.Black.copy(alpha = 0.38f), offset = DpOffset(0.dp, 3.dp)))
                .clip(labelShape).background(CarLabelBackground).border(1.dp, accent.copy(alpha = if (selected || due || driving) 0.7f else 0.2f), labelShape)
                .padding(horizontal = 7.dp, vertical = 3.dp).clearAndSetSemantics {},
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            if (driving || due) Icon(if (driving) Icons.Filled.Navigation else Icons.Filled.LocalParking, null, tint = accent, modifier = Modifier.size(13.dp))
            Text(car.name, style = MaterialTheme.typography.labelMedium, color = Color.White, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.widthIn(max = 152.dp))
        }
    }
}

/** The road and the turntable share the same telemetry and Back gesture. */
@Composable
internal fun CarModelPage(car: HouseholdCar, now: Long, onClose: () -> Unit, modifier: Modifier = Modifier) {
    val driving = car.drivingNow(now)
    var street by rememberSaveable(car.id) { mutableStateOf(driving || car.parked != null) }
    val back = rememberPredictiveBack { onClose() }
    val model = remember(car.id, car.name) { carModelFor(car.id, car.name) }
    val description = stringResource(Res.string.household_cars_3d_description, car.name)
    Column(
        modifier
            .graphicsLayer {
                val scale = 1f - back.progress * 0.08f
                scaleX = scale
                scaleY = scale
                alpha = 1f - back.progress * 0.25f
            }
            // Keep taps in the gaps between controls from reaching the map or cards below.
            .pointerInput(Unit) {}
            .background(if (street) StreetGround else CarBackdrop)
            .testTag("cars_model_page"),
    ) {
        Box(Modifier.fillMaxWidth().weight(1f)) {
            if (street) {
                CarStreet(model, driving, Modifier.fillMaxSize().testTag("cars_model_street"))
            } else {
                CarViewer(
                    model,
                    Modifier.fillMaxSize().semantics { contentDescription = description }.testTag("cars_model_viewer"),
                )
            }
            Row(
                Modifier.fillMaxWidth().statusBarsPadding().padding(horizontal = 8.dp, vertical = 4.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                WithTooltip(stringResource(Res.string.common_back)) {
                    IconButton(onClick = onClose, modifier = Modifier.handCursor().testTag("cars_model_back")) {
                        Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = stringResource(Res.string.common_back), tint = Color.White)
                    }
                }
                Column(Modifier.weight(1f).padding(start = 4.dp)) {
                    Text(car.name, style = MaterialTheme.typography.titleLarge, color = Color.White)
                    Text(stringResource(model.descriptionKey()), style = MaterialTheme.typography.bodyMedium, color = Color.White.copy(alpha = 0.72f))
                }
            }
        }
        Column(
            Modifier.fillMaxWidth().padding(bottom = bottomNavClearance()).padding(horizontal = 16.dp, vertical = 10.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            if (street) {
                val live = car.live
                val spot = car.parked
                val status = when {
                    driving && live != null -> carTrip(live) ?: carWhereabouts(car)
                    spot != null -> parkingPlace(spot.street, spot.side)
                    car.lastSeen?.moving == true -> carSeen(car, now) ?: carWhereabouts(car)
                    else -> carWhereabouts(car)
                }
                Text(status, style = MaterialTheme.typography.titleMedium, color = Color.White, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis)
                live?.batteryPercent?.let { ChargeGauge(it) }
            } else {
                Text(stringResource(Res.string.household_cars_3d_hint), style = MaterialTheme.typography.labelMedium, color = Color.White.copy(alpha = 0.8f), textAlign = TextAlign.Center)
            }
            CameraSwitch(street, onSelect = { street = it })
        }
    }
}

@Composable
private fun CameraSwitch(street: Boolean, onSelect: (Boolean) -> Unit) {
    val shape = RoundedCornerShape(24.dp)
    Row(
        Modifier.padding(vertical = 6.dp)
            .dropShadow(shape, Shadow(radius = 12.dp, color = Color.Black.copy(alpha = 0.4f), offset = DpOffset(0.dp, 4.dp)))
            .background(CameraSwitchBackground, shape).border(1.dp, Color.White.copy(alpha = 0.16f), shape).padding(3.dp),
    ) {
        for (road in listOf(true, false)) {
            val active = street == road
            val tint = if (active) Color(0xFF102033) else Color(0xFFCDDBED)
            Row(
                Modifier.clip(shape).background(if (active) SelectedCameraBackground else Color.Transparent)
                    .handCursor().clickable(role = Role.Tab) { onSelect(road) }.semantics { selected = active }
                    .heightIn(min = 44.dp).padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(7.dp),
            ) {
                Icon(if (road) Icons.Filled.DirectionsCar else Icons.Filled.ViewInAr, null, tint = tint, modifier = Modifier.size(19.dp))
                Text(stringResource(if (road) Res.string.car_model_street else Res.string.car_model_studio), style = MaterialTheme.typography.labelLarge, color = tint)
            }
        }
    }
}

@Composable
private fun ChargeGauge(percent: Int) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Canvas(Modifier.size(104.dp, 8.dp)) {
            val step = size.width / CHARGE_SEGMENTS
            val fill = Brush.horizontalGradient(listOf(Color(0xFF64DDB3), Color(0xFF99EAFF)))
            repeat(CHARGE_SEGMENTS) { i ->
                val origin = Offset(step * i, 0f)
                val segment = Size(step * 0.74f, size.height)
                drawRect(Color.White.copy(alpha = 0.23f), origin, segment)
                val fraction = (percent * CHARGE_SEGMENTS / 100f - i).coerceIn(0f, 1f)
                drawRect(fill, origin, Size(segment.width * fraction, segment.height))
            }
        }
        Text(stringResource(Res.string.household_cars_battery, percent), style = MaterialTheme.typography.labelLarge, color = Color.White)
    }
}

private fun CarModel.descriptionKey(): StringResource = when (this) {
    CarModel.BLUE_PERFORMANCE -> Res.string.car_model_blue_performance
    CarModel.RED_LONG_RANGE -> Res.string.car_model_red_long_range
}

/**
 * One car: its name, where it is, the sign and its deadline at a curb, the trip and battery it
 * streamed, how long since Tesla saw it with its locks and Sentry, and directions there.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun CarCard(car: HouseholdCar, nowEpochSeconds: Long, units: WeatherUnits, selected: Boolean, onClick: () -> Unit, onShowModel: () -> Unit) {
    val uriHandler = LocalUriHandler.current
    val shape = RoundedCornerShape(16.dp)
    val parked = car.parked
    val live = car.live
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(shape)
            .background(if (selected) MaterialTheme.colorScheme.secondaryContainer else MaterialTheme.colorScheme.surfaceContainer)
            .clickable(onClickLabel = stringResource(Res.string.household_cars_select), onClick = onClick)
            .semantics { this.selected = selected }
            .padding(start = 16.dp, top = 12.dp, bottom = 12.dp, end = 8.dp)
            .testTag("cars_card_${car.id}"),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(car.name, style = MaterialTheme.typography.titleMedium, color = MaterialTheme.colorScheme.onSurface)
            Text(
                if (parked != null) parkingPlace(parked.street, parked.side) else carWhereabouts(car),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            val by = parked?.moveByEpochSeconds
            if (by != null) {
                Text(
                    if (by <= nowEpochSeconds) stringResource(Res.string.household_cars_move_now) else stringResource(Res.string.household_cars_move_by, parkingWhen(by, nowEpochSeconds)),
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.primary,
                )
                parkingReason(parked.note, parked.limitMinutes, parked.fromEpochSeconds, parked.untilEpochSeconds)?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            // A route the car has stopped streaming may be over: only while it streams.
            val streaming = live?.streaming(nowEpochSeconds) == true
            if (live != null && streaming) {
                carTrip(live)?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
            if (live != null) {
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    carBattery(live, units)?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    carCharging(live)?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.tertiary) }
                }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val label = MaterialTheme.typography.labelSmall
                val quiet = MaterialTheme.colorScheme.onSurfaceVariant
                // A car streaming now is where it says: a parked one streams its place only once it moves,
                // so "seen 3 hours ago" would read as stale beside it.
                if (streaming) {
                    Text(stringResource(Res.string.household_cars_live), style = label, color = MaterialTheme.colorScheme.primary)
                } else {
                    carSeen(car, nowEpochSeconds)?.let { Text(it, style = label, color = quiet) }
                    if (car.asleep) Text(stringResource(Res.string.household_cars_asleep), style = label, color = MaterialTheme.colorScheme.tertiary)
                }
                when (live?.locked) {
                    true -> Text(stringResource(Res.string.household_cars_locked), style = label, color = quiet)
                    false -> Text(stringResource(Res.string.household_cars_unlocked), style = label, color = MaterialTheme.colorScheme.error)
                    null -> Unit
                }
                if (live?.sentry == true) Text(stringResource(Res.string.household_cars_sentry), style = label, color = quiet)
                live?.insideCelsius?.let { Text(stringResource(Res.string.household_cars_inside, WeatherFormat.degrees(it, units)), style = label, color = quiet) }
            }
        }
        val latitude = car.latitude
        val longitude = car.longitude
        Spacer(Modifier.size(4.dp))
        Column(horizontalAlignment = Alignment.End) {
            val model = remember(car.id, car.name) { carModelFor(car.id, car.name) }
            val seeIt = stringResource(Res.string.household_cars_view_3d, car.name)
            CarPoster(
                model,
                Modifier
                    .padding(end = 4.dp)
                    .size(width = 120.dp, height = 76.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .handCursor()
                    .clickable(role = Role.Button, onClickLabel = seeIt, onClick = onShowModel)
                    .semantics { contentDescription = seeIt }
                    .testTag("cars_model_${car.id}"),
            )
            if (latitude != null && longitude != null) {
                TextButton(onClick = { runCatching { uriHandler.openUri("https://www.google.com/maps/search/?api=1&query=$latitude,$longitude") } }, modifier = Modifier.handCursor()) {
                    Text(stringResource(Res.string.parking_map_directions))
                }
            }
            TextButton(
                onClick = {
                    ChargingLink.show(car.id)
                    ShellCommands.send(ShellCommand.Open(InnerApp.CHARGING))
                },
                modifier = Modifier.handCursor().testTag("cars_charging_${car.id}"),
            ) {
                Text(stringResource(Res.string.household_cars_charging_costs))
            }
        }
    }
}

/** "72% · 215 mi", in the weather app's distance; null when the car hasn't said its battery. */
@Composable
private fun carBattery(live: CarLive, units: WeatherUnits): String? {
    val battery = live.batteryPercent ?: return null
    val miles = live.rangeMiles ?: return stringResource(Res.string.household_cars_battery, battery)
    return when (units.measures) {
        MeasureSystem.IMPERIAL -> stringResource(Res.string.household_cars_battery_miles, battery, miles.roundToInt())
        MeasureSystem.METRIC -> stringResource(Res.string.household_cars_battery_km, battery, (miles * KM_PER_MILE).roundToInt())
    }
}

/** Charging, how long until full, done, or plugged in and not charging; null when unplugged. */
@Composable
private fun carCharging(live: CarLive): String? = when (live.charging) {
    CarLive.Charging.CHARGING -> {
        val minutes = live.minutesToFull
        if (minutes != null) stringResource(Res.string.household_cars_charging_full_in, carDuration(minutes)) else stringResource(Res.string.household_cars_charging)
    }

    CarLive.Charging.COMPLETE -> stringResource(Res.string.household_cars_charged)

    CarLive.Charging.PLUGGED_IN -> stringResource(Res.string.household_cars_plugged_in)

    null -> null
}

/** Where the car is navigating to and how far off it is; null when it isn't navigating. */
@Composable
private fun carTrip(live: CarLive): String? {
    val destination = live.destination ?: return null
    val minutes = live.minutesToArrival ?: return stringResource(Res.string.household_cars_trip_no_eta, destination)
    return stringResource(Res.string.household_cars_trip, destination, carDuration(minutes))
}

@Composable
private fun carDuration(minutes: Int): String = if (minutes < 60) {
    stringResource(Res.string.household_cars_duration_minutes, minutes)
} else {
    stringResource(Res.string.household_cars_duration_hours, minutes / 60, minutes % 60)
}

private const val KM_PER_MILE = 1.609344
