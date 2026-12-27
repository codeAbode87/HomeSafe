package com.meticulouscreations.homesafe.assistant

import com.meticulouscreations.homesafe.data.ApiKeyStore

// The model the person picked for the assistant, and what each family meant when last looked up, as
// kept in the assistant's store (`ApiKeyStoreName.ASSISTANT`).

private const val PREF_FAMILY = "family"
private const val PREF_MODELS = "models"

fun ApiKeyStore.savedFamily(): AssistantModelFamily =
    string(PREF_FAMILY)?.let { name -> AssistantModelFamily.entries.firstOrNull { it.name == name } } ?: AssistantModelFamily.Default

fun ApiKeyStore.saveFamily(family: AssistantModelFamily) = saveString(PREF_FAMILY, family.name)

/** Each family's model as last looked up; null when it never was. */
fun ApiKeyStore.savedModels(): List<AssistantModel>? {
    val saved = string(PREF_MODELS)?.lines()?.mapNotNull { line ->
        val (family, id, name) = line.split('\t').takeIf { it.size == 3 } ?: return@mapNotNull null
        val known = AssistantModelFamily.entries.firstOrNull { it.name == family } ?: return@mapNotNull null
        AssistantModel(known, id, name.ifEmpty { null })
    }?.associateBy { it.family } ?: return null
    return AssistantModelFamily.entries.map { saved[it] ?: AssistantModel.fallback(it) }
}

fun ApiKeyStore.saveModels(models: List<AssistantModel>) =
    saveString(PREF_MODELS, models.joinToString("\n") { "${it.family.name}\t${it.id}\t${it.displayName.orEmpty()}" })

/** The model the assistant is on, for the rest of the app to follow. */
fun ApiKeyStore.savedModel(): AssistantModel {
    val family = savedFamily()
    return savedModels()?.firstOrNull { it.family == family } ?: AssistantModel.fallback(family)
}
