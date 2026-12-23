package com.blueair.android.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Path
import android.graphics.Rect
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import com.blueair.android.protocol.AXElement
import com.blueair.android.protocol.AxFocusInfo
import com.blueair.android.protocol.CommandResult
import com.blueair.android.protocol.WireCommand
import com.blueair.android.safety.AXNode
import com.blueair.android.safety.CommandParser
import com.blueair.android.safety.ParsedCommand
import com.blueair.android.safety.SafetyGuard
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import java.util.Locale
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Android AccessibilityService reading visible UI nodes (strictly skipping password fields)
 * and executing gestures / text entry / app launches ONLY when safety checks pass.
 */
class BlueAirAccessibilityService : AccessibilityService() {

    companion object {
        private const val MAX_ELEMENTS = 150
        private val _serviceState = MutableStateFlow<BlueAirAccessibilityService?>(null)
        val serviceFlow: StateFlow<BlueAirAccessibilityService?> = _serviceState.asStateFlow()

        fun current(): BlueAirAccessibilityService? = _serviceState.value

        fun isEnabledInSettings(context: Context): Boolean {
            if (current() != null) return true
            val enabled = Settings.Secure.getString(
                context.contentResolver,
                Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES,
            ) ?: return false
            val expected = "${context.packageName}/${BlueAirAccessibilityService::class.java.name}"
            val shortName = "${context.packageName}/.accessibility.BlueAirAccessibilityService"
            return enabled.split(':').any {
                it.equals(expected, ignoreCase = true) || it.equals(shortName, ignoreCase = true)
            }
        }
    }

    private data class SnapshotEntry(
        val axNode: AXNode,
        val nodeRef: AccessibilityNodeInfo?,
    )

    private val emergencyStopped = AtomicBoolean(false)
    @Volatile
    private var latestSnapshot: List<SnapshotEntry> = emptyList()
    @Volatile
    var lastFrontmostPackage: String? = null
        private set
    @Volatile
    var lastFrontmostAppName: String? = null
        private set

    var onUiChanged: (() -> Unit)? = null

    override fun onServiceConnected() {
        super.onServiceConnected()
        _serviceState.value = this
        emergencyStopped.set(false)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null) return
        val pkg = event.packageName?.toString()
        if (!pkg.isNullOrBlank() && pkg != packageName) {
            lastFrontmostPackage = pkg
            lastFrontmostAppName = resolveAppName(pkg) ?: pkg
        }
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED ||
            event.eventType == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED
        ) {
            onUiChanged?.invoke()
        }
    }

    override fun onInterrupt() {
        stopAllActions()
    }

    override fun onDestroy() {
        stopAllActions()
        latestSnapshot = emptyList()
        onUiChanged = null
        _serviceState.compareAndSet(this, null)
        super.onDestroy()
    }

    fun stopAllActions() {
        emergencyStopped.set(true)
    }

    fun resetStopFlag() {
        emergencyStopped.set(false)
    }

    data class HierarchyCapture(
        val allNodes: List<AXNode>,
        val wireElements: List<AXElement>,
        val frontmostApp: String?,
        val frontmostPackage: String?,
        val focusInfo: AxFocusInfo?,
        val hasPasswordField: Boolean,
    )

    fun captureHierarchy(
        targetWidth: Int? = null,
        targetHeight: Int? = null,
        afterCmdId: String? = null,
    ): HierarchyCapture {
        val dm = resources.displayMetrics
        val screenW = dm.widthPixels.coerceAtLeast(1)
        val screenH = dm.heightPixels.coerceAtLeast(1)
        val scaleX = if (targetWidth != null && targetWidth > 0) targetWidth.toDouble() / screenW else 1.0
        val scaleY = if (targetHeight != null && targetHeight > 0) targetHeight.toDouble() / screenH else 1.0

        val roots = collectRoots()
        val entries = ArrayList<SnapshotEntry>(64)
        val rect = Rect()

        for (root in roots) {
            val rootPkg = try {
                root.packageName?.toString()
            } catch (_: Throwable) {
                null
            }
            if (rootPkg == packageName) continue
            try {
                traverseNode(
                    node = root,
                    entries = entries,
                    rect = rect,
                    scaleX = scaleX,
                    scaleY = scaleY,
                    dialogContext = null,
                )
            } catch (_: Throwable) {
            }
            if (entries.size >= MAX_ELEMENTS) break
        }

        latestSnapshot = entries
        val allNodes = entries.map { it.axNode }
        val wireElements = SafetyGuard.filterSecureNodesForWire(allNodes)
        val hasPassword = SafetyGuard.hasVisiblePasswordNode(allNodes)

        val focusedNode = allNodes.firstOrNull { it.focused && !it.isPassword }
        val focusInfo = focusedNode?.let {
            AxFocusInfo(
                role = it.role,
                title = it.title.ifBlank { it.hint.ifBlank { it.label.ifBlank { it.role } } },
                context = it.dialog,
                afterCmd = afterCmdId,
            )
        }

        val activePkg = lastFrontmostPackage
            ?: roots.firstOrNull { it.packageName?.toString() != packageName }?.packageName?.toString()
        val activeName = activePkg?.let { resolveAppName(it) ?: it }

        return HierarchyCapture(
            allNodes = allNodes,
            wireElements = wireElements,
            frontmostApp = activeName,
            frontmostPackage = activePkg,
            focusInfo = focusInfo,
            hasPasswordField = hasPassword,
        )
    }

    private fun collectRoots(): List<AccessibilityNodeInfo> {
        val list = ArrayList<AccessibilityNodeInfo>()
        try {
            windows?.forEach { window ->
                window.root?.let { list.add(it) }
            }
        } catch (_: Throwable) {
        }
        if (list.isEmpty()) {
            rootInActiveWindow?.let { list.add(it) }
        }
        return list
    }

    private fun traverseNode(
        node: AccessibilityNodeInfo,
        entries: MutableList<SnapshotEntry>,
        rect: Rect,
        scaleX: Double,
        scaleY: Double,
        dialogContext: String?,
    ) {
        if (entries.size >= MAX_ELEMENTS) return
        if (!node.isVisibleToUser) return

        node.getBoundsInScreen(rect)
        val isPassword = isPasswordField(node)
        val rawTitle = if (isPassword) "" else (node.contentDescription?.toString()?.trim().orEmpty())
        val rawText = if (isPassword) "" else (node.text?.toString()?.trim().orEmpty())
        val rawHint = if (isPassword) "" else (node.hintText?.toString()?.trim().orEmpty())
        val role = mapRole(node)
        val pkg = node.packageName?.toString()

        val shouldEmit = rect.width() > 2 && rect.height() > 2 && (
            isPassword ||
                node.isClickable ||
                node.isEditable ||
                node.isCheckable ||
                node.isFocused ||
                rawTitle.isNotEmpty() ||
                rawText.isNotEmpty() ||
                rawHint.isNotEmpty()
            )

        if (shouldEmit) {
            val n = entries.size + 1
            val x = (rect.left * scaleX).toInt().coerceAtLeast(0)
            val y = (rect.top * scaleY).toInt().coerceAtLeast(0)
            val w = (rect.width() * scaleX).toInt().coerceAtLeast(1)
            val h = (rect.height() * scaleY).toInt().coerceAtLeast(1)
            val displayTitle = rawTitle.ifBlank { if (!node.isEditable) rawText else "" }
            val value = if (node.isEditable && !isPassword) rawText else ""
            val axNode = AXNode(
                n = n,
                role = role,
                title = displayTitle.take(160),
                label = rawTitle.take(160),
                hint = rawHint.take(120),
                value = value.take(240),
                viewId = (node.viewIdResourceName ?: "").substringAfterLast('/').take(80),
                x = x,
                y = y,
                w = w,
                h = h,
                enabled = node.isEnabled,
                focused = node.isFocused,
                clickable = node.isClickable,
                editable = node.isEditable,
                isPassword = isPassword,
                packageName = pkg,
                dialog = dialogContext,
            )
            entries.add(SnapshotEntry(axNode = axNode, nodeRef = node))
        }

        // Security rule: never recurse into a password field's children
        if (isPassword) return

        for (i in 0 until node.childCount) {
            if (entries.size >= MAX_ELEMENTS) break
            val child = node.getChild(i) ?: continue
            traverseNode(
                node = child,
                entries = entries,
                rect = rect,
                scaleX = scaleX,
                scaleY = scaleY,
                dialogContext = dialogContext,
            )
        }
    }

    private fun isPasswordField(node: AccessibilityNodeInfo): Boolean {
        if (node.isPassword) return true
        val inputType = node.inputType
        val variation = inputType and InputType.TYPE_MASK_VARIATION
        val cls = inputType and InputType.TYPE_MASK_CLASS
        if (cls == InputType.TYPE_CLASS_TEXT && (
                variation == InputType.TYPE_TEXT_VARIATION_PASSWORD ||
                    variation == InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD ||
                    variation == InputType.TYPE_TEXT_VARIATION_WEB_PASSWORD
                )
        ) {
            return true
        }
        if (cls == InputType.TYPE_CLASS_NUMBER && variation == InputType.TYPE_NUMBER_VARIATION_PASSWORD) {
            return true
        }
        return false
    }

    private fun mapRole(node: AccessibilityNodeInfo): String {
        val cls = node.className?.toString()?.substringAfterLast('.')?.lowercase(Locale.ROOT).orEmpty()
        return when {
            node.isEditable || cls.contains("edittext") -> "textfield"
            cls.contains("switch") -> "switch"
            cls.contains("checkbox") -> "checkbox"
            cls.contains("radiobutton") -> "radio"
            cls.contains("button") || cls.contains("imagebutton") -> "button"
            cls.contains("recyclerview") || cls.contains("listview") -> "list"
            cls.contains("webview") -> "webview"
            cls.contains("textview") -> "text"
            cls.contains("imageview") -> "image"
            node.isClickable -> "button"
            else -> cls.ifBlank { "element" }
        }
    }

    suspend fun executeWireCommand(
        cmd: WireCommand,
        sessionMode: String,
        driveConsent: Boolean,
        frameWidth: Int?,
        frameHeight: Int?,
        clockSeconds: () -> Double,
    ): CommandResult {
        val parsed = CommandParser.parse(cmd.line).getOrElse { err ->
            return CommandResult(
                cmdId = cmd.cmdId,
                ok = false,
                at = clockSeconds(),
                error = err.message ?: "bad_command",
            )
        }

        val targetEntry = when (parsed) {
            is ParsedCommand.PressElement -> latestSnapshot.firstOrNull { it.axNode.n == parsed.n }
            is ParsedCommand.TypeElement -> latestSnapshot.firstOrNull { it.axNode.n == parsed.n }
            is ParsedCommand.FocusElement -> latestSnapshot.firstOrNull { it.axNode.n == parsed.n }
            is ParsedCommand.TypeText -> latestSnapshot.firstOrNull { it.axNode.focused }
            else -> null
        }

        val gate = SafetyGuard.evaluateExecution(
            sessionMode = sessionMode,
            cmdMode = cmd.mode,
            driveConsent = driveConsent,
            command = parsed,
            targetIsPassword = targetEntry?.axNode?.isPassword == true,
            confirmed = cmd.confirmed == true,
            stopped = emergencyStopped.get(),
        )

        when (gate) {
            is SafetyGuard.GateResult.Simulated -> {
                return CommandResult(
                    cmdId = cmd.cmdId,
                    ok = true,
                    at = clockSeconds(),
                    observed = buildJsonObject {
                        put("via", JsonPrimitive("dry-run"))
                    },
                )
            }
            is SafetyGuard.GateResult.Denied -> {
                return CommandResult(
                    cmdId = cmd.cmdId,
                    ok = false,
                    at = clockSeconds(),
                    error = "${gate.errorCode}: ${gate.reason}",
                )
            }
            SafetyGuard.GateResult.Allowed -> Unit
        }

        if (parsed is ParsedCommand.NoInput) {
            return CommandResult(
                cmdId = cmd.cmdId,
                ok = true,
                at = clockSeconds(),
                observed = buildJsonObject { put("via", JsonPrimitive("overlay")) },
            )
        }

        if (parsed is ParsedCommand.Wait) {
            delay(parsed.ms.coerceAtMost(CommandParser.MAX_WAIT_MS))
            return CommandResult(
                cmdId = cmd.cmdId,
                ok = true,
                at = clockSeconds(),
                observed = buildJsonObject { put("via", JsonPrimitive("noop")) },
            )
        }

        val dm = resources.displayMetrics
        val screenW = dm.widthPixels.coerceAtLeast(1)
        val screenH = dm.heightPixels.coerceAtLeast(1)
        val mapX = { x: Int ->
            if (frameWidth != null && frameWidth > 0) (x.toFloat() * screenW / frameWidth).coerceIn(1f, (screenW - 1).toFloat())
            else x.toFloat().coerceIn(1f, (screenW - 1).toFloat())
        }
        val mapY = { y: Int ->
            if (frameHeight != null && frameHeight > 0) (y.toFloat() * screenH / frameHeight).coerceIn(1f, (screenH - 1).toFloat())
            else y.toFloat().coerceIn(1f, (screenH - 1).toFloat())
        }

        return when (parsed) {
            is ParsedCommand.Move -> {
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = true,
                    at = clockSeconds(),
                    observed = buildJsonObject { put("via", JsonPrimitive("noop")) },
                )
            }
            is ParsedCommand.Click -> {
                val sx = mapX(parsed.x)
                val sy = mapY(parsed.y)
                var ok = true
                repeat(parsed.count.coerceIn(1, 3)) { idx ->
                    if (!performTap(sx, sy)) {
                        ok = false
                    }
                    if (idx + 1 < parsed.count) delay(85)
                }
                if (ok) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject { put("via", JsonPrimitive("hid-events")) },
                    )
                } else {
                    CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "gesture_failed")
                }
            }
            is ParsedCommand.DoubleClick -> {
                val sx = mapX(parsed.x)
                val sy = mapY(parsed.y)
                val ok = performTap(sx, sy) && run {
                    delay(85)
                    performTap(sx, sy)
                }
                if (ok) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject { put("via", JsonPrimitive("hid-events")) },
                    )
                } else {
                    CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "gesture_failed")
                }
            }
            is ParsedCommand.Drag -> {
                val ok = performSwipe(
                    mapX(parsed.x1),
                    mapY(parsed.y1),
                    mapX(parsed.x2),
                    mapY(parsed.y2),
                    durationMs = 340L,
                )
                if (ok) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject { put("via", JsonPrimitive("hid-events")) },
                    )
                } else {
                    CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "gesture_failed")
                }
            }
            is ParsedCommand.Scroll -> {
                val sx = mapX(parsed.x)
                val sy = mapY(parsed.y)
                val dxPx = if (frameWidth != null && frameWidth > 0) parsed.dx.toFloat() * screenW / frameWidth else parsed.dx.toFloat()
                val dyPx = if (frameHeight != null && frameHeight > 0) parsed.dy.toFloat() * screenH / frameHeight else parsed.dy.toFloat()
                // Scroll down (positive dy in typical command semantics or negative wheel) -> swipe up/down
                val ex = (sx + dxPx).coerceIn(1f, (screenW - 1).toFloat())
                val ey = (sy + dyPx).coerceIn(1f, (screenH - 1).toFloat())
                val ok = performSwipe(sx, sy, ex, ey, durationMs = 280L)
                if (ok) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject { put("via", JsonPrimitive("hid-events")) },
                    )
                } else {
                    CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "gesture_failed")
                }
            }
            is ParsedCommand.PressElement -> {
                val entry = targetEntry
                    ?: return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "stale_target")
                if (!entry.axNode.enabled) {
                    return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "element_disabled")
                }
                val clicked = entry.nodeRef?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
                val ok = if (clicked) true else if (cmd.axOnly != true) {
                    performTap(mapX(entry.axNode.centerX()), mapY(entry.axNode.centerY()))
                } else {
                    false
                }
                if (ok) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject { put("via", JsonPrimitive("ax-press")) },
                    )
                } else {
                    CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "ax_focus_failed")
                }
            }
            is ParsedCommand.FocusElement -> {
                val entry = targetEntry
                    ?: return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "stale_target")
                val ok = entry.nodeRef?.performAction(AccessibilityNodeInfo.ACTION_FOCUS) == true ||
                    entry.nodeRef?.performAction(AccessibilityNodeInfo.ACTION_ACCESSIBILITY_FOCUS) == true
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = ok,
                    at = clockSeconds(),
                    error = if (ok) null else "ax_focus_failed",
                    observed = if (ok) buildJsonObject { put("via", JsonPrimitive("ax-focus")) } else null,
                )
            }
            is ParsedCommand.TypeElement -> {
                val entry = targetEntry
                    ?: return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "stale_target")
                if (entry.axNode.isPassword && cmd.confirmed != true) {
                    return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "secure_field")
                }
                val node = entry.nodeRef
                    ?: return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "stale_target")
                val ok = setNodeText(node, parsed.text)
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = ok,
                    at = clockSeconds(),
                    error = if (ok) null else "ax_focus_failed",
                    observed = if (ok) buildJsonObject { put("via", JsonPrimitive("ax-insert")) } else null,
                )
            }
            is ParsedCommand.TypeText -> {
                val node = findFocusedEditableNode()
                    ?: return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "ax_focus_failed")
                if (isPasswordField(node) && cmd.confirmed != true) {
                    return CommandResult(cmdId = cmd.cmdId, ok = false, at = clockSeconds(), error = "secure_field")
                }
                val ok = setNodeText(node, parsed.text)
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = ok,
                    at = clockSeconds(),
                    error = if (ok) null else "ax_focus_failed",
                    observed = if (ok) buildJsonObject { put("via", JsonPrimitive("ax-insert")) } else null,
                )
            }
            is ParsedCommand.PressKey -> {
                val ok = executeKeyCombo(parsed.keys)
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = ok,
                    at = clockSeconds(),
                    error = if (ok) null else "bad_command: unsupported key ${parsed.keys.joinToString("+")}",
                    observed = if (ok) buildJsonObject { put("via", JsonPrimitive("ax-press")) } else null,
                )
            }
            is ParsedCommand.HoldKey,
            is ParsedCommand.ReleaseKey -> {
                CommandResult(
                    cmdId = cmd.cmdId,
                    ok = true,
                    at = clockSeconds(),
                    observed = buildJsonObject { put("via", JsonPrimitive("noop")) },
                )
            }
            is ParsedCommand.OpenApp -> {
                val opened = openTargetApp(parsed.target)
                if (opened != null) {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = true,
                        at = clockSeconds(),
                        observed = buildJsonObject {
                            put("via", JsonPrimitive("ax-confirm"))
                            put("open", JsonPrimitive(opened.first))
                            put("opened_app", JsonPrimitive(opened.second))
                        },
                    )
                } else {
                    CommandResult(
                        cmdId = cmd.cmdId,
                        ok = false,
                        at = clockSeconds(),
                        error = "open_not_found: ${parsed.target}",
                    )
                }
            }
            is ParsedCommand.NoInput,
            is ParsedCommand.Wait -> CommandResult(cmdId = cmd.cmdId, ok = true, at = clockSeconds())
        }
    }

    fun openTargetApp(target: String): Pair<String, String>? {
        val clean = target.trim()
        if (clean.isEmpty()) return null
        if (clean.startsWith("http://", ignoreCase = true) || clean.startsWith("https://", ignoreCase = true)) {
            return try {
                val intent = Intent(Intent.ACTION_VIEW, Uri.parse(clean)).apply {
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                }
                startActivity(intent)
                "url" to clean
            } catch (_: Throwable) {
                null
            }
        }

        val pm = packageManager
        val mainIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val apps = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            pm.queryIntentActivities(mainIntent, PackageManager.ResolveInfoFlags.of(0L))
        } else {
            @Suppress("DEPRECATION")
            pm.queryIntentActivities(mainIntent, 0)
        }

        val query = clean.lowercase(Locale.ROOT)
        val match = apps.firstOrNull { info ->
            val label = info.loadLabel(pm).toString().lowercase(Locale.ROOT)
            label == query || info.activityInfo.packageName.lowercase(Locale.ROOT) == query
        } ?: apps.firstOrNull { info ->
            val label = info.loadLabel(pm).toString().lowercase(Locale.ROOT)
            label.contains(query) || query.contains(label) ||
                info.activityInfo.packageName.lowercase(Locale.ROOT).contains(query)
        }

        if (match != null) {
            val launch = pm.getLaunchIntentForPackage(match.activityInfo.packageName) ?: return null
            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(launch)
            return "app" to match.loadLabel(pm).toString()
        }

        if (query in setOf("settings", "setting", "android settings")) {
            val intent = Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
            return "app" to "Settings"
        }
        return null
    }

    private fun findFocusedEditableNode(): AccessibilityNodeInfo? {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        if (focused != null && focused.isEditable) return focused
        return latestSnapshot.firstOrNull { it.axNode.focused && it.axNode.editable }?.nodeRef
            ?: latestSnapshot.firstOrNull { it.axNode.editable }?.nodeRef
    }

    private fun setNodeText(node: AccessibilityNodeInfo, text: String): Boolean {
        node.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
        val args = Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
        }
        return node.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
    }

    private fun executeKeyCombo(keys: List<String>): Boolean {
        val normalized = keys.map { it.lowercase(Locale.ROOT) }
        return when {
            normalized == listOf("back") || normalized == listOf("escape") || normalized == listOf("esc") ->
                performGlobalAction(GLOBAL_ACTION_BACK)
            normalized == listOf("home") ->
                performGlobalAction(GLOBAL_ACTION_HOME)
            normalized == listOf("recents") || normalized == listOf("overview") ->
                performGlobalAction(GLOBAL_ACTION_RECENTS)
            normalized == listOf("notifications") ->
                performGlobalAction(GLOBAL_ACTION_NOTIFICATIONS)
            normalized == listOf("return") || normalized == listOf("enter") -> {
                val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R &&
                    focused?.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id) == true
                ) {
                    true
                } else {
                    focused?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
                }
            }
            else -> false
        }
    }

    private suspend fun performTap(x: Float, y: Float): Boolean {
        if (emergencyStopped.get()) return false
        val path = Path().apply { moveTo(x, y) }
        val stroke = GestureDescription.StrokeDescription(path, 0L, 45L)
        return dispatchGestureAwait(GestureDescription.Builder().addStroke(stroke).build())
    }

    private suspend fun performSwipe(x1: Float, y1: Float, x2: Float, y2: Float, durationMs: Long): Boolean {
        if (emergencyStopped.get()) return false
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs.coerceIn(60L, 2000L))
        return dispatchGestureAwait(GestureDescription.Builder().addStroke(stroke).build())
    }

    private suspend fun dispatchGestureAwait(gesture: GestureDescription): Boolean {
        val deferred = CompletableDeferred<Boolean>()
        val dispatched = withContext(Dispatchers.Main) {
            dispatchGesture(
                gesture,
                object : GestureResultCallback() {
                    override fun onCompleted(gestureDescription: GestureDescription?) {
                        deferred.complete(true)
                    }

                    override fun onCancelled(gestureDescription: GestureDescription?) {
                        deferred.complete(false)
                    }
                },
                null,
            )
        }
        if (!dispatched) return false
        return withTimeoutOrNull(3000L) { deferred.await() } ?: false
    }

    private fun resolveAppName(pkg: String): String? {
        return try {
            val info = packageManager.getApplicationInfo(pkg, 0)
            packageManager.getApplicationLabel(info).toString()
        } catch (_: Throwable) {
            null
        }
    }
}
