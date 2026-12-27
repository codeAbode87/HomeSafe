package com.meticulouscreations.homesafe.github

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
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

internal const val TOKEN_URL = "https://github.com/settings/personal-access-tokens/new?name=HomeSafe+apksim&target_name=aglose&expires_in=90&issues=write&discussions=write&pull_requests=write"

@Serializable
internal data class Author(val login: String, @SerialName("__typename") val kind: String = "User")

@Serializable
internal data class Nodes<T>(val nodes: List<T> = emptyList())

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
)

@Serializable
internal data class ReviewThread(
    val id: String,
    val path: String,
    val line: Int? = null,
    val comments: Nodes<Post>,
)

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
) {
    val url get() = "https://github.com/aglose/apksim/${pathFor(kind)}/$number"
    val posts: List<Post> by lazy {
        buildList {
            add(Post(id, createdAt, author, bodyText))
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

    fun withReply(post: Post): Question {
        if (post.reviewId == null) return copy(comments = Nodes(comments.nodes + post))
        val threads = reviewThreads.nodes.map {
            if (it.id == post.reviewId) it.copy(comments = Nodes(it.comments.nodes + post)) else it
        }
        return copy(reviewThreads = Nodes(threads))
    }
}

private fun pathFor(kind: String) = when (kind) {
    "Discussion" -> "discussions"
    "PullRequest" -> "pull"
    else -> "issues"
}

@Serializable
internal data class Inbox(val viewer: Author, val repository: Repository) {
    val questions get() = (repository.issues.nodes + repository.discussions.nodes + repository.pullRequests.nodes).sortedByDescending { it.posts.last().createdAt }
}

@Serializable
internal data class Repository(val issues: Nodes<Question>, val discussions: Nodes<Question>, val pullRequests: Nodes<Question> = Nodes())

// GitHub timestamps are UTC with second precision. Keep every ID on the boundary, so two
// questions in one second remain distinct. An edit, label change or reopen isn't a new post.
@Serializable
internal data class Cursor(val time: String, val ids: Set<String>) {
    fun accepts(post: Post) = post.createdAt > time || (post.createdAt == time && post.id !in ids)

    companion object {
        fun after(inbox: Inbox, previous: Cursor? = null): Cursor {
            val posts = inbox.questions.flatMap { it.posts }
            val time = maxOf(previous?.time.orEmpty(), posts.maxOfOrNull { it.createdAt }.orEmpty())
            val ids = if (previous?.time == time) previous.ids else emptySet()
            return Cursor(time, ids + posts.filter { it.createdAt == time }.map { it.id })
        }
    }
}

internal fun Inbox.alertsSince(cursor: Cursor?): List<Pair<Question, Post>> {
    if (cursor == null) return emptyList()
    return questions.mapNotNull { question ->
        question.posts.lastOrNull {
            it.author != null && it.author.login != viewer.login && it.author.kind != "Bot" && cursor.accepts(it)
        }?.let { question to it }
    }
}

internal class GitHubDenied : Exception()

// No Frigate cookies, request logging or relay. All node IDs come from this repository's
// authenticated response. Never accept a mutation target or endpoint from a notification.
internal class GitHub(private val client: HttpClient, private val token: String) {
    private val json = Json { ignoreUnknownKeys = true }

    suspend fun inbox(): Inbox = json.decodeFromJsonElement(Inbox.serializer(), execute(INBOX))

    suspend fun thread(number: Int, kind: String): Question {
        val (field, fields) = when (kind) {
            "Discussion" -> "discussion" to DISCUSSION_DETAIL
            "Issue" -> "issue" to ISSUE_DETAIL
            "PullRequest" -> "pullRequest" to PR_DETAIL
            else -> error("Unknown thread kind")
        }
        val data = execute(
            """query(${'$'}number:Int!){repository(owner:"aglose",name:"apksim"){$field(number:${'$'}number){$fields}}}""",
            buildJsonObject { put("number", number) },
        )
        return json.decodeFromJsonElement(Question.serializer(), data.getValue("repository").jsonObject.getValue(field))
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
        const val POST = "id createdAt author{login __typename}"
        const val HEAD = "__typename number title $POST"
        const val ISSUE_DETAIL = "$HEAD bodyText comments(last:50){nodes{$POST bodyText}}"
        const val DISCUSSION_DETAIL = "$HEAD bodyText comments(last:50){nodes{$POST bodyText replies(last:20){nodes{$POST bodyText}}}}"
        const val REVIEWS = "reviews(last:20){nodes{$POST bodyText submittedAt state}}"
        const val PR_DETAIL = "$ISSUE_DETAIL $REVIEWS reviewThreads(last:50){nodes{id path line comments(last:20){nodes{$POST bodyText publishedAt state}}}}"
        const val RECENT = "first:30,orderBy:{field:UPDATED_AT,direction:DESC}"
        const val INBOX = """query {
            viewer { login }
            repository(owner:"aglose",name:"apksim") {
                issues($RECENT) { nodes { $HEAD comments(last:5){nodes{$POST}} } }
                pullRequests($RECENT) { nodes {
                    $HEAD comments(last:5){nodes{$POST}} $REVIEWS
                    reviewThreads(last:20){nodes{id path line comments(last:5){nodes{$POST publishedAt state}}}}
                } }
                discussions($RECENT) { nodes { $HEAD comments(last:20){nodes{$POST replies(last:5){nodes{$POST}}}} } }
            }
        }"""
        const val REVIEW_REPLY = "mutation(\$id:ID!,\$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:\$id,body:\$body}){comment{$POST bodyText state}}}"
        const val ANSWER = "mutation(\$id:ID!,\$body:String!){addDiscussionComment(input:{discussionId:\$id,body:\$body}){comment{$POST bodyText}}}"
        const val COMMENT = "mutation(\$id:ID!,\$body:String!){addComment(input:{subjectId:\$id,body:\$body}){commentEdge{node{$POST bodyText}}}}"
    }
}
