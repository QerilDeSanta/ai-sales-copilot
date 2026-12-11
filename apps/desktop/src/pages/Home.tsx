import { useEffect, useState } from "react";
import type { Screen } from "../App";
import {
  listCalls, getCallStats, formatDate, formatDuration,
  type CallSummary, type CallStats,
} from "../lib/api";

interface Props {
  onNavigate: (s: Screen) => void;
  onStartCall: () => void;
}

const SKILL_ORDER: Array<[string, string]> = [
  ["objections", "Работа с возражениями"],
  ["discovery", "Выявление потребностей"],
  ["questions", "Открытые вопросы"],
  ["closing", "Закрытие"],
];

/** Главная — дашборд ИИ-наставника с реальными последними разговорами. */
export default function Home({ onNavigate, onStartCall }: Props) {
  const [calls, setCalls] = useState<CallSummary[]>([]);
  const [stats, setStats] = useState<CallStats | null>(null);
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    let alive = true;
    Promise.all([listCalls(5, 0), getCallStats()])
      .then(([c, s]) => {
        if (!alive) return;
        setCalls(c.calls);
        setStats(s);
        setOffline(false);
      })
      .catch(() => alive && setOffline(true));
    return () => {
      alive = false;
    };
  }, []);

  const skills = stats?.skill_breakdown ?? {};
  const skillRows = SKILL_ORDER.filter(([key]) => skills[key] !== undefined);
  const avg = stats?.avg_score ?? 0;
  const level = avg >= 80 ? "Продвинутый" : avg >= 60 ? "Уверенный" : "Начинающий";
  const weakObjections = skills.objections !== undefined && skills.objections < 60;

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Добрый день, Алексей!</h1>
          <p>Вот что подготовил ваш ИИ-наставник на сегодня</p>
        </div>
        <div className="user-block">
          <span className="user-name">Алексей Иванов</span>
          <div className="avatar">А</div>
        </div>
      </header>

      {offline && (
        <div className="panel" style={{ borderColor: "#fcd34d" }}>
          Нет связи с локальным API (127.0.0.1:8420) — запустите бэкенд, чтобы видеть историю и прогресс.
        </div>
      )}

      <section className="banner">
        <span className="banner-tag">Рекомендация ИИ-наставника</span>
        <h2>
          {weakObjections
            ? "Сегодня стоит потренировать работу с возражениями"
            : "Продолжайте практику — динамика хорошая"}
        </h2>
        <p>
          {weakObjections
            ? "По вашим последним разговорам работа с возражениями проседает сильнее всего. Пройдите короткую тренировку на 10 минут."
            : "Оценки растут. Закрепите результат короткой тренировкой или сразу переходите к реальному звонку."}
        </p>
        <button className="btn-primary" onClick={onStartCall} data-testid="start-call">
          Начать звонок
        </button>
      </section>

      <div className="cards-grid">
        <div className="card">
          <h3>Подготовка к звонку</h3>
          <p>Узнайте о клиенте всё важное до разговора</p>
          <button className="btn-secondary" onClick={() => onNavigate("prep")}>Открыть</button>
        </div>

        <div className="card">
          <h3>Помощник звонка</h3>
          <p>Запустите подсказки ИИ во время разговора</p>
          <button className="btn-secondary" onClick={onStartCall} data-testid="open-copilot">Открыть</button>
        </div>

        <div className="card">
          <h3>Тренировки</h3>
          <p>Практика на виртуальном клиенте</p>
          <button className="btn-secondary" onClick={() => onNavigate("training")}>Открыть</button>
        </div>
      </div>

      <div className="bottom-grid">
        <div className="conversations">
          <h3 className="section-title">Последние разговоры</h3>

          {calls.length === 0 && (
            <div className="empty-state">
              {offline ? "API недоступен" : "Разговоров пока нет — начните первый звонок"}
            </div>
          )}

          {calls.map((c) => (
            <div
              className="conversation-item"
              key={c.id}
              onClick={() => onNavigate("analytics")}
              style={{ cursor: "pointer" }}
            >
              <div className="conversation-info">
                <h4>{c.client_name || c.script_name || "Звонок"}</h4>
                <p>
                  {formatDate(c.started_at)} · {formatDuration(c.duration_ms)} ·{" "}
                  {c.is_training ? "тренировка" : "рабочий"}
                </p>
              </div>
              <span className="score">
                {c.score?.overall ? `${Math.round(c.score.overall)}%` : "—"}
              </span>
            </div>
          ))}
        </div>

        <div className="progress-card">
          <h3 className="section-title">Мой прогресс</h3>
          <span className="level-badge">
            Уровень: {level}
            {stats ? ` · ${stats.total_calls} звонков` : ""}
          </span>

          {skillRows.length === 0 && (
            <div className="muted-sm">Оценки появятся после первого завершённого звонка.</div>
          )}

          {skillRows.map(([key, label]) => (
            <div className="progress-item" key={key}>
              <div className="progress-header">
                <span className="progress-label">{label}</span>
                <span className="progress-value">{Math.round(skills[key])}%</span>
              </div>
              <div className="progress-bar">
                <div
                  className="progress-fill"
                  style={{ width: `${Math.round(skills[key])}%` }}
                />
              </div>
            </div>
          ))}
        </div>
      </div>
    </main>
  );
}
