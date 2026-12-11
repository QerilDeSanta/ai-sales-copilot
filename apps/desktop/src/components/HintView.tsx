import { memo, useState, useCallback } from "react";
import type { HintPayload } from "@copilot/contracts";
import { parseHint } from "../lib/hintText";
import { useCopilotStore, selectGraph } from "../store/copilotStore";

export type HintLife = "idle" | "draft" | "final" | "stale";

interface Props {
  status: HintLife;
  payload: HintPayload | null;
  latencyTotalMs?: number | null;
  staleCount: number;
}

const STATUS_LABEL: Record<HintLife, string> = {
  idle: "—",
  draft: "черновик",
  final: "финал",
  stale: "устарела",
};

function HintViewImpl({ status, payload, latencyTotalMs, staleCount }: Props) {
  const [copied, setCopied] = useState(false);
  const graph = useCopilotStore(selectGraph);

  const handleCopy = useCallback(async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback для старых браузеров
      const textarea = document.createElement("textarea");
      textarea.value = text;
      document.body.appendChild(textarea);
      textarea.select();
      document.execCommand("copy");
      document.body.removeChild(textarea);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  }, []);

  if (status === "idle" || !payload) {
    return (
      <div className="hint hint--idle" data-testid="hint">
        <div className="hint__empty">
          <span className="hint__empty-icon">💡</span>
          <p>Подсказки появятся после начала звонка</p>
        </div>
      </div>
    );
  }

  const parsed = parseHint(payload);
  const exactText = parsed.exact || payload.title;

  return (
    <div className={`hint hint--${status}`} data-testid="hint" data-status={status}>
      {/* Статус и заголовок */}
      <div className="hint__head">
        <span className={`badge badge-${status}`}>
          {STATUS_LABEL[status]}
        </span>
        <span className="hint__title">{payload.title}</span>
        {staleCount > 0 && (
          <span className="hint__stale-badge" title="Подсказка устарела, генерируется новая">
            ↻ {staleCount}
          </span>
        )}
      </div>

      {/* Точная фраза с кнопкой копирования */}
      <div className="hint__exact-block">
        <div className="hint__exact" data-testid="hint-exact">
          {exactText}
        </div>
        <button
          className={`hint__copy-btn ${copied ? "hint__copy-btn--copied" : ""}`}
          onClick={() => handleCopy(exactText)}
          title="Скопировать фразу"
        >
          {copied ? "✓ Скопировано" : "📋 Копировать"}
        </button>
      </div>

      {/* Буллеты */}
      {parsed.bullets.length > 0 && (
        <ul className="hint__bullets" data-testid="hint-bullets">
          {parsed.bullets.map((b, i) => (
            <li key={i}>{b}</li>
          ))}
        </ul>
      )}

      {/* Мета-информация */}
      <div className="hint__foot">
        {payload.script_node_id && (
          <span className="hint__node">
            этап: {graph?.nodes.find((n) => n.id === payload.script_node_id)?.title
              ?? payload.script_node_id}
          </span>
        )}
        <span className="hint__confidence">
          уверенность: {Math.round(payload.confidence * 100)}%
        </span>
        {latencyTotalMs != null && (
          <span className="hint__latency">{latencyTotalMs.toFixed(0)} мс</span>
        )}
      </div>
    </div>
  );
}

export const HintView = memo(
  HintViewImpl,
  (a, b) =>
    a.status === b.status &&
    a.payload === b.payload &&
    a.latencyTotalMs === b.latencyTotalMs &&
    a.staleCount === b.staleCount
);
