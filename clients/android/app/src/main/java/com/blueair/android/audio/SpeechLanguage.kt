package com.blueair.android.audio

import java.util.Locale

enum class SpeechLanguage(
    val code: String,
    val displayName: String,
    val sttHint: String,
    val bcp47Tag: String,
) {
    AUTO("", "Auto (En/Hi/Hinglish)", "Auto-detect Hindi, Hinglish, or English", "en-IN"),
    ENGLISH("en", "English", "English", "en-IN"),
    HINDI("hi", "Hindi (हिन्दी)", "Hindi Devanagari", "hi-IN"),
    HINGLISH("hinglish", "Hinglish", "Hinglish (Romanized Hindi + English)", "hi-IN");

    companion object {
        fun fromCode(code: String?): SpeechLanguage {
            val normalized = (code ?: "").trim().lowercase(Locale.ROOT).replace('_', '-')
            return when (normalized) {
                "", "auto", "detect" -> AUTO
                "en", "en-in", "en-us", "english" -> ENGLISH
                "hi", "hi-in", "hindi" -> HINDI
                "hinglish", "hi-latn" -> HINGLISH
                else -> AUTO
            }
        }
    }
}

data class IndianVoicePreset(
    val id: String,
    val name: String,
    val voiceId: String,
    val gender: String,
    val accent: String,
    val style: String,
)

object IndianVoicePresets {
    val PRESETS: List<IndianVoicePreset> = listOf(
        IndianVoicePreset(
            id = "anika",
            name = "Anika",
            voiceId = "EXAVITQu4vr4xnSDxMaL",
            gender = "Female",
            accent = "Indian English / Hindi",
            style = "Warm & clear conversational assistant",
        ),
        IndianVoicePreset(
            id = "arjun",
            name = "Arjun",
            voiceId = "pNInz6obpgDQGcFmaJgB",
            gender = "Male",
            accent = "Indian English / Hinglish",
            style = "Calm, articulate & natural",
        ),
        IndianVoicePreset(
            id = "neha",
            name = "Neha",
            voiceId = "21m00Tcm4TlvDq8ikWAM",
            gender = "Female",
            accent = "Hindi / Hinglish",
            style = "Expressive & friendly",
        ),
        IndianVoicePreset(
            id = "kabir",
            name = "Kabir",
            voiceId = "TxGEqnHWrfWFTfGW9XjX",
            gender = "Male",
            accent = "Indian Multilingual",
            style = "Natural & conversational",
        ),
    )

    fun resolveVoiceId(presetOrVoiceId: String, language: SpeechLanguage): String {
        val trimmed = presetOrVoiceId.trim()
        if (trimmed.isEmpty()) {
            return when (language) {
                SpeechLanguage.HINDI -> PRESETS[2].voiceId
                SpeechLanguage.HINGLISH -> PRESETS[0].voiceId
                SpeechLanguage.ENGLISH, SpeechLanguage.AUTO -> PRESETS[0].voiceId
            }
        }
        val preset = PRESETS.firstOrNull {
            it.id.equals(trimmed, ignoreCase = true) || it.name.equals(trimmed, ignoreCase = true)
        }
        return preset?.voiceId ?: trimmed
    }
}
