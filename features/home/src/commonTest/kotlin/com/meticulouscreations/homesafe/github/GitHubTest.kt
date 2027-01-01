package com.meticulouscreations.homesafe.github

import androidx.compose.ui.graphics.Color
import io.ktor.client.HttpClient
import io.ktor.client.engine.mock.MockEngine
import io.ktor.client.engine.mock.respond
import io.ktor.client.engine.mock.toByteArray
import io.ktor.http.HttpHeaders
import io.ktor.http.HttpStatusCode
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertTrue

class GitHubTest {
    private val viewer = Author("owner")
    private val author = Author("reader")
    private val original = Question("q", 12, "Help", "2026-01-01T01:00:00Z", author, comments = Nodes(), kind = "Issue")
    private val later = "2026-01-01T02:00:00Z"

    private fun inbox(vararg posts: Post) = Inbox(viewer, Repository(Nodes(listOf(original.copy(comments = Nodes(posts.toList())))), Nodes()))

    @Test
    fun quietFirstRunAndNoRepeatAfterRestart() {
        assertTrue(inbox().alertsSince(null).isEmpty())
        val next = inbox(Post("1", later, author))
        val cursor = Cursor.after(inbox())
        assertEquals("1", next.alertsSince(cursor).single().second.id)
        val saved = Json.encodeToString(Cursor.after(next, cursor))
        assertTrue(next.alertsSince(Json.decodeFromString<Cursor>(saved)).isEmpty())
        val simultaneous = inbox(Post("1", later, author), Post("2", later, author))
        assertEquals("2", simultaneous.alertsSince(Cursor.after(next)).single().second.id)
    }

    @Test
    fun ignoresSelfAndBotsAndFindsNestedReplies() {
        val cursor = Cursor.after(inbox())
        val self = Post("1", later, viewer)
        val bot = Post("2", later, Author("robot", "Bot"))
        assertTrue(inbox(self, bot).alertsSince(cursor).isEmpty())
        val nested = self.copy(replies = Nodes(listOf(Post("3", later, author))))
        assertEquals("3", inbox(nested, bot).alertsSince(cursor).single().second.id)
    }

    @Test
    fun newThreadsAndCommentsGroupByThreadAndDoNotRollBack() {
        val cursor = Cursor.after(inbox())
        val discussion = original.copy(id = "d", number = 13, kind = "Discussion", createdAt = later)
        val both = Inbox(viewer, Repository(inbox(Post("1", later, author), Post("2", later, author)).repository.issues, Nodes(listOf(discussion))))
        assertEquals(setOf("q", "d"), both.alertsSince(cursor).map { it.first.id }.toSet())
        val next = Cursor.after(both, cursor)
        assertEquals(next, Cursor.after(inbox(), next))
    }

    @Test
    fun readsIssueAndDiscussionAndUsesDistinctMutationsWithVariables() = runTest {
        val text = "Try \"--headless\"\nwith a second line"
        val issue = Json.encodeToString(original)
        val discussion = Json.encodeToString(original.copy(id = "d", kind = "Discussion", number = 13))
        val posted = Json.encodeToString(Post("sent", later, viewer, text))
        val engine = MockEngine { request ->
            assertEquals("https://api.github.com/graphql", request.url.toString())
            assertEquals("Bearer test", request.headers[HttpHeaders.Authorization])
            val payload = Json.parseToJsonElement(request.body.toByteArray().decodeToString()).jsonObject
            val query = payload.getValue("query").jsonPrimitive.content
            val vars = payload.getValue("variables").jsonObject
            if (query.contains("apksim-contributors")) {
                respond("""{"errors":[{"type":"NOT_FOUND"}],"data":{"repository":null}}""")
            } else if (query.startsWith("mutation")) {
                assertFalse(query.contains(text))
                assertEquals(text, vars.getValue("body").jsonPrimitive.content)
                if (query.contains("addDiscussionComment")) {
                    assertEquals("d", vars.getValue("id").jsonPrimitive.content)
                    respond("""{"data":{"addDiscussionComment":{"comment":$posted}}}""")
                } else {
                    assertTrue(query.contains("addComment"))
                    assertEquals("q", vars.getValue("id").jsonPrimitive.content)
                    respond("""{"data":{"addComment":{"commentEdge":{"node":$posted}}}}""")
                }
            } else {
                assertTrue(query.contains("owner:\"aglose\",name:\"apksim\""))
                when (vars["number"]?.jsonPrimitive?.content) {
                    "12" -> respond("""{"data":{"repository":{"issue":$issue}}}""")
                    "13" -> respond("""{"data":{"repository":{"discussion":$discussion}}}""")
                    else -> respond("""{"data":{"viewer":{"login":"owner"},"repository":{"issues":{"nodes":[$issue]},"discussions":{"nodes":[$discussion]}}}}""")
                }
            }
        }
        HttpClient(engine).use { client ->
            val github = GitHub(client, "test")
            val questions = github.inbox().questions
            assertEquals(2, questions.size)
            for (q in questions) {
                val thread = github.thread(q.number, q.kind)
                assertEquals(q, thread)
                assertEquals(text, github.reply(thread, text).bodyText)
            }
            assertFailsWith<IllegalArgumentException> { github.reply(original, "  ") }
        }
    }

    @Test
    fun privateDiscussionHasItsOwnAlertLinkAndReplyTarget() = runTest {
        val public = original.copy(kind = "Discussion", author = viewer)
        val reply = Post("nested", later, author, "Will the command change?")
        val comment = Post("parent", original.createdAt, viewer, replies = Nodes(listOf(reply)))
        val privateThread = public.copy(id = "private", comments = Nodes(listOf(comment)))
        val wire = Json.encodeToString(privateThread)
        val posted = Post("posted", "2026-01-01T03:00:00Z", viewer, "No")
        val engine = MockEngine { request ->
            val payload = Json.parseToJsonElement(request.body.toByteArray().decodeToString()).jsonObject
            val query = payload.getValue("query").jsonPrimitive.content
            val vars = payload.getValue("variables").jsonObject
            when {
                query.contains("addDiscussionComment") -> {
                    assertEquals("private", vars.getValue("id").jsonPrimitive.content)
                    assertEquals(posted.bodyText, vars.getValue("body").jsonPrimitive.content)
                    respond("""{"data":{"addDiscussionComment":{"comment":${Json.encodeToString(posted)}}}}""")
                }

                query.contains("apksim-contributors") -> {
                    assertTrue(query.contains("replies("))
                    if (query.contains("discussion(number:")) {
                        assertEquals("12", vars.getValue("number").jsonPrimitive.content)
                        respond("""{"data":{"repository":{"isPrivate":true,"discussion":$wire}}}""")
                    } else {
                        respond("""{"data":{"repository":{"isPrivate":true,"discussions":{"nodes":[$wire]}}}}""")
                    }
                }

                else -> respond("""{"data":${Json.encodeToString(Inbox(viewer, Repository(Nodes(), Nodes(listOf(public)))))}}""")
            }
        }
        HttpClient(engine).use { client ->
            val github = GitHub(client, "test")
            val combined = github.inbox()
            assertEquals(2, combined.questions.size)
            val (question, latest) = combined.alertsSince(Cursor.after(inbox())).single()
            assertEquals(reply, latest)
            assertTrue(question.contributors)
            assertEquals("https://github.com/aglose/apksim-contributors/discussions/12", question.url)
            assertTrue(question.noticeId != public.noticeId && question.noticeId != original.noticeId)
            val loaded = github.thread(question.number, question.kind, question.contributors)
            assertEquals(question, loaded)
            assertEquals(posted, github.reply(loaded, posted.bodyText))
            assertFailsWith<IllegalArgumentException> { github.thread(12, "Issue", contributors = true) }
        }
    }

    @Test
    fun publicProgressDoesNotHidePrivateRepliesAfterAnOutage() {
        val question = original.copy(id = "d", kind = "Discussion", author = viewer, contributors = true)
        val first = inbox().copy(contributorDiscussions = Nodes(listOf(question)))
        val before = Cursor.after(first)
        val advanced = inbox(Post("newer", "2026-01-01T03:00:00Z", author))
        val saved = Json.encodeToString(Cursor.after(advanced, before))
        val restored = Json.decodeFromString<Cursor>(saved)
        val returned = advanced.copy(contributorDiscussions = Nodes(listOf(question.withReply(Post("missed", later, author)))))
        assertEquals("missed", returned.alertsSince(restored).single().second.id)
        assertTrue(returned.alertsSince(Cursor.after(returned, restored)).isEmpty())
        val legacy = Json.decodeFromString<Cursor>("""{"time":"2026-01-01T03:00:00Z","ids":["newer"]}""")
        assertEquals("missed", returned.alertsSince(legacy).single().second.id)
    }

    @Test
    fun rejectsExpiredCredentialsAndPartialData() = runTest {
        val engine = MockEngine.create {
            addHandler { respond("{}", HttpStatusCode.Unauthorized) }
            addHandler { respond("""{"errors":[{"type":"FORBIDDEN"}],"data":{"repository":null}}""") }
        }
        HttpClient(engine).use { client ->
            val github = GitHub(client, "test")
            repeat(2) { assertFailsWith<GitHubDenied> { github.inbox() } }
        }
    }

    @Test
    fun reviewsNotifyWhenPublishedAndSkipDraftsAndEmptyApprovals() {
        val cursor = Cursor.after(inbox())
        val approval = Post("review", later, author, state = "APPROVED")
        val draft = Post("inline", original.createdAt, author, "Why?", state = "PENDING")
        fun activity(comment: Post, review: Post): Inbox {
            val thread = ReviewThread("thread", "Example.kt", 12, Nodes(listOf(comment)))
            val pr = original.copy(kind = "PullRequest", reviews = Nodes(listOf(review)), reviewThreads = Nodes(listOf(thread)))
            return Inbox(viewer, Repository(Nodes(), Nodes(), Nodes(listOf(pr))))
        }
        assertTrue(activity(draft, approval).alertsSince(cursor).isEmpty())
        val posted = draft.copy(state = "SUBMITTED", publishedAt = later)
        val alert = activity(posted, approval).alertsSince(cursor).single()
        assertEquals("thread", alert.second.reviewId)
        assertEquals("https://github.com/aglose/apksim/pull/12", alert.first.url)
        val review = approval.copy(createdAt = original.createdAt, submittedAt = later, bodyText = "What about Android?")
        assertEquals("review", activity(draft, review).alertsSince(cursor).single().second.id)
    }

    @Test
    fun inlineAndGeneralPullRequestRepliesUseDifferentTargets() = runTest {
        val thread = ReviewThread("thread", "Example.kt", 12, Nodes(listOf(Post("comment", later, author, "Why?"))))
        val pr = original.copy(kind = "PullRequest", reviewThreads = Nodes(listOf(thread)))
        val post = Json.encodeToString(Post("sent", later, viewer, "Answer"))
        val engine = MockEngine { request ->
            val payload = Json.parseToJsonElement(request.body.toByteArray().decodeToString()).jsonObject
            val query = payload.getValue("query").jsonPrimitive.content
            val vars = payload.getValue("variables").jsonObject
            when {
                query.contains("pullRequest(number:") -> respond("""{"data":{"repository":{"pullRequest":${Json.encodeToString(pr)}}}}""")

                query.contains("addPullRequestReviewThreadReply") -> {
                    assertEquals("thread", vars.getValue("id").jsonPrimitive.content)
                    respond("""{"data":{"addPullRequestReviewThreadReply":{"comment":$post}}}""")
                }

                else -> {
                    assertTrue(query.contains("addComment"))
                    assertEquals("q", vars.getValue("id").jsonPrimitive.content)
                    respond("""{"data":{"addComment":{"commentEdge":{"node":$post}}}}""")
                }
            }
        }
        HttpClient(engine).use { client ->
            val github = GitHub(client, "test")
            val loaded = github.thread(12, "PullRequest")
            assertEquals(pr, loaded)
            assertEquals("sent", github.reply(loaded, "Answer").id)
            val inline = github.reply(loaded, "Answer", "thread")
            assertEquals("sent", loaded.withReply(inline).reviewThreads.nodes.single().comments.nodes.last().id)
            assertFailsWith<IllegalArgumentException> { github.reply(loaded, "Answer", "not-in-this-pr") }
        }
    }

    @Test
    fun inboxTriageAndCountsTrackViewerBotsAndInlineReviews() {
        assertTrue(original.needsReply(viewer.login))
        assertFalse(original.needsReply(null))
        assertEquals(0, original.replyCount)

        val answered = original.withReply(Post("r1", later, viewer, "Use --headless"))
        assertFalse(answered.needsReply(viewer.login))
        assertEquals(1, answered.replyCount)

        val withBotAfterAnswer = answered.withReply(Post("b1", "2026-01-01T03:00:00Z", Author("bot", "Bot"), "Labeled"))
        assertFalse(withBotAfterAnswer.needsReply(viewer.login))

        val thread = ReviewThread("rt1", "runtime/Window.java", 12, Nodes(listOf(Post("rc1", later, author, "Skip window?")), totalCount = 3))
        val pr = original.copy(kind = "PullRequest", author = viewer, comments = Nodes(totalCount = 2), reviewThreads = Nodes(listOf(thread)))
        assertTrue(pr.needsReply(viewer.login))
        assertEquals(5, pr.replyCount)
        assertEquals("runtime/Window.java:12", pr.latestReviewThread()?.locationLabel())
    }

    @Test
    fun snippetAndInlineCodeFormatting() {
        assertEquals("Line one composeapp line two", collapseSnippet("  Line one\n\n  `composeapp`   line   two  "))
        val styled = formatInlineCode("Use `--headless` or `top > bottom`", Color.Red, Color.Black)
        assertEquals("Use  --headless  or  top > bottom ", styled.text)
        assertEquals(2, styled.spanStyles.size)
        val unclosed = formatInlineCode("Unclosed `backtick", Color.Red, Color.Black)
        assertEquals("Unclosed `backtick", unclosed.text)
        assertTrue(unclosed.spanStyles.isEmpty())
    }
}
