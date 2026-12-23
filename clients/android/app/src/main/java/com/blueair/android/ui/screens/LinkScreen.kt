package com.blueair.android.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.QrCodeScanner
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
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
import androidx.compose.ui.unit.dp
import com.blueair.android.BlueAirUiState
import com.blueair.android.link.DiscoveredPeer
import com.blueair.android.ui.components.ObsidianCard
import com.blueair.android.ui.components.StatusPill
import com.blueair.android.ui.theme.BlueAirColors

@Composable
fun LinkScreen(
    state: BlueAirUiState,
    onRefreshDiscovery: () -> Unit,
    onSelectPeer: (DiscoveredPeer) -> Unit,
    onUpdateInputs: (host: String, port: Int, pin: String, relayUrl: String) -> Unit,
    onConnectPair: () -> Unit,
    onDisconnect: () -> Unit,
    onApplyPairingUri: (String) -> Unit,
    onLaunchQrScanner: () -> Unit,
    onSetPreferRelay: (Boolean) -> Unit,
    onSetClipboardSync: (Boolean) -> Unit,
    onSendClipboard: () -> Unit,
    onSendQuickPcCommand: (String) -> Unit,
) {
    var hostInput by remember(state.linkHost) { mutableStateOf(state.linkHost) }
    var portInput by remember(state.linkPort) { mutableStateOf(state.linkPort.toString()) }
    var pinInput by remember(state.linkPin) { mutableStateOf(state.linkPin) }
    var relayInput by remember(state.linkRelayUrl) { mutableStateOf(state.linkRelayUrl) }
    var qrUriInput by remember { mutableStateOf("") }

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
                        Text("Blue Air Link", style = MaterialTheme.typography.titleLarge)
                        Text(
                            text = "Pair Windows PC & Android over Wi-Fi or Relay",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    StatusPill(
                        label = when {
                            state.linkPaired -> "Paired: ${state.linkedPcName}"
                            state.linkConnected -> "Connected"
                            else -> "Not Linked"
                        },
                        dotColor = when {
                            state.linkPaired -> BlueAirColors.EmeraldOk
                            state.linkConnected -> BlueAirColors.SkyAccent
                            else -> BlueAirColors.TextSecondary
                        },
                    )
                }

                if (state.linkPaired || state.linkConnected) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Button(
                            onClick = onSendClipboard,
                            colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                            modifier = Modifier.weight(1f),
                        ) {
                            Icon(Icons.Rounded.ContentCopy, contentDescription = null, tint = BlueAirColors.ObsidianBg)
                            Spacer(modifier = Modifier.width(6.dp))
                            Text("Sync Clipboard", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                        }
                        OutlinedButton(
                            onClick = onDisconnect,
                            border = BorderStroke(1.dp, BlueAirColors.StopRed),
                        ) {
                            Text("Disconnect", color = BlueAirColors.StopRed)
                        }
                    }
                }
            }
        }

        item {
            ObsidianCard {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Discovered PCs (mDNS / LAN)", style = MaterialTheme.typography.titleMedium)
                    IconButton(onClick = onRefreshDiscovery) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "Refresh discovery", tint = BlueAirColors.SkyAccent)
                    }
                }
                if (state.discoveredPeers.isEmpty()) {
                    Text(
                        text = "Scanning _blueair._tcp. and UDP beacon 8767... Make sure Windows Blue Air UI is running on the same Wi-Fi.",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }

        items(state.discoveredPeers, key = { it.key }) { peer ->
            ObsidianCard(
                modifier = Modifier.clickable { onSelectPeer(peer) },
                containerColor = BlueAirColors.ObsidianElevated,
                borderColor = BlueAirColors.SkyAccent.copy(alpha = 0.45f),
            ) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column {
                        Text(peer.deviceName, style = MaterialTheme.typography.titleMedium)
                        Text("${peer.host}:${peer.port} · ${peer.source}", style = MaterialTheme.typography.bodySmall)
                    }
                    Text("Select", color = BlueAirColors.SkyAccent, fontWeight = FontWeight.SemiBold)
                }
            }
        }

        item {
            ObsidianCard {
                Text("QR Pair URI / Scanner", style = MaterialTheme.typography.titleMedium)
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    OutlinedTextField(
                        value = qrUriInput,
                        onValueChange = { qrUriInput = it },
                        modifier = Modifier.weight(1f),
                        placeholder = { Text("blueair://pair?host=...&pin=...", style = MaterialTheme.typography.bodySmall) },
                        singleLine = true,
                    )
                    IconButton(onClick = onLaunchQrScanner) {
                        Icon(Icons.Rounded.QrCodeScanner, contentDescription = "Scan QR", tint = BlueAirColors.SkyAccent)
                    }
                }
                Button(
                    onClick = {
                        if (qrUriInput.isNotBlank()) {
                            onApplyPairingUri(qrUriInput)
                        }
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Pair from URI", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                }
            }
        }

        item {
            ObsidianCard {
                Text("Manual Host & 6-Digit PIN", style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = hostInput,
                        onValueChange = { hostInput = it },
                        label = { Text("PC Host / IP") },
                        modifier = Modifier.weight(2f),
                        singleLine = true,
                    )
                    OutlinedTextField(
                        value = portInput,
                        onValueChange = { portInput = it.filter { c -> c.isDigit() } },
                        label = { Text("Port") },
                        modifier = Modifier.weight(1f),
                        singleLine = true,
                    )
                }
                OutlinedTextField(
                    value = pinInput,
                    onValueChange = { pinInput = it.filter { c -> c.isDigit() }.take(6) },
                    label = { Text("6-Digit PIN") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
                OutlinedTextField(
                    value = relayInput,
                    onValueChange = { relayInput = it },
                    label = { Text("Remote Relay URL (optional wss://...)") },
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Use Remote Relay wss://", style = MaterialTheme.typography.bodyMedium)
                    Switch(checked = state.preferRelay, onCheckedChange = onSetPreferRelay)
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text("Two-way Clipboard Sync", style = MaterialTheme.typography.bodyMedium)
                    Switch(checked = state.clipboardSyncEnabled, onCheckedChange = onSetClipboardSync)
                }
                Button(
                    onClick = {
                        val port = portInput.toIntOrNull()?.coerceIn(1, 65535) ?: 8766
                        onUpdateInputs(hostInput, port, pinInput, relayInput)
                        onConnectPair()
                    },
                    colors = ButtonDefaults.buttonColors(containerColor = BlueAirColors.SkyAccent),
                    modifier = Modifier.fillMaxWidth(),
                ) {
                    Text("Connect & Pair", color = BlueAirColors.ObsidianBg, fontWeight = FontWeight.Bold)
                }
            }
        }

        item {
            ObsidianCard {
                Text("Cross-Device Quick Actions", style = MaterialTheme.typography.titleMedium)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(
                        onClick = { onSendQuickPcCommand("PC pe Chrome kholo") },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("PC pe Chrome kholo", style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedButton(
                        onClick = { onSendQuickPcCommand("PC pe Notepad kholo") },
                        modifier = Modifier.weight(1f),
                    ) {
                        Text("PC pe Notepad", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
        item { Spacer(modifier = Modifier.height(16.dp)) }
    }
}
