package com.blueair.android.prefs

import android.content.Context
import android.content.SharedPreferences
import com.blueair.android.audio.SpeechLanguage
import com.blueair.android.cloud.CloudSyncClient
import com.blueair.android.protocol.ProtocolEvents

class BlueAirPreferences(context: Context) {
    companion object {
        private const val PREFS_NAME = "blueair_settings"

        private const val KEY_BRAIN_URL = "brain_url"
        private const val KEY_API_BASE_URL = "api_base_url"
        private const val KEY_SERVER_MODE = "server_mode"
        private const val KEY_LANGUAGE = "speech_language"
        private const val KEY_VOICE_PRESET = "voice_preset_or_id"
        private const val KEY_ELEVENLABS_ENABLED = "elevenlabs_enabled"
        private const val KEY_LINK_HOST = "link_host"
        private const val KEY_LINK_PORT = "link_port"
        private const val KEY_LINK_DEVICE_ID = "link_device_id"
        private const val KEY_LINK_DEVICE_NAME = "link_device_name"
        private const val KEY_LINK_RELAY_URL = "link_relay_url"
        private const val KEY_CLIPBOARD_SYNC = "clipboard_sync_enabled"
    }

    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var brainUrl: String
        get() = prefs.getString(KEY_BRAIN_URL, ProtocolEvents.DEFAULT_URL) ?: ProtocolEvents.DEFAULT_URL
        set(value) = prefs.edit().putString(KEY_BRAIN_URL, value.trim().ifEmpty { ProtocolEvents.DEFAULT_URL }).apply()

    var apiBaseUrl: String
        get() = prefs.getString(KEY_API_BASE_URL, CloudSyncClient.DEFAULT_API_BASE_URL)
            ?: CloudSyncClient.DEFAULT_API_BASE_URL
        set(value) = prefs.edit().putString(
            KEY_API_BASE_URL,
            value.trim().trimEnd('/').ifEmpty { CloudSyncClient.DEFAULT_API_BASE_URL },
        ).apply()

    var serverMode: String
        get() = prefs.getString(KEY_SERVER_MODE, "lan") ?: "lan"
        set(value) {
            val clean = value.trim().lowercase().takeIf { it in setOf("cloud", "lan", "local") } ?: "lan"
            prefs.edit().putString(KEY_SERVER_MODE, clean).apply()
        }

    var speechLanguage: SpeechLanguage
        get() = SpeechLanguage.fromCode(prefs.getString(KEY_LANGUAGE, ""))
        set(value) = prefs.edit().putString(KEY_LANGUAGE, value.code).apply()

    var voicePresetOrId: String
        get() = prefs.getString(KEY_VOICE_PRESET, "anika") ?: "anika"
        set(value) = prefs.edit().putString(KEY_VOICE_PRESET, value.trim().ifEmpty { "anika" }).apply()

    var elevenLabsEnabled: Boolean
        get() = prefs.getBoolean(KEY_ELEVENLABS_ENABLED, true)
        set(value) = prefs.edit().putBoolean(KEY_ELEVENLABS_ENABLED, value).apply()

    var linkHost: String
        get() = prefs.getString(KEY_LINK_HOST, "") ?: ""
        set(value) = prefs.edit().putString(KEY_LINK_HOST, value.trim()).apply()

    var linkPort: Int
        get() = prefs.getInt(KEY_LINK_PORT, 8766)
        set(value) = prefs.edit().putInt(KEY_LINK_PORT, value).apply()

    var linkDeviceId: String
        get() = prefs.getString(KEY_LINK_DEVICE_ID, "") ?: ""
        set(value) = prefs.edit().putString(KEY_LINK_DEVICE_ID, value.trim()).apply()

    var linkDeviceName: String
        get() = prefs.getString(KEY_LINK_DEVICE_NAME, "") ?: ""
        set(value) = prefs.edit().putString(KEY_LINK_DEVICE_NAME, value.trim()).apply()

    var linkRelayUrl: String
        get() = prefs.getString(KEY_LINK_RELAY_URL, "") ?: ""
        set(value) = prefs.edit().putString(KEY_LINK_RELAY_URL, value.trim()).apply()

    var clipboardSyncEnabled: Boolean
        get() = prefs.getBoolean(KEY_CLIPBOARD_SYNC, true)
        set(value) = prefs.edit().putBoolean(KEY_CLIPBOARD_SYNC, value).apply()
}
