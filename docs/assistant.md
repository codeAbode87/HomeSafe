# The assistant

Claude, over every screen. Hold any bottom bar (the shell's pill or its side rail, iOS 26's
Liquid Glass tab bar, or the Finance, Weather, Fitness or Atlas app's own bar) and a small box
grows out of it, edged with flowing
light, with Claude's answers on a card above it. Nothing new is drawn on any screen to open it:
the long press is the whole of the way in, and a second hold closes it, as does Back (predictive:
the box folds back toward its bar under the finger).

The box floats just above the bar it came from and covers nothing else. The screen beneath isn't
dimmed or blocked, so it keeps scrolling and its tabs keep switching while the box is up, and a
question is asked about whatever is showing by then.

## What Claude knows

- **The screen.** Every question goes with a `<screen>` block: the local time and a line from
  each part of the app that is showing (the shell's tab and the page drilled into, the drawer app
  and its tab; see `AssistantScreenContext`). Unless it is turned off in the model menu ("Show
  Claude this screen"), a JPEG of the app as it is drawn goes too, so "what's this?" works on any
  page. The assistant itself is never in the picture. Video drawn by a platform surface may come
  out blank in it.
- **The app's data.** Tools Claude calls when a question needs them, each contributed by the
  module that owns the data (`@ContributesIntoSet(AppScope::class)` of `AssistantTool`):

  | Tool | Module | What it reads |
  | --- | --- | --- |
  | `list_cameras` | shared | the cameras, enabled, indoor/outdoor, Frigate or Nest |
  | `recent_moments` | shared | detections, newest first, optionally for one camera |
  | `doors` | shared | each door open or shut, battery, recent openings |
  | `who_is_home` | shared | Away mode's phones, home or away |
  | `server_status` | shared | Frigate's version, load, storage, detector, pipelines |
  | `finance_sheet`, `budget` | finance | the sheet, and a month's budget or the card purchases matching a search across months; held back while the finance app is locked |
  | `bank_transactions` | finance | every transaction kept from every card and bank account, budget or no budget, and what the bank wrote of it; asked of the relay each time, never kept on the phone, and held back while the finance app is locked |
  | `market_quotes` | finance | prices for symbols, or the watchlist (held back while the finance app is locked) |
  | `weather` | weather | the saved places' forecasts, or a place by name |
  | `training_log` | fitness | workouts and sets, body weight, phase |
  | `location_history` | atlas | one day's visits, or the Atlas overview; held back while Atlas is locked |

  Tools only read. A tool's output is written for Claude (English, often `toString()` of the
  domain model) and isn't copy; what the screen says while it runs (`activity`) is. A result past
  60,000 characters is cut off at that point, so a tool that can have more than that says what it
  left out itself and takes input to ask for less, as `budget` does (`BudgetAssistantText.kt`).

## Locks

Finance and Atlas open behind a lock while there is no server to vouch for the phone
(`FinanceAccess`). The assistant keeps to it:

- A tool reading from behind a lock declares it (`AssistantTool.lock`) and, while it is on, answers
  that it is locked instead of reading (checked again once the read is done). The market prices
  themselves are public, so `market_quotes` still gives them for symbols asked for by name.
- A screen showing what a lock holds back says so for as long as it is up
  (`AssistantHost.showsBehind`); Finance and Atlas do.
- A question that read through a tool behind a lock, or was asked over such a screen while the
  lock was open, is taken back when that lock comes back on: the view model clears the whole
  conversation, the answers on the card and the history that goes to the API (a picture of the
  screen included), rather than editing it.

## Models

The menu on the box's chip offers Haiku, Sonnet, Opus and Fable: families, not versions. Which
model each means is the newest of that family that Anthropic's Models API lists for the key
(`latestModels`), looked up once a day and whenever a key is saved, so a new release appears
without an app update. Until the list has been read the app uses the ids it shipped with
(`AssistantModelFamily.fallbackId`). Opus is the default.

Requests stream, use adaptive thinking at `medium` effort, cache the conversation prefix, and
ask for Anthropic's server-side refusal fallback (`fallbacks: "default"`) on the families that
have one. The conversation history is only ever appended to: a turn's content blocks go back
exactly as they came, thinking signatures included. A declined question is dropped from the
history rather than edited out.

## The key

The assistant uses the household's own Anthropic API key, pasted into the box the first time it is
opened. It is kept in the household's key vault on the server, sealed so that only a phone signed in
with a household member's Frigate login can open it ([key-vault.md](key-vault.md)), and held in
memory only while the app runs: it is never written to the phone. "Forget the API key" in the model
menu removes it for everyone. A key an older build kept on the phone is moved into the vault, and
off the phone, the first time the vault opens. Calls go through their own HTTP client, so Frigate's
session cookies never ride along.

## Drafting GitHub replies

Android's GitHub screen (`features/home`, package `github`) asks Claude for an automatic draft only
when the latest human post asks the connected account a question. The app looks for an exact
`@login` in the same sentence before a question mark. Opening an issue or pull request, submitting
a review or commenting inline never triggers a draft. Tap **Draft** to request one on those posts
or any other thread awaiting a reply. Alerts and the **Needs reply** filter work independently.

The inbox checks up to five qualifying threads, and each background check can add drafts to
three qualifying alerts. Opening a thread uses the same rule. Before calling Claude, the app
checks the latest post again using the original Markdown to skip quoted questions and code.

`GitHubDrafter` runs `AssistantAgent` with its own prompt and the model selected for the assistant.
Its two tools can search issues and pull requests and read files in the public repository. Only the
person can send the reply from the composer. The app keeps one draft per thread for the latest post
so refreshing the inbox or opening the thread can reuse it without another Claude request.

The screen is an Activity of its own and its checks run with the app closed, where the vault is
shut. So it uses the household's key only while the signed-in app is alive in the same process
(`SignedInKeys`, in memory, never copied), and otherwise a key the person adds for this phone under
the inbox's alert settings, sealed by the Keystore as the GitHub token is. Disconnecting GitHub
removes that key and the drafts.

## The look

The glow is a runtime shader (`ASSISTANT_GLOW_SHADER`): AGSL on Android, the same source as a Skia
runtime effect on iOS, with a plain gradient rim where neither runs (previews). The four colours
flow round the box's edge, a halo with outward ripples spills over the screen beneath, and the
light bursts as the box blooms out of the bar, settles to a breathing rim, and breathes faster
while Claude works.

## Opening it from a native bar

The Compose bars open it with `Modifier.assistantTrigger`. iOS 26's tab bar is SwiftUI's, out of
Compose's reach, so `AssistantBarHold` (`ContentView.swift`) adds a long press to the `UITabBar`
under the `TabView`, found through a tab's view controller, and calls `IosShell.toggleAssistant`
(or `toggleAppAssistant` for an app's sidebar tab) with the bar's frame. Each tab is its own
Compose view controller, so each has its own assistant, handed in through `AppChrome`; the one
for the tab that is up opens. On an iPad the bar is along the top, and the box then sits at the
foot of the window instead of above the bar.

## Not yet

- The conversation lasts as long as the app process; it isn't saved.
