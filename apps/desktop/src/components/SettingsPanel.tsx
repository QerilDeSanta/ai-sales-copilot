import { useEffect, useState } from "react";
import { useCopilotStore, selectSettings } from "../store/copilotStore";
import {
  getProviders, getSettings, patchSettings, putSecret,
  type ProviderStatus,
} from "../lib/api";

interface Props {
  open: boolean;
  onClose: () => void;
}

/**
 * Settings: hint provider (Groq/GigaChat/mock), STT provider/engine, proxy and
 * audio devices. Secrets go to Windows Credential Manager (keyring) through
 * the backend; non-secret prefs are persisted into the backend settings blob.
 */
export function SettingsPanel({ open, onClose }: Props) {
  const settings = useCopilotStore(selectSettings);
  const updateSettings = useCopilotStore((s) => s.updateSettings);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [status, setStatus] = useState<string>("");
  const [groqKey, setGroqKey] = useState("");
  const [gigaId, setGigaId] = useState("");
  const [gigaSecret, setGigaSecret] = useState("");
  const [sttProvider, setSttProvider] = useState("mock");
  const [sttEngine, setSttEngine] = useState("groq");
  const [providers, setProviders] = useState<ProviderStatus | null>(null);

  useEffect(() => {
    if (!open) return;
    navigator.mediaDevices?.enumerateDevices?.().then(setDevices).catch(() => setDevices([]));
    getSettings()
      .then((s) => {
        updateSettings({
          hintProvider: (s.hint_provider as never) ?? "mock",
          proxyUrl: s.proxy_url ?? "",
        });
        setSttProvider(s.stt_provider ?? "mock");
        setSttEngine(s.stt_engine ?? "groq");
      })
      .catch(() => undefined);
    getProviders().then(setProviders).catch(() => setProviders(null));
  }, [open, updateSettings]);

  if (!open) return null;

  const inputs = devices.filter((d) => d.kind === "audioinput");
  const outputs = devices.filter((d) => d.kind === "audiooutput");

  const save = async () => {
    setStatus("сохранение…");
    try {
      const res = await patchSettings({
        hint_provider: settings.hintProvider,
        stt_provider: sttProvider,
        stt_engine: sttEngine,
        proxy_url: settings.proxyUrl,
        audio_input_device_id: settings.audioInputDeviceId,
        audio_loopback_device_id: settings.audioLoopbackDeviceId,
      });
      if (!res.ok) throw new Error(res.error ?? "ошибка сохранения");
      const secrets: Array<[string, string]> = [];
      if (groqKey.trim()) secrets.push(["groq:api_key", groqKey.trim()]);
      if (gigaId.trim()) secrets.push(["gigachat:client_id", gigaId.trim()]);
      if (gigaSecret.trim()) secrets.push(["gigachat:client_secret", gigaSecret.trim()]);
      for (const [key, value] of secrets) {
        await putSecret(key, value);
      }
      setStatus(`сохранено ✓${secrets.length ? ` (+${secrets.length} в Credential Manager)` : ""}`);
      setTimeout(() => setStatus(""), 2500);
      onClose();
    } catch (e) {
      setStatus(`ошибка: ${String(e)}`);
    }
  };

  return (
    <div className="modal-backdrop" data-testid="settings">
      <div className="modal">
        <div className="modal__head">
          <h2>Настройки</h2>
          <button className="btn btn-ghost" onClick={onClose}>✕</button>
        </div>

        <label className="field">
          <span>Провайдер подсказок</span>
          <select
            value={settings.hintProvider}
            onChange={(e) => updateSettings({ hintProvider: e.target.value as never })}
          >
            <option value="mock">Mock (без LLM)</option>
            <option value="giga">GigaChat (giga-chat-2)</option>
            <option value="groq">Groq (Llama 3.3)</option>
          </select>
        </label>

        <label className="field">
          <span>Распознавание речи (STT)</span>
          <select value={sttProvider} onChange={(e) => setSttProvider(e.target.value)}
            data-testid="settings-stt">
            <option value="mock">Mock (симуляция диалога)</option>
            <option value="groq">
              Groq Whisper{providers?.stt_available?.groq === false ? " (нужен ключ)" : ""}
            </option>
            <option value="whisper">Offline Whisper (локально)</option>
            <option value="salute">SaluteSpeech</option>
          </select>
        </label>

        <label className="field">
          <span>Движок транскрипции</span>
          <select value={sttEngine} onChange={(e) => setSttEngine(e.target.value)}>
            <option value="groq">groq</option>
            <option value="local">local</option>
            <option value="salute">salute</option>
          </select>
        </label>

        {providers && (
          <div className="field" style={{ fontSize: 11 }}>
            <span>Статус: подсказки — {providers.hint_provider}; RAG —{" "}
              {providers.rag.enabled ? `включён (${providers.rag.points} фрагм.)` : "недоступен"}
            </span>
          </div>
        )}

        {settings.hintProvider === "groq" && (
          <label className="field">
            <span>Groq API key → Credential Manager</span>
            <input type="password" value={groqKey} onChange={(e) => setGroqKey(e.target.value)}
              placeholder="gsk_..." />
          </label>
        )}
        {settings.hintProvider === "giga" && (
          <>
            <label className="field">
              <span>GigaChat Client ID → Credential Manager</span>
              <input value={gigaId} onChange={(e) => setGigaId(e.target.value)} />
            </label>
            <label className="field">
              <span>GigaChat Client Secret → Credential Manager</span>
              <input type="password" value={gigaSecret} onChange={(e) => setGigaSecret(e.target.value)} />
            </label>
          </>
        )}

        <label className="field">
          <span>Proxy (опционально)</span>
          <input value={settings.proxyUrl}
            onChange={(e) => updateSettings({ proxyUrl: e.target.value })}
            placeholder="http://127.0.0.1:7890" />
        </label>

        <label className="field">
          <span>Микрофон (STT)</span>
          <select value={settings.audioInputDeviceId}
            onChange={(e) => updateSettings({ audioInputDeviceId: e.target.value })}>
            <option value="">По умолчанию</option>
            {inputs.map((d) => <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 12)}</option>)}
          </select>
        </label>
        <label className="field">
          <span>Системный звук / колонки (loopback)</span>
          <select value={settings.audioLoopbackDeviceId}
            onChange={(e) => updateSettings({ audioLoopbackDeviceId: e.target.value })}>
            <option value="">По умолчанию</option>
            {(outputs.length ? outputs : devices).map((d) => (
              <option key={d.deviceId} value={d.deviceId}>{d.label || d.deviceId.slice(0, 12)}</option>
            ))}
          </select>
        </label>

        <div className="modal__foot">
          {status && <span className="save-status">{status}</span>}
          <button className="btn btn-primary" onClick={save} data-testid="settings-save">Сохранить</button>
        </div>
      </div>
    </div>
  );
}
