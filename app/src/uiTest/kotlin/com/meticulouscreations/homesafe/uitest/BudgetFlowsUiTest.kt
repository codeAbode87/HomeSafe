package com.meticulouscreations.homesafe.uitest

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.requiredSize
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.ui.Modifier
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ComposeUiTest
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertHasClickAction
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.v2.runComposeUiTest
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.unit.dp
import com.meticulouscreations.homesafe.finance.BudgetUiState
import com.meticulouscreations.homesafe.finance.domain.BankProblem
import com.meticulouscreations.homesafe.finance.domain.Budget
import com.meticulouscreations.homesafe.finance.domain.BudgetConfigPatch
import com.meticulouscreations.homesafe.finance.domain.ExpenseLine
import com.meticulouscreations.homesafe.finance.domain.PersonalFinance
import com.meticulouscreations.homesafe.finance.ui.BudgetFixtures
import com.meticulouscreations.homesafe.finance.ui.BudgetScreen
import com.meticulouscreations.homesafe.finance.ui.BudgetSettingsScreen
import com.meticulouscreations.homesafe.finance.ui.FinanceFixtures
import com.meticulouscreations.homesafe.finance.ui.FinanceStage
import com.meticulouscreations.homesafe.text.asUiText
import kotlin.test.Test
import kotlin.test.assertEquals

@OptIn(ExperimentalTestApi::class)
@Suppress("TooManyFunctions") // a test per behaviour
class BudgetFlowsUiTest {

    private val month = BudgetFixtures.onPace
    private val state = BudgetFixtures.state(month)
    private val changes = mutableListOf<BudgetConfigPatch>()
    private val commands = mutableListOf<String>()
    private val months = mutableListOf<String?>()
    private val notes = mutableListOf<Pair<String, String?>>()
    private val sheet = FinanceFixtures.finance.copy(expenses = listOf(ExpenseLine("Groceries", 620.0), ExpenseLine("Rent", 875.0)))

    private fun ComposeUiTest.show(data: BudgetUiState = state, settings: Boolean = false, finance: PersonalFinance? = null) {
        mainClock.autoAdvance = false
        setContent {
            FinanceStage {
                Box(Modifier.fillMaxSize()) {
                    // Lay out the purchase list as well as the summary, even on a small test host.
                    Box(Modifier.requiredSize(412.dp, 4800.dp)) {
                        if (settings) {
                            BudgetSettingsScreen(
                                data,
                                finance,
                                PaddingValues(),
                                onSave = { changes += it },
                                onForgetRule = { commands += "person:$it" },
                                onForgetLineRule = { commands += "line:$it" },
                            )
                        } else {
                            BudgetScreen(
                                data, rememberLazyListState(), PaddingValues(),
                                onTag = { _, _, _ -> }, onTagLine = { _, _, _ -> },
                                onSetRole = { _, _ -> }, onSetHolder = { _, _, _ -> },
                                onShowMonth = { months += it }, onSyncNow = { commands += "sync" },
                                onRetry = { commands += "retry" }, onOpenLinkedAccounts = { commands += "accounts" },
                                onOpenSettings = { commands += "settings" }, onNote = { id, note -> notes += id to note },
                            )
                        }
                    }
                }
            }
        }
        settleScreen()
    }

    private fun ComposeUiTest.settings(budget: Budget = month, finance: PersonalFinance? = null) =
        show(BudgetFixtures.state(budget), settings = true, finance = finance)

    private fun ComposeUiTest.edit(tag: String, value: String) {
        onNodeWithTag("finance_budget_$tag").performSemanticsAction(SemanticsActions.SetText) { it(AnnotatedString(value)) }
        settleScreen()
    }

    private fun ComposeUiTest.purchase(note: String? = null) {
        val item = month.purchases.first().copy(name = "Example kiosk", note = note)
        show(state.copy(budget = month.copy(purchases = listOf(item))))
        tapAndSettle(onNodeWithText(item.name))
    }

    @Test
    fun failedReadCanBeRetried() = runComposeUiTest {
        show(BudgetUiState(loading = false, problemText = "Offline".asUiText()))
        onNodeWithText("Offline").assertExists()
        tapAndSettle(onNodeWithText("Try again"))
        assertEquals(listOf("retry"), commands)
    }

    @Test
    fun outdatedRelayExplainsUpdate() = runComposeUiTest {
        show(BudgetUiState(loading = false, problem = BankProblem.RELAY_OUTDATED))
        onNodeWithText("The server needs an update").assertExists()
        onNodeWithText("Limits and cards").assertDoesNotExist()
    }

    @Test
    fun signedOutOffersAccountGuidance() = runComposeUiTest {
        show(BudgetUiState(loading = false, problem = BankProblem.SIGNED_OUT))
        onNodeWithText("Sign in to link accounts").assertExists()
        onNodeWithText("Read the cards now").assertDoesNotExist()
    }

    @Test
    fun disallowedAccountDoesNotOfferLinking() = runComposeUiTest {
        show(BudgetUiState(loading = false, problem = BankProblem.NOT_ALLOWED))
        onNodeWithText("Not for this account").assertExists()
        onNodeWithText("Sign in to link accounts").assertDoesNotExist()
    }

    @Test
    fun missingConfigurationTakesPrecedenceOverCardData() = runComposeUiTest {
        show(state.copy(budget = month.copy(configured = false)))
        onNodeWithText("Plaid isn't set up yet").assertExists()
        onNodeWithText("Limits and cards").assertDoesNotExist()
    }

    @Test
    fun unreadCardsHaveNoFabricatedFreshness() = runComposeUiTest {
        show(state.copy(budget = month.copy(syncedAtEpochSeconds = null)))
        onNodeWithText("The cards haven't been read yet").assertExists()
        onNodeWithText("last new purchase", substring = true).assertDoesNotExist()
    }

    @Test
    fun partialMonthWarnsOfMissingPurchases() = runComposeUiTest {
        show(state.copy(budget = month.copy(ready = false)))
        onNodeWithText("still fetching these cards", substring = true).assertExists()
    }

    @Test
    fun sandboxIdentifiesInventedTransactions() = runComposeUiTest {
        show(state.copy(budget = month.copy(sandbox = true)))
        onNodeWithText("test banks and made-up purchases", substring = true).assertExists()
    }

    @Test
    fun pendingAmountIsExplained() = runComposeUiTest {
        show(state.copy(budget = month.copy(pending = 78.0)))
        onNodeWithText("$78 of this hasn't settled", substring = true).assertExists()
    }

    @Test
    fun relinkWarningOpensAccounts() = runComposeUiTest {
        show(state.copy(budget = month.copy(cards = listOf(month.cards.first().copy(needsRelink = true)))))
        tapAndSettle(onNodeWithText("wants you to sign in again", substring = true))
        assertEquals(listOf("accounts"), commands)
    }

    @Test
    fun loanOnlyCardExplainsMissingPurchases() = runComposeUiTest {
        show(state.copy(budget = month.copy(cards = listOf(month.cards.first().copy(readsPurchases = false)))))
        tapAndSettle(onNodeWithText("wasn't linked for its purchases", substring = true))
        assertEquals(listOf("accounts"), commands)
    }

    @Test
    fun manualReadRequestsSync() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Read the cards now"))
        assertEquals(listOf("sync"), commands)
    }

    @Test
    fun requestedSyncReplacesStaleTimestamp() = runComposeUiTest {
        show(state.copy(syncRequested = true))
        onNodeWithText("Reading the cards…").assertExists()
        onNodeWithText("Reading…").assertExists()
        onNodeWithText("Read the cards now").assertDoesNotExist()
    }

    @Test
    fun limitsShortcutOpensSettings() = runComposeUiTest {
        show()
        tapAndSettle(onNodeWithText("Limits and cards"))
        assertEquals(listOf("settings"), commands)
    }

    @Test
    fun pastMonthReturnsToCurrentWithoutHardcodingDate() = runComposeUiTest {
        show(BudgetFixtures.lookingBack)
        tapAndSettle(onNodeWithText("Back to this month"))
        assertEquals(listOf<String?>(null), months)
    }

    @Test
    fun emptyListDoesNotLookLikeAnEmptySearch() = runComposeUiTest {
        show(state.copy(budget = month.copy(purchases = emptyList())))
        onNodeWithText("Nothing has been bought on these cards this month.").assertExists()
        onNodeWithText("Nothing here this month.").assertDoesNotExist()
    }

    @Test
    fun searchIncludesNotesAndIgnoresCase() = runComposeUiTest {
        val items = month.purchases.take(2)
        val first = items.first().copy(name = "Kiosk", note = "Spare cable")
        show(state.copy(budget = month.copy(purchases = listOf(first, items.last()))))
        edit("search", "  CABLE ")
        onNodeWithText("Kiosk").assertExists()
        onNodeWithTag("finance_budget_purchase_${items.last().id}").assertDoesNotExist()
    }

    @Test
    fun clearSearchBringsBackPurchases() = runComposeUiTest {
        show()
        edit("search", "nomatch123")
        onNodeWithText("Nothing here this month.").assertExists()
        tapAndSettle(onNodeWithContentDescription("Clear search"))
        onNodeWithTag("finance_budget_purchase_${month.purchases.first().id}").assertExists()
    }

    @Test
    fun savePurchaseNoteTargetsOpenPurchase() = runComposeUiTest {
        purchase()
        edit("note", "Work supplies")
        tapAndSettle(onNodeWithText("Save note"))
        assertEquals(listOf<Pair<String, String?>>(month.purchases.first().id to "Work supplies"), notes)
    }

    @Test
    fun removingNotePassesNull() = runComposeUiTest {
        purchase("Original")
        tapAndSettle(onNodeWithText("Remove note"))
        assertEquals(listOf<Pair<String, String?>>(month.purchases.first().id to null), notes)
    }

    @Test
    fun whitespaceChangesDoNotOfferToSave() = runComposeUiTest {
        purchase("Original")
        edit("note", " Original ")
        onNodeWithText("Save note").assertDoesNotExist()
        onNodeWithText("Remove note").assertHasClickAction()
    }

    @Test
    fun settingsFailureDoesNotExposeBlankEditableLimits() = runComposeUiTest {
        show(BudgetUiState(loading = false, problemText = "Offline".asUiText()), settings = true)
        onNodeWithText("Offline").assertExists()
        onNodeWithText("The whole month").assertDoesNotExist()
    }

    @Test
    fun updatingTotalPreservesIndividualAndFamilyLimits() = runComposeUiTest {
        settings()
        edit("limit_total", "3210.50")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(listOf(BudgetConfigPatch(limits = month.config.limits.copy(total = 3210.5))), changes)
    }

    @Test
    fun blankFamilyLimitRemovesOnlyThatCap() = runComposeUiTest {
        settings()
        edit("limit_family", "")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(month.config.limits.copy(family = null), changes.single().limits)
    }

    @Test
    fun personalLimitUsesNameAndIgnoresCurrencyCharacters() = runComposeUiTest {
        settings()
        edit("limit_person_Sam", "$815")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(mapOf("Alex" to 900.0, "Sam" to 815.0), changes.single().limits?.people)
    }

    @Test
    fun malformedFieldBlocksTheWholePatch() = runComposeUiTest {
        settings()
        edit("limit_family", "1..2")
        edit("limit_total", "3000")
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(emptyList(), changes)
    }

    @Test
    fun unchangedLimitsCannotBeSubmitted() = runComposeUiTest {
        settings()
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(emptyList(), changes)
    }

    @Test
    fun savingLocksAlertAndLineControls() = runComposeUiTest {
        show(state.copy(saving = true), settings = true, finance = sheet)
        onNodeWithText("The month's limit").assertIsNotEnabled()
        onNodeWithText("Rent").assertIsNotEnabled()
        onNodeWithText("Saving…").assertExists()
    }

    @Test
    fun suggestionUsesCardExpensesBeforeSavings() = runComposeUiTest {
        settings(BudgetFixtures.month(limit = null), sheet)
        tapAndSettle(onNodeWithText("Use the sheet's $620"))
        assertEquals(emptyList(), changes)
        tapAndSettle(onNodeWithText("Save"))
        assertEquals(620.0, changes.single().limits?.total)
    }

    @Test
    fun noCardExpensesFallsBackToSavings() = runComposeUiTest {
        settings(BudgetFixtures.month(limit = null))
        onNodeWithText("Use the sheet's $4,353").assertHasClickAction()
    }

    @Test
    fun tickingBillAddsItToExistingCardLines() = runComposeUiTest {
        settings(finance = sheet)
        onNodeWithText("Rent").assertIsOff()
        tapAndSettle(onNodeWithText("Rent"))
        assertEquals(month.config.cardPaidLines + "Rent", changes.single().cardPaidLines)
    }

    @Test
    fun untickingALinePreservesOtherLines() = runComposeUiTest {
        settings(finance = sheet)
        onNodeWithText("Groceries").assertIsOn()
        tapAndSettle(onNodeWithText("Groceries"))
        assertEquals(month.config.cardPaidLines - "Groceries", changes.single().cardPaidLines)
    }

    @Test
    fun missingExpenseSheetDoesNotImplyZeroBills() = runComposeUiTest {
        settings()
        onNodeWithText("expense lines haven't been read", substring = true).assertExists()
        onNodeWithText("Bills not on a card", substring = true).assertDoesNotExist()
    }

    @Test
    fun settingsWithoutCardsExplainMissingRoles() = runComposeUiTest {
        settings(BudgetFixtures.noCards)
        onNodeWithText("No credit card is linked yet.").assertExists()
        onNodeWithText("The whole month").assertExists()
    }

    @Test
    fun noPeopleLeavesOnlyHouseholdLimits() = runComposeUiTest {
        settings(month.copy(config = month.config.copy(people = emptyList())))
        onNodeWithText("sheet names nobody yet", substring = true).assertExists()
        onNodeWithTag("finance_budget_limit_person_Sam").assertDoesNotExist()
    }

    @Test
    fun forgetPersonRuleUsesMerchantKey() = runComposeUiTest {
        settings(month.copy(config = month.config.copy(rules = month.config.rules.take(1), lineRules = emptyList())))
        tapAndSettle(onNodeWithText("Forget"))
        assertEquals(listOf("person:corner coffee"), commands)
    }

    @Test
    fun forgetLineRuleUsesSeparateCallback() = runComposeUiTest {
        settings(month.copy(config = month.config.copy(rules = emptyList())))
        onNodeWithText("Budget line: Groceries").assertExists()
        tapAndSettle(onNodeWithText("Forget"))
        assertEquals(listOf("line:warehouse club"), commands)
    }

    @Test
    fun noRulesExplainsHowToRememberAShop() = runComposeUiTest {
        settings(month.copy(config = month.config.copy(rules = emptyList(), lineRules = emptyList())))
        onNodeWithText("to remember its shop", substring = true).assertExists()
        onNodeWithText("Forget").assertDoesNotExist()
    }
}
