package com.meticulouscreations.homesafe.domain.usecase

import com.meticulouscreations.homesafe.domain.model.CameraLinks
import com.meticulouscreations.homesafe.domain.repository.CameraLinksRepository
import dev.zacsweers.metro.Inject
import kotlinx.coroutines.flow.Flow

/** Which cameras see the same ground (see [CameraLinks]). */
@Inject
class ObserveCameraLinksUseCase(private val repository: CameraLinksRepository) {
    operator fun invoke(): Flow<CameraLinks> = repository.links
}

/** Asks the relay for its linked cameras again. */
@Inject
class RefreshCameraLinksUseCase(private val repository: CameraLinksRepository) {
    suspend operator fun invoke(): Result<Unit> = repository.refresh()
}
