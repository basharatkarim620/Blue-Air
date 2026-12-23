package com.blueair.android

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import com.blueair.android.capture.ScreenCaptureService
import com.blueair.android.overlay.FloatingOverlayService
import com.blueair.android.ui.screens.ControlScreen
import com.blueair.android.ui.screens.LinkScreen
import com.blueair.android.ui.screens.SettingsScreen
import com.blueair.android.ui.theme.BlueAirColors
import com.blueair.android.ui.theme.BlueAirTheme

class MainActivity : ComponentActivity() {

    private lateinit var viewModel: BlueAirViewModel

    private val micPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) { granted ->
        viewModel.refreshPermissions(micGranted = granted)
    }

    private val notificationPermissionLauncher = registerForActivityResult(
        ActivityResultContracts.RequestPermission()
    ) {}

    private val mediaProjectionLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        if (result.resultCode == Activity.RESULT_OK && result.data != null) {
            val intent = ScreenCaptureService.startIntent(this, result.resultCode, result.data!!)
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                startForegroundService(intent)
            } else {
                startService(intent)
            }
        }
        viewModel.refreshPermissions()
    }

    private val qrScannerLauncher = registerForActivityResult(
        ActivityResultContracts.StartActivityForResult()
    ) { result ->
        val raw = result.data?.getStringExtra("SCAN_RESULT") ?: result.data?.dataString
        if (!raw.isNullOrBlank()) {
            viewModel.applyPairingUri(raw)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        viewModel = (application as BlueAirApplication).viewModel
        handleIncomingPairingIntent(intent)

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            notificationPermissionLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
        }

        setContent {
            BlueAirTheme {
                val state by viewModel.uiState.collectAsState()
                MainAppScaffold(
                    state = state,
                    viewModel = viewModel,
                    onOpenAccessibilitySettings = {
                        startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
                    },
                    onOpenOverlaySettings = {
                        val intent = Intent(
                            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                            Uri.parse("package:$packageName"),
                        )
                        startActivity(intent)
                    },
                    onToggleOverlay = {
                        if (FloatingOverlayService.runningFlow.value) {
                            FloatingOverlayService.hide(this)
                        } else {
                            FloatingOverlayService.show(this)
                        }
                        viewModel.refreshPermissions()
                    },
                    onRequestMicrophone = {
                        micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                    },
                    onTogglePtt = {
                        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == android.content.pm.PackageManager.PERMISSION_GRANTED) {
                            viewModel.togglePushToTalk()
                        } else {
                            micPermissionLauncher.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    },
                    onToggleScreenCapture = {
                        if (ScreenCaptureService.runningFlow.value) {
                            ScreenCaptureService.stop(this)
                        } else {
                            val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
                            mediaProjectionLauncher.launch(mgr.createScreenCaptureIntent())
                        }
                    },
                    onLaunchQrScanner = {
                        try {
                            val scanIntent = Intent("com.google.zxing.client.android.SCAN").apply {
                                putExtra("SCAN_MODE", "QR_CODE_MODE")
                            }
                            qrScannerLauncher.launch(scanIntent)
                        } catch (_: Throwable) {
                            // No external barcode app installed; user can paste blueair://pair URI directly
                            viewModel.applyPairingUri("")
                        }
                    },
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleIncomingPairingIntent(intent)
    }

    override fun onResume() {
        super.onResume()
        viewModel.refreshPermissions()
    }

    private fun handleIncomingPairingIntent(intent: Intent?) {
        val data = intent?.data ?: return
        if (data.scheme.equals("blueair", ignoreCase = true) && data.host.equals("pair", ignoreCase = true)) {
            viewModel.applyPairingUri(data.toString())
        }
    }
}

@Composable
private fun MainAppScaffold(
    state: BlueAirUiState,
    viewModel: BlueAirViewModel,
    onOpenAccessibilitySettings: () -> Unit,
    onOpenOverlaySettings: () -> Unit,
    onToggleOverlay: () -> Unit,
    onRequestMicrophone: () -> Unit,
    onTogglePtt: () -> Unit,
    onToggleScreenCapture: () -> Unit,
    onLaunchQrScanner: () -> Unit,
) {
    var selectedTab by rememberSaveable { mutableIntStateOf(0) }

    Scaffold(
        containerColor = BlueAirColors.ObsidianBg,
        bottomBar = {
            NavigationBar(containerColor = BlueAirColors.ObsidianSurface) {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Rounded.Home, contentDescription = "Control") },
                    label = { Text("Control") },
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    icon = { Icon(Icons.Rounded.Link, contentDescription = "Link") },
                    label = { Text("Link") },
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Rounded.Settings, contentDescription = "Settings") },
                    label = { Text("Settings") },
                )
            }
        },
    ) { padding ->
        Box(modifier = Modifier.padding(padding)) {
            when (selectedTab) {
                0 -> ControlScreen(
                    state = state,
                    onConnectToggle = {
                        if (state.brainConnected) viewModel.disconnectBrain() else viewModel.connectBrain()
                    },
                    onModeSelect = { viewModel.requestModeChange(it) },
                    onDriveConsentReply = { viewModel.confirmDriveConsent(it) },
                    onConfirmReply = { viewModel.respondToConfirm(it) },
                    onTogglePtt = onTogglePtt,
                    onSubmitText = { viewModel.submitTextCommand(it) },
                    onEmergencyStop = { viewModel.triggerEmergencyStop(propagateLink = true) },
                    onOpenAccessibilitySettings = onOpenAccessibilitySettings,
                    onOpenOverlaySettings = onOpenOverlaySettings,
                    onToggleOverlay = onToggleOverlay,
                    onRequestMicrophone = onRequestMicrophone,
                    onToggleScreenCapture = onToggleScreenCapture,
                )
                1 -> LinkScreen(
                    state = state,
                    onRefreshDiscovery = { viewModel.linkDiscovery.refreshNow() },
                    onSelectPeer = { viewModel.selectDiscoveredPeer(it) },
                    onUpdateInputs = { host, port, pin, relay ->
                        viewModel.updateLinkConnectionInputs(host, port, pin, relay)
                    },
                    onConnectPair = { viewModel.connectOrPairLink() },
                    onDisconnect = { viewModel.disconnectLink() },
                    onApplyPairingUri = { viewModel.applyPairingUri(it) },
                    onLaunchQrScanner = onLaunchQrScanner,
                    onSetPreferRelay = { viewModel.setPreferRelay(it) },
                    onSetClipboardSync = { viewModel.setClipboardSyncEnabled(it) },
                    onSendClipboard = { viewModel.sendLocalClipboardToPc() },
                    onSendQuickPcCommand = { viewModel.submitTextCommand(it) },
                )
                2 -> SettingsScreen(
                    state = state,
                    onLanguageSelected = { viewModel.updateSpeechLanguage(it) },
                    onVoiceSelected = { viewModel.updateVoicePresetOrId(it) },
                    onElevenLabsEnabled = { viewModel.updateElevenLabsEnabled(it) },
                    onSaveApiKey = { viewModel.saveElevenLabsApiKey(it) },
                    onTestVoice = { viewModel.testElevenLabsVoice() },
                    onStopVoice = { viewModel.voicePlayback.bargeIn() },
                    onUpdateBrainUrl = { viewModel.updateBrainUrl(it) },
                    onUpdateServerConfig = { mode, url -> viewModel.updateServerConfig(mode, url) },
                    onCheckCloudHealth = { viewModel.checkCloudHealth() },
                )
            }
        }
    }
}
