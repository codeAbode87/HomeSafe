package com.meticulouscreations.homesafe.uitest

import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertHasNoClickAction
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasSetTextAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.text.AnnotatedString
import com.meticulouscreations.homesafe.packages.PackagesUiState
import com.meticulouscreations.homesafe.packages.domain.PackagesProblem
import com.meticulouscreations.homesafe.packages.domain.PackagesSync
import com.meticulouscreations.homesafe.packages.domain.Parcel
import com.meticulouscreations.homesafe.packages.domain.ParcelChange
import com.meticulouscreations.homesafe.packages.domain.PorchState
import com.meticulouscreations.homesafe.packages.domain.ReturnState
import com.meticulouscreations.homesafe.packages.ui.LocalPackagesShaders
import com.meticulouscreations.homesafe.packages.ui.PackagesActions
import com.meticulouscreations.homesafe.packages.ui.PackagesAppContent
import com.meticulouscreations.homesafe.packages.ui.PackagesPage
import com.meticulouscreations.homesafe.packages.ui.PackagesPreviewData
import com.meticulouscreations.homesafe.packages.ui.PackagesTab
import com.meticulouscreations.homesafe.text.asUiText
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class ParcelFlowsUiTest {

    private val loaded = PackagesPreviewData.state()
    private val empty = PackagesUiState(loaded = true)
    private val changes = mutableListOf<Pair<String, ParcelChange>>()
    private val forgotten = mutableListOf<String>()
    private val owners = mutableListOf<String?>()
    private val alerts = mutableListOf<Pair<String, Boolean>>()
    private val gifts = mutableListOf<Pair<String, Boolean>>()
    private val additions = mutableListOf<Addition>()
    private var refreshes = 0
    private var links = 0
    private var accepted = 0

    private data class Addition(val number: String, val name: String?, val person: String?, val secret: Boolean)

    private fun ComposeUiTest.show(
        state: PackagesUiState = loaded,
        page: PackagesPage? = null,
        tab: PackagesTab = PackagesTab.TODAY,
        link: String? = null,
    ) {
        mainClock.autoAdvance = false
        val actions = PackagesActions(
            onChange = { id, change -> changes += id to change },
            onForget = { forgotten += it },
            onSetPhoneOwner = { owners += it },
            onSetNotify = { kind, value -> alerts += kind to value },
            onSetHideNew = { person, value -> gifts += person to value },
            onAdd = { number, name, person, secret -> additions += Addition(number, name, person, secret) },
            onRefresh = { refreshes++ },
            onAddSeen = { accepted++ },
        )
        setContent {
            MaterialTheme {
                CompositionLocalProvider(LocalPackagesShaders provides false) {
                    PackagesAppContent(state, actions, initialPage = page, initialTab = tab, link = link, onShowLink = { links++ })
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.detail(id: String, transform: (Parcel) -> Parcel = { it }) {
        val snapshot = loaded.snapshot
        val parcels = snapshot.parcels.map { if (it.id == id) transform(it) else it }
        show(loaded.copy(snapshot = snapshot.copy(parcels = parcels)), PackagesPage.Detail(id))
    }

    private fun ComposeUiTest.edit(tag: String, text: String) {
        onNodeWithTag(tag).performSemanticsAction(SemanticsActions.SetText) { it(AnnotatedString(text)) }
        settleScreen()
    }

    private fun ComposeUiTest.choose(person: String) = tapAndSettle(onNode(hasClickAction() and hasText(person)))

    @Test
    fun firstReadDoesNotOfferRetry() = runComposeUiTest {
        show(PackagesUiState())
        onNodeWithText("Looking for your packages…").assertExists()
        onNodeWithText("Retry").assertDoesNotExist()
    }

    @Test
    fun unreachableRelayCanBeRetried() = runComposeUiTest {
        show(PackagesUiState(sync = PackagesSync(problem = PackagesProblem.UNREACHABLE, message = "Offline".asUiText())))
        onNodeWithText("Offline").assertExists()
        tapAndSettle(onNodeWithText("Retry"))
        assertEquals(1, refreshes)
    }

    @Test
    fun signedOutCannotRetryMail() = runComposeUiTest {
        show(PackagesUiState(sync = PackagesSync(problem = PackagesProblem.SIGNED_OUT, message = "Signed out".asUiText())))
        onNodeWithText("Signed out").assertExists()
        onNodeWithText("Retry").assertDoesNotExist()
    }

    @Test
    fun notificationReplacesTheAddPage() = runComposeUiTest {
        show(page = PackagesPage.Add, link = "tmrw")
        onNode(hasText("Porch light") and hasSetTextAction()).assertExists()
        onNodeWithText("Track it").assertDoesNotExist()
        assertEquals(1, links)
    }

    @Test
    fun missingLinkHasNoParcelActions() = runComposeUiTest {
        show(link = "unknown")
        assertEquals(1, refreshes)
        onNodeWithText("Looking for your packages…").assertExists()
        onNodeWithText("Forget").assertDoesNotExist()
    }

    @Test
    fun emptyReturnsExplainEligibility() = runComposeUiTest {
        show(empty, tab = PackagesTab.RETURNS)
        onNodeWithText("Nothing to send back").assertExists()
        onNodeWithText("UNDER WAY").assertDoesNotExist()
    }

    @Test
    fun emptyInsightsDoNotInventStatistics() = runComposeUiTest {
        show(empty, tab = PackagesTab.INSIGHTS)
        onNodeWithText("Patterns show up here", substring = true).assertExists()
        onNodeWithText("CARRIERS").assertDoesNotExist()
    }

    @Test
    fun populatedInsightsBreakDownDeliveries() = runComposeUiTest {
        show(tab = PackagesTab.INSIGHTS)
        onNodeWithText("LAST TWELVE MONTHS", substring = true).assertExists()
        onNodeWithText("WHO GETS THE MOST", substring = true).assertExists()
    }

    @Test
    fun noParcelsHasAnEmptyToday() = runComposeUiTest {
        show(empty)
        onNodeWithText("Nothing on its way").assertExists()
        onNodeWithText("NEEDS YOU").assertDoesNotExist()
    }

    @Test
    fun maskedParcelOmitsIdentifyingActions() = runComposeUiTest {
        detail("kept")
        onNodeWithText("Someone's keeping a secret").assertExists()
        onNodeWithText("Forget").assertDoesNotExist()
        onNodeWithText("DETAILS").assertDoesNotExist()
        onNodeWithText("Who it's for").assertDoesNotExist()
    }

    @Test
    fun ownerCanRevealTheirOwnGift() = runComposeUiTest {
        detail("gift")
        onNode(hasText("Anniversary") and hasSetTextAction()).assertExists()
        tapAndSettle(onNodeWithText("Keep it a surprise"))
        assertEquals(listOf("gift" to ParcelChange(surprise = false)), changes)
    }

    @Test
    fun anotherPersonsOrderCannotBeHidden() = runComposeUiTest {
        detail("out")
        onNodeWithText("Keep it a surprise").assertDoesNotExist()
        onNodeWithText("It's here").assertHasClickAction()
    }

    @Test
    fun signatureWarningBeforeDelivery() = runComposeUiTest {
        detail("tmrw")
        onNodeWithText("Someone needs to sign").assertExists()
        onNodeWithText("Start a return").assertDoesNotExist()
    }

    @Test
    fun attemptedDeliveryOffersHelp() = runComposeUiTest {
        detail("attempt")
        onNodeWithText("They tried, and couldn't deliver it").assertExists()
        onNodeWithText("Report a problem").assertHasClickAction()
    }

    @Test
    fun ordinaryInTransitOrderDoesNotOfferAClaim() = runComposeUiTest {
        detail("out") { it.copy(url = "https://example.com/parcel") }
        onNodeWithText("Report a problem").assertDoesNotExist()
        onNodeWithText("Track on the carrier's site").assertHasClickAction()
    }

    @Test
    fun lateOrderOpensClaimFromActions() = runComposeUiTest {
        detail("late")
        tapAndSettle(onNodeWithText("Report a problem"))
        onNodeWithText("D10011223344556", substring = true).assertExists()
        onNodeWithText("Archive").assertDoesNotExist()
    }

    @Test
    fun claimForMissingDeliveryIncludesCameraEvidence() = runComposeUiTest {
        show(page = PackagesPage.Claim("gone"))
        onNodeWithText("no longer there", substring = true).assertExists()
        onNodeWithText("Headphones", substring = true).assertExists()
    }

    @Test
    fun deliveryElsewhereUsesDestinationLanguage() = runComposeUiTest {
        detail("away")
        onNodeWithText("It's here").assertDoesNotExist()
        tapAndSettle(onNodeWithText("It got there"))
        assertEquals(listOf("away" to ParcelChange(markDelivered = true)), changes)
    }

    @Test
    fun archiveLeavesTheParcelRecoverable() = runComposeUiTest {
        detail("out")
        tapAndSettle(onNodeWithText("Archive"))
        assertEquals(listOf("out" to ParcelChange(archived = true)), changes)
        assertEquals(emptyList(), forgotten)
    }

    @Test
    fun archivedParcelCanBeRestored() = runComposeUiTest {
        detail("out") { it.copy(archived = true) }
        tapAndSettle(onNodeWithText("Unarchive"))
        assertEquals(listOf("out" to ParcelChange(archived = false)), changes)
    }

    @Test
    fun forgetUsesTheCurrentParcelId() = runComposeUiTest {
        detail("late")
        tapAndSettle(onNodeWithText("Forget"))
        assertEquals(listOf("late"), forgotten)
    }

    @Test
    fun pinnedParcelCanBeUnpinned() = runComposeUiTest {
        detail("door") { it.copy(pinned = true) }
        tapAndSettle(onNodeWithText("Pin to the top"))
        assertEquals(listOf("door" to ParcelChange(pinned = false)), changes)
    }

    @Test
    fun reassignOrderByMailboxId() = runComposeUiTest {
        detail("out")
        choose("Sam")
        assertEquals(listOf("out" to ParcelChange(owner = "sam")), changes)
    }

    @Test
    fun changingNicknamePreservesHouseholdNotes() = runComposeUiTest {
        detail("door") { it.copy(notes = "Leave dry") }
        edit("parcel_nickname", "Cups")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf("door" to ParcelChange(nickname = "Cups", notes = "Leave dry")), changes)
    }

    @Test
    fun unchangedNotesHaveNoSaveAction() = runComposeUiTest {
        detail("tmrw")
        onNodeWithText("Save").assertDoesNotExist()
        onNodeWithText("YOUR WORDS").assertExists()
    }

    @Test
    fun porchSensorExplainsAutomaticPickup() = runComposeUiTest {
        detail("door")
        onNodeWithText("door sensor will mark", substring = true).assertExists()
        onNodeWithText("It's still out there").assertDoesNotExist()
    }

    @Test
    fun incorrectDoorSensorReadingCanBeUndone() = runComposeUiTest {
        detail("ret")
        onNodeWithText("Probably inside", substring = true).assertExists()
        tapAndSettle(onNodeWithText("It's still out there"))
        assertEquals(listOf("ret" to ParcelChange(porch = PorchState.ON_PORCH)), changes)
    }

    @Test
    fun disputeCameraDetection() = runComposeUiTest {
        detail("door")
        tapAndSettle(onNodeWithText("No"))
        assertEquals(listOf("door" to ParcelChange(cameraRight = false)), changes)
    }

    @Test
    fun reviewedDetectionIsAttributedAndCannotBeVotedAgain() = runComposeUiTest {
        detail("door") { it.copy(verdictBy = "sam") }
        onNodeWithText("Sam said so").assertExists()
        onNodeWithText("Yes, it's there").assertDoesNotExist()
    }

    @Test
    fun deliveryCanStartAReturn() = runComposeUiTest {
        detail("closing")
        tapAndSettle(onNodeWithText("Start a return"))
        assertEquals(listOf("closing" to ParcelChange(returnState = ReturnState.STARTED)), changes)
    }

    @Test
    fun returnReminderCanBeRemoved() = runComposeUiTest {
        detail("closing")
        tapAndSettle(onNodeWithText("No reminder"))
        assertEquals(listOf("closing" to ParcelChange(returnBy = "")), changes)
    }

    @Test
    fun unknownReturnWindowGetsThirtyDaysFromToday() = runComposeUiTest {
        detail("cam")
        tapAndSettle(onNodeWithText("Remind me in 30 days"))
        assertEquals(listOf("cam" to ParcelChange(returnBy = "2026-11-29")), changes)
    }

    @Test
    fun startedReturnCanBeSent() = runComposeUiTest {
        detail("ret") { it.copy(returnState = ReturnState.STARTED) }
        tapAndSettle(onNodeWithText("I've sent it back"))
        assertEquals(listOf("ret" to ParcelChange(returnState = ReturnState.SENT)), changes)
    }

    @Test
    fun sentReturnCanBeRefunded() = runComposeUiTest {
        detail("ret")
        tapAndSettle(onNodeWithText("I've been refunded"))
        assertEquals(listOf("ret" to ParcelChange(returnState = ReturnState.REFUNDED)), changes)
    }

    @Test
    fun completedReturnHasNoFurtherActions() = runComposeUiTest {
        detail("ret") { it.copy(returnState = ReturnState.REFUNDED) }
        onNodeWithText("Refunded").assertExists()
        onNodeWithText("I've been refunded").assertDoesNotExist()
        onNodeWithText("Start a return").assertDoesNotExist()
    }

    @Test
    fun spacesAloneAreNotATrackingNumber() = runComposeUiTest {
        show(page = PackagesPage.Add)
        edit("add_tracking", "   ")
        onNodeWithText("Track it").assertHasNoClickAction()
    }

    @Test
    fun giftNeedsAnOwner() = runComposeUiTest {
        show(loaded.copy(snapshot = loaded.snapshot.copy(viewer = null)), PackagesPage.Add)
        onNodeWithContentDescription("Keep it a surprise").assertIsNotEnabled()
        choose("Alex")
        onNodeWithContentDescription("Keep it a surprise").assertIsEnabled()
    }

    @Test
    fun addTrimsFieldsAndPassesTheChosenGiftOwner() = runComposeUiTest {
        show(page = PackagesPage.Add)
        edit("add_tracking", " 123456789012 ")
        edit("add_nickname", " Scarf ")
        choose("Alex")
        tapAndSettle(onNodeWithContentDescription("Keep it a surprise"))
        tapAndSettle(onNodeWithText("Track it"))
        assertEquals(listOf(Addition("123456789012", "Scarf", "alex", true)), additions)
    }

    @Test
    fun successfulAddReturnsToOriginalTab() = runComposeUiTest {
        show(loaded.copy(added = true), PackagesPage.Add, PackagesTab.ALL)
        onNodeWithText("All").assertIsSelected()
        onNodeWithText("Track it").assertDoesNotExist()
        assertEquals(1, accepted)
    }

    @Test
    fun lateAddResultDoesNotPopAnotherPage() = runComposeUiTest {
        show(loaded.copy(added = true), PackagesPage.Setup)
        onNodeWithText("THIS PHONE").assertExists()
        assertEquals(1, accepted)
    }

    @Test
    fun choosePhoneOwner() = runComposeUiTest {
        show(page = PackagesPage.Setup)
        choose("Alex")
        assertEquals(listOf<String?>("alex"), owners)
    }

    @Test
    fun selectingCurrentOwnerClearsIt() = runComposeUiTest {
        show(page = PackagesPage.Setup)
        choose("Sam")
        assertEquals(listOf<String?>(null), owners)
    }

    @Test
    fun giftSeasonSwitchChangesOnlyOneMailbox() = runComposeUiTest {
        show(page = PackagesPage.Setup)
        tapAndSettle(onNodeWithContentDescription("Hide what Sam orders"))
        assertEquals(listOf("sam" to false), gifts)
    }

    @Test
    fun notificationsUseTheCorrectEventKey() = runComposeUiTest {
        show(page = PackagesPage.Setup)
        onNodeWithContentDescription("Something ships").assertIsOff()
        tapAndSettle(onNodeWithContentDescription("Something ships"))
        assertEquals(listOf("shipped" to true), alerts)
    }

    @Test
    fun missingIntegrationsExplainWhatIsUnavailable() = runComposeUiTest {
        show(empty, PackagesPage.Setup)
        onNodeWithText("No mailbox is linked on the relay").assertExists()
        onNodeWithText("No front door sensor found").assertExists()
        onNodeWithText("GIFT SEASON").assertDoesNotExist()
    }
}
