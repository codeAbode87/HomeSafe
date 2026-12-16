package com.meticulouscreations.homesafe.text

import androidx.compose.runtime.Composable
import org.jetbrains.compose.resources.pluralStringResource
import org.jetbrains.compose.resources.stringResource

@Composable
fun UiText.resolve(): String = when (this) {
    is UiText.Verbatim -> value

    is UiText.Resource -> stringResource(res, *resolveArgs(args))

    is UiText.Plural -> pluralStringResource(res, quantity, *resolveArgs(args))

    is UiText.Joined -> {
        val sep = separator.resolve()
        val resolved = parts.map { it.resolve() }
        resolved.joinToString(sep)
    }
}

@Composable
private fun resolveArgs(args: List<Any>): Array<Any> = args.map { if (it is UiText) it.resolve() else it }.toTypedArray()
