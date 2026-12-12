package com.meticulouscreations.homesafe.data

import com.meticulouscreations.homesafe.PlatformContext

/**
 * A few plain preferences for a part of the app (the assistant's model, the maps' provider), and
 * a secret slot held the way the platform keeps secrets (the Android Keystore, the iOS Keychain).
 * Kept outside the database: none of it is worth a migration. The slot is no longer where API keys
 * live: they are in the household's key vault on the server (`HouseholdKeys`, docs/key-vault.md),
 * and the slot is only read to move a key an older build kept there into the vault, then cleared.
 * Each part has a store of its own ([ApiKeyStoreName]).
 */
interface ApiKeyStore {
    fun apiKey(): String?

    fun saveApiKey(key: String?)

    fun string(name: String): String?

    fun saveString(name: String, value: String?)
}

/**
 * Where a store is kept on the device: [name] names its preferences and the key that seals its
 * secret (and, on iOS, its Keychain service), [account] its Keychain entry. Changing either
 * loses what was saved under the old one.
 */
class ApiKeyStoreName(val name: String, val account: String) {
    companion object {
        val ASSISTANT = ApiKeyStoreName("assistant", "anthropic_api_key")
        val MAPS = ApiKeyStoreName("maps", "google_maps_api_key")

        /** The relay's linked cameras ([CameraLinksRepositoryImpl]): plain preferences only, its secret slot unused. */
        val CAMERAS = ApiKeyStoreName("cameras", "cameras_unused")
    }
}

expect fun createApiKeyStore(platformContext: PlatformContext, name: ApiKeyStoreName): ApiKeyStore

/** For tests and previews: forgets everything with the process. */
class InMemoryApiKeyStore(private var key: String? = null) : ApiKeyStore {
    private val values = HashMap<String, String>()

    override fun apiKey(): String? = key

    override fun saveApiKey(key: String?) {
        this.key = key
    }

    override fun string(name: String): String? = values[name]

    override fun saveString(name: String, value: String?) {
        if (value == null) values.remove(name) else values[name] = value
    }
}

/** The qualifiers the graph (`AppGraph`) provides each store under. */
const val ASSISTANT_KEYS = "assistantKeys"
const val MAPS_KEYS = "mapsKeys"
const val CAMERA_LINKS_STORE = "cameraLinksStore"
