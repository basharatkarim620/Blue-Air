package com.blueair.android

import com.blueair.android.protocol.ProtocolModes
import com.blueair.android.safety.AXNode
import com.blueair.android.safety.CommandParser
import com.blueair.android.safety.ParsedCommand
import com.blueair.android.safety.SafetyGuard
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SafetyGuardTest {

    @Test
    fun dryRunSimulatesMutatingCommandsWithoutExecuting() {
        val click = CommandParser.parse("click 420 880").getOrThrow()
        val type = CommandParser.parse("type \"Namaste Blue Air\"").getOrThrow()
        val open = CommandParser.parse("open \"WhatsApp\"").getOrThrow()

        for (cmd in listOf(click, type, open)) {
            val result = SafetyGuard.evaluateExecution(
                sessionMode = ProtocolModes.DRY_RUN,
                cmdMode = ProtocolModes.DRY_RUN,
                driveConsent = false,
                command = cmd,
            )
            assertTrue("Expected Simulated for $cmd, got $result", result is SafetyGuard.GateResult.Simulated)
        }
    }

    @Test
    fun guideModeRefusesEveryMutatingGestureAndInputCommand() {
        val mutatingLines = listOf(
            "click 100 200",
            "double 100 200",
            "drag 10 20 300 400",
            "scroll 300 600 0 -400",
            "type \"hello\"",
            "type #2 \"secret\"",
            "press #1",
            "press back",
            "open \"Chrome\"",
        )
        for (line in mutatingLines) {
            val cmd = CommandParser.parse(line).getOrThrow()
            val result = SafetyGuard.evaluateExecution(
                sessionMode = ProtocolModes.GUIDE,
                cmdMode = ProtocolModes.GUIDE,
                driveConsent = true,
                command = cmd,
            )
            assertTrue("Guide must deny $line", result is SafetyGuard.GateResult.Denied)
        }

        val noInput = CommandParser.parse("say \"Tap the blue button\"").getOrThrow()
        val allowed = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.GUIDE,
            cmdMode = ProtocolModes.GUIDE,
            driveConsent = false,
            command = noInput,
        )
        assertEquals(SafetyGuard.GateResult.Allowed, allowed)
    }

    @Test
    fun driveModeRequiresExplicitConsentAndRefusesCrossMode() {
        val click = CommandParser.parse("click 200 300").getOrThrow()
        val noConsent = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRIVE,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = false,
            command = click,
        )
        assertTrue(noConsent is SafetyGuard.GateResult.Denied)

        val mismatch = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRY_RUN,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = true,
            command = click,
        )
        assertTrue(mismatch is SafetyGuard.GateResult.Denied)

        val consented = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRIVE,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = true,
            command = click,
        )
        assertEquals(SafetyGuard.GateResult.Allowed, consented)
    }

    @Test
    fun passwordFieldsAreFilteredAndNeverExposeText() {
        val nodes = listOf(
            AXNode(
                n = 1,
                role = "textfield",
                title = "Email",
                value = "user@example.com",
                x = 20,
                y = 100,
                w = 600,
                h = 60,
                isPassword = false,
            ),
            AXNode(
                n = 2,
                role = "textfield",
                title = "Password",
                value = "hunter2_secret",
                x = 20,
                y = 200,
                w = 600,
                h = 60,
                isPassword = true,
            ),
            AXNode(
                n = 3,
                role = "button",
                title = "Sign In",
                x = 20,
                y = 300,
                w = 600,
                h = 60,
                isPassword = false,
            ),
        )

        assertTrue(SafetyGuard.hasVisiblePasswordNode(nodes))
        val wire = SafetyGuard.filterSecureNodesForWire(nodes)
        assertEquals(2, wire.size)
        assertTrue(wire.none { it.value == "hunter2_secret" || it.title == "Password" })

        val typeIntoPass = CommandParser.parse("type #2 \"hunter2\"").getOrThrow()
        assertTrue(typeIntoPass is ParsedCommand.TypeElement)
        val denied = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRIVE,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = true,
            command = typeIntoPass,
            targetIsPassword = true,
            confirmed = false,
        )
        assertTrue(denied is SafetyGuard.GateResult.Denied)
        assertEquals("secure_field", (denied as SafetyGuard.GateResult.Denied).errorCode)

        val confirmedOk = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRIVE,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = true,
            command = typeIntoPass,
            targetIsPassword = true,
            confirmed = true,
        )
        assertEquals(SafetyGuard.GateResult.Allowed, confirmedOk)
    }

    @Test
    fun emergencyStopBlocksExecution() {
        val open = CommandParser.parse("open \"Chrome\"").getOrThrow()
        val denied = SafetyGuard.evaluateExecution(
            sessionMode = ProtocolModes.DRIVE,
            cmdMode = ProtocolModes.DRIVE,
            driveConsent = true,
            command = open,
            stopped = true,
        )
        assertTrue(denied is SafetyGuard.GateResult.Denied)
        assertEquals("stopped", (denied as SafetyGuard.GateResult.Denied).errorCode)
        assertFalse(SafetyGuard.isMutating(CommandParser.parse("wait 200").getOrThrow()))
    }
}
