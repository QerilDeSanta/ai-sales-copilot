import { useEffect, useState } from "react";
import {
  getCallStats, formatDuration, formatDate, SKILL_LABELS,
  type CallStats,
} from "../lib/api";
import { Panel, EmptyState, SkillBars } from "../components/ui";

/** Прогресс: агрегаты по всем звонкам, навыки и динамика оценок. */
export default function Progress() {
  const [stats, setStats] = useState<CallStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    getCallStats()
      .then(setStats)
      .catch((e) => setError(`Не удалось загрузить статистику: ${String(e)}`))
      .finally(() => setLoading(false));
  }, []);

  const trend = [...(stats?.recent_scores ?? [])].reverse().slice(-12);

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Мой прогресс</h1>
          <p>Агрегаты по завершённым звонкам и тренировкам</p>
        </div>
      </header>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      {loading && <Panel title="Статистика"><EmptyState text="Загрузка…" /></Panel>}

      {stats && stats.total_calls === 0 && (
        <Panel title="Статистика">
          <EmptyState text="Пока нет завершённых звонков — проведите первый разговор" />
        </Panel>
      )}

      {stats && stats.total_calls > 0 && (
        <>
          <div className="grid-3" style={{ marginBottom: 20 }}>
            <div className="stat-card">
              <div className="stat-label">Звонков</div>
              <div className="stat-value">{stats.total_calls}</div>
              <div className="stat-sub">всего завершено</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Средняя оценка</div>
              <div className="stat-value">{Math.round(stats.avg_score)}%</div>
              <div className="stat-sub">лучшая: {Math.round(stats.best_score)}%</div>
            </div>
            <div className="stat-card">
              <div className="stat-label">Время в разговорах</div>
              <div className="stat-value">{formatDuration(stats.total_duration_ms)}</div>
              <div className="stat-sub">суммарно</div>
            </div>
          </div>

          <div className="grid-2">
            <Panel title="Навыки" hint="среднее по всем звонкам">
              <SkillBars
                skills={stats.skill_breakdown as Record<string, number | undefined>}
                labels={SKILL_LABELS}
              />
            </Panel>

            <Panel title="Динамика оценок" hint={`последние ${trend.length}`}>
              {trend.length === 0 ? (
                <EmptyState text="Нет оценённых звонков" />
              ) : (
                <div className="trend">
                  {trend.map((t) => (
                    <div className="trend-col" key={t.id} title={`${formatDate(t.started_at)} · ${t.script_name}`}>
                      <span className="trend-cap">{Math.round(t.overall)}</span>
                      <div
                        className="trend-bar"
                        style={{ height: `${Math.max(4, Math.min(100, t.overall))}%` }}
                      />
                    </div>
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <Panel title="По сценариям">
            {stats.by_script.length === 0 ? (
              <EmptyState text="Нет данных" />
            ) : (
              <table className="list-table">
                <thead>
                  <tr>
                    <th>Сценарий</th>
                    <th>Звонков</th>
                    <th>Средняя оценка</th>
                  </tr>
                </thead>
                <tbody>
                  {stats.by_script.map((row) => (
                    <tr key={row.script} style={{ cursor: "default" }}>
                      <td className="cell-strong">{row.script}</td>
                      <td>{row.count}</td>
                      <td>{Math.round(row.avg_score)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </Panel>
        </>
      )}
    </main>
  );
}
