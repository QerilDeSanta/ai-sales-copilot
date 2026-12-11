import { useCallback, useEffect, useState } from "react";
import {
  listCalls, getCall, deleteCall, formatDate, formatDuration, SKILL_LABELS,
  type CallSummary, type CallDetail,
} from "../lib/api";
import { Panel, EmptyState, ScoreBadge, SkillBars } from "../components/ui";

type Filter = "all" | "work" | "training";

/** Анализ разговоров: история звонков, детали, скор и транскрипт. */
export default function Analytics() {
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<CallDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await listCalls(100, 0);
      setCalls(data.calls);
      setError("");
    } catch (e) {
      setError(`Не удалось загрузить историю: ${String(e)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const open = async (id: string) => {
    setDetailLoading(true);
    try {
      setSelected(await getCall(id));
    } catch (e) {
      setError(`Не удалось открыть звонок: ${String(e)}`);
    } finally {
      setDetailLoading(false);
    }
  };

  const remove = async (id: string) => {
    if (!window.confirm("Удалить звонок из истории?")) return;
    try {
      await deleteCall(id);
      setCalls((prev) => prev.filter((c) => c.id !== id));
      setSelected((prev) => (prev?.id === id ? null : prev));
    } catch (e) {
      setError(`Не удалось удалить: ${String(e)}`);
    }
  };

  const visible = calls.filter((c) =>
    filter === "all" ? true : filter === "training" ? c.is_training : !c.is_training,
  );

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Анализ разговоров</h1>
          <p>История звонков, оценки и разбор диалогов</p>
        </div>
      </header>

      <div className="page-toolbar">
        <select value={filter} onChange={(e) => setFilter(e.target.value as Filter)}
          data-testid="analytics-filter">
          <option value="all">Все звонки</option>
          <option value="work">Рабочие</option>
          <option value="training">Тренировки</option>
        </select>
        <span className="muted-sm">показано: {visible.length}</span>
        <div style={{ flex: 1 }} />
        <button className="btn btn-sm" onClick={load} disabled={loading}>
          {loading ? "Обновление…" : "Обновить"}
        </button>
      </div>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      <div className="grid-2" style={{ gridTemplateColumns: "minmax(320px, 44%) 1fr" }}>
        <Panel title="Звонки" hint={loading ? "загрузка…" : `${visible.length} записей`}>
          {visible.length === 0 && !loading ? (
            <EmptyState text="Звонков пока нет — начните разговор в «Помощнике звонка»" />
          ) : (
            <table className="list-table" data-testid="calls-table">
              <thead>
                <tr>
                  <th>Клиент / сценарий</th>
                  <th>Когда</th>
                  <th>Оценка</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((c) => (
                  <tr key={c.id} onClick={() => open(c.id)}
                    style={selected?.id === c.id ? { background: "var(--panel-2)" } : undefined}>
                    <td>
                      <div className="cell-strong">{c.client_name || c.script_name || "Звонок"}</div>
                      <div className="muted-sm">
                        {c.is_training ? "тренировка" : c.script_name} · {formatDuration(c.duration_ms)}
                      </div>
                    </td>
                    <td className="muted-sm">{formatDate(c.started_at)}</td>
                    <td><ScoreBadge value={c.score?.overall} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Panel>

        <div>
          {detailLoading && <Panel title="Звонок"><EmptyState text="Загрузка…" /></Panel>}
          {!detailLoading && !selected && (
            <Panel title="Детали звонка">
              <EmptyState text="Выберите звонок слева" />
            </Panel>
          )}
          {selected && !detailLoading && (
            <>
              <Panel
                title={selected.client_name || selected.script_name || "Звонок"}
                hint={formatDate(selected.started_at)}
                actions={
                  <button className="icon-btn danger" onClick={() => remove(selected.id)}>
                    Удалить
                  </button>
                }
              >
                <div className="call-meta">
                  <span>Сценарий: <b>{selected.script_name}</b></span>
                  <span>Длительность: <b>{formatDuration(selected.duration_ms)}</b></span>
                  <span>Реплик: <b>{selected.transcript.length}</b></span>
                  <span>Подсказок: <b>{selected.hint_count}</b></span>
                  <span>Итог: <ScoreBadge value={selected.score?.overall} /></span>
                </div>
                {selected.summary && <div className="muted">{selected.summary}</div>}
              </Panel>

              <Panel title="Навыки">
                <SkillBars
                  skills={(selected.score?.skills ?? {}) as Record<string, number | undefined>}
                  labels={SKILL_LABELS}
                />
                {selected.score?.metrics && (
                  <div className="call-meta" style={{ marginTop: 14, marginBottom: 0 }}>
                    <span>Доля речи менеджера: <b>{Math.round(Number(selected.score.metrics.talk_ratio ?? 0) * 100)}%</b></span>
                    <span>Вопросов: <b>{String(selected.score.metrics.questions ?? 0)}</b></span>
                    <span>Узлов выявления: <b>{String(selected.score.metrics.discovery_nodes ?? 0)}</b></span>
                    <span>Закрытие: <b>{selected.score.metrics.reached_close ? "да" : "нет"}</b></span>
                  </div>
                )}
              </Panel>

              <Panel title="Транскрипт">
                {selected.transcript.length === 0 ? (
                  <EmptyState text="Транскрипт пуст" />
                ) : (
                  <div className="transcript-list">
                    {selected.transcript.map((line, i) => (
                      <div key={i} className={`transcript-line ${line.speaker}`}>
                        <span className="who">
                          {line.speaker === "agent" ? "Вы" : line.speaker === "customer" ? "Клиент" : "SYS"}
                        </span>
                        <span>{line.text}</span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
