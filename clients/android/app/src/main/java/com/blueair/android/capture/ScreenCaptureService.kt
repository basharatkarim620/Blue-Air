package com.blueair.android.capture

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.util.DisplayMetrics
import android.view.WindowManager
import androidx.core.app.NotificationCompat
import com.blueair.android.R
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.io.ByteArrayOutputStream
import java.util.concurrent.atomic.AtomicBoolean
import kotlin.math.max
import kotlin.math.roundToInt

/**
 * Foreground Service (`mediaProjection`) capturing the Android display, scaling longest edge <= 1280px,
 * encoding JPEG, and streaming via [FrameCallback]. Stops immediately on emergency Stop.
 */
class ScreenCaptureService : Service() {

    fun interface FrameCallback {
        fun onFrame(jpegBytes: ByteArray, width: Int, height: Int, displayId: Long, scale: Double)
    }

    companion object {
        const val ACTION_START = "com.blueair.android.action.START_CAPTURE"
        const val ACTION_STOP = "com.blueair.android.action.STOP_CAPTURE"
        const val EXTRA_RESULT_CODE = "result_code"
        const val EXTRA_RESULT_DATA = "result_data"
        const val MAX_EDGE_PX = 1280
        private const val NOTIFICATION_ID = 2001
        private const val CHANNEL_ID = "blueair_capture_channel"
        private const val MIN_FRAME_INTERVAL_MS = 250L // ~4 fps max

        @Volatile
        var frameCallback: FrameCallback? = null

        private val _running = MutableStateFlow(false)
        val runningFlow: StateFlow<Boolean> = _running.asStateFlow()

        fun startIntent(context: Context, resultCode: Int, data: Intent): Intent {
            return Intent(context, ScreenCaptureService::class.java).apply {
                action = ACTION_START
                putExtra(EXTRA_RESULT_CODE, resultCode)
                putExtra(EXTRA_RESULT_DATA, data)
            }
        }

        fun stop(context: Context) {
            context.startService(
                Intent(context, ScreenCaptureService::class.java).apply {
                    action = ACTION_STOP
                }
            )
        }
    }

    private var mediaProjection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var captureThread: HandlerThread? = null
    private var captureHandler: Handler? = null
    private val active = AtomicBoolean(false)
    private var lastEmitMs = 0L

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        ensureChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopCapture()
                stopSelf()
                return START_NOT_STICKY
            }
            ACTION_START -> {
                val resultCode = intent.getIntExtra(EXTRA_RESULT_CODE, Activity.RESULT_CANCELED)
                val resultData = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    intent.getParcelableExtra(EXTRA_RESULT_DATA, Intent::class.java)
                } else {
                    @Suppress("DEPRECATION")
                    intent.getParcelableExtra(EXTRA_RESULT_DATA)
                }
                if (resultCode != Activity.RESULT_OK || resultData == null) {
                    stopSelf()
                    return START_NOT_STICKY
                }
                startForegroundWithNotification()
                startProjection(resultCode, resultData)
            }
        }
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        stopCapture()
        super.onDestroy()
    }

    private fun startForegroundWithNotification() {
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            startForeground(
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun startProjection(resultCode: Int, data: Intent) {
        stopCapture()
        val mgr = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val projection = mgr.getMediaProjection(resultCode, data) ?: run {
            stopSelf()
            return
        }
        mediaProjection = projection
        val metrics = DisplayMetrics()
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        @Suppress("DEPRECATION")
        wm.defaultDisplay.getRealMetrics(metrics)

        val srcW = metrics.widthPixels.coerceAtLeast(320)
        val srcH = metrics.heightPixels.coerceAtLeast(320)
        val longest = max(srcW, srcH)
        val scaleFactor = if (longest > MAX_EDGE_PX) MAX_EDGE_PX.toDouble() / longest else 1.0
        val outW = (srcW * scaleFactor).roundToInt().coerceAtLeast(1)
        val outH = (srcH * scaleFactor).roundToInt().coerceAtLeast(1)

        val thread = HandlerThread("BlueAirScreenCapture").apply { start() }
        captureThread = thread
        val handler = Handler(thread.looper)
        captureHandler = handler

        projection.registerCallback(
            object : MediaProjection.Callback() {
                override fun onStop() {
                    stopCapture()
                    stopSelf()
                }
            },
            handler,
        )

        val reader = ImageReader.newInstance(outW, outH, PixelFormat.RGBA_8888, 2)
        imageReader = reader
        active.set(true)
        _running.value = true

        reader.setOnImageAvailableListener(
            { r ->
                if (!active.get()) return@setOnImageAvailableListener
                val image = try {
                    r.acquireLatestImage()
                } catch (_: Throwable) {
                    null
                } ?: return@setOnImageAvailableListener
                try {
                    val now = System.currentTimeMillis()
                    if (now - lastEmitMs < MIN_FRAME_INTERVAL_MS) return@setOnImageAvailableListener
                    lastEmitMs = now

                    val plane = image.planes[0]
                    val rowStride = plane.rowStride
                    val pixelStride = plane.pixelStride
                    val rowPadding = rowStride - pixelStride * outW
                    val bmpWidth = outW + rowPadding / pixelStride
                    var rawBmp: Bitmap? = null
                    var cropped: Bitmap? = null
                    try {
                        rawBmp = Bitmap.createBitmap(bmpWidth, outH, Bitmap.Config.ARGB_8888)
                        rawBmp.copyPixelsFromBuffer(plane.buffer)
                        cropped = if (bmpWidth != outW) {
                            Bitmap.createBitmap(rawBmp, 0, 0, outW, outH)
                        } else {
                            rawBmp
                        }
                        val baos = ByteArrayOutputStream(64 * 1024)
                        cropped.compress(Bitmap.CompressFormat.JPEG, 70, baos)
                        frameCallback?.onFrame(
                            baos.toByteArray(),
                            outW,
                            outH,
                            1L,
                            scaleFactor,
                        )
                    } finally {
                        if (cropped != null && cropped !== rawBmp && !cropped.isRecycled) {
                            cropped.recycle()
                        }
                        if (rawBmp != null && !rawBmp.isRecycled) {
                            rawBmp.recycle()
                        }
                    }
                } catch (_: Throwable) {
                } finally {
                    image.close()
                }
            },
            handler,
        )

        virtualDisplay = projection.createVirtualDisplay(
            "BlueAirDisplay",
            outW,
            outH,
            metrics.densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            handler,
        )
    }

    private fun stopCapture() {
        active.set(false)
        _running.value = false
        try {
            imageReader?.setOnImageAvailableListener(null, null)
            imageReader?.close()
        } catch (_: Throwable) {
        }
        imageReader = null
        try {
            virtualDisplay?.release()
        } catch (_: Throwable) {
        }
        virtualDisplay = null
        try {
            mediaProjection?.stop()
        } catch (_: Throwable) {
        }
        mediaProjection = null
        try {
            captureHandler?.removeCallbacksAndMessages(null)
            captureThread?.quitSafely()
        } catch (_: Throwable) {
        }
        captureThread = null
        captureHandler = null
    }

    private fun ensureChannel() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.channel_capture_name),
            NotificationManager.IMPORTANCE_LOW,
        )
        nm.createNotificationChannel(channel)
    }

    private fun buildNotification(): Notification {
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_menu_camera)
            .setContentTitle("Blue Air Screen Sharing")
            .setContentText("Streaming screen frames to Blue Air Brain")
            .setOngoing(true)
            .build()
    }
}
