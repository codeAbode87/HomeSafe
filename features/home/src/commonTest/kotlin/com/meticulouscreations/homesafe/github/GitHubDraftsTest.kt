package com.meticulouscreations.homesafe.github

import com.meticulouscreations.homesafe.assistant.AnthropicApi
import com.meticulouscreations.homesafe.assistant.AssistantModel
import com.meticulouscreations.homesafe.assistant.AssistantModelFamily
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.toByteArray
import io.ktor.http.HttpHeaders
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class GitHubDraftsTest {
    private val viewer = Author("owner")
    private val reader = Author("reader")
    private val asked = Post("1", "2026-01-01T02:00:00Z", reader, "| a | b |\n@owner, does it work on Linux?")
    private val question = Question("q", 12, "Help", "2026-01-01T01:00:00Z", reader, "Opening", Nodes(listOf(asked)), "Issue")
    private val answered = Question("a", 9, "Old", "2026-01-01T01:00:00Z", reader, "", Nodes(listOf(Post("v", "2026-01-01T01:30:00Z", viewer, "Yep, merged!"))), "Issue")
    private val inbox = Inbox(viewer, Repository(Nodes(listOf(question, answered)), Nodes()))
    private val draft = ReplyDraft("1", "Yes, it does.")

    @Test
    fun privateMessagesNeverBecomeDraftsOrVoiceSamples() {
        val thread = question.copy(kind = "Discussion", contributors = true)
        assertTrue(thread.needsReply(viewer.login))
        assertNull(thread.draftTarget(viewer.login))
        assertNull(thread.draftTarget(viewer.login, manual = true))
        val privateAnswer = thread.withReply(Post("private", asked.createdAt, viewer, "private sample"))
        val mixed = inbox.copy(contributorDiscussions = Nodes(listOf(privateAnswer)))
        val request = draftRequest(question, asked, mixed, "", "")
        assertFalse(request.contains("private sample"))
        assertTrue(request.contains("Yep, merged!"))
    }

    @Test
    fun aDraftIsForTheNewestPostAndGoesOnceAnswered() {
        val drafts = mapOf("q" to draft)
        assertEquals(draft, drafts.draftFor(question, "owner"))
        assertNull(drafts.draftFor(question, null))
        assertNull(drafts.draftFor(question.withReply(Post("2", "2026-01-01T03:00:00Z", reader)), "owner"))
        assertNull(drafts.draftFor(question.withReply(Post("2", "2026-01-01T03:00:00Z", viewer)), "owner"))
        assertEquals(draft, drafts.draftFor(question.withReply(Post("2", "2026-01-01T03:00:00Z", Author("ci", "Bot"))), "owner"))
    }

    @Test
    fun onlyADirectQuestionInTheLatestHumanPostQualifies() {
        fun comment(body: String) = question.copy(comments = Nodes(listOf(asked.copy(bodyText = body))))
        assertEquals(asked, question.draftTarget("OWNER"))
        assertEquals("1", comment("Does this work, @owner?").draftTarget(viewer.login)?.id)
        assertEquals("1", comment("@owner\nDoes `run` work？").draftTarget(viewer.login)?.id)
        val skipped = listOf(
            "Does it work?", "@owner thanks", "@owner-bot, why?", "@owner/team, why?", "mail@owner.com?",
            "Thanks @owner. @other, why?", "@owner see https://example.org/?q=1", "> @owner, why?",
            "    @owner why?", "`@owner` why?", "```kt\n@owner why?\n```", "<!-- @owner why? -->",
        )
        for (body in skipped) {
            val thread = comment(body)
            assertNull(thread.draftTarget(viewer.login), body)
            assertEquals("1", thread.draftTarget(viewer.login, manual = true)?.id, body)
        }
        val newer = asked.copy(id = "2", createdAt = "2026-01-01T03:00:00Z", bodyText = "Never mind")
        assertNull(question.withReply(newer).draftTarget(viewer.login))
        assertEquals(asked, question.withReply(newer.copy(author = Author("ci", "Bot"))).draftTarget(viewer.login))
        assertNull(question.draftTarget(null))
        assertNull(question.draftTarget("READER"))
        assertNull(comment("@owner, can you help?").draftTarget("someone-else"))
        assertNull(answered.draftTarget(viewer.login, manual = true))
    }

    @Test
    fun openingsAndReviewsStayManualEvenWhenTagged() {
        val issue = question.copy(bodyText = asked.bodyText, comments = Nodes())
        val pr = issue.copy(kind = "PullRequest")
        val review = pr.copy(reviews = Nodes(listOf(asked.copy(state = "COMMENTED"))))
        val inline = pr.copy(reviewThreads = Nodes(listOf(ReviewThread("r", "Main.kt", comments = Nodes(listOf(asked))))))
        for (thread in listOf(issue, pr, review, inline)) {
            assertTrue(thread.needsReply(viewer.login))
            assertNull(thread.draftTarget(viewer.login))
            assertEquals(thread.latestPost, thread.draftTarget(viewer.login, manual = true))
        }
        assertEquals("r", inline.draftTarget(viewer.login, manual = true)?.reviewId)
        assertEquals(asked, pr.withReply(asked).draftTarget(viewer.login))
        assertEquals(issue.id, issue.copy(kind = "Discussion").draftTarget(viewer.login)?.id)
    }

    @Test
    fun rechecksMarkdownBeforeCallingClaudeAndAllowsAnExplicitDraft() = runTest {
        val quoted = question.copy(comments = Nodes(listOf(asked.copy(body = "> @owner, why?"))))
        val github = MockEngine { respond(gitHubAnswer(it.body.toByteArray().decodeToString(), quoted)) }
        val claude = MockEngine { respond(text("<reply>Yes, it does.</reply>")) }
        val drafter = GitHubDrafter(GitHub(HttpClient(github), "token"), AnthropicApi(HttpClient(claude)))
        val model = AssistantModel.fallback(AssistantModelFamily.Opus)
        assertNull(drafter.draft("sk-test", model, question, inbox))
        assertEquals(1, github.requestHistory.size)
        assertTrue(claude.requestHistory.isEmpty())
        assertEquals(draft, drafter.draft("sk-test", model, question, inbox, manual = true))
        assertEquals(1, claude.requestHistory.size)
    }

    @Test
    fun keepsTheNewestDrafts() {
        val many = (1..80).fold(emptyMap<String, ReplyDraft>()) { kept, id -> kept.with("$id", draft) }.with("30", draft)
        assertEquals(60, many.size)
        assertEquals("30", many.keys.last())
        assertFalse("20" in many)
    }

    @Test
    fun theRequestCarriesTheThreadAndTheOwnersVoice() {
        val request = draftRequest(question, asked, inbox, "PullRequest #13", "Latest release: v1")
        for (part in listOf("| a | b |", "Opening", "Yep, merged!", "PullRequest #13", "Latest release: v1", "Write the reply to @reader's post of 2026-01-01T02:00:00Z.")) {
            assertTrue(part in request, part)
        }
    }

    @Test
    fun aLongThreadLosesItsMiddleNotItsEnds() {
        val posts = List(20) { Post("p$it", "2026-01-02T00:00:${10 + it}Z", reader, "post$it " + "x".repeat(7_000)) }
        val request = draftRequest(question.copy(comments = Nodes(posts)), posts.last(), inbox, "", "")
        assertTrue("Opening" in request && "post19 " in request && "earlier posts left out" in request)
        assertFalse("post0 " in request)
        assertTrue(request.length < 65_000)
    }

    @Test
    fun onlyWhatIsBetweenTheTagsIsTheReply() {
        fun message(text: String) = Json.parseToJsonElement("""{"content":[{"type":"thinking","thinking":""},{"type":"text","text":"$text"}]}""") as JsonObject
        assertEquals("Yes.", replyIn(message("Here you go: <reply> Yes. </reply> Hope it helps")))
        assertNull(replyIn(message("I can't help with that")))
        assertNull(replyIn(message("<reply>  </reply>")))
        assertNull(replyIn(message("<reply>Cut o")))
    }

    @Test
    fun readsTheRepositoryThenDraftsForTheThreadAsItStands() = runTest {
        val sent = mutableListOf<String>()
        val turns = ArrayDeque(listOf(toolCall("AGENTS.md"), text("<reply>Yes, since #13.</reply>")))
        val claude = MockEngine { request ->
            sent += request.body.toByteArray().decodeToString()
            respond(turns.removeFirst())
        }
        val gitHub = MockEngine { respond(gitHubAnswer(it.body.toByteArray().decodeToString(), question)) }
        val result = GitHubDrafter(GitHub(HttpClient(gitHub), "token"), AnthropicApi(HttpClient(claude)))
            .draft("sk-test", AssistantModel.fallback(AssistantModelFamily.Opus), question, inbox)
        assertEquals(ReplyDraft("1", "Yes, since #13."), result)
        assertTrue("Runs on Linux" in sent.last())
        assertTrue("PullRequest #13 MERGED" in sent.first())
        // A result from another repository is left out, and the GitHub token stays with GitHub.
        assertFalse("elsewhere" in sent.first() || "unrelated" in sent.first())
        assertFalse(sent.any { "Bearer" in it || "sk-test" in it })
        assertTrue(claude.requestHistory.none { HttpHeaders.Authorization in it.headers })
        // Reading is all it did there.
        assertTrue(gitHub.requestHistory.none { "mutation" in it.body.toByteArray().decodeToString() })
    }

    @Test
    fun noReplyOwedMeansNoDraftAndAnAnswerWithoutOneFails() = runTest {
        val now = question.withReply(Post("2", "2026-01-01T03:00:00Z", viewer, "Done"))
        val claude = MockEngine { respond(text("Sorry")) }
        fun drafter(thread: Question) =
            GitHubDrafter(GitHub(HttpClient(MockEngine { respond(gitHubAnswer(it.body.toByteArray().decodeToString(), thread)) }), "token"), AnthropicApi(HttpClient(claude)))
        val model = AssistantModel.fallback(AssistantModelFamily.Opus)
        assertNull(drafter(now).draft("sk-test", model, question, inbox))
        assertTrue(claude.requestHistory.isEmpty())
        // A draft kept for the post GitHub shows now is used before Claude is asked.
        assertEquals(draft, drafter(question).draft("sk-test", model, question, inbox) { post -> draft.takeIf { it.postId == post.id } })
        assertTrue(claude.requestHistory.isEmpty())
        assertFailsWith<NoDraftException> { drafter(question).draft("sk-test", model, question, inbox) }
    }

    @Test
    fun findsLinesInALongFile() {
        val text = (1..100).joinToString("\n") { if (it == 20 || it == 80) "WebView $it" else "line $it" }
        val found = linesAround(text, "webview")
        assertTrue("20: WebView 20" in found && "80: WebView 80" in found && "\n…\n" in found)
        assertFalse("50: " in found)
        assertTrue("isn't in it" in linesAround(text, "missing"))
    }

    private fun gitHubAnswer(body: String, thread: Question): String {
        val payload = Json.parseToJsonElement(body).jsonObject
        val query = payload.getValue("query").jsonPrimitive.content
        fun pr(repository: String, title: String, body: String = "Fixes #12.") =
            """{"__typename":"PullRequest","number":13,"title":"$title","state":"MERGED","createdAt":"2026","bodyText":"$body","author":null,"repository":{"nameWithOwner":"$repository"}}"""
        return when {
            "search(" in query -> """{"data":{"search":{"nodes":[${pr("aglose/apksim", "Linux")},${pr("other/repo", "elsewhere")},${pr("aglose/apksim", "unrelated", "12 frames, see #123")}]}}}"""
            "latestRelease" in query -> """{"data":{"repository":{"latestRelease":null,"pullRequests":{"nodes":[]}}}}"""
            "object(" in query -> """{"data":{"repository":{"object":{"text":"Runs on Linux"}}}}"""
            else -> """{"data":{"repository":{"issue":${Json.encodeToString(thread)}}}}"""
        }
    }

    private fun stream(block: String, delta: String, stop: String) = """
        data: {"type":"message_start","message":{"model":"claude-opus-5-5"}}
        data: {"type":"content_block_start","index":0,"content_block":$block}
        data: {"type":"content_block_delta","index":0,"delta":$delta}
        data: {"type":"content_block_stop","index":0}
        data: {"type":"message_delta","delta":{"stop_reason":"$stop"}}
        data: {"type":"message_stop"}
    """.trimIndent() + "\n"

    private fun text(text: String) = stream("""{"type":"text","text":""}""", """{"type":"text_delta","text":"$text"}""", "end_turn")

    private fun toolCall(path: String) =
        stream("""{"type":"tool_use","id":"t","name":"read_repository","input":{}}""", """{"type":"input_json_delta","partial_json":"{\"path\":\"$path\"}"}""", "tool_use")
}
