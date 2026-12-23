package com.blueair.android.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.MicOff
import androidx.compose.material.icons.rounded.ScreenShare
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material.icons.rounded.StopScreenShare
import androidx.compose.material.icons.rounded.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.blueair.android.BlueAirUiState
import com.blueair.android.protocol.ProtocolModes
import com.blueair.android.ui.components.ObsidianCard
import com.blueair.android.ui.components.StatusPill
import com.blueair.android.ui.theme.BlueAirColors

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ControlScreen(
    state: BlueAirUiState,
    onConnectToggle: () -> Unit,
    onModeSelect: (String) -> Unit,
    onDriveConsentReply: (Boolean) -> Unit,
    onConfirmReply: (Boolean) -> Unit,
    onTogglePtt: () -> Unit,
    onSubmitText: (String) -> Unit,
    onEmergencyStop: () -> Unit,
    onOpenAccessibilitySettings: () -> Unit,
    onOpenOverlaySettings: () -> Unit,
    onToggleOverlay: () -> Unit,
    onRequestMicrophone: () -> Unit,
    onToggleScreenCapture: () -> Unit,
) {
    var inputText by remember { mutableStateOf("") }

    if (state.showDriveConsentDialog) {
        AlertDialog(
            onDismissRequest = { onDriveConsentReply(false) },
            containerColor = BlueAirColors.ObsidianSurface,
            icon = {
                Icon(
                    imageVector = Icons.Rounded.Warning,
                    contentDescription = null,
                    tint = BlueAirColors.AmberWarn,
                )
            },
            title = { Text("Enable Drive Mode?") },
            text = {
                Text(
                    "Drive mode lets Blue Air dispatch real taps, swipes, text input, and app launches on your Android device via AccessibilityService. Password fields remain hidden and require confirmation. You can stop anytime with the red STOP button.",
                    style = MaterialTheme.typography.bodyMedium,
                )
            },
            confirmButton = {
                Button(
                    onClick = { onDriveConsentReply(true) },
                    colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                ) {
                    Text("I Consent", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { onDriveConsentReply(false) }) {
                    Text("Stay Safe")
                }
            },
        )
    }

    state.pendingConfirm?.let { req ->
        AlertDialog(
            onDismissRequest = { onConfirmReply(false) },
            containerColor = BlueAirColors.ObsidianSurface,
            icon = {
                Icon(
                    imageVector = Icons.Rounded.Warning,
                    contentDescription = null,
                    tint = BlueAirColors.AmberWarn,
                )
            },
            title = { Text("Confirm Action (${state.confirmRemainingSeconds}s)") },
            text = {
                Text(
                    req.summary,
                    style = MaterialTheme.typography.bodyMedium,
                )
            },
            confirmButton = {
                Button(
                    onClick = { onConfirmReply(true) },
                    colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                ) {
                    Text("Approve", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { onConfirmReply(false) }) {
                    Text("Deny", color = BlueAirColors.StopRed)
                }
            },
        )
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 14.dp),
        contentPadding = PaddingValues(vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            ObsidianCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text(
                            text = "Blue Air Assistant",
                            style = MaterialTheme.typography.titleLarge,
                        )
                        Text(
                            text = state.brainUrl,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Button(
                        onClick = onConnectToggle,
                        colors = ButtonDefaults.buttonColors(
                            containerColor = if (state.brainConnected) BlueAirColors.ObsidianElevated else BlueAirColors.SkyAccent,
                        ),
                    ) {
                        Text(
                            text = if (state.brainConnected) "Disconnect" else "Connect",
                            color = if (state.brainConnected) BlueAirColors.TextPrimary else BlueAirColors.ObsidianBg,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    StatusPill(
                        label = if (state.brainConnected) "Brain: ${state.brainLabel}" else "Brain: Offline",
                        dotColor = if (state.brainConnected) BlueAirColors.EmeraldOk else BlueAirColors.TextSecondary,
                    )
                    StatusPill(
                        label = if (state.linkPaired) "Linked: ${state.linkedPcName}" else "Link: Unpaired",
                        dotColor = if (state.linkPaired) BlueAirColors.SkyAccent else BlueAirColors.TextSecondary,
                    )
                    StatusPill(
                        label = "Lang: ${state.speechLanguage.displayName}",
                        dotColor = BlueAirColors.SkyAccent,
                    )
                }

                state.statusBanner?.let { banner ->
                    Text(
                        text = banner,
                        style = MaterialTheme.typography.bodySmall,
                        color = BlueAirColors.SkySoft,
                    )
                }
            }
        }

        item {
            ObsidianCard(
                borderColor = BlueAirColors.StopRed.copy(alpha = 0.7f),
                containerColor = Color(0xFF210F18),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text(
                            text = "Emergency Stop",
                            style = MaterialTheme.typography.titleMedium,
                            color = Color.White,
                        )
                        Text(
                            text = "NACK escape, halt gestures, barge-in TTS & Link stop",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Spacer(modifier = Modifier.width(10.dp))
                    Button(
                        onClick = onEmergencyStop,
                        colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.StopRed),
                        shape = RoundedCornerShape(12.dp),
                    ) {
                        Icon(Icons.Rounded.Stop, contentDescription = null, tint = Color.White)
                        Spacer(modifier = Modifier.width(4.dp))
                        Text("STOP", color = Color.White, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        item {
            ObsidianCard {
                Text("Safety Mode", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    val modes = listOf(
                        ProtocolModes.DRY_RUN to "Dry-Run",
                        ProtocolModes.GUIDE to "Guide",
                        ProtocolModes.DRIVE to "Drive",
                    )
                    modes.forEach { (modeKey, title) ->
                        val selected = state.mode == modeKey
                        FilterChip(
                            selected = selected,
                            onClick = { onModeSelect(modeKey) },
                            label = {
                                Text(
                                    title,
                                    fontWeight = if (selected) FontWeight.Bold else FontWeight.Normal,
                                )
                            },
                            colors = FilterChipDefaults.filterChipColors(
                                selectedContainerColor = if (modeKey == ProtocolModes.DRIVE) {
                                    BlueAirColors.AmberWarn.copy(alpha = 0.25f)
                                } else {
                                    BlueAirColors.SkyAccent.copy(alpha = 0.25f)
                                },
                                selectedLabelColor = BlueAirColors.TextPrimary,
                            ),
                        )
                    }
                }
                Text(
                    text = when (state.mode) {
                        ProtocolModes.DRIVE -> "Drive consented: Accessibility taps, typing & app launch active."
                        ProtocolModes.GUIDE -> "Guide mode: explains and points only, never dispatches input."
                        else -> "Dry-Run mode (default safe): simulates actions without touching the screen."
                    },
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }

        item {
            ObsidianCard {
                Text("Permissions & Capture", style = MaterialTheme.typography.titleMedium)
                PermissionRow(
                    title = "Accessibility Control",
                    granted = state.permissions.accessibilityEnabled,
                    actionLabel = if (state.permissions.accessibilityEnabled) "Enabled" else "Enable",
                    onClick = onOpenAccessibilitySettings,
                )
                PermissionRow(
                    title = "Floating Overlay Pill",
                    granted = state.permissions.overlayEnabled,
                    actionLabel = when {
                        !state.permissions.overlayEnabled -> "Grant"
                        state.permissions.overlayVisible -> "Hide Pill"
                        else -> "Show Pill"
                    },
                    onClick = {
                        if (!state.permissions.overlayEnabled) onOpenOverlaySettings() else onToggleOverlay()
                    },
                )
                PermissionRow(
                    title = "Microphone (24kHz PTT)",
                    granted = state.permissions.microphoneGranted,
                    actionLabel = if (state.permissions.microphoneGranted) "Ready" else "Grant",
                    onClick = onRequestMicrophone,
                )
                PermissionRow(
                    title = "Screen Capture Stream",
                    granted = state.permissions.screenCaptureActive,
                    actionLabel = if (state.permissions.screenCaptureActive) "Stop Stream" else "Start Stream",
                    onClick = onToggleScreenCapture,
                    icon = if (state.permissions.screenCaptureActive) Icons.Rounded.StopScreenShare else Icons.Rounded.ScreenShare,
                )
            }
        }

        item {
            ObsidianCard {
                Text("Voice & Text Command (Hindi / Hinglish / English)", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    OutlinedTextField(
                        value = inputText,
                        onValueChange = { inputText = it },
                        modifier = Modifier.weight(1f),
                        placeholder = {
                            Text(
                                "e.g. PC pe Chrome kholo / Open Settings",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        },
                        singleLine = true,
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = BlueAirColors.SkyAccent,
                            unfocusedBorderColor = BlueAirColors.ObsidianBorder,
                        ),
                    )
                    IconButton(
                        onClick = onTogglePtt,
                        modifier = Modifier
                            .size(48.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(
                                if (state.isListening) BlueAirColors.EmeraldOk else BlueAirColors.ObsidianElevated
                            ),
                    ) {
                        Icon(
                            imageVector = if (state.isListening) Icons.Rounded.Mic else Icons.Rounded.MicOff,
                            contentDescription = "Push to Talk",
                            tint = if (state.isListening) Color.White else BlueAirColors.SkyAccent,
                        )
                    }
                    IconButton(
                        onClick = {
                            if (inputText.isNotBlank()) {
                                onSubmitText(inputText)
                                inputText = ""
                            }
                        },
                        modifier = Modifier
                            .size(48.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(BlueAirColors.SkyAccent),
                    ) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.Send,
                            contentDescription = "Send command",
                            tint = BlueAirColors.ObsidianBg,
                        )
                    }
                }
            }
        }

        item {
            Text(
                text = "Shared Conversation Timeline",
                style = MaterialTheme.typography.titleMedium,
                modifier = Modifier.padding(top = 4.dp),
            )
        }

        if (state.timeline.isEmpty()) {
            item {
                ObsidianCard {
                    Text(
                        text = "No messages yet. Speak with PTT or type a command in English, Hindi, or Hinglish.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        } else {
            items(state.timeline.reversed(), key = { it.id }) { entry ->
                val isUser = entry.role == "user"
                ObsidianCard(
                    containerColor = if (isUser) BlueAirColors.ObsidianElevated else BlueAirColors.ObsidianSurface,
                    borderColor = if (isUser) BlueAirColors.SkyAccent.copy(alpha = 0.4f) else BlueAirColors.ObsidianBorder,
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(
                            text = if (isUser) "You" else "Blue Air",
                            style = MaterialTheme.typography.bodySmall,
                            color = if (isUser) BlueAirColors.SkyAccent else BlueAirColors.EmeraldOk,
                            fontWeight = FontWeight.Bold,
                        )
                        Text(
                            text = entry.source,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Text(
                        text = entry.text,
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}

@Composable
private fun PermissionRow(
    title: String,
    granted: Boolean,
    actionLabel: String,
    onClick: () -> Unit,
    icon: androidx.compose.ui.graphics.vector.ImageVector? = null,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 42.dp),
        horizontalArrangement = Arrangement.SpaceBetween,
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            modifier = Modifier.weight(1f),
        ) {
            Icon(
                imageVector = icon ?: if (granted) Icons.Rounded.CheckCircle else Icons.Rounded.Warning,
                contentDescription = null,
                tint = if (granted) BlueAirColors.EmeraldOk else BlueAirColors.AmberWarn,
                modifier = Modifier.size(18.dp),
            )
            Spacer(modifier = Modifier.width(8.dp))
            Text(text = title, style = MaterialTheme.typography.bodyMedium)
        }
        OutlinedButton(
            onClick = onClick,
            border = BorderStroke(1.dp, BlueAirColors.ObsidianBorder),
            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 4.dp),
        ) {
            Text(actionLabel, style = MaterialTheme.typography.bodySmall, color = BlueAirColors.SkyAccent)
        }
    }
}
