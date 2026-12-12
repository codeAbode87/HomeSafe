package com.meticulouscreations.homesafe.domain.repository

import com.meticulouscreations.homesafe.domain.model.CameraLinks
import kotlinx.coroutines.flow.Flow

/** The current server's linked cameras (see [CameraLinks]), as its push relay last said. */
interface CameraLinksRepository {
    /** The current server's links: what its relay last answered, kept across launches; [CameraLinks.NONE] until it has. */
    val links: Flow<CameraLinks>

    /** Asks the relay again. A relay that predates links answers none. */
    suspend fun refresh(): Result<Unit>
}
