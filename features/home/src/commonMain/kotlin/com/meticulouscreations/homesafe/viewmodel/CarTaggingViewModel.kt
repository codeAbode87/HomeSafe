package com.meticulouscreations.homesafe.viewmodel

import androidx.compose.runtime.Immutable
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import com.meticulouscreations.homesafe.domain.model.ClassifierDataset
import com.meticulouscreations.homesafe.domain.model.ClassifierModel
import com.meticulouscreations.homesafe.domain.model.SeenBox
import com.meticulouscreations.homesafe.domain.model.TrackedObject
import com.meticulouscreations.homesafe.domain.model.carClassifier
import com.meticulouscreations.homesafe.domain.model.contains
import com.meticulouscreations.homesafe.domain.model.isTaggable
import com.meticulouscreations.homesafe.domain.model.jpegSize
import com.meticulouscreations.homesafe.domain.model.subLabelDisplayName
import com.meticulouscreations.homesafe.domain.model.trackedObjectAt
import com.meticulouscreations.homesafe.domain.usecase.CarTag
import com.meticulouscreations.homesafe.domain.usecase.GetCameraFrameUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetClassifierDatasetUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetClassifierModelsUseCase
import com.meticulouscreations.homesafe.domain.usecase.GetTrackedObjectsUseCase
import com.meticulouscreations.homesafe.domain.usecase.TagCarUseCase
import com.meticulouscreations.homesafe.text.UiText
import com.meticulouscreations.homesafe.text.userMessage
import dev.zacsweers.metro.AppScope
import dev.zacsweers.metro.Assisted
import dev.zacsweers.metro.AssistedFactory
import dev.zacsweers.metro.AssistedInject
import dev.zacsweers.metro.ContributesIntoMap
import dev.zacsweers.metrox.viewmodel.ManualViewModelAssistedFactory
import dev.zacsweers.metrox.viewmodel.ManualViewModelAssistedFactoryKey
import homesafe.shared.generated.resources.Res
import homesafe.shared.generated.resources.cars_load_camera_failed
import homesafe.shared.generated.resources.cars_load_classifiers_failed
import homesafe.shared.generated.resources.cars_load_known_cars_failed
import homesafe.shared.generated.resources.cars_no_car_classifier
import homesafe.shared.generated.resources.cars_retraining
import homesafe.shared.generated.resources.cars_saved_for_training
import homesafe.shared.generated.resources.cars_sighting_cleared
import homesafe.shared.generated.resources.cars_sighting_rename_failed
import homesafe.shared.generated.resources.cars_sighting_renamed
import homesafe.shared.generated.resources.cars_sighting_untracked
import homesafe.shared.generated.resources.cars_tag_failed
import homesafe.shared.generated.resources.cars_tagged
import homesafe.shared.generated.resources.cars_tagged_not_ours
import homesafe.shared.generated.resources.cars_unreadable_frame
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch

/**
 * The frame a car is tagged on. Compared by identity: a fresh frame is a different picture even
 * when the bytes happen to match, and comparing bytes on every state update would be waste.
 */
@Immutable
class CameraFrame(val jpeg: ByteArray, val width: Int, val height: Int)

@Immutable
data class CarTaggingUiState(
    /** The launch of the screen this state belongs to (see [CarTaggingViewModel.open]); null before the first. */
    val launch: Long? = null,
    val isLoading: Boolean = true,
    val loadError: UiText? = null,
    /** The classifier a tag teaches: the server's first enabled one that runs on cars. */
    val modelName: String? = null,
    /** What can be tagged: the model's categories, `none` ("Not ours") last. */
    val categories: List<String> = emptyList(),
    val frame: CameraFrame? = null,
    /** The cars Frigate is tracking on [frame], with their boxes and what it calls them now. */
    val trackedCars: List<TrackedObject> = emptyList(),
    /** The car being tagged: a tracked car's box, or a rectangle the person drew. */
    val selection: SeenBox? = null,
    /** The tracked car [selection] is about, when there is one; naming it is what puts it in view. */
    val selectedEventId: String? = null,
    val isSaving: Boolean = false,
    /** What the last tag did, or why it failed. */
    val notice: UiText? = null,
    val noticeIsError: Boolean = false,
) {
    val selectedCar: TrackedObject? get() = selectedEventId?.let { id -> trackedCars.firstOrNull { it.eventId == id } }
}

/**
 * Tagging a car on a live camera by hand (see [com.meticulouscreations.homesafe.domain.model.CarTagging]).
 * The screen freezes one frame — boxing a car on moving video is a game nobody wins — along with
 * what Frigate is tracking on it, so the boxes drawn over the picture are where the cars were on
 * that very frame. A new frame is on request, and after every tag, so the name just given shows
 * up on its box.
 */
@AssistedInject
class CarTaggingViewModel(
    @Assisted private val cameraName: String,
    private val getClassifierModelsUseCase: GetClassifierModelsUseCase,
    private val getClassifierDatasetUseCase: GetClassifierDatasetUseCase,
    private val getCameraFrameUseCase: GetCameraFrameUseCase,
    private val getTrackedObjectsUseCase: GetTrackedObjectsUseCase,
    private val tagCarUseCase: TagCarUseCase,
) : ViewModel() {

    @AssistedFactory
    @ManualViewModelAssistedFactoryKey
    @ContributesIntoMap(AppScope::class)
    interface Factory : ManualViewModelAssistedFactory {
        fun create(cameraName: String): CarTaggingViewModel
    }

    private val _uiState = MutableStateFlow(CarTaggingUiState())
    val uiState: StateFlow<CarTaggingUiState> = _uiState.asStateFlow()

    private var model: ClassifierModel? = null
    private var loadJob: Job? = null
    private var tagJob: Job? = null

    /**
     * A launch of the screen: everything from scratch, the classifier and its categories, a frame
     * and what's tracked on it, and nothing kept from the last time it was open. This view model
     * outlives the screen (the shell keeps it per camera), so a reopened screen used to show the
     * frame, boxes and choice it was left on. The same [launch] again, the screen recreated on
     * rotation, keeps what's there.
     */
    fun open(launch: Long) {
        if (_uiState.value.launch == launch) return
        loadJob?.cancel()
        tagJob?.cancel()
        model = null
        _uiState.value = CarTaggingUiState(launch = launch)
        load()
    }

    /** The classifier and its categories (once a launch), then a frame and what's tracked on it. */
    fun load() {
        loadJob?.cancel()
        val launch = _uiState.value.launch
        _uiState.update { it.copy(isLoading = it.frame == null, loadError = null) }
        loadJob = viewModelScope.launch {
            val model = model ?: run {
                val models = getClassifierModelsUseCase().getOrElse { e -> return@launch fail(launch, e.userMessage(Res.string.cars_load_classifiers_failed)) }
                models.carClassifier()
                    ?: return@launch fail(launch, UiText.of(Res.string.cars_no_car_classifier))
            }
            if (_uiState.value.launch != launch) return@launch
            this@CarTaggingViewModel.model = model
            if (_uiState.value.categories.isEmpty()) {
                val dataset = getClassifierDatasetUseCase(model.name).getOrElse { e -> return@launch fail(launch, e.userMessage(Res.string.cars_load_known_cars_failed)) }
                updateFor(launch) { it.copy(modelName = model.name, categories = dataset.categories) }
            }
            refreshFrame(model, launch)
        }
    }

    /** A fresh frame and fresh boxes; the current selection goes, since it was drawn on the old picture. */
    fun refresh() {
        val model = model ?: return load()
        loadJob?.cancel()
        val launch = _uiState.value.launch
        loadJob = viewModelScope.launch { refreshFrame(model, launch) }
    }

    /** A tap on the frame ([x], [y] in fractions): picks the smallest tracked car under it, or clears the selection. */
    fun tapAt(x: Double, y: Double) {
        val car = _uiState.value.trackedCars
            .filter { it.box?.contains(x, y) == true }
            .minByOrNull {
                val b = it.box!!
                b.width * b.height
            }
        _uiState.update { it.copy(selection = car?.box, selectedEventId = car?.eventId, notice = null) }
    }

    /** A rectangle dragged round a car; it is about whichever tracked car it overlaps enough. Too small to be a car, it's ignored. */
    fun drawBox(box: SeenBox) {
        if (!box.isTaggable) return
        val car = _uiState.value.trackedCars.trackedObjectAt(box)
        _uiState.update { it.copy(selection = box, selectedEventId = car?.eventId, notice = null) }
    }

    fun clearSelection() = _uiState.update { it.copy(selection = null, selectedEventId = null) }

    /** Tags the selected car as [category]; see [TagCarUseCase]. */
    fun tag(category: String) {
        val state = _uiState.value
        val model = model ?: return
        val frame = state.frame ?: return
        val box = state.selection ?: return
        if (state.isSaving) return
        val launch = state.launch
        _uiState.update { it.copy(isSaving = true, notice = null) }
        tagJob = viewModelScope.launch {
            tagCarUseCase(CarTag(model.name, category, frame.jpeg, box, state.selectedEventId))
                .onSuccess { outcome ->
                    val sighting = UiText.of(
                        when {
                            state.selectedEventId == null -> Res.string.cars_sighting_untracked
                            !outcome.namedTrackedCar -> Res.string.cars_sighting_rename_failed
                            category == NONE -> Res.string.cars_sighting_cleared
                            else -> Res.string.cars_sighting_renamed
                        },
                    )
                    val training = UiText.of(if (outcome.trainingStarted) Res.string.cars_retraining else Res.string.cars_saved_for_training)
                    val notice = if (category == NONE) {
                        UiText.of(Res.string.cars_tagged_not_ours, sighting, training)
                    } else {
                        UiText.of(Res.string.cars_tagged, subLabelDisplayName(category), sighting, training)
                    }
                    updateFor(launch) {
                        it.copy(isSaving = false, notice = notice, noticeIsError = false, selection = null, selectedEventId = null)
                    }
                    // The frame again, so the name just given shows on the car's box.
                    refreshFrame(model, launch, keepNotice = true)
                }
                .onFailure { e ->
                    updateFor(launch) { it.copy(isSaving = false, notice = e.userMessage(Res.string.cars_tag_failed), noticeIsError = true) }
                }
        }
    }

    private suspend fun refreshFrame(model: ClassifierModel, launch: Long?, keepNotice: Boolean = false) {
        val (frameResult, trackedResult) = coroutineScope {
            val frame = async { getCameraFrameUseCase(cameraName) }
            val tracked = async { getTrackedObjectsUseCase(cameraName) }
            frame.await() to tracked.await()
        }
        val jpeg = frameResult.getOrElse { e -> return fail(launch, e.userMessage(Res.string.cars_load_camera_failed)) }
        val (width, height) = jpegSize(jpeg) ?: return fail(launch, UiText.of(Res.string.cars_unreadable_frame))
        // A failed read of the tracked cars still leaves a frame to draw a rectangle on.
        val cars = trackedResult.getOrElse { emptyList() }.filter { it.label in model.objects && it.box != null }
        updateFor(launch) {
            it.copy(
                isLoading = false,
                loadError = null,
                modelName = model.name,
                frame = CameraFrame(jpeg, width, height),
                trackedCars = cars,
                selection = null,
                selectedEventId = null,
                notice = if (keepNotice) it.notice else null,
            )
        }
    }

    /** With a frame already up, a failed reload is a notice over it rather than an error in place of it. */
    private fun fail(launch: Long?, message: UiText) = updateFor(launch) {
        if (it.frame != null) it.copy(isLoading = false, notice = message, noticeIsError = true) else it.copy(isLoading = false, loadError = message)
    }

    /**
     * [change], but only while the state is still [launch]'s. A job from a launch since replaced is
     * cancelled, yet can still land: the repositories catch the cancellation as a failed result, and
     * its error or old frame would otherwise overwrite the new launch.
     */
    private inline fun updateFor(launch: Long?, change: (CarTaggingUiState) -> CarTaggingUiState) =
        _uiState.update { if (it.launch == launch) change(it) else it }

    private companion object {
        const val NONE = ClassifierDataset.NONE_CATEGORY
    }
}
