package com.meticulouscreations.homesafe.github

import androidx.compose.runtime.Immutable
import com.meticulouscreations.homesafe.assistant.listing
import io.ktor.client.HttpClient
import io.ktor.client.request.bearerAuth
import io.ktor.client.request.header
import io.ktor.client.request.post
import io.ktor.client.request.setBody
import io.ktor.client.statement.bodyAsText
import io.ktor.http.ContentType
import io.ktor.http.HttpStatusCode
import io.ktor.http.contentType
import io.ktor.http.isSuccess
import kotlinx.coroutines.CancellationException
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

internal const val TOKEN_URL = "https://github.com/settings/personal-access-tokens/new?name=HomeSafe+apksim&target_name=aglose&expires_in=90&issues=write&discussions=write&pull_requests=write"

private const val CONTRIBUTORS = "apksim-contributors"

@Immutable
@Serializable
internal data class Author(val login: String, @SerialName("__typename") val kind: String = "User")

@Immutable
@Serializable
internal data class Nodes<T>(val nodes: List<T> = emptyList(), val totalCount: Int = 0)

@Immutable
@Serializable
internal data class Post(
    val id: String,
    val createdAt: String,
    val author: Author?,
    val bodyText: String = "",
    val replies: Nodes<Post> = Nodes(),
    val reviewId: String? = null,
    val publishedAt: String? = null,
    val submittedAt: String? = null,
    val state: String? = null,
    val body: String? = null,
)

@Immutable
@Serializable
internal data class ReviewThread(
    val id: String,
    val path: String,
    val line: Int? = null,
    val comments: Nodes<Post>,
)

@Immutable
@Serializable
internal data class Question(
    val id: String,
    val number: Int,
    val title: String,
    val createdAt: String,
    val author: Author?,
    val bodyText: String = "",
    val comments: Nodes<Post>,
    @SerialName("__typename") val kind: String,
    val reviews: Nodes<Post>? = null,
    val reviewThreads: Nodes<ReviewThread> = Nodes(),
    val body: String? = null,
    val contributors: Boolean = false,
) {
    val url get() = "https://github.com/aglose/${if (contributors) CONTRIBUTORS else "apksim"}/${pathFor(kind)}/$number"

    // Keep existing notification and PendingIntent IDs. Private discussions have their own number space.
    val noticeId get() = when {
        contributors -> -number
        kind == "Discussion" -> number * 2 + 1
        else -> number * 2
    }

    val posts: List<Post> by lazy {
        buildList {
            add(Post(id, createdAt, author, bodyText, body = body))
            comments.nodes.forEach {
                add(it)
                addAll(it.replies.nodes)
            }
            // Draft comments can be written long before their review is submitted.
            reviews?.nodes?.filter { it.bodyText.isNotBlank() && it.state != "PENDING" }?.forEach {
                add(it.copy(createdAt = it.submittedAt ?: it.createdAt))
            }
            for (thread in reviewThreads.nodes) {
                thread.comments.nodes.filter { it.state != "PENDING" || it.reviewId != null }.forEach {
                    add(it.copy(createdAt = it.publishedAt ?: it.createdAt, reviewId = thread.id))
                }
            }
        }.sortedBy { it.createdAt }
    }

    val latestPost: Post get() = posts.last()

    val replyCount: Int
        get() {
            val topComments = maxOf(comments.totalCount, comments.nodes.size)
            val nestedReplies = comments.nodes.sumOf { maxOf(it.replies.totalCount, it.replies.nodes.size) }
            val reviewBodies = reviews?.nodes?.count { it.bodyText.isNotBlank() && it.state != "PENDING" } ?: 0
            val inlineComments = reviewThreads.nodes.sumOf { thread ->
                val visible = thread.comments.nodes.count { it.state != "PENDING" || it.reviewId != null }
                maxOf(thread.comments.totalCount, visible)
            }
            return topComments + nestedReplies + reviewBodies + inlineComments
        }

    fun needsReply(viewerLogin: String?): Boolean = awaitingReply(viewerLogin) != null

    fun latestReviewThread(): ReviewThread? = latestPost.reviewId?.let { reviewId ->
        reviewThreads.nodes.find { it.id == reviewId }
    }

    fun withReply(post: Post): Question {
        if (post.reviewId == null) {
            val next = comments.nodes + post
            return copy(comments = Nodes(next, maxOf(comments.totalCount + 1, next.size)))
        }
        val threads = reviewThreads.nodes.map {
            if (it.id == post.reviewId) {
                val next = it.comments.nodes + post
                it.copy(comments = Nodes(next, maxOf(it.comments.totalCount + 1, next.size)))
            } else {
                it
            }
        }
        return copy(reviewThreads = Nodes(threads, maxOf(reviewThreads.totalCount, threads.size)))
    }
}

private fun pathFor(kind: String) = when (kind) {
    "Discussion" -> "discussions"
    "PullRequest" -> "pull"
    else -> "issues"
}

@Immutable
@Serializable
internal data class Inbox(
    val viewer: Author,
    val repository: Repository,
    val contributorDiscussions: Nodes<Question>? = null,
) {
    val publicQuestions get() = repository.issues.nodes + repository.discussions.nodes + repository.pullRequests.nodes
    val questions get() = (publicQuestions + contributorDiscussions?.nodes.orEmpty()).sortedByDescending { it.latestPost.createdAt }
}

@Immutable
@Serializable
internal data class Repository(val issues: Nodes<Question>, val discussions: Nodes<Question>, val pullRequests: Nodes<Question> = Nodes())

// GitHub timestamps are UTC with second precision. Keep every ID on the boundary, so two
// questions in one second remain distinct. An edit, label change or reopen isn't a new post.
@Serializable
internal data class Cursor(val time: String, val ids: Set<String>, val contributors: Cursor? = null) {
    fun accepts(post: Post) = post.createdAt > time || (post.createdAt == time && post.id !in ids)

    companion object {
        fun after(inbox: Inbox, previous: Cursor? = null): Cursor {
            // An unavailable private feed must not lose comments when the public cursor advances.
            val privateCursor = inbox.contributorDiscussions?.let { advance(it.nodes, previous?.contributors) }
            return advance(inbox.publicQuestions, previous).copy(contributors = privateCursor ?: previous?.contributors)
        }

        private fun advance(questions: List<Question>, previous: Cursor?): Cursor {
            val posts = questions.flatMap { it.posts }
            val time = maxOf(previous?.time.orEmpty(), posts.maxOfOrNull { it.createdAt }.orEmpty())
            val ids = if (previous?.time == time) previous.ids else emptySet()
            return Cursor(time, ids + posts.filter { it.createdAt == time }.map { it.id })
        }
    }
}

internal fun Inbox.alertsSince(cursor: Cursor?): List<Pair<Question, Post>> {
    if (cursor == null) return emptyList()
    return questions.mapNotNull { question ->
        val position = if (question.contributors) cursor.contributors else cursor
        question.posts.lastOrNull {
            it.author != null && it.author.login != viewer.login && it.author.kind != "Bot" && position?.accepts(it) != false
        }?.let { question to it }
    }
}

private const val LINES_AROUND = 12

/** The lines of [text] near each place [find] turns up, numbered, stretches apart from each other. */
internal fun linesAround(text: String, find: String): String {
    val lines = text.lines()
    val near = lines.indices.filter { lines[it].contains(find, ignoreCase = true) }
        .flatMap { it - LINES_AROUND..it + LINES_AROUND }
        .filter { it in lines.indices }
        .distinct()
    if (near.isEmpty()) return "\"$find\" isn't in it (${lines.size} lines)."
    return near.mapIndexed { index, line ->
        (if (index > 0 && near[index - 1] != line - 1) "…\n" else "") + "${line + 1}: ${lines[line]}"
    }.joinToString("\n")
}

private fun JsonObject.text(name: String): String? = (this[name] as? JsonPrimitive)?.contentOrNull

internal class GitHubDenied : Exception()

// No Frigate cookies, request logging or relay. All node IDs come from GitHub's
// authenticated response. Never accept a mutation target or endpoint from a notification.
internal class GitHub(private val client: HttpClient, private val token: String) {
    private val json = Json { ignoreUnknownKeys = true }

    suspend fun inbox(): Inbox {
        val inbox = json.decodeFromJsonElement(Inbox.serializer(), execute(INBOX))
        // Existing tokens may only have access to the public repository.
        val discussions = try {
            val repo = execute(CONTRIBUTOR_INBOX).getValue("repository").jsonObject
            check(repo.text("isPrivate") == "true")
            val feed = json.decodeFromJsonElement(Nodes.serializer(Question.serializer()), repo.getValue("discussions"))
            feed.copy(nodes = feed.nodes.map { it.copy(contributors = true) })
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            null
        }
        return inbox.copy(contributorDiscussions = discussions)
    }

    suspend fun thread(number: Int, kind: String, contributors: Boolean = false): Question {
        require(!contributors || kind == "Discussion")
        val name = if (contributors) CONTRIBUTORS else "apksim"
        val (field, fields) = when (kind) {
            "Discussion" -> "discussion" to DISCUSSION_DETAIL
            "Issue" -> "issue" to ISSUE_DETAIL
            "PullRequest" -> "pullRequest" to PR_DETAIL
            else -> error("Unknown thread kind")
        }
        val data = execute(
            """query(${'$'}number:Int!){repository(owner:"aglose",name:"$name"){isPrivate $field(number:${'$'}number){$fields}}}""",
            buildJsonObject { put("number", number) },
        )
        val repo = data.getValue("repository").jsonObject
        if (contributors) check(repo.text("isPrivate") == "true")
        return json.decodeFromJsonElement(Question.serializer(), repo.getValue(field)).copy(contributors = contributors)
    }

    /** The pull requests that name thread [number], described for Claude. A search for a number alone matches it anywhere, so each is checked. */
    suspend fun pullRequestsMentioning(number: Int): String {
        val mention = Regex("(#|/issues/|/pull/|/discussions/)$number\\b")
        return search("is:pr $number") { found ->
            found.text("number") != "$number" && mention.containsMatchIn(found.text("title").orEmpty() + "\n" + found.text("bodyText").orEmpty())
        }
    }

    /** The repository's issues and pull requests matching [query] that [keep] lets through, described for Claude. */
    suspend fun search(query: String, keep: (JsonObject) -> Boolean = { true }): String {
        val data = execute(SEARCH, buildJsonObject { put("query", "repo:$REPOSITORY $query") })
        val found = data.getValue("search").jsonObject.getValue("nodes").jsonArray.map { it.jsonObject }
            // A `repo:` in the query itself would widen the search past this repository.
            .filter { it["repository"]?.jsonObject?.text("nameWithOwner") == REPOSITORY && keep(it) }
        return listing(found, SEARCH_LIMIT) {
            val author = (it["author"] as? JsonObject)?.text("login") ?: "ghost"
            "${it.text("__typename")} #${it.text("number")} ${it.text("state")}, @$author, ${it.text("createdAt")}: ${it.text("title")}\n  ${collapseSnippet(it.text("bodyText").orEmpty()).take(SEARCH_BODY_CHARS)}"
        }
    }

    /** The latest release and what merged lately, described for Claude. */
    suspend fun news(): String {
        val repository = execute(NEWS).getValue("repository").jsonObject
        val release = (repository["latestRelease"] as? JsonObject)?.let { "Latest release: ${it.text("tagName")}, ${it.text("publishedAt")}" } ?: "No release yet"
        val merged = repository.getValue("pullRequests").jsonObject.getValue("nodes").jsonArray.map { it.jsonObject }
        return "$release\nMerged lately:\n" + listing(merged, merged.size) { "#${it.text("number")} ${it.text("mergedAt")}: ${it.text("title")}" }
    }

    /** A file of the main branch, or only its lines around [find]; or what a folder holds. */
    suspend fun read(path: String, find: String? = null): String {
        val data = execute(READ, buildJsonObject { put("expression", "HEAD:${path.trim().trim('/')}") })
        val found = data.getValue("repository").jsonObject["object"] as? JsonObject ?: return "There is no $path."
        found["entries"]?.let { entries -> return entries.jsonArray.joinToString("\n") { "${it.jsonObject.text("type")} ${it.jsonObject.text("name")}" } }
        val text = found.text("text") ?: return "$path isn't a text file."
        return if (find == null) text else linesAround(text, find)
    }

    suspend fun reply(question: Question, text: String, reviewId: String? = null): Post {
        require(text.isNotBlank())
        require(reviewId == null || (question.kind == "PullRequest" && question.reviewThreads.nodes.any { it.id == reviewId }))
        val mutation = when {
            reviewId != null -> REVIEW_REPLY
            question.kind == "Discussion" -> ANSWER
            else -> COMMENT
        }
        val data = execute(
            mutation,
            buildJsonObject {
                put("id", reviewId ?: question.id)
                put("body", text)
            },
        )
        val post = when (mutation) {
            REVIEW_REPLY -> data.getValue("addPullRequestReviewThreadReply").jsonObject.getValue("comment")
            ANSWER -> data.getValue("addDiscussionComment").jsonObject.getValue("comment")
            else -> data.getValue("addComment").jsonObject.getValue("commentEdge").jsonObject.getValue("node")
        }
        return json.decodeFromJsonElement(Post.serializer(), post).copy(reviewId = reviewId)
    }

    private suspend fun execute(query: String, variables: JsonObject = buildJsonObject {}): JsonObject {
        val response = client.post("https://api.github.com/graphql") {
            bearerAuth(token)
            header("User-Agent", "HomeSafe")
            contentType(ContentType.Application.Json)
            setBody(
                buildJsonObject {
                    put("query", query)
                    put("variables", variables)
                }.toString(),
            )
        }
        if (response.status == HttpStatusCode.Unauthorized || response.status == HttpStatusCode.Forbidden) throw GitHubDenied()
        check(response.status.isSuccess())
        val result = json.parseToJsonElement(response.bodyAsText()).jsonObject
        // Partial GraphQL data must never advance the background check's cursor.
        val errors = result["errors"]?.jsonArray.orEmpty()
        if (errors.any { it.jsonObject["type"]?.jsonPrimitive?.content == "FORBIDDEN" }) throw GitHubDenied()
        check(errors.isEmpty())
        return result.getValue("data").jsonObject
    }

    private companion object {
        const val REPOSITORY = "aglose/apksim"
        const val SEARCH_LIMIT = 10
        const val SEARCH_BODY_CHARS = 400
        const val FOUND = "__typename number title state createdAt bodyText author{login} repository{nameWithOwner}"
        const val SEARCH = "query(\$query:String!){search(query:\$query,type:ISSUE,first:30){nodes{... on Issue{$FOUND} ... on PullRequest{$FOUND}}}}"
        const val NEWS = """query{repository(owner:"aglose",name:"apksim"){latestRelease{tagName publishedAt}
            pullRequests(states:MERGED,first:40,orderBy:{field:UPDATED_AT,direction:DESC}){nodes{number title mergedAt}}}}"""
        const val READ = """query(${'$'}expression:String!){repository(owner:"aglose",name:"apksim"){object(expression:${'$'}expression){... on Blob{text} ... on Tree{entries{name type}}}}}"""
        const val POST = "id createdAt author{login __typename}"
        const val POST_BODY = "$POST bodyText"
        const val HEAD = "__typename number title $POST"
        const val HEAD_BODY = "$HEAD bodyText"

        // Only detail needs the original Markdown to distinguish a direct question from a quote or code.
        const val ISSUE_DETAIL = "$HEAD_BODY comments(last:50){totalCount nodes{$POST_BODY body}}"
        const val DISCUSSION_DETAIL = "$HEAD_BODY body comments(last:50){totalCount nodes{$POST_BODY body replies(last:20){totalCount nodes{$POST_BODY body}}}}"
        const val REVIEWS = "reviews(last:20){nodes{$POST_BODY submittedAt state}}"
        const val PR_DETAIL = "$ISSUE_DETAIL $REVIEWS reviewThreads(last:50){totalCount nodes{id path line comments(last:20){totalCount nodes{$POST_BODY publishedAt state}}}}"
        const val RECENT = "first:30,orderBy:{field:UPDATED_AT,direction:DESC}"
        const val CONTRIBUTOR_INBOX = """query { repository(owner:"aglose",name:"$CONTRIBUTORS") {
            isPrivate discussions($RECENT) { nodes { $DISCUSSION_DETAIL } }
        } }"""
        const val INBOX = """query {
            viewer { login }
            repository(owner:"aglose",name:"apksim") {
                issues($RECENT) { nodes { $HEAD_BODY comments(last:5){totalCount nodes{$POST_BODY}} } }
                pullRequests($RECENT) { nodes {
                    $HEAD_BODY comments(last:5){totalCount nodes{$POST_BODY}} $REVIEWS
                    reviewThreads(last:20){totalCount nodes{id path line comments(last:5){totalCount nodes{$POST_BODY publishedAt state}}}}
                } }
                discussions($RECENT) { nodes { $HEAD_BODY comments(last:20){totalCount nodes{$POST_BODY replies(last:5){totalCount nodes{$POST_BODY}}}} } }
            }
        }"""
        const val REVIEW_REPLY = "mutation(\$id:ID!,\$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:\$id,body:\$body}){comment{$POST bodyText state}}}"
        const val ANSWER = "mutation(\$id:ID!,\$body:String!){addDiscussionComment(input:{discussionId:\$id,body:\$body}){comment{$POST bodyText}}}"
        const val COMMENT = "mutation(\$id:ID!,\$body:String!){addComment(input:{subjectId:\$id,body:\$body}){commentEdge{node{$POST bodyText}}}}"
    }
}
