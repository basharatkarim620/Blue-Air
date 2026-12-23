package com.blueair.android.cloud

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

data class CloudHealthResult(
    val ok: Boolean,
    val service: String = "",
    val version: String = "",
    val error: String = "",
)

data class CloudPairJoinResult(
    val ok: Boolean,
    val roomId: String = "",
    val roomToken: String = "",
    val hostDeviceName: String = "",
    val brainWsUrl: String = "",
    val relayWsUrl: String = "",
    val error: String = "",
)

class CloudSyncClient(
    private val okHttpClient: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(15, TimeUnit.SECONDS)
        .writeTimeout(15, TimeUnit.SECONDS)
        .build(),
) {
    companion object {
        const val DEFAULT_API_BASE_URL =
            "https://soqgylafkwrrvlvuwbhw.supabase.co/functions/v1/blueair-relay"
        private val JSON_MEDIA = "application/json; charset=utf-8".toMediaType()
    }

    private val json = Json { ignoreUnknownKeys = true }

    suspend fun checkHealth(apiBaseUrl: String): CloudHealthResult = withContext(Dispatchers.IO) {
        val base = apiBaseUrl.trim().trimEnd('/').ifEmpty { DEFAULT_API_BASE_URL }
        runCatching {
            val req = Request.Builder().url("$base/health").get().build()
            okHttpClient.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                if (!resp.isSuccessful) {
                    return@runCatching CloudHealthResult(ok = false, error = "HTTP ${resp.code}")
                }
                val obj = json.parseToJsonElement(raw).jsonObject
                CloudHealthResult(
                    ok = obj["ok"]?.jsonPrimitive?.booleanOrNull == true,
                    service = obj["service"]?.jsonPrimitive?.content.orEmpty(),
                    version = obj["version"]?.jsonPrimitive?.content.orEmpty(),
                )
            }
        }.getOrElse { exc ->
            CloudHealthResult(ok = false, error = exc.message ?: "Network error")
        }
    }

    suspend fun joinByPin(apiBaseUrl: String, pin: String): CloudPairJoinResult =
        withContext(Dispatchers.IO) {
            val base = apiBaseUrl.trim().trimEnd('/').ifEmpty { DEFAULT_API_BASE_URL }
            val body = buildJsonObject { put("pin", pin.trim()) }.toString()
            runCatching {
                val req = Request.Builder()
                    .url("$base/pair/join")
                    .post(body.toRequestBody(JSON_MEDIA))
                    .build()
                okHttpClient.newCall(req).execute().use { resp ->
                    val raw = resp.body?.string().orEmpty()
                    val obj: JsonObject = json.parseToJsonElement(raw).jsonObject
                    if (!resp.isSuccessful || obj["ok"]?.jsonPrimitive?.booleanOrNull != true) {
                        val err = obj["error"]?.jsonPrimitive?.content ?: "HTTP ${resp.code}"
                        return@runCatching CloudPairJoinResult(ok = false, error = err)
                    }
                    CloudPairJoinResult(
                        ok = true,
                        roomId = obj["room_id"]?.jsonPrimitive?.content.orEmpty(),
                        roomToken = obj["room_token"]?.jsonPrimitive?.content.orEmpty(),
                        hostDeviceName = obj["host_device_name"]?.jsonPrimitive?.content.orEmpty(),
                        brainWsUrl = obj["brain_ws_url"]?.jsonPrimitive?.content.orEmpty(),
                        relayWsUrl = obj["relay_ws_url"]?.jsonPrimitive?.content.orEmpty(),
                    )
                }
            }.getOrElse { exc ->
                CloudPairJoinResult(ok = false, error = exc.message ?: "Join failed")
            }
        }
}
