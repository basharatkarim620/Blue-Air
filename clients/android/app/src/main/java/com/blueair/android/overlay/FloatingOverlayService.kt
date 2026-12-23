package com.blueair.android.overlay

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.app.NotificationCompat
import com.blueair.android.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlin.math.abs

/**
 * Persistent floating control pill (`TYPE_APPLICATION_OVERLAY`) showing:
 * - Status indicator dot
 * - Current mode (`Dry-Run` / `Guide` / `Drive`)
 * - Push-to-Talk microphone toggle button
 * - Prominent one-tap red STOP button (nack escape, stops Accessibility, stops TTS, sends `link.stop`)
 */
class FloatingOverlayService : Service() {

    interface ActionHandler {
        fun onTogglePushToTalk()
        fun onEmergencyStop()
        fun onOpenApp()
    }

    data class OverlayUiState(
        val statusText: String = "Idle",
        val modeLabel: String = "Dry-Run",
        val connected: Boolean = false,
        val listening: Boolean = false,
        val speaking: Boolean = false,
        val active: Boolean = false,
    )

    companion object {
        const val ACTION_SHOW = "com.blueair.android.action.SHOW_OVERLAY"
        const val ACTION_HIDE = "com.blueair.android.action.HIDE_OVERLAY"
        private const val NOTIFICATION_ID = 2002
        private const val CHANNEL_ID = "blueair_overlay_channel"

        @Volatile
        var actionHandler: ActionHandler? = null

        private val _overlayState = MutableStateFlow(OverlayUiState())
        val overlayStateFlow: StateFlow<OverlayUiState> = _overlayState.asStateFlow()

        private val _running = MutableStateFlow(false)
        val runningFlow: StateFlow<Boolean> = _running.asStateFlow()

        private val mainHandler = Handler(Looper.getMainLooper())

        fun updateState(state: OverlayUiState) {
            _overlayState.value = state
            if (Looper.myLooper() == Looper.getMainLooper()) {
                currentService?.refreshViews()
            } else {
                mainHandler.post { currentService?.refreshViews() }
            }
        }

        @Volatile
        private var currentService: FloatingOverlayService? = null

        fun canDrawOverlays(context: Context): Boolean = Settings.canDrawOverlays(context)

        fun show(context: Context) {
            if (!canDrawOverlays(context)) return
            val intent = Intent(context, FloatingOverlayService::class.java).apply {
                action = ACTION_SHOW
            }
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        fun hide(context: Context) {
            context.stopService(Intent(context, FloatingOverlayService::class.java))
        }
    }

    private var windowManager: WindowManager? = null
    private var rootView: View? = null
    private var statusDot: View? = null
    private var modeLabelView: TextView? = null
    private var micButton: Button? = null
    private var stopButton: Button? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        currentService = this
        ensureChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_HIDE || !canDrawOverlays(this)) {
            removeOverlay()
            stopSelf()
            return START_NOT_STICKY
        }
        startForegroundCompat()
        ensureOverlayAttached()
        refreshViews()
        return START_STICKY
    }

    override fun onDestroy() {
        removeOverlay()
        if (currentService === this) currentService = null
        super.onDestroy()
    }

    private fun startForegroundCompat() {
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun ensureOverlayAttached() {
        if (rootView != null) return
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        windowManager = wm

        val pill = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(8), dp(12), dp(8))
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = dp(28).toFloat()
                setColor(Color.parseColor("#EE0B1020"))
                setStroke(dp(1), Color.parseColor("#6638BDF8"))
            }
            elevation = dp(8).toFloat()
        }

        val dot = View(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(10), dp(10)).apply {
                marginEnd = dp(8)
            }
            background = GradientDrawable().apply {
                shape = GradientDrawable.OVAL
                setColor(Color.parseColor("#38BDF8"))
            }
        }
        statusDot = dot

        val modeText = TextView(this).apply {
            text = "Dry-Run"
            setTextColor(Color.parseColor("#E2E8F0"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setPadding(0, 0, dp(10), 0)
            setOnClickListener { actionHandler?.onOpenApp() }
        }
        modeLabelView = modeText

        val pttBtn = Button(this).apply {
            text = "PTT"
            isAllCaps = false
            setTextColor(Color.parseColor("#0B1020"))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            minimumHeight = 0
            minHeight = dp(32)
            minimumWidth = 0
            minWidth = dp(52)
            setPadding(dp(10), dp(4), dp(10), dp(4))
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = dp(16).toFloat()
                setColor(Color.parseColor("#38BDF8"))
            }
            setOnClickListener { actionHandler?.onTogglePushToTalk() }
        }
        micButton = pttBtn

        val stopBtn = Button(this).apply {
            text = "STOP"
            isAllCaps = true
            setTextColor(Color.WHITE)
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            minimumHeight = 0
            minHeight = dp(32)
            minimumWidth = 0
            minWidth = dp(60)
            setPadding(dp(12), dp(4), dp(12), dp(4))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply {
                marginStart = dp(8)
            }
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = dp(16).toFloat()
                setColor(Color.parseColor("#EF4444"))
            }
            setOnClickListener { actionHandler?.onEmergencyStop() }
        }
        stopButton = stopBtn

        pill.addView(dot)
        pill.addView(modeText)
        pill.addView(pttBtn)
        pill.addView(stopBtn)

        val params = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.END
            x = dp(16)
            y = dp(96)
        }

        var initialX = 0
        var initialY = 0
        var initialTouchX = 0f
        var initialTouchY = 0f
        var dragging = false
        pill.setOnTouchListener { _, event ->
            when (event.action) {
                MotionEvent.ACTION_DOWN -> {
                    initialX = params.x
                    initialY = params.y
                    initialTouchX = event.rawX
                    initialTouchY = event.rawY
                    dragging = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = (initialTouchX - event.rawX).toInt()
                    val dy = (event.rawY - initialTouchY).toInt()
                    if (abs(dx) > dp(4) || abs(dy) > dp(4)) dragging = true
                    if (dragging) {
                        params.x = initialX + dx
                        params.y = initialY + dy
                        wm.updateViewLayout(pill, params)
                    }
                    true
                }
                MotionEvent.ACTION_UP -> {
                    if (!dragging) {
                        actionHandler?.onOpenApp()
                    }
                    true
                }
                else -> false
            }
        }

        try {
            wm.addView(pill, params)
            rootView = pill
            _running.value = true
        } catch (_: Throwable) {
            rootView = null
            _running.value = false
        }
    }

    private fun refreshViews() {
        mainHandler.post {
            if (rootView == null) return@post
            val state = _overlayState.value
            val dotBg = statusDot?.background as? GradientDrawable
            val dotColor = when {
                state.listening -> Color.parseColor("#22C55E")
                state.speaking || state.active -> Color.parseColor("#F59E0B")
                state.connected -> Color.parseColor("#38BDF8")
                else -> Color.parseColor("#64748B")
            }
            dotBg?.setColor(dotColor)

            modeLabelView?.text = "${state.modeLabel} · ${state.statusText}"
            val pttBg = micButton?.background as? GradientDrawable
            if (state.listening) {
                micButton?.text = "Listening"
                micButton?.setTextColor(Color.WHITE)
                pttBg?.setColor(Color.parseColor("#16A34A"))
            } else {
                micButton?.text = "PTT"
                micButton?.setTextColor(Color.parseColor("#0B1020"))
                pttBg?.setColor(Color.parseColor("#38BDF8"))
            }
        }
    }

    private fun removeOverlay() {
        _running.value = false
        mainHandler.removeCallbacksAndMessages(null)
        val view = rootView ?: return
        rootView = null
        statusDot = null
        modeLabelView = null
        micButton = null
        stopButton = null
        try {
            windowManager?.removeView(view)
        } catch (_: Throwable) {
        }
    }

    private fun dp(value: Int): Int =
        TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value.toFloat(),
            resources.displayMetrics,
        ).toInt()

    private fun ensureChannel() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.channel_overlay_name),
            NotificationManager.IMPORTANCE_LOW,
        )
        nm.createNotificationChannel(channel)
    }

    private fun buildNotification(): Notification {
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("Blue Air Overlay Active")
            .setContentText("One-tap Stop & Push-to-Talk ready")
            .setOngoing(true)
            .build()
    }
}
