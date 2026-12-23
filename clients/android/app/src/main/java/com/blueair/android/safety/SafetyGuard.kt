package com.blueair.android.safety

import com.blueair.android.protocol.AXElement
import com.blueair.android.protocol.ProtocolModes

/**
 * Pure-Kotlin representation of an Android Accessibility node before wire serialization.
 * Password nodes MUST have `isPassword = true` and MUST never expose `text`/`value` to the wire.
 */
data class AXNode(
    val n: Int,
    val role: String,
    val title: String = "",
    val label: String = "",
    val hint: String = "",
    val value: String = "",
    val viewId: String = "",
    val x: Int,
    val y: Int,
    val w: Int,
    val h: Int,
    val enabled: Boolean = true,
    val focused: Boolean = false,
    val clickable: Boolean = false,
    val editable: Boolean = false,
    val isPassword: Boolean = false,
    val packageName: String? = null,
    val dialog: String? = null,
) {
    fun centerX(): Int = x + (w / 2)
    fun centerY(): Int = y + (h / 2)
}

/**
 * Client-side safety enforcement matching Blue Air's defense-in-depth contract:
 * 1. Dry-Run and Guide modes NEVER execute mutating gestures, key presses, text input, or app launches.
 * 2. Drive mode requires explicit user consent (`driveConsent == true`).
 * 3. Password / secure fields are strictly skipped / redacted so their values never leave the device.
 */
object SafetyGuard {

    sealed interface GateResult {
        data object Allowed : GateResult
        data class Simulated(val reason: String) : GateResult
        data class Denied(val errorCode: String, val reason: String) : GateResult
    }

    fun isMutating(cmd: ParsedCommand): Boolean = when (cmd) {
        is ParsedCommand.NoInput,
        is ParsedCommand.Wait -> false
        is ParsedCommand.Move,
        is ParsedCommand.Click,
        is ParsedCommand.DoubleClick,
        is ParsedCommand.Drag,
        is ParsedCommand.Scroll,
        is ParsedCommand.TypeText,
        is ParsedCommand.TypeElement,
        is ParsedCommand.PressElement,
        is ParsedCommand.FocusElement,
        is ParsedCommand.PressKey,
        is ParsedCommand.HoldKey,
        is ParsedCommand.ReleaseKey,
        is ParsedCommand.OpenApp -> true
    }

    fun evaluateExecution(
        sessionMode: String,
        cmdMode: String?,
        driveConsent: Boolean,
        command: ParsedCommand,
        targetIsPassword: Boolean = false,
        confirmed: Boolean = false,
        stopped: Boolean = false,
    ): GateResult {
        if (stopped) {
            return GateResult.Denied("stopped", "Session stopped by user")
        }
        if (cmdMode != null && cmdMode != sessionMode) {
            return GateResult.Denied(
                "bad_command",
                "mode $cmdMode in a $sessionMode session"
            )
        }
        if (!isMutating(command)) {
            return GateResult.Allowed
        }
        return when (sessionMode) {
            ProtocolModes.DRY_RUN -> GateResult.Simulated("dry-run: simulated ${command::class.simpleName}")
            ProtocolModes.GUIDE -> GateResult.Denied(
                "bad_command",
                "guide mode never dispatches gestures or text input"
            )
            ProtocolModes.DRIVE -> {
                if (!driveConsent) {
                    GateResult.Denied("bad_command", "drive requires explicit consent")
                } else if (targetIsPassword && !confirmed &&
                    (command is ParsedCommand.TypeText || command is ParsedCommand.TypeElement)
                ) {
                    GateResult.Denied("secure_field", "password field requires explicit confirmation")
                } else {
                    GateResult.Allowed
                }
            }
            ProtocolModes.BACKGROUND -> {
                if (targetIsPassword && !confirmed &&
                    (command is ParsedCommand.TypeText || command is ParsedCommand.TypeElement)
                ) {
                    GateResult.Denied("secure_field", "password field requires explicit confirmation")
                } else {
                    GateResult.Allowed
                }
            }
            else -> GateResult.Denied("bad_command", "unknown mode $sessionMode")
        }
    }

    /**
     * Filters out password nodes entirely from wire `AXElement` serialization
     * so password field contents or values NEVER leave the device.
     */
    fun filterSecureNodesForWire(nodes: List<AXNode>): List<AXElement> {
        return nodes
            .filterNot { it.isPassword }
            .mapIndexed { idx, node ->
                AXElement(
                    n = if (node.n > 0) node.n else idx + 1,
                    role = node.role,
                    title = node.title.takeIf { it.isNotBlank() },
                    label = node.label.takeIf { it.isNotBlank() && it != node.title },
                    placeholder = node.hint.takeIf { it.isNotBlank() },
                    id = node.viewId.takeIf { it.isNotBlank() },
                    value = node.value.takeIf { it.isNotBlank() },
                    enabled = node.enabled,
                    dialog = node.dialog?.takeIf { it.isNotBlank() },
                    x = node.x,
                    y = node.y,
                    w = node.w,
                    h = node.h,
                )
            }
    }

    fun hasVisiblePasswordNode(nodes: List<AXNode>): Boolean = nodes.any { it.isPassword }
}
