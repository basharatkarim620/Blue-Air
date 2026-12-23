package com.blueair.android

import android.app.Application
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Build
import android.provider.Settings
import com.blueair.android.accessibility.BlueAirAccessibilityService
import com.blueair.android.audio.IndianVoicePresets
import com.blueair.android.audio.SpeechLanguage
import com.blueair.android.audio.VoiceCaptureManager
import com.blueair.android.audio.VoicePlaybackManager
import com.blueair.android.capture.ScreenCaptureService
import com.blueair.android.cloud.CloudSyncClient
import com.blueair.android.link.DeviceTarget
import com.blueair.android.link.DiscoveredPeer
import com.blueair.android.link.LinkClient
import com.blueair.android.link.LinkClipboardPayload
import com.blueair.android.link.LinkCommand
import com.blueair.android.link.LinkContextPayload
import com.blueair.android.link.LinkDiscovery
import com.blueair.android.link.LinkErrorPayload
import com.blueair.android.link.LinkEvents
import com.blueair.android.link.LinkPairedResponse
import com.blueair.android.link.LinkResult
import com.blueair.android.link.LinkRouter
import com.blueair.android.link.LinkStatusPayload
import com.blueair.android.link.LinkStopPayload
import com.blueair.android.link.PairingInfo
import com.blueair.android.link.PairingUriParser
import com.blueair.android.link.RouteKind
import com.blueair.android.overlay.FloatingOverlayService
import com.blueair.android.prefs.BlueAirPreferences
import com.blueair.android.prefs.SecureCredentialStore
import com.blueair.android.protocol.AXQuery
import com.blueair.android.protocol.AXResult
import com.blueair.android.protocol.BrainWebSocketClient
import com.blueair.android.protocol.ClientState
import com.blueair.android.protocol.ClockReport
import com.blueair.android.protocol.Commands
import com.blueair.android.protocol.ConfirmRequest
import com.blueair.android.protocol.DisplayInfo
import com.blueair.android.protocol.ErrorPayload
import com.blueair.android.protocol.LabelUpdated
import com.blueair.android.protocol.LiveActivity
import com.blueair.android.protocol.LiveState
import com.blueair.android.protocol.LiveTranscript
import com.blueair.android.protocol.ProtocolCapabilities
import com.blueair.android.protocol.ProtocolEvents
import com.blueair.android.protocol.ProtocolModes
import com.blueair.android.protocol.Say
import com.blueair.android.protocol.SessionCreate
import com.blueair.android.protocol.SessionCreated
import com.blueair.android.protocol.TaskUpdated
import com.blueair.android.safety.CommandParser
import com.blueair.android.safety.ParsedCommand
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.UUID

data class TimelineEntry(
    val id: String = UUID.randomUUID().toString(),
    val role: String,
    val text: String,
    val source: String = "android",
    val timestampMs: Long = System.currentTimeMillis(),
)

data class PermissionChecklistState(
    val accessibilityEnabled: Boolean = false,
    val overlayEnabled: Boolean = false,
    val microphoneGranted: Boolean = false,
    val screenCaptureActive: Boolean = false,
    val overlayVisible: Boolean = false,
)

data class BlueAirUiState(
    val brainConnected: Boolean = false,
    val brainLabel: String = "Idle",
    val brainUrl: String = ProtocolEvents.DEFAULT_URL,
    val apiBaseUrl: String = CloudSyncClient.DEFAULT_API_BASE_URL,
    val serverMode: String = "lan",
    val cloudStatus: String = "Ready",
    val sessionId: String? = null,
    val mode: String = ProtocolModes.DRY_RUN,
    val driveConsent: Boolean = false,
    val showDriveConsentDialog: Boolean = false,
    val pendingConfirm: ConfirmRequest? = null,
    val confirmRemainingSeconds: Int = 0,
    val isListening: Boolean = false,
    val isSpeaking: Boolean = false,
    val speechLanguage: SpeechLanguage = SpeechLanguage.AUTO,
    val voicePresetOrId: String = "anika",
    val elevenLabsEnabled: Boolean = true,
    val elevenLabsKeyConfigured: Boolean = false,
    val timeline: List<TimelineEntry> = emptyList(),
    val statusBanner: String? = null,
    val permissions: PermissionChecklistState = PermissionChecklistState(),
    val discoveredPeers: List<DiscoveredPeer> = emptyList(),
    val linkHost: String = "",
    val linkPort: Int = LinkEvents.DEFAULT_LINK_PORT,
    val linkPin: String = "",
    val linkRelayUrl: String = "",
    val preferRelay: Boolean = false,
    val linkConnected: Boolean = false,
    val linkPaired: Boolean = false,
    val linkedPcName: String = "",
    val clipboardSyncEnabled: Boolean = true,
    val lastSyncedClipboard: String = "",
)

class BlueAirViewModel(application: Application) : AndroidViewModelCompat(application) {
    private val appContext = application.applicationContext
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    val prefs = BlueAirPreferences(appContext)
    val secrets = SecureCredentialStore(appContext)

    private val deviceId: String = Settings.Secure.getString(
        appContext.contentResolver,
        Settings.Secure.ANDROID_ID,
    )?.takeIf { it.isNotBlank() } ?: "android-${Build.MODEL.lowercase().replace(' ', '-')}"
    private val deviceName: String = "${Build.MANUFACTURER} ${Build.MODEL}".trim()

    private val _uiState = MutableStateFlow(
        BlueAirUiState(
            brainUrl = prefs.brainUrl,
            apiBaseUrl = prefs.apiBaseUrl,
            serverMode = prefs.serverMode,
            speechLanguage = prefs.speechLanguage,
            voicePresetOrId = prefs.voicePresetOrId,
            elevenLabsEnabled = prefs.elevenLabsEnabled,
            elevenLabsKeyConfigured = secrets.elevenLabsApiKey.isNotBlank(),
            linkHost = prefs.linkHost,
            linkPort = prefs.linkPort,
            linkPin = secrets.linkPin,
            linkRelayUrl = prefs.linkRelayUrl,
            linkedPcName = prefs.linkDeviceName,
            clipboardSyncEnabled = prefs.clipboardSyncEnabled,
        )
    )
    val uiState: StateFlow<BlueAirUiState> = _uiState.asStateFlow()

    private var lastFrameWidth: Int? = null
    private var lastFrameHeight: Int? = null
    @Volatile private var lastVoiceOutAtMs: Long = 0L
    private var confirmTimerJob: Job? = null
    private var sayFallbackJob: Job? = null

    val cloudSync = CloudSyncClient()
    val linkDiscovery = LinkDiscovery(appContext, scope)

    val voicePlayback = VoicePlaybackManager(
        context = appContext,
        scope = scope,
        onSpeakingChanged = { speaking ->
            _uiState.update { it.copy(isSpeaking = speaking) }
            syncOverlayState()
        },
    )

    val voiceCapture = VoiceCaptureManager(
        scope = scope,
        onAudioChunk = { pcm ->
            brainClient.sendAudioChunk(pcm)
        },
        onCaptureStopped = {
            brainClient.sendAudioEnd()
            _uiState.update { it.copy(isListening = false) }
            syncOverlayState()
        },
        onError = { err ->
            _uiState.update { it.copy(isListening = false, statusBanner = err) }
            syncOverlayState()
        },
    )

    val brainClient: BrainWebSocketClient = BrainWebSocketClient(
        listener = object : BrainWebSocketClient.Listener {
            override fun onConnected(sessionCreated: SessionCreated) {
                _uiState.update {
                    it.copy(
                        brainConnected = true,
                        sessionId = sessionCreated.session,
                        brainLabel = "Listening",
                        statusBanner = "Connected to ${sessionCreated.brain}",
                    )
                }
                sendCurrentClientState()
                syncOverlayState()
            }

            override fun onDisconnected(reason: String) {
                _uiState.update {
                    it.copy(
                        brainConnected = false,
                        sessionId = null,
                        brainLabel = "Offline",
                        statusBanner = "Brain disconnected: $reason",
                    )
                }
                syncOverlayState()
            }

            override fun onLabelUpdated(label: LabelUpdated) {
                _uiState.update { it.copy(brainLabel = label.label) }
                if (linkClient.isPaired) {
                    linkClient.sendStatus(_uiState.value.mode, label.label == "Working")
                }
                syncOverlayState()
            }

            override fun onCommands(commands: Commands) {
                scope.launch(Dispatchers.Default) {
                    handleIncomingCommands(commands)
                }
            }

            override fun onConfirmRequest(request: ConfirmRequest) {
                startConfirmCountdown(request)
            }

            override fun onAxQuery(query: AXQuery) {
                scope.launch(Dispatchers.Default) {
                    val ax = BlueAirAccessibilityService.current()
                    val hierarchy = ax?.captureHierarchy(lastFrameWidth, lastFrameHeight)
                    val elements = hierarchy?.wireElements ?: emptyList()
                    brainClient.sendAxResult(
                        AXResult(
                            queryId = query.queryId,
                            app = hierarchy?.frontmostApp,
                            elements = elements,
                            frame = if (lastFrameWidth != null && lastFrameHeight != null) {
                                listOf(lastFrameWidth!!, lastFrameHeight!!)
                            } else {
                                null
                            },
                        )
                    )
                }
            }

            override fun onSay(say: Say) {
                appendTimeline("assistant", say.text, source = "brain")
                if (linkClient.isPaired) {
                    linkClient.sendContext("assistant", say.text)
                }
                val state = _uiState.value
                val apiKey = secrets.elevenLabsApiKey
                if (state.elevenLabsEnabled) {
                    sayFallbackJob?.cancel()
                    val triggerAt = System.currentTimeMillis()
                    sayFallbackJob = scope.launch {
                        delay(250L)
                        val recentVoiceOut = (System.currentTimeMillis() - lastVoiceOutAtMs) < 1500L &&
                            lastVoiceOutAtMs >= triggerAt - 1500L
                        if (!voicePlayback.isSpeaking() && !recentVoiceOut) {
                            val voiceId = IndianVoicePresets.resolveVoiceId(
                                state.voicePresetOrId,
                                state.speechLanguage,
                            )
                            voicePlayback.speakWithElevenLabs(say.text, apiKey, voiceId)
                        }
                    }
                }
            }

            override fun onTaskUpdated(task: TaskUpdated) {
                if (task.state == "done" || task.state == "stopped") {
                    _uiState.update { it.copy(statusBanner = "Task ${task.state}: ${task.title}") }
                }
            }

            override fun onClockReport(report: ClockReport) {}

            override fun onLiveState(state: LiveState) {
                _uiState.update {
                    it.copy(statusBanner = if (state.on) "Live active" else (state.error ?: "Live off"))
                }
            }

            override fun onLiveTranscript(transcript: LiveTranscript) {
                if (transcript.final == true && transcript.text.isNotBlank()) {
                    appendTimeline(transcript.role, transcript.text, source = "live")
                }
            }

            override fun onLiveActivity(activity: LiveActivity) {
                if (activity.who == "user" && activity.active) {
                    voicePlayback.bargeIn()
                }
            }

            override fun onVoiceOut(frame: com.blueair.android.protocol.MediaCodec.DecodedMediaFrame) {
                lastVoiceOutAtMs = System.currentTimeMillis()
                sayFallbackJob?.cancel()
                voicePlayback.enqueueVoiceOutChunk(frame.payload)
            }

            override fun onError(error: ErrorPayload) {
                _uiState.update { it.copy(statusBanner = "${error.code}: ${error.message}") }
            }
        }
    )

    val linkClient: LinkClient = LinkClient(
        deviceId = deviceId,
        deviceName = deviceName,
        listener = object : LinkClient.Listener {
            override fun onConnected() {
                _uiState.update { it.copy(linkConnected = true, statusBanner = "Link socket open") }
            }

            override fun onPaired(response: LinkPairedResponse) {
                if (response.sessionToken.isNotBlank()) {
                    secrets.linkSessionToken = response.sessionToken
                }
                if (response.deviceId.isNotBlank()) prefs.linkDeviceId = response.deviceId
                if (response.deviceName.isNotBlank()) prefs.linkDeviceName = response.deviceName
                _uiState.update {
                    it.copy(
                        linkConnected = true,
                        linkPaired = response.ok && response.paired,
                        linkedPcName = response.deviceName.ifBlank { it.linkedPcName.ifBlank { "Windows PC" } },
                        statusBanner = "Paired with ${response.deviceName.ifBlank { "Windows PC" }}",
                    )
                }
                if (response.ok && response.paired && _uiState.value.brainUrl.isNotBlank()) {
                    scope.launch(Dispatchers.Main.immediate) { connectBrain(_uiState.value.brainUrl) }
                }
            }

            override fun onDisconnected(reason: String) {
                _uiState.update {
                    it.copy(
                        linkConnected = false,
                        linkPaired = false,
                        statusBanner = "Link disconnected: $reason",
                    )
                }
            }

            override fun onCommand(command: LinkCommand) {
                scope.launch(Dispatchers.Main) {
                    executeCrossDeviceCommandOnAndroid(command)
                }
            }

            override fun onResult(result: LinkResult) {
                appendTimeline(
                    role = "assistant",
                    text = "[PC] ${result.message.ifBlank { if (result.ok) "Done" else "Failed" }}",
                    source = "link-pc",
                )
            }

            override fun onContext(context: LinkContextPayload) {
                if (context.messages.isNotEmpty()) {
                    context.messages.forEach { msg ->
                        if (msg.text.isNotBlank() && msg.sourceDevice != deviceId) {
                            appendTimeline(msg.role, msg.text, source = "link-sync")
                        }
                    }
                } else if (!context.text.isNullOrBlank() && context.sourceDevice != deviceId) {
                    appendTimeline(context.role ?: "assistant", context.text, source = "link-sync")
                }
            }

            override fun onClipboard(clipboard: LinkClipboardPayload) {
                if (clipboard.sourceDevice == deviceId || clipboard.text.isBlank()) return
                if (!_uiState.value.clipboardSyncEnabled) return
                scope.launch(Dispatchers.Main.immediate) {
                    setAndroidClipboard(clipboard.text)
                }
                _uiState.update {
                    it.copy(
                        lastSyncedClipboard = clipboard.text,
                        statusBanner = "Clipboard received from PC",
                    )
                }
            }

            override fun onStatus(status: LinkStatusPayload) {
                val pairedNow = status.paired || status.authenticated == true
                _uiState.update {
                    it.copy(
                        linkedPcName = status.deviceName.ifBlank { it.linkedPcName },
                        linkPaired = pairedNow,
                    )
                }
            }

            override fun onStop(stop: LinkStopPayload) {
                if (stop.sourceDevice != deviceId) {
                    triggerEmergencyStop(propagateLink = false)
                }
            }

            override fun onError(error: LinkErrorPayload) {
                _uiState.update { it.copy(statusBanner = "Link error (${error.code}): ${error.message}") }
            }
        },
    )

    init {
        ScreenCaptureService.frameCallback = ScreenCaptureService.FrameCallback { jpeg, w, h, displayId, scale ->
            lastFrameWidth = w
            lastFrameHeight = h
            val capturedTs = brainClient.sessionClockSeconds()
            val seq = brainClient.sendScreenFrame(jpeg, w, h, displayId, scale, capturedTs)
            if (seq != null && !brainClient.currentConfig.targetApp.isNullOrBlank()) {
                val ax = BlueAirAccessibilityService.current()
                val hierarchy = ax?.captureHierarchy(w, h)
                if (hierarchy != null) {
                    brainClient.sendAxElements(
                        com.blueair.android.protocol.AXElements(
                            table = "t_$seq",
                            frameSeq = seq,
                            frame = listOf(w, h),
                            elements = hierarchy.wireElements,
                        )
                    )
                }
            }
        }

        FloatingOverlayService.actionHandler = object : FloatingOverlayService.ActionHandler {
            override fun onTogglePushToTalk() {
                togglePushToTalk()
            }

            override fun onEmergencyStop() {
                triggerEmergencyStop(propagateLink = true)
            }

            override fun onOpenApp() {
                val launch = Intent(appContext, MainActivity::class.java).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
                }
                appContext.startActivity(launch)
            }
        }

        scope.launch {
            linkDiscovery.peers.collect { peers ->
                _uiState.update { it.copy(discoveredPeers = peers) }
            }
        }
        scope.launch {
            ScreenCaptureService.runningFlow.collect { refreshPermissions() }
        }
        scope.launch {
            FloatingOverlayService.runningFlow.collect { refreshPermissions() }
        }
        scope.launch {
            BlueAirAccessibilityService.serviceFlow.collect { refreshPermissions() }
        }

        refreshPermissions()
        linkDiscovery.startDiscovery()
    }

    fun refreshPermissions(micGranted: Boolean? = null) {
        val hasMic = micGranted ?: (
            appContext.checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) ==
                android.content.pm.PackageManager.PERMISSION_GRANTED
            )
        _uiState.update {
            it.copy(
                permissions = PermissionChecklistState(
                    accessibilityEnabled = BlueAirAccessibilityService.isEnabledInSettings(appContext),
                    overlayEnabled = FloatingOverlayService.canDrawOverlays(appContext),
                    microphoneGranted = hasMic,
                    screenCaptureActive = ScreenCaptureService.runningFlow.value,
                    overlayVisible = FloatingOverlayService.runningFlow.value,
                )
            )
        }
    }

    fun connectBrain(url: String = _uiState.value.brainUrl) {
        prefs.brainUrl = url
        val dm = appContext.resources.displayMetrics
        val display = DisplayInfo(
            id = 1L,
            widthPt = (dm.widthPixels / dm.density).toDouble(),
            heightPt = (dm.heightPixels / dm.density).toDouble(),
            scale = dm.density.toDouble(),
            origin = listOf(0.0, 0.0),
        )
        val state = _uiState.value
        val sessionCreate = SessionCreate(
            client = ProtocolEvents.CLIENT_NAME,
            displays = listOf(display),
            modes = ProtocolModes.ANDROID_MODES,
            mode = state.mode,
            inputBackend = ProtocolEvents.INPUT_BACKEND,
            capabilities = ProtocolCapabilities.ANDROID_DEFAULT,
            driveConsent = state.driveConsent,
            confirmations = true,
        )
        _uiState.update { it.copy(brainUrl = prefs.brainUrl, statusBanner = "Connecting to Brain...") }
        brainClient.connect(prefs.brainUrl, sessionCreate)
    }

    fun disconnectBrain() {
        brainClient.disconnect("user_disconnect")
        _uiState.update { it.copy(brainConnected = false, brainLabel = "Idle") }
        syncOverlayState()
    }

    fun requestModeChange(targetMode: String) {
        if (targetMode == ProtocolModes.DRIVE && !_uiState.value.driveConsent) {
            _uiState.update { it.copy(showDriveConsentDialog = true) }
            return
        }
        val consent = targetMode == ProtocolModes.DRIVE
        applyMode(targetMode, consent)
    }

    fun confirmDriveConsent(approved: Boolean) {
        if (approved) {
            applyMode(ProtocolModes.DRIVE, driveConsent = true)
        } else {
            _uiState.update { it.copy(showDriveConsentDialog = false, driveConsent = false) }
        }
    }

    private fun applyMode(mode: String, driveConsent: Boolean) {
        BlueAirAccessibilityService.current()?.resetStopFlag()
        _uiState.update {
            it.copy(
                mode = mode,
                driveConsent = driveConsent,
                showDriveConsentDialog = false,
                statusBanner = "Mode: $mode",
            )
        }
        if (brainClient.isConnected()) {
            connectBrain(_uiState.value.brainUrl)
        }
        syncOverlayState()
    }

    fun togglePushToTalk() {
        if (voiceCapture.isRecording()) {
            voiceCapture.stopPushToTalk()
        } else {
            voicePlayback.bargeIn()
            if (voiceCapture.startPushToTalk()) {
                _uiState.update { it.copy(isListening = true) }
                syncOverlayState()
            }
        }
    }

    fun submitTextCommand(rawText: String) {
        val text = rawText.trim()
        if (text.isEmpty()) return
        appendTimeline("user", text, source = "android")

        val routed = LinkRouter.routeCommand(text, localPlatform = "android")
        if (routed.target == DeviceTarget.PC) {
            if (routed.kind == RouteKind.CLIPBOARD) {
                sendLocalClipboardToPc()
                return
            }
            if (linkClient.isConnected()) {
                linkClient.sendCommand(text, targetDevice = "pc", language = _uiState.value.speechLanguage.code)
                linkClient.sendContext("user", text)
                _uiState.update { it.copy(statusBanner = "Sent to PC: ${routed.normalizedAction}") }
            } else {
                _uiState.update { it.copy(statusBanner = "PC not linked. Open Link tab to pair.") }
            }
            return
        }

        if (linkClient.isPaired) {
            linkClient.sendContext("user", text)
        }

        if (brainClient.isConnected()) {
            brainClient.sendText(text)
        } else {
            // Local offline/direct fallback for simple phone open/navigation commands
            val ax = BlueAirAccessibilityService.current()
            val parsed = CommandParser.parse(routed.normalizedAction).getOrNull()
            if (ax != null && parsed is ParsedCommand.OpenApp && _uiState.value.mode == ProtocolModes.DRIVE && _uiState.value.driveConsent) {
                val opened = ax.openTargetApp(parsed.target)
                val msg = if (opened != null) "Opened ${opened.second}" else "App not found: ${parsed.target}"
                appendTimeline("assistant", msg, source = "local")
            } else {
                _uiState.update { it.copy(statusBanner = "Brain offline. Connect Brain in Control/Settings.") }
            }
        }
    }

    fun respondToConfirm(approved: Boolean) {
        val req = _uiState.value.pendingConfirm ?: return
        confirmTimerJob?.cancel()
        confirmTimerJob = null
        brainClient.sendConfirmReply(req.confirmId, approved)
        _uiState.update { it.copy(pendingConfirm = null, confirmRemainingSeconds = 0) }
    }

    /**
     * One-tap red emergency STOP:
     * 1) Sends `computer.input.nack` scope="escape"
     * 2) Stops Accessibility gestures immediately
     * 3) Stops TTS playback (`bargeIn()`) & voice capture
     * 4) Stops screen capture
     * 5) Sends `link.stop` over Blue Air Link
     */
    fun triggerEmergencyStop(propagateLink: Boolean = true) {
        confirmTimerJob?.cancel()
        confirmTimerJob = null
        sayFallbackJob?.cancel()
        sayFallbackJob = null
        voicePlayback.bargeIn()
        voiceCapture.stopPushToTalk()
        BlueAirAccessibilityService.current()?.stopAllActions()
        if (ScreenCaptureService.runningFlow.value) {
            ScreenCaptureService.stop(appContext)
        }
        if (brainClient.isConnected()) {
            brainClient.sendInputNack(scope = "escape")
        }
        if (propagateLink && linkClient.isConnected()) {
            linkClient.sendStop("android_stop_button")
        }
        _uiState.update {
            it.copy(
                isListening = false,
                isSpeaking = false,
                pendingConfirm = null,
                brainLabel = "Paused",
                statusBanner = "STOPPED (barge-in + nack escape)",
            )
        }
        syncOverlayState()
    }

    fun updateSpeechLanguage(lang: SpeechLanguage) {
        prefs.speechLanguage = lang
        _uiState.update { it.copy(speechLanguage = lang) }
    }

    fun updateVoicePresetOrId(value: String) {
        prefs.voicePresetOrId = value
        _uiState.update { it.copy(voicePresetOrId = prefs.voicePresetOrId) }
    }

    fun updateElevenLabsEnabled(enabled: Boolean) {
        prefs.elevenLabsEnabled = enabled
        _uiState.update { it.copy(elevenLabsEnabled = enabled) }
    }

    fun saveElevenLabsApiKey(apiKey: String) {
        secrets.elevenLabsApiKey = apiKey
        _uiState.update {
            it.copy(
                elevenLabsKeyConfigured = secrets.elevenLabsApiKey.isNotBlank(),
                statusBanner = if (secrets.elevenLabsApiKey.isNotBlank()) {
                    "ElevenLabs API key encrypted in Android Keystore"
                } else {
                    "ElevenLabs API key cleared"
                },
            )
        }
    }

    fun testElevenLabsVoice() {
        val key = secrets.elevenLabsApiKey
        if (key.isBlank()) {
            _uiState.update { it.copy(statusBanner = "Add your ElevenLabs API key first") }
            return
        }
        val state = _uiState.value
        val sample = when (state.speechLanguage) {
            SpeechLanguage.HINDI -> "नमस्ते, मैं ब्लू एयर हूँ। बताइए मैं आपकी क्या मदद करूँ?"
            SpeechLanguage.HINGLISH -> "Namaste! Main Blue Air hoon, aapki help ke liye ready hoon."
            SpeechLanguage.ENGLISH, SpeechLanguage.AUTO -> "Hello, I am Blue Air. Ready to assist you safely."
        }
        val voiceId = IndianVoicePresets.resolveVoiceId(state.voicePresetOrId, state.speechLanguage)
        voicePlayback.speakWithElevenLabs(sample, key, voiceId) { err ->
            _uiState.update { it.copy(statusBanner = err) }
        }
    }

    fun updateBrainUrl(url: String) {
        prefs.brainUrl = url
        _uiState.update { it.copy(brainUrl = prefs.brainUrl) }
    }

    fun updateServerConfig(mode: String, apiBaseUrl: String) {
        prefs.serverMode = mode
        prefs.apiBaseUrl = apiBaseUrl
        _uiState.update {
            it.copy(
                serverMode = prefs.serverMode,
                apiBaseUrl = prefs.apiBaseUrl,
            )
        }
    }

    fun checkCloudHealth() {
        val url = _uiState.value.apiBaseUrl
        _uiState.update { it.copy(cloudStatus = "Checking...") }
        scope.launch {
            val res = cloudSync.checkHealth(url)
            if (res.ok) {
                val label = "Online (${res.service.ifEmpty { "blueair-relay" }} v${res.version.ifEmpty { "0.3.0" }})"
                _uiState.update { it.copy(cloudStatus = label, statusBanner = "Cloud relay $label") }
            } else {
                _uiState.update { it.copy(cloudStatus = "Offline: ${res.error}", statusBanner = res.error) }
            }
        }
    }

    fun applyPairingUri(rawUri: String) {
        PairingUriParser.parse(rawUri).onSuccess { info ->
            updateLinkConnectionInputs(info.host, info.port, info.pin, info.relayUrl)
            prefs.linkDeviceId = info.deviceId
            prefs.linkDeviceName = info.deviceName
            _uiState.update { it.copy(linkedPcName = info.deviceName) }
            pairLink(info)
        }.onFailure { err ->
            _uiState.update { it.copy(statusBanner = err.message ?: "Invalid pairing URI") }
        }
    }

    fun selectDiscoveredPeer(peer: DiscoveredPeer) {
        updateLinkConnectionInputs(peer.host, peer.port, _uiState.value.linkPin, _uiState.value.linkRelayUrl)
        prefs.linkDeviceId = peer.deviceId
        prefs.linkDeviceName = peer.deviceName
        _uiState.update { it.copy(linkedPcName = peer.deviceName, statusBanner = "Selected ${peer.deviceName}") }
    }

    fun updateLinkConnectionInputs(host: String, port: Int, pin: String, relayUrl: String) {
        prefs.linkHost = host
        prefs.linkPort = port
        secrets.linkPin = pin
        prefs.linkRelayUrl = relayUrl
        _uiState.update {
            it.copy(
                linkHost = host.trim(),
                linkPort = port,
                linkPin = pin.trim(),
                linkRelayUrl = relayUrl.trim(),
            )
        }
    }

    fun setPreferRelay(prefer: Boolean) {
        _uiState.update { it.copy(preferRelay = prefer) }
    }

    fun setClipboardSyncEnabled(enabled: Boolean) {
        prefs.clipboardSyncEnabled = enabled
        _uiState.update { it.copy(clipboardSyncEnabled = enabled) }
    }

    fun connectOrPairLink() {
        val state = _uiState.value
        val info = PairingInfo(
            host = state.linkHost,
            port = state.linkPort,
            pin = state.linkPin,
            deviceId = prefs.linkDeviceId,
            deviceName = state.linkedPcName.ifBlank { "Windows PC" },
            relayUrl = state.linkRelayUrl,
        )
        pairLink(info)
    }

    private fun pairLink(info: PairingInfo) {
        val state = _uiState.value
        if (!state.preferRelay && info.host.isBlank()) {
            _uiState.update { it.copy(statusBanner = "Enter PC host or select a discovered PC") }
            return
        }
        val wsUrl = info.webSocketUrl(preferRelay = state.preferRelay)
        if (!state.preferRelay && info.host.isNotBlank()) {
            val brainUrl = "ws://${info.host}:8765/v1/session"
            prefs.brainUrl = brainUrl
            _uiState.update { it.copy(brainUrl = brainUrl) }
        }
        val cachedToken = secrets.linkSessionToken
        if (info.pin.isNotBlank()) {
            if (!PairingUriParser.isValidPin(info.pin)) {
                _uiState.update { it.copy(statusBanner = "PIN must be exactly 6 digits") }
                return
            }
            linkClient.connectWithPin(wsUrl, info.pin)
            _uiState.update { it.copy(statusBanner = "Pairing with ${info.host}:${info.port}...") }
        } else if (cachedToken.isNotBlank()) {
            linkClient.connectWithToken(wsUrl, cachedToken)
            _uiState.update { it.copy(statusBanner = "Reconnecting with saved token...") }
        } else {
            _uiState.update { it.copy(statusBanner = "Enter 6-digit PIN from PC") }
        }
    }

    fun disconnectLink() {
        linkClient.disconnect("user_disconnect")
        _uiState.update { it.copy(linkConnected = false, linkPaired = false) }
    }

    fun sendLocalClipboardToPc() {
        val cm = appContext.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
        val text = cm?.primaryClip?.getItemAt(0)?.coerceToText(appContext)?.toString().orEmpty()
        if (text.isBlank()) {
            _uiState.update { it.copy(statusBanner = "Android clipboard is empty") }
            return
        }
        if (!linkClient.isConnected()) {
            _uiState.update { it.copy(statusBanner = "Link not connected") }
            return
        }
        linkClient.sendClipboard(text)
        _uiState.update {
            it.copy(
                lastSyncedClipboard = text,
                statusBanner = "Sent clipboard (${text.length} chars) to PC",
            )
        }
    }

    private suspend fun handleIncomingCommands(commands: Commands) {
        val ax = BlueAirAccessibilityService.current()
        val state = _uiState.value
        val results = ArrayList<com.blueair.android.protocol.CommandResult>(commands.cmds.size)
        for (cmd in commands.cmds) {
            if (ax == null) {
                val parsed = CommandParser.parse(cmd.line).getOrNull()
                if (parsed is ParsedCommand.NoInput) {
                    results.add(
                        com.blueair.android.protocol.CommandResult(
                            cmdId = cmd.cmdId,
                            ok = true,
                            at = brainClient.sessionClockSeconds(),
                        )
                    )
                } else {
                    results.add(
                        com.blueair.android.protocol.CommandResult(
                            cmdId = cmd.cmdId,
                            ok = false,
                            at = brainClient.sessionClockSeconds(),
                            error = "accessibility_disabled",
                        )
                    )
                }
            } else {
                val res = ax.executeWireCommand(
                    cmd = cmd,
                    sessionMode = state.mode,
                    driveConsent = state.driveConsent,
                    frameWidth = lastFrameWidth,
                    frameHeight = lastFrameHeight,
                    clockSeconds = { brainClient.sessionClockSeconds() },
                )
                results.add(res)
                if (!res.ok) break
            }
        }
        brainClient.sendCommandResults(results)
        sendCurrentClientState(afterCmdId = commands.cmds.lastOrNull()?.cmdId)
    }

    private suspend fun executeCrossDeviceCommandOnAndroid(command: LinkCommand) {
        appendTimeline("user", "[From PC] ${command.text}", source = "link-pc")
        val routed = LinkRouter.routeCommand(command.text, localPlatform = "pc")
        val ax = BlueAirAccessibilityService.current()
        val state = _uiState.value

        if (state.mode == ProtocolModes.DRY_RUN || state.mode == ProtocolModes.GUIDE) {
            val msg = "Refused on Android (${state.mode} mode): ${routed.normalizedAction}"
            linkClient.sendResult(command.commandId, ok = false, message = msg)
            appendTimeline("assistant", msg, source = "android")
            return
        }

        if (!state.driveConsent) {
            val msg = "Android requires Drive consent to execute remote commands"
            linkClient.sendResult(command.commandId, ok = false, message = msg)
            appendTimeline("assistant", msg, source = "android")
            return
        }

        val parsed = CommandParser.parse(routed.normalizedAction).getOrNull()
        if (ax != null && parsed != null) {
            val wireCmd = com.blueair.android.protocol.WireCommand(
                cmdId = command.commandId,
                line = routed.normalizedAction,
                mode = state.mode,
            )
            val result = ax.executeWireCommand(
                cmd = wireCmd,
                sessionMode = state.mode,
                driveConsent = state.driveConsent,
                frameWidth = lastFrameWidth,
                frameHeight = lastFrameHeight,
                clockSeconds = { brainClient.sessionClockSeconds() },
            )
            val msg = if (result.ok) "Executed on Android: ${routed.normalizedAction}" else (result.error ?: "Failed")
            linkClient.sendResult(command.commandId, ok = result.ok, message = msg)
            appendTimeline("assistant", msg, source = "android")
        } else if (brainClient.isConnected()) {
            brainClient.sendText(command.text)
            linkClient.sendResult(command.commandId, ok = true, message = "Forwarded to Android Brain")
        } else {
            linkClient.sendResult(
                command.commandId,
                ok = false,
                message = "Enable Blue Air Accessibility Service on Android first",
            )
        }
    }

    private fun startConfirmCountdown(request: ConfirmRequest) {
        confirmTimerJob?.cancel()
        val initialSeconds = request.countdownS.toInt().coerceIn(5, 120)
        _uiState.update {
            it.copy(pendingConfirm = request, confirmRemainingSeconds = initialSeconds)
        }
        confirmTimerJob = scope.launch {
            var remaining = initialSeconds
            while (remaining > 0) {
                delay(1000L)
                remaining -= 1
                _uiState.update { it.copy(confirmRemainingSeconds = remaining) }
            }
            if (_uiState.value.pendingConfirm?.confirmId == request.confirmId) {
                respondToConfirm(false)
            }
        }
    }

    private fun sendCurrentClientState(afterCmdId: String? = null) {
        val ax = BlueAirAccessibilityService.current()
        val hierarchy = ax?.captureHierarchy(lastFrameWidth, lastFrameHeight, afterCmdId)
        brainClient.sendClientState(
            ClientState(
                held = emptyList(),
                frontmostApp = hierarchy?.frontmostApp,
                frontmostBundle = hierarchy?.frontmostPackage,
                driveConsent = _uiState.value.driveConsent,
                axFocus = hierarchy?.focusInfo,
                framesHeld = if (hierarchy?.hasPasswordField == true) "password_field_visible" else null,
                framesHeldSince = if (hierarchy?.hasPasswordField == true) brainClient.sessionClockSeconds() else null,
            )
        )
    }

    private fun appendTimeline(role: String, text: String, source: String) {
        _uiState.update { state ->
            val updated = (state.timeline + TimelineEntry(role = role, text = text, source = source)).takeLast(80)
            state.copy(timeline = updated)
        }
    }

    private fun setAndroidClipboard(text: String) {
        val cm = appContext.getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager ?: return
        cm.setPrimaryClip(ClipData.newPlainText("Blue Air Link", text))
    }

    private fun syncOverlayState() {
        val state = _uiState.value
        val modeLabel = when (state.mode) {
            ProtocolModes.DRIVE -> "Drive"
            ProtocolModes.GUIDE -> "Guide"
            else -> "Dry-Run"
        }
        FloatingOverlayService.updateState(
            FloatingOverlayService.OverlayUiState(
                statusText = state.brainLabel,
                modeLabel = modeLabel,
                connected = state.brainConnected,
                listening = state.isListening,
                speaking = state.isSpeaking,
                active = state.brainLabel == "Working" || state.brainLabel == "Thinking",
            )
        )
    }

    fun cleanup() {
        sayFallbackJob?.cancel()
        confirmTimerJob?.cancel()
        linkDiscovery.stopDiscovery()
        voiceCapture.stopPushToTalk()
        voicePlayback.release()
        brainClient.disconnect("app_exit")
        linkClient.shutdown()
    }
}

open class AndroidViewModelCompat(val application: Application)
