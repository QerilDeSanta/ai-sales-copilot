import { useCallback, useEffect, useRef, useState } from "react";
import {
  useCopilotStore, selectConnected, selectHint, selectQueue,
} from "./store/copilotStore";
import { useCopilotWebSocket, startCall } from "./hooks/useCopilotWebSocket";
import { TranscriptView } from "./components/TranscriptView";
import { HintView } from "./components/HintView";
import { QueueStatusBar } from "./components/QueueStatusBar";
import { SettingsPanel } from "./components/SettingsPanel";
import Sidebar from "./components/Sidebar";
import Home from "./pages/Home";
import Clients from "./pages/Clients";
import Notes from "./pages/Notes";
import Prep from "./pages/Prep";
import Training from "./pages/Training";
import Analytics from "./pages/Analytics";
import Progress from "./pages/Progress";
import ScriptGraph from "./graph/ScriptGraph";
import {
  getProviders, getSettings, patchSettings, getAudioDevices,
  type ProviderStatus, type AppSettings, type AudioDevices,
} from "./lib/api";
import type { TranscriptSegment } from "@copilot/contracts";

export type Screen =
  | "home" | "call"
  | "clients" | "prep" | "training" | "analytics" | "notes" | "progress" | "settings";

/** Extra context passed into a new call session (script / client). */
export interface CallParams {
  script_id?: string;
  client_id?: string | null;
  client_name?: string;
}

export default function App() {
  const [screen, setScreen] = useState<Screen>("home");
  const [showSettings, setShowSettings] = useState(false);
  const [callParams, setCallParams] = useState<CallParams>({});
  const [notesClientId, setNotesClientId] = useState<string | null>(null);

  const navigate = useCallback((s: Screen) => setScreen(s), []);

  const openCall = useCallback((params: CallParams = {}) => {
    setCallParams(params);
    setScreen("call");
  }, []);

  const openNotes = useCallback((clientId: string | null = null) => {
    setNotesClientId(clientId);
    setScreen("notes");
  }, []);

  const openSettings = useCallback(() => setShowSettings(true), []);

  return (
    <div className="app-shell">
      <Sidebar active={screen} onNavigate={navigate} />

      {screen === "home" && <Home onNavigate={navigate} onStartCall={() => openCall()} />}
      {screen === "call" && (
        <CallScreen params={callParams} onBack={() => setScreen("home")} />
      )}
      {screen === "clients" && (
        <Clients onStartCall={openCall} onOpenNotes={(id) => openNotes(id)} />
      )}
      {screen === "notes" && <Notes initialClientId={notesClientId} />}
      {screen === "prep" && (
        <Prep onStartCall={openCall} initialClientId={notesClientId} />
      )}
      {screen === "training" && <Training onStartCall={openCall} />}
      {screen === "analytics" && <Analytics />}
      {screen === "progress" && <Progress />}
      {screen === "settings" && <SettingsScreen onOpenSettings={openSettings} />}

      <SettingsPanel open={showSettings} onClose={() => setShowSettings(false)} />
      <button className="settings-fab" onClick={() => setShowSettings(true)} title="Настройки">⚙</button>
    </div>
  );
}

/* ===== Экран звонка: фиксированный 3-колоночный разделяемый layout ===== */

interface ColumnWidths {
  left: number;   // карта скрипта
  center: number; // подсказка
  right: number;  // транскрипт
}

const DEFAULT_WIDTHS: ColumnWidths = { left: 28, center: 34, right: 38 };
const MIN_PERCENT = 15;

function CallScreen({ params, onBack }: { params: CallParams; onBack: () => void }) {
  const connected = useCopilotStore(selectConnected);
  const hint = useCopilotStore(selectHint);
  const queue = useCopilotStore(selectQueue);
  const { connect, disconnect } = useCopilotWebSocket();

  const [inCall, setInCall] = useState(false);
  const [widths, setWidths] = useState<ColumnWidths>(DEFAULT_WIDTHS);
  const [activeTab, setActiveTab] = useState<"graph" | "hint" | "transcript">("hint");
  const [isNarrow, setIsNarrow] = useState(false);
  const [startError, setStartError] = useState("");

  const containerRef = useRef<HTMLDivElement>(null);

  // Проверка ширины для переключения в табы
  useEffect(() => {
    const check = () => {
      setIsNarrow(window.innerWidth < 1024);
    };
    check();
    window.addEventListener("resize", check);
    return () => window.removeEventListener("resize", check);
  }, []);

  // Загрузка сохранённых ширин
  useEffect(() => {
    const saved = localStorage.getItem("call-layout-widths");
    if (saved) {
      try {
        setWidths(JSON.parse(saved));
      } catch { /* ignore */ }
    }
  }, []);

  const onStart = useCallback(async () => {
    setStartError("");
    try {
      const data = await startCall({
        script_id: params.script_id,
        client_id: params.client_id,
        client_name: params.client_name,
      });
      setInCall(true);
      connect(data.ws_url);
    } catch (e) {
      setStartError(`Не удалось начать звонок: ${String(e)}`);
    }
  }, [connect, params]);

  const onStop = useCallback(() => {
    disconnect();
    setInCall(false);
  }, [disconnect]);

  // Drag-разделители
  const startDrag = (divider: "left" | "right") => (e: React.PointerEvent) => {
    e.preventDefault();
    const startX = e.clientX;
    const startWidths = { ...widths };
    const containerWidth = containerRef.current?.clientWidth ?? 1200;

    const onMove = (ev: PointerEvent) => {
      const deltaPercent = ((ev.clientX - startX) / containerWidth) * 100;

      setWidths((prev) => {
        const next = { ...prev };
        if (divider === "left") {
          next.left = Math.max(MIN_PERCENT, Math.min(50, startWidths.left + deltaPercent));
          next.center = 100 - next.left - next.right;
        } else {
          next.right = Math.max(MIN_PERCENT, Math.min(50, startWidths.right - deltaPercent));
          next.center = 100 - next.left - next.right;
        }
        // Гарантируем минимум для центра
        if (next.center < MIN_PERCENT) {
          if (divider === "left") {
            next.left = 100 - MIN_PERCENT - next.right;
          } else {
            next.right = 100 - next.left - MIN_PERCENT;
          }
          next.center = MIN_PERCENT;
        }
        return next;
      });
    };

    const onUp = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      // Сохраняем
      setWidths((prev) => {
        localStorage.setItem("call-layout-widths", JSON.stringify(prev));
        return prev;
      });
    };

    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  };

  // Горячие клавиши
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement) return;
      if (e.key === "1") setActiveTab("graph");
      if (e.key === "2") setActiveTab("hint");
      if (e.key === "3") setActiveTab("transcript");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <main className="main-page call-page">
      <header className="header">
        <div className="greeting">
          <h1>Помощник звонка</h1>
          <p>
            {inCall
              ? "Звонок активен"
              : params.client_name
                ? `Клиент: ${params.client_name}`
                : params.script_id && params.script_id !== "default"
                  ? `Сценарий: ${params.script_id}`
                  : "Готов к звонку"}
          </p>
        </div>
        <div className="controls">
          {inCall ? (
            <button className="btn-primary btn-danger" onClick={onStop}>
              Завершить звонок
            </button>
          ) : (
            <button className="btn-primary" onClick={onStart} data-testid="start-call">
              Начать звонок
            </button>
          )}
          <button className="btn-secondary" onClick={onBack}>← На главную</button>
        </div>
      </header>

      {startError && (
        <div className="queuebar" style={{ borderColor: "#f87171", marginBottom: 10 }}>
          {startError}
        </div>
      )}

      <QueueStatusBar queue={queue} connected={connected} />

      {/* Табы для узкого экрана */}
      {isNarrow && (
        <div className="tabs">
          {[
            { id: "graph" as const, label: "1. Скрипт" },
            { id: "hint" as const, label: "2. Подсказка" },
            { id: "transcript" as const, label: "3. Транскрипт" },
          ].map((tab) => (
            <button
              key={tab.id}
              className={`tab ${activeTab === tab.id ? "tab--active" : ""}`}
              onClick={() => setActiveTab(tab.id)}
            >
              {tab.label}
            </button>
          ))}
        </div>
      )}

      {/* Контент */}
      <div
        className={`call-container ${isNarrow ? "call-container--tabs" : ""}`}
        ref={containerRef}
      >
        {!isNarrow ? (
          <>
            {/* Левая колонка: Карта скрипта */}
            <div className="column column--graph" style={{ width: `${widths.left}%` }}>
              <PanelHeader title="Карта скрипта" icon="🗺" />
              <div className="column__body">
                <ScriptGraph />
              </div>
            </div>

            <div className="divider" onPointerDown={startDrag("left")} />

            {/* Центр: Подсказка */}
            <div className="column column--hint" style={{ width: `${widths.center}%` }}>
              <PanelHeader title="Подсказка ИИ" icon="💡" />
              <div className="column__body">
                <HintView
                  status={hint.status}
                  payload={hint.payload}
                  latencyTotalMs={hint.latency?.total_ms ?? null}
                  staleCount={hint.staleCount}
                />
              </div>
            </div>

            <div className="divider" onPointerDown={startDrag("right")} />

            {/* Правая: Транскрипт */}
            <div className="column column--transcript" style={{ width: `${widths.right}%` }}>
              <PanelHeader title="Транскрипт" icon="📄" />
              <div className="column__body">
                <TranscriptPanel />
              </div>
            </div>
          </>
        ) : (
          /* Мобильный вид: табы */
          <div className="tab-content">
            {activeTab === "graph" && <ScriptGraph />}
            {activeTab === "hint" && (
              <HintView
                status={hint.status}
                payload={hint.payload}
                latencyTotalMs={hint.latency?.total_ms ?? null}
                staleCount={hint.staleCount}
              />
            )}
            {activeTab === "transcript" && <TranscriptPanel />}
          </div>
        )}
      </div>
    </main>
  );
}

function PanelHeader({ title, icon }: { title: string; icon: string }) {
  return (
    <div className="panel-header">
      <span className="panel-header__icon">{icon}</span>
      <span className="panel-header__title">{title}</span>
    </div>
  );
}

function TranscriptPanel() {
  const [showHistory, setShowHistory] = useState(false);
  const segments = useCopilotStore((s) => s.recentSegments);
  const historyLength = useCopilotStore((s) => s.fullHistory.length);

  return (
    <TranscriptView
      segments={segments as TranscriptSegment[]}
      historyLength={historyLength}
      showHistory={showHistory}
      onToggleHistory={() => setShowHistory((v) => !v)}
    />
  );
}

/* ===== Экран настроек ===== */

function SettingsScreen({ onOpenSettings }: { onOpenSettings: () => void }) {
  const [providers, setProviders] = useState<ProviderStatus | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [devices, setDevices] = useState<AudioDevices | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState("");

  useEffect(() => {
    Promise.all([getProviders(), getSettings()])
      .then(([p, s]) => {
        setProviders(p);
        setSettings(s);
      })
      .catch((e) => setError(`Не удалось получить настройки: ${String(e)}`));
    getAudioDevices()
      .then(setDevices)
      .catch((e) => setError(`Не удалось получить аудиоустройства: ${String(e)}`));
  }, []);

  const patch = async (body: Parameters<typeof patchSettings>[0]) => {
    setSaving(true);
    try {
      const res = await patchSettings(body);
      if (!res.ok) throw new Error(res.error ?? "ошибка сохранения");
      setSettings((prev) => (prev ? { ...prev, ...body } as AppSettings : prev));
      setToast("сохранено");
      setTimeout(() => setToast(""), 2000);
      const p = await getProviders();
      setProviders(p);
    } catch (e) {
      setError(String(e));
    } finally {
      setSaving(false);
    }
  };

  const sttAvailable = providers?.stt_available ?? {};

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Настройки</h1>
          <p>Провайдеры, ключи API, аудиоустройства</p>
        </div>
        <button className="btn-secondary" onClick={onOpenSettings}>Открыть панель настроек</button>
      </header>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      <div className="grid-2">
        <section className="panel">
          <div className="panel-head"><h3>Распознавание речи (STT)</h3></div>
          <div className="form-grid" style={{ gridTemplateColumns: "1fr" }}>
            <label className="form-field">
              <span>Провайдер</span>
              <select
                value={settings?.stt_provider ?? ""}
                disabled={saving || !settings}
                onChange={(e) => patch({ stt_provider: e.target.value })}
                data-testid="settings-stt-provider"
              >
                {(settings?.available_stt_providers ?? ["mock", "groq", "whisper", "salute"]).map((p) => (
                  <option key={p} value={p}>
                    {p}{sttAvailable[p] === false ? " (недоступен)" : ""}
                  </option>
                ))}
              </select>
            </label>
            <label className="form-field">
              <span>Движок транскрипции</span>
              <select
                value={settings?.stt_engine ?? ""}
                disabled={saving || !settings}
                onChange={(e) => patch({ stt_engine: e.target.value })}
              >
                {(settings?.available_stt_engines ?? ["groq", "salute", "local"]).map((p) => (
                  <option key={p} value={p}>{p}</option>
                ))}
              </select>
            </label>
          </div>
          <div className="muted-sm" style={{ marginTop: 12 }}>
            Новый провайдер подхватывается следующей сессией звонка (без перезапуска API).
          </div>
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Звук звонка</h3></div>
          <div className="form-grid" style={{ gridTemplateColumns: "1fr" }}>
            <label className="form-field">
              <span>Микрофон менеджера</span>
              <select
                value={settings?.audio_input_device_id ?? ""}
                disabled={saving || !settings}
                onChange={(e) => patch({ audio_input_device_id: e.target.value })}
                data-testid="settings-mic"
              >
                <option value="">
                  По умолчанию{devices?.default_input ? `: ${devices.default_input}` : ""}
                </option>
                {(devices?.mics ?? []).map((d) => (
                  <option key={d.index} value={String(d.index)}>{d.name}</option>
                ))}
              </select>
            </label>
            <label className="form-field">
              <span>Звук клиента (loopback)</span>
              <select
                value={settings?.audio_loopback_device_id ?? ""}
                disabled={saving || !settings}
                onChange={(e) => patch({ audio_loopback_device_id: e.target.value })}
                data-testid="settings-loopback"
              >
                <option value="">
                  По умолчанию{devices?.default_output ? `: ${devices.default_output}` : ""}
                </option>
                {(devices?.loops ?? []).map((d) => (
                  <option key={d.index} value={String(d.index)}>
                    {d.name}{d.is_default ? " (основное)" : ""}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div className="muted-sm" style={{ marginTop: 12 }}>
            Клиент слышен через системный звук: включите динамики или гарнитуру, из которой
            идёт звонок. Наушники лучше колонок — тогда микрофон не ловит голос клиента.
          </div>
          {devices?.error && (
            <div className="muted-sm" style={{ color: "#f87171", marginTop: 8 }}>
              Устройства недоступны: {devices.error}
            </div>
          )}
        </section>

        <section className="panel">
          <div className="panel-head"><h3>Статус провайдеров</h3></div>
          <table className="list-table">
            <tbody>
              <tr style={{ cursor: "default" }}>
                <td>STT</td>
                <td>
                  <span className="chip chip--accent">{providers?.stt_provider ?? "—"}</span>{" "}
                  <span className="chip">{providers?.stt_engine ?? "—"}</span>
                </td>
              </tr>
              <tr style={{ cursor: "default" }}>
                <td>Подсказки</td>
                <td><span className="chip chip--accent">{providers?.hint_provider ?? "—"}</span></td>
              </tr>
              <tr style={{ cursor: "default" }}>
                <td>RAG</td>
                <td>
                  {providers?.rag.enabled ? (
                    <>
                      <span className="chip chip--ok">включён</span>{" "}
                      <span className="muted-sm">{providers.rag.points} фрагментов · {providers.rag.embedder ?? "—"}</span>
                    </>
                  ) : (
                    <span className="chip chip--warn">недоступен</span>
                  )}
                </td>
              </tr>
              <tr style={{ cursor: "default" }}>
                <td>Секреты</td>
                <td className="muted-sm">
                  {Object.entries(settings?.secrets_set ?? {})
                    .map(([k, v]) => `${k}: ${v ? "✓" : "—"}`)
                    .join(" · ") || "—"}
                </td>
              </tr>
            </tbody>
          </table>
        </section>
      </div>

      {toast && <div className="toast">{toast}</div>}
    </main>
  );
}
