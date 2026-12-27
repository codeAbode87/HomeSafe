package com.meticulouscreations.homesafe.github

import android.content.Context
import com.meticulouscreations.homesafe.PlatformContext
import com.meticulouscreations.homesafe.assistant.AnthropicApi
import com.meticulouscreations.homesafe.assistant.AssistantAgent
import com.meticulouscreations.homesafe.assistant.assistantHttpClient
import com.meticulouscreations.homesafe.assistant.savedModel
import com.meticulouscreations.homesafe.data.ApiKeyStoreName
import com.meticulouscreations.homesafe.data.SignedInKeys
import com.meticulouscreations.homesafe.data.createApiKeyStore
import com.meticulouscreations.homesafe.vault.HouseholdKeys
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.serialization.json.Json
import java.util.concurrent.ConcurrentHashMap

/** The replies Claude suggests, kept on the phone with the key and the switch for them; [gitHub] has the account they are for. */
internal class GitHubDraftStore(private val context: Context, private val gitHub: GitHubStore) {
    private val prefs = createApiKeyStore(PlatformContext(context), ApiKeyStoreName("github_drafts", "claude_key"))

    var on: Boolean
        get() = prefs.string("off") != "true"
        set(on) {
            prefs.saveString("off", if (on) null else "true")
            if (!on) stop()
        }

    val hasKey get() = prefs.apiKey() != null

    fun saveKey(key: String?) = prefs.saveApiKey(key)

    /** This phone's own key for drafts, or the household's while the app is signed in, which is never copied here. */
    fun key(): String? = prefs.apiKey() ?: SignedInKeys.current(HouseholdKeys.ANTHROPIC)

    fun all(): Map<String, ReplyDraft> = prefs.string("drafts")?.let { runCatching { Json.decodeFromString<Map<String, ReplyDraft>>(it) }.getOrNull() }.orEmpty()

    fun clear() {
        stop()
        prefs.saveString("drafts", null)
        saveKey(null)
    }

    /**
     * Drafts a reply to [question] and keeps it, unless one is kept already and it isn't wanted
     * [again]. It runs for the app rather than for whoever asked, one at a time: the inbox, an open
     * thread and the background check can all want the same one, a rotation or a refresh asks anew,
     * and each is paid for. Asking for one being written waits for it.
     */
    suspend fun draft(question: Question, inbox: Inbox?, again: Boolean = false): ReplyDraft? {
        val writing = synchronized(running) {
            running[question.id]?.takeIf { it.isActive }
                ?: background.async { oneAtATime.withLock { write(question, inbox, again) } }.also { running[question.id] = it }
        }
        return writing.await()
    }

    fun isDrafting(question: Question) = synchronized(running) { running[question.id]?.isActive == true }

    private fun stop() = synchronized(running) {
        running.values.forEach { it.cancel() }
        running.clear()
    }

    private suspend fun write(question: Question, inbox: Inbox?, again: Boolean): ReplyDraft? {
        val key = key()
        val token = gitHub.token()
        if (!on || key == null || token == null) return null
        val model = createApiKeyStore(PlatformContext(context), ApiKeyStoreName.ASSISTANT).savedModel()
        val draft = gitHubClient().use { client ->
            assistantHttpClient().use { claude ->
                val api = GitHub(client, token)
                try {
                    GitHubDrafter(api, AnthropicApi(claude)).draft(key, model, question, inbox ?: api.inbox()) { post ->
                        if (again) null else keptFor(question, post)
                    }
                } catch (none: NoDraftException) {
                    failed += none.postId
                    throw none
                }
            }
        }
        // Disconnected, or connected as someone else, while Claude was writing.
        if (draft == null || gitHub.token() != token) return null
        prefs.saveString("drafts", Json.encodeToString(all().with(question.id, draft)))
        return draft
    }

    private fun keptFor(question: Question, post: Post): ReplyDraft? {
        if (post.id in failed) throw NoDraftException(post.id, AssistantAgent.Ending.Refused)
        return all()[question.id]?.takeIf { it.postId == post.id }
    }

    private companion object {
        val oneAtATime = Mutex()
        val background = CoroutineScope(SupervisorJob() + Dispatchers.Default)
        val running = mutableMapOf<String, Deferred<ReplyDraft?>>()

        /** Posts Claude gave no reply to, so only the person asking tries them again while the app runs. */
        val failed: MutableSet<String> = ConcurrentHashMap.newKeySet()
    }
}
