import type { ReactNode } from "react";

/** Small shared UI atoms for the CRM/history screens. */

export function ScoreBadge({ value }: { value?: number | null }) {
  if (value === undefined || value === null || Number.isNaN(value)) {
    return <span className="score-badge none">—</span>;
  }
  const cls = value >= 80 ? "high" : value >= 55 ? "mid" : "low";
  return <span className={`score-badge ${cls}`}>{Math.round(value)}%</span>;
}

export function Panel({
  title,
  hint,
  actions,
  children,
}: {
  title: string;
  hint?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="panel">
      <div className="panel-head">
        <h3>{title}</h3>
        {hint && <span className="muted">{hint}</span>}
        {actions}
      </div>
      {children}
    </section>
  );
}

export function EmptyState({ text }: { text: string }) {
  return <div className="empty-state">{text}</div>;
}

export function SkillBars({
  skills,
  labels,
}: {
  skills: Record<string, number | undefined>;
  labels: Record<string, string>;
}) {
  const entries = Object.entries(labels).filter(([key]) => skills[key] !== undefined);
  if (entries.length === 0) return <EmptyState text="Нет данных по навыкам" />;
  return (
    <div className="bars">
      {entries.map(([key, label]) => {
        const value = Math.max(0, Math.min(100, skills[key] ?? 0));
        return (
          <div className="bar-row" key={key}>
            <div className="bar-head">
              <span>{label}</span>
              <span>{Math.round(value)}%</span>
            </div>
            <div className="bar-track">
              <div className="bar-fill" style={{ width: `${value}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}
