-- Blue Air multi-device shared schema (isolated via public.blueair_* tables)

create table if not exists public.blueair_settings (
  user_id uuid primary key references auth.users(id) on delete cascade,
  server_mode text not null default 'cloud' check (server_mode in ('local', 'lan', 'cloud')),
  api_base_url text not null default 'https://soqgylafkwrrvlvuwbhw.supabase.co/functions/v1/blueair-relay',
  brain_ws_url text not null default '',
  link_ws_url text not null default '',
  speech_language text not null default '',
  voice_preset_or_id text not null default 'anika',
  elevenlabs_enabled boolean not null default true,
  clipboard_sync_enabled boolean not null default true,
  updated_at timestamptz not null default now()
);

create table if not exists public.blueair_devices (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  device_id text not null,
  device_name text not null,
  platform text not null check (platform in ('windows', 'android', 'web', 'macos', 'linux')),
  brain_ws_url text not null default '',
  link_ws_url text not null default '',
  relay_mode text not null default 'cloud' check (relay_mode in ('local', 'lan', 'cloud')),
  capabilities jsonb not null default '{}'::jsonb,
  last_seen_at timestamptz not null default now(),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (user_id, device_id)
);

create table if not exists public.blueair_sessions (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  device_id text not null,
  mode text not null default 'dry-run' check (mode in ('dry-run', 'guide', 'drive')),
  language text not null default 'auto',
  voice_id text not null default 'anika',
  title text not null default '',
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.blueair_messages (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  session_id uuid not null references public.blueair_sessions(id) on delete cascade,
  device_id text not null,
  role text not null check (role in ('user', 'assistant', 'system', 'command')),
  content text not null,
  language text not null default 'auto',
  created_at timestamptz not null default now()
);

create table if not exists public.blueair_pairing_codes (
  id uuid primary key default gen_random_uuid(),
  user_id uuid references auth.users(id) on delete cascade,
  code_hash text not null unique,
  room_token_hash text not null,
  peer_token_hash text,
  host_device_id text not null,
  host_device_name text not null,
  host_platform text not null default 'windows',
  relay_ws_url text not null default '',
  brain_ws_url text not null default '',
  expires_at timestamptz not null,
  consumed_at timestamptz,
  created_at timestamptz not null default now()
);

create table if not exists public.blueair_relay_events (
  id uuid primary key default gen_random_uuid(),
  room_id text not null,
  user_id uuid references auth.users(id) on delete cascade,
  source_device_id text not null,
  target_device_id text not null,
  event_type text not null,
  payload jsonb not null default '{}'::jsonb,
  delivered boolean not null default false,
  created_at timestamptz not null default now()
);

create index if not exists idx_blueair_devices_user_last_seen
  on public.blueair_devices (user_id, last_seen_at desc);

create index if not exists idx_blueair_sessions_user_updated
  on public.blueair_sessions (user_id, updated_at desc);

create index if not exists idx_blueair_messages_session_created
  on public.blueair_messages (session_id, created_at asc);

create index if not exists idx_blueair_messages_user_created
  on public.blueair_messages (user_id, created_at desc);

create index if not exists idx_blueair_pairing_codes_user_expires
  on public.blueair_pairing_codes (user_id, expires_at desc);

create index if not exists idx_blueair_relay_events_room_pending
  on public.blueair_relay_events (room_id, delivered, created_at asc);

create index if not exists idx_blueair_relay_events_user_created
  on public.blueair_relay_events (user_id, created_at desc);

alter table public.blueair_settings enable row level security;
alter table public.blueair_devices enable row level security;
alter table public.blueair_sessions enable row level security;
alter table public.blueair_messages enable row level security;
alter table public.blueair_pairing_codes enable row level security;
alter table public.blueair_relay_events enable row level security;

create policy blueair_settings_select_own on public.blueair_settings
  for select to authenticated using ((select auth.uid()) = user_id);
create policy blueair_settings_insert_own on public.blueair_settings
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy blueair_settings_update_own on public.blueair_settings
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy blueair_settings_delete_own on public.blueair_settings
  for delete to authenticated using ((select auth.uid()) = user_id);

create policy blueair_devices_select_own on public.blueair_devices
  for select to authenticated using ((select auth.uid()) = user_id);
create policy blueair_devices_insert_own on public.blueair_devices
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy blueair_devices_update_own on public.blueair_devices
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy blueair_devices_delete_own on public.blueair_devices
  for delete to authenticated using ((select auth.uid()) = user_id);

create policy blueair_sessions_select_own on public.blueair_sessions
  for select to authenticated using ((select auth.uid()) = user_id);
create policy blueair_sessions_insert_own on public.blueair_sessions
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy blueair_sessions_update_own on public.blueair_sessions
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy blueair_sessions_delete_own on public.blueair_sessions
  for delete to authenticated using ((select auth.uid()) = user_id);

create policy blueair_messages_select_own on public.blueair_messages
  for select to authenticated using ((select auth.uid()) = user_id);
create policy blueair_messages_insert_own on public.blueair_messages
  for insert to authenticated with check ((select auth.uid()) = user_id);
create policy blueair_messages_update_own on public.blueair_messages
  for update to authenticated using ((select auth.uid()) = user_id) with check ((select auth.uid()) = user_id);
create policy blueair_messages_delete_own on public.blueair_messages
  for delete to authenticated using ((select auth.uid()) = user_id);

create policy blueair_pairing_codes_select_own on public.blueair_pairing_codes
  for select to authenticated using (user_id is not null and (select auth.uid()) = user_id);
create policy blueair_pairing_codes_delete_own on public.blueair_pairing_codes
  for delete to authenticated using (user_id is not null and (select auth.uid()) = user_id);

create policy blueair_relay_events_select_own on public.blueair_relay_events
  for select to authenticated using (user_id is not null and (select auth.uid()) = user_id);
create policy blueair_relay_events_insert_own on public.blueair_relay_events
  for insert to authenticated with check (user_id is not null and (select auth.uid()) = user_id);
create policy blueair_relay_events_update_own on public.blueair_relay_events
  for update to authenticated using (user_id is not null and (select auth.uid()) = user_id) with check (user_id is not null and (select auth.uid()) = user_id);
create policy blueair_relay_events_delete_own on public.blueair_relay_events
  for delete to authenticated using (user_id is not null and (select auth.uid()) = user_id);
