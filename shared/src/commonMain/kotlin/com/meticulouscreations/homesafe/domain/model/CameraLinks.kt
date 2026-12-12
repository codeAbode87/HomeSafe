package com.meticulouscreations.homesafe.domain.model

/**
 * Cameras that look at the same ground, as the push relay is told (`LINKED_CAMERAS` in
 * relay/relay.py, answered at `GET /cameras/links`): the Front Yard and the Front Door see the
 * same walk up to the house. A person who crosses from one to the other is one visit, in the feed
 * ([groupIntoVisits]) as in the notifications. Each group is camera names (Frigate's keys).
 */
data class CameraLinks(val groups: List<List<String>>) {
    /** Two different cameras in one group. */
    fun linked(a: String, b: String): Boolean = a != b && groups.any { a in it && b in it }

    companion object {
        /** Nothing linked: every camera's visits are its own, as before the relay knew of links. */
        val NONE = CameraLinks(emptyList())
    }
}
