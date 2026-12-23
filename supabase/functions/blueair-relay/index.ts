import "jsr:@supabase/functions-js/edge-runtime.d.ts";
import { createClient } from "npm:@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers":
    "authorization, x-client-info, apikey, content-type, x-blueair-room-token, x-blueair-device-id",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}

async function sha256Hex(value: string): Promise<string> {
  const bytes = new TextEncoder().encode(value);
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function randomHex(byteLen = 16): string {
  const buf = new Uint8Array(byteLen);
  crypto.getRandomValues(buf);
  return Array.from(buf)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function generatePin(): string {
  const buf = new Uint32Array(1);
  crypto.getRandomValues(buf);
  return String(100000 + (buf[0] % 900000));
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") {
    return new Response("ok", { headers: corsHeaders });
  }

  const url = new URL(req.url);
  const path = url.pathname.replace(/^.*\/blueair-relay/, "") || "/";

  if (req.method === "GET" && (path === "/" || path === "/health")) {
    return json({
      ok: true,
      service: "blueair-relay",
      version: "0.3.0",
      time: new Date().toISOString(),
    });
  }

  const supabaseUrl = Deno.env.get("SUPABASE_URL") ?? "";
  const serviceKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  if (!supabaseUrl || !serviceKey) {
    return json({ ok: false, error: "server_not_configured" }, 500);
  }

  const admin = createClient(supabaseUrl, serviceKey, {
    auth: { persistSession: false, autoRefreshToken: false },
  });

  async function resolveUserId(): Promise<string | null> {
    const authHeader = req.headers.get("authorization") ?? "";
    const token = authHeader.toLowerCase().startsWith("bearer ")
      ? authHeader.slice(7).trim()
      : "";
    if (!token) return null;
    const { data, error } = await admin.auth.getUser(token);
    if (error || !data?.user?.id) return null;
    return data.user.id;
  }

  async function verifyRoomAuth(roomId: string): Promise<{ ok: boolean; userId: string | null }> {
    const userId = await resolveUserId();
    if (userId) return { ok: true, userId };
    const roomToken = (req.headers.get("x-blueair-room-token") ?? "").trim();
    if (!roomToken || !roomId) return { ok: false, userId: null };
    const tokenHash = await sha256Hex(roomToken);
    const { data, error } = await admin
      .from("blueair_pairing_codes")
      .select("id, user_id, room_token_hash, peer_token_hash")
      .eq("id", roomId)
      .maybeSingle();
    if (error || !data) return { ok: false, userId: null };
    if (tokenHash !== data.room_token_hash && tokenHash !== data.peer_token_hash) {
      return { ok: false, userId: null };
    }
    return { ok: true, userId: data.user_id ?? null };
  }

  let body: Record<string, unknown> = {};
  if (req.method === "POST") {
    try {
      body = (await req.json()) as Record<string, unknown>;
    } catch {
      return json({ ok: false, error: "invalid_json" }, 400);
    }
  }

  if (req.method === "POST" && path === "/pair/create") {
    const userId = await resolveUserId();
    const deviceId = String(body.device_id ?? "").trim();
    const deviceName = String(body.device_name ?? "Blue Air PC").trim();
    const platform = String(body.platform ?? "windows").trim();
    const relayWsUrl = String(body.relay_ws_url ?? "").trim();
    const brainWsUrl = String(body.brain_ws_url ?? "").trim();
    if (!deviceId) {
      return json({ ok: false, error: "missing_device_id" }, 400);
    }
    const pin = String(body.pin ?? "").trim() || generatePin();
    const roomToken = randomHex(24);
    const codeHash = await sha256Hex(pin);
    const roomTokenHash = await sha256Hex(roomToken);
    const expiresAt = new Date(Date.now() + 10 * 60 * 1000).toISOString();

    const { data, error } = await admin
      .from("blueair_pairing_codes")
      .upsert(
        {
          user_id: userId,
          code_hash: codeHash,
          room_token_hash: roomTokenHash,
          peer_token_hash: null,
          host_device_id: deviceId,
          host_device_name: deviceName,
          host_platform: platform,
          relay_ws_url: relayWsUrl,
          brain_ws_url: brainWsUrl,
          expires_at: expiresAt,
          consumed_at: null,
        },
        { onConflict: "code_hash" },
      )
      .select("id, expires_at")
      .single();

    if (error || !data) {
      return json({ ok: false, error: "pair_create_failed", detail: error?.message }, 500);
    }

    return json({
      ok: true,
      room_id: data.id,
      pin,
      room_token: roomToken,
      expires_at: data.expires_at,
    });
  }

  if (req.method === "POST" && path === "/pair/join") {
    const code = String(body.pin ?? body.code ?? "").trim();
    if (!code) return json({ ok: false, error: "missing_pin" }, 400);
    const codeHash = await sha256Hex(code);
    const nowIso = new Date().toISOString();
    const { data, error } = await admin
      .from("blueair_pairing_codes")
      .select("id, user_id, host_device_id, host_device_name, host_platform, relay_ws_url, brain_ws_url, expires_at")
      .eq("code_hash", codeHash)
      .gt("expires_at", nowIso)
      .maybeSingle();

    if (error || !data) {
      return json({ ok: false, error: "invalid_or_expired_pin" }, 403);
    }

    const peerToken = randomHex(24);
    const peerTokenHash = await sha256Hex(peerToken);
    const { error: updErr } = await admin
      .from("blueair_pairing_codes")
      .update({ consumed_at: nowIso, peer_token_hash: peerTokenHash })
      .eq("id", data.id);

    if (updErr) {
      return json({ ok: false, error: "pair_join_failed" }, 500);
    }

    return json({
      ok: true,
      room_id: data.id,
      room_token: peerToken,
      host_device_id: data.host_device_id,
      host_device_name: data.host_device_name,
      host_platform: data.host_platform,
      relay_ws_url: data.relay_ws_url,
      brain_ws_url: data.brain_ws_url,
      expires_at: data.expires_at,
    });
  }

  if (req.method === "POST" && path === "/relay/push") {
    const roomId = String(body.room_id ?? "").trim();
    const sourceDeviceId = String(body.source_device_id ?? "").trim();
    const targetDeviceId = String(body.target_device_id ?? "*").trim() || "*";
    const eventType = String(body.event_type ?? "").trim();
    const payload = (body.payload && typeof body.payload === "object") ? body.payload : {};
    if (!roomId || !sourceDeviceId || !eventType) {
      return json({ ok: false, error: "missing_fields" }, 400);
    }
    const auth = await verifyRoomAuth(roomId);
    if (!auth.ok) {
      return json({ ok: false, error: "unauthorized" }, 401);
    }
    const { data, error } = await admin
      .from("blueair_relay_events")
      .insert({
        room_id: roomId,
        user_id: auth.userId,
        source_device_id: sourceDeviceId,
        target_device_id: targetDeviceId,
        event_type: eventType,
        payload,
      })
      .select("id, created_at")
      .single();

    if (error || !data) {
      return json({ ok: false, error: "push_failed", detail: error?.message }, 500);
    }
    return json({ ok: true, id: data.id, created_at: data.created_at });
  }

  if (req.method === "POST" && path === "/relay/pull") {
    const roomId = String(body.room_id ?? "").trim();
    const targetDeviceId = String(body.target_device_id ?? "").trim();
    if (!roomId || !targetDeviceId) {
      return json({ ok: false, error: "missing_fields" }, 400);
    }
    const auth = await verifyRoomAuth(roomId);
    if (!auth.ok) {
      return json({ ok: false, error: "unauthorized" }, 401);
    }
    const { data, error } = await admin
      .from("blueair_relay_events")
      .select("id, source_device_id, target_device_id, event_type, payload, created_at")
      .eq("room_id", roomId)
      .eq("delivered", false)
      .in("target_device_id", [targetDeviceId, "*"])
      .neq("source_device_id", targetDeviceId)
      .order("created_at", { ascending: true })
      .limit(50);

    if (error) {
      return json({ ok: false, error: "pull_failed", detail: error.message }, 500);
    }
    const events = data ?? [];
    if (events.length > 0) {
      await admin
        .from("blueair_relay_events")
        .update({ delivered: true })
        .in("id", events.map((e) => e.id));
    }
    return json({ ok: true, events });
  }

  if (path === "/state/sync" && req.method === "POST") {
    const userId = await resolveUserId();
    if (!userId) return json({ ok: false, error: "auth_required" }, 401);

    if (body.settings && typeof body.settings === "object") {
      const s = body.settings as Record<string, unknown>;
      await admin.from("blueair_settings").upsert({
        user_id: userId,
        server_mode: s.server_mode ?? "cloud",
        api_base_url: s.api_base_url ?? "",
        brain_ws_url: s.brain_ws_url ?? "",
        link_ws_url: s.link_ws_url ?? "",
        speech_language: s.speech_language ?? "",
        voice_preset_or_id: s.voice_preset_or_id ?? "anika",
        elevenlabs_enabled: s.elevenlabs_enabled ?? true,
        clipboard_sync_enabled: s.clipboard_sync_enabled ?? true,
        updated_at: new Date().toISOString(),
      });
    }

    if (body.device && typeof body.device === "object") {
      const d = body.device as Record<string, unknown>;
      const did = String(d.device_id ?? "").trim();
      if (did) {
        await admin.from("blueair_devices").upsert(
          {
            user_id: userId,
            device_id: did,
            device_name: String(d.device_name ?? "Blue Air Device"),
            platform: String(d.platform ?? "windows"),
            brain_ws_url: String(d.brain_ws_url ?? ""),
            link_ws_url: String(d.link_ws_url ?? ""),
            relay_mode: String(d.relay_mode ?? "cloud"),
            capabilities: (d.capabilities && typeof d.capabilities === "object") ? d.capabilities : {},
            last_seen_at: new Date().toISOString(),
            updated_at: new Date().toISOString(),
          },
          { onConflict: "user_id,device_id" },
        );
      }
    }

    if (body.message && typeof body.message === "object") {
      const m = body.message as Record<string, unknown>;
      let sessionId = String(m.session_id ?? "").trim();
      if (!sessionId) {
        const { data: created } = await admin
          .from("blueair_sessions")
          .insert({
            user_id: userId,
            device_id: String(m.device_id ?? "unknown"),
            mode: String(m.mode ?? "dry-run"),
            language: String(m.language ?? "auto"),
            voice_id: String(m.voice_id ?? "anika"),
            title: String(m.title ?? "Cloud Synced Session"),
          })
          .select("id")
          .single();
        sessionId = created?.id ?? "";
      }
      if (sessionId && m.content) {
        await admin.from("blueair_messages").insert({
          user_id: userId,
          session_id: sessionId,
          device_id: String(m.device_id ?? "unknown"),
          role: String(m.role ?? "user"),
          content: String(m.content),
          language: String(m.language ?? "auto"),
        });
      }
    }

    return json({ ok: true, synced_at: new Date().toISOString() });
  }

  if (path === "/state/pull" && req.method === "GET") {
    const userId = await resolveUserId();
    if (!userId) return json({ ok: false, error: "auth_required" }, 401);

    const [settingsRes, devicesRes, sessionsRes, messagesRes] = await Promise.all([
      admin.from("blueair_settings").select("*").eq("user_id", userId).maybeSingle(),
      admin.from("blueair_devices").select("*").eq("user_id", userId).order("last_seen_at", { ascending: false }).limit(20),
      admin.from("blueair_sessions").select("*").eq("user_id", userId).order("updated_at", { ascending: false }).limit(20),
      admin.from("blueair_messages").select("*").eq("user_id", userId).order("created_at", { ascending: false }).limit(50),
    ]);

    return json({
      ok: true,
      settings: settingsRes.data ?? null,
      devices: devicesRes.data ?? [],
      sessions: sessionsRes.data ?? [],
      messages: messagesRes.data ?? [],
    });
  }

  return json({ ok: false, error: "not_found", path }, 404);
});
