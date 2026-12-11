/**
 * Typed client for the local FastAPI backend (127.0.0.1:8420).
 *
 * Every screen talks to the CRM/history/settings API through this module so
 * the base URL and error handling live in one place.
 */

export const API_BASE = "http://127.0.0.1:8420/api/v1";

export interface Client {
  id: string;
  name: string;
  company: string;
  role: string;
  phone: string;
  email: string;
  notes: string;
  created_at: string;
  updated_at: string;
}

export type ClientInput = Pick<
  Client,
  "name" | "company" | "role" | "phone" | "email" | "notes"
>;

export interface Note {
  id: string;
  client_id: string | null;
  title: string;
  body: string;
  created_at: string;
  updated_at: string;
}

export interface ScoreSkills {
  talk_balance?: number;
  questions?: number;
  discovery?: number;
  objections?: number;
  closing?: number;
  engagement?: number;
}

export interface CallScore {
  overall?: number;
  skills?: ScoreSkills;
  metrics?: Record<string, number | boolean>;
  summary?: string;
}

export interface CallSummary {
  id: string;
  script_id: string;
  script_name: string;
  client_id: string | null;
  client_name: string;
  is_training: boolean;
  started_at: string;
  ended_at: string | null;
  duration_ms: number;
  hint_count: number;
  transcript_len: number;
  score: CallScore;
  summary: string;
}

export interface TranscriptLine {
  speaker: string;
  text: string;
  segment_seq?: number;
  started_at?: string;
  ended_at?: string;
}

export interface CallDetail extends Omit<CallSummary, "transcript_len"> {
  transcript: TranscriptLine[];
}

export interface CallStats {
  total_calls: number;
  avg_score: number;
  best_score: number;
  total_duration_ms: number;
  by_script: Array<{ script: string; count: number; avg_score: number }>;
  recent_scores: Array<{
    id: string;
    started_at: string;
    script_name: string;
    overall: number;
  }>;
  skill_breakdown: Record<string, number>;
}

export interface ScriptMeta {
  script_id: string;
  name: string;
  version: string;
  is_training: boolean;
  node_count: number;
}

export interface PrepBrief {
  client: Client | null;
  query: string;
  rag_available: boolean;
  knowledge: Array<{ text: string; source: string; score: number }>;
  talking_points: string[];
  recommended_script: string;
}

export interface ProviderStatus {
  stt_provider: string;
  stt_engine: string;
  stt_available: Record<string, boolean>;
  hint_provider: string;
  rag: {
    enabled: boolean;
    points: number;
    embedder: string | null;
    warm: boolean;
  };
}

export interface AppSettings {
  hint_provider: string;
  stt_provider: string;
  stt_engine: string;
  available_stt_providers: string[];
  available_stt_engines: string[];
  proxy_url: string;
  audio_input_device_id: string;
  audio_loopback_device_id: string;
  keyring_available: boolean;
  secrets_set: Record<string, boolean>;
}

export interface AudioDevice {
  index: number;
  name: string;
}

export interface AudioDevices {
  mics: AudioDevice[];
  loops: Array<AudioDevice & { is_default?: boolean }>;
  default_input?: string;
  default_output?: string;
  error?: string;
}

export interface StartCallResult {
  call_id: string;
  ws_url: string;
  script_id: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText}${text ? `: ${text}` : ""}`);
  }
  return res.json() as Promise<T>;
}

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const patch = (body: unknown): RequestInit => ({
  method: "PATCH",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

// -- health / providers / settings --

export const getHealth = () =>
  request<{ status: string; version: string }>("/health");

export const getProviders = () => request<ProviderStatus>("/providers");

export const getSettings = () => request<AppSettings>("/settings");

/** Capture devices: microphone (manager) and WASAPI loopback (client). */
export const getAudioDevices = () => request<AudioDevices>("/audio/devices");

export const patchSettings = (
  body: Partial<{
    hint_provider: string;
    stt_provider: string;
    stt_engine: string;
    proxy_url: string;
    audio_input_device_id: string;
    audio_loopback_device_id: string;
  }>,
) => request<{ ok: boolean; error?: string }>("/settings", json(body));

export const putSecret = (key: string, value: string) =>
  request<{ ok: boolean; error?: string }>("/secret", json({ key, value }));

// -- clients --

export const listClients = (search = "") =>
  request<{ clients: Client[] }>(`/clients?search=${encodeURIComponent(search)}`);

export const createClient = (body: Partial<ClientInput>) =>
  request<Client>("/clients", json(body));

export const updateClient = (id: string, body: Partial<ClientInput>) =>
  request<Client>(`/clients/${id}`, patch(body));

export const deleteClient = (id: string) =>
  request<{ ok: boolean }>(`/clients/${id}`, { method: "DELETE" });

// -- notes --

export const listNotes = (clientId?: string) =>
  request<{ notes: Note[] }>(
    `/notes${clientId ? `?client_id=${encodeURIComponent(clientId)}` : ""}`,
  );

export const createNote = (
  body: Partial<Pick<Note, "title" | "body" | "client_id">>,
) => request<Note>("/notes", json(body));

export const updateNote = (
  id: string,
  body: Partial<Pick<Note, "title" | "body" | "client_id">>,
) => request<Note>(`/notes/${id}`, patch(body));

export const deleteNote = (id: string) =>
  request<{ ok: boolean }>(`/notes/${id}`, { method: "DELETE" });

// -- calls / history --

export const listCalls = (limit = 50, offset = 0, clientId?: string) =>
  request<{ calls: CallSummary[] }>(
    `/calls?limit=${limit}&offset=${offset}${clientId ? `&client_id=${encodeURIComponent(clientId)}` : ""
    }`,
  );

export const getCall = (id: string) => request<CallDetail>(`/calls/${id}`);

export const deleteCall = (id: string) =>
  request<{ ok: boolean }>(`/calls/${id}`, { method: "DELETE" });

export const getCallStats = () => request<CallStats>("/calls-stats");

// -- scripts / prep --

export const listScripts = () => request<{ scripts: ScriptMeta[] }>("/scripts");

export const prepBrief = (body: {
  client_id?: string | null;
  query?: string;
  categories?: string[];
}) => request<PrepBrief>("/prep-brief", json(body));

// -- call session --

export const startCall = (
  params: {
    script_id?: string;
    client_id?: string | null;
    client_name?: string;
  } = {},
) => {
  const qs = new URLSearchParams();
  if (params.script_id) qs.set("script_id", params.script_id);
  if (params.client_id) qs.set("client_id", params.client_id);
  if (params.client_name) qs.set("client_name", params.client_name);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<StartCallResult>(`/call/start${suffix}`, { method: "POST" });
};

// -- helpers --

export function formatDuration(ms: number): string {
  if (!ms || ms < 0) return "0:00";
  const total = Math.round(ms / 1000);
  const m = Math.floor(total / 60);
  const s = total % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const SKILL_LABELS: Record<string, string> = {
  talk_balance: "Баланс речи",
  questions: "Открытые вопросы",
  discovery: "Выявление потребностей",
  objections: "Работа с возражениями",
  closing: "Закрытие",
  engagement: "Вовлечённость клиента",
};
