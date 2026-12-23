package com.blueair.android.ui.screens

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
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Visibility
import androidx.compose.material.icons.rounded.VisibilityOff
import androidx.compose.material.icons.rounded.VolumeUp
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import com.blueair.android.BlueAirUiState
import com.blueair.android.audio.IndianVoicePresets
import com.blueair.android.audio.SpeechLanguage
import com.blueair.android.ui.components.ObsidianCard
import com.blueair.android.ui.theme.BlueAirColors

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(
    state: BlueAirUiState,
    onLanguageSelected: (SpeechLanguage) -> Unit,
    onVoiceSelected: (String) -> Unit,
    onElevenLabsEnabled: (Boolean) -> Unit,
    onSaveApiKey: (String) -> Unit,
    onTestVoice: () -> Unit,
    onStopVoice: () -> Unit,
    onUpdateBrainUrl: (String) -> Unit,
    onUpdateServerConfig: (String, String) -> Unit = { _, _ -> },
    onCheckCloudHealth: () -> Unit = {},
) {
    var apiKeyInput by remember { mutableStateOf("") }
    var showApiKey by remember { mutableStateOf(false) }
    var customVoiceInput by remember(state.voicePresetOrId) {
        mutableStateOf(
            if (IndianVoicePresets.PRESETS.any { it.id.equals(state.voicePresetOrId, ignoreCase = true) }) {
                ""
            } else {
                state.voicePresetOrId
            }
        )
    }
    var brainUrlInput by remember(state.brainUrl) { mutableStateOf(state.brainUrl) }
    var apiBaseUrlInput by remember(state.apiBaseUrl) { mutableStateOf(state.apiBaseUrl) }
    var serverModeInput by remember(state.serverMode) { mutableStateOf(state.serverMode) }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(horizontal = 14.dp),
        contentPadding = PaddingValues(vertical = 12.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            ObsidianCard {
                Text("Server & Cloud Connection", style = MaterialTheme.typography.titleMedium)
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    listOf("cloud" to "Cloud", "lan" to "LAN", "local" to "Local").forEach { (id, title) ->
                        FilterChip(
                            selected = serverModeInput == id,
                            onClick = {
                                serverModeInput = id
                                onUpdateServerConfig(id, apiBaseUrlInput)
                            },
                            label = { Text(title) },
                        )
                    }
                }
                OutlinedTextField(
                    value = apiBaseUrlInput,
                    onValueChange = { apiBaseUrlInput = it },
                    label = { Text("Cloud API / Relay Base URL") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
                OutlinedTextField(
                    value = brainUrlInput,
                    onValueChange = { brainUrlInput = it },
                    label = { Text("Brain WebSocket URL") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
                Text(
                    text = "Cloud Status: ${state.cloudStatus}",
                    style = MaterialTheme.typography.bodySmall,
                    color = BlueAirColors.SkySoft,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = {
                            onUpdateServerConfig(serverModeInput, apiBaseUrlInput)
                            onUpdateBrainUrl(brainUrlInput)
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Save URLs", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = {
                            onUpdateServerConfig(serverModeInput, apiBaseUrlInput)
                            onCheckCloudHealth()
                        },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Test Cloud")
                    }
                }
            }
        }

        item {
            ObsidianCard {
                Text("Language & Speech (Auto / En / Hi / Hinglish)", style = MaterialTheme.typography.titleMedium)
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    SpeechLanguage.entries.forEach { lang ->
                        FilterChip(
                            selected = state.speechLanguage == lang,
                            onClick = { onLanguageSelected(lang) },
                            label = { Text(lang.displayName) },
                        )
                    }
                }
                Text(
                    text = state.speechLanguage.sttHint,
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }

        item {
            ObsidianCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("ElevenLabs Indian Voices", style = MaterialTheme.typography.titleMedium)
                        Text(
                            text = "24kHz PCM streaming fallback with instant barge-in",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    Switch(checked = state.elevenLabsEnabled, onCheckedChange = onElevenLabsEnabled)
                }

                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    IndianVoicePresets.PRESETS.forEach { preset ->
                        val selected = state.voicePresetOrId.equals(preset.id, ignoreCase = true)
                        FilterChip(
                            selected = selected,
                            onClick = {
                                customVoiceInput = ""
                                onVoiceSelected(preset.id)
                            },
                            label = { Text("${preset.name} (${preset.gender})") },
                        )
                    }
                }

                val activePreset = IndianVoicePresets.PRESETS.firstOrNull {
                    it.id.equals(state.voicePresetOrId, ignoreCase = true)
                }
                if (activePreset != null) {
                    Text(
                        text = "${activePreset.accent} · ${activePreset.style}",
                        style = MaterialTheme.typography.bodySmall,
                        color = BlueAirColors.SkySoft,
                    )
                }

                OutlinedTextField(
                    value = customVoiceInput,
                    onValueChange = { customVoiceInput = it },
                    label = { Text("Custom ElevenLabs Voice ID (optional)") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
                if (customVoiceInput.isNotBlank()) {
                    OutlinedButton(
                        onClick = { onVoiceSelected(customVoiceInput) },
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Text("Use Custom Voice ID")
                    }
                }

                OutlinedTextField(
                    value = apiKeyInput,
                    onValueChange = { apiKeyInput = it },
                    label = {
                        Text(
                            if (state.elevenLabsKeyConfigured) {
                                "ElevenLabs API Key (encrypted in Keystore)"
                            } else {
                                "ElevenLabs API Key"
                            }
                        )
                    },
                    visualTransformation = if (showApiKey) VisualTransformation.None else PasswordVisualTransformation(),
                    trailingIcon = {
                        IconButton(onClick = { showApiKey = !showApiKey }) {
                            Icon(
                                imageVector = if (showApiKey) Icons.Rounded.VisibilityOff else Icons.Rounded.Visibility,
                                contentDescription = "Toggle API key visibility",
                            )
                        }
                    },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )

                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Button(
                        onClick = {
                            onSaveApiKey(apiKeyInput)
                            apiKeyInput = ""
                        },
                        colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("Save Key", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                    }
                    OutlinedButton(
                        onClick = {
                            if (state.isSpeaking) onStopVoice() else onTestVoice()
                        },
                        modifier = Modifier.weight(1f),
                    ) {
                        Icon(Icons.Rounded.VolumeUp, contentDescription = null)
                        Spacer(modifier = Modifier.width(6.dp))
                        Text(if (state.isSpeaking) "Stop Voice" else "Test Voice")
                    }
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}
