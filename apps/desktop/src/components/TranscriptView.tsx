import { memo, useEffect, useRef } from "react";
import type { TranscriptSegment } from "@copilot/contracts";

interface Props {
  /** Sliced from the store: last 30-50 segments only. */
  segments: TranscriptSegment[];
  /** Full history length for the "hat" counter. */
  historyLength: number;
  showHistory: boolean;
  onToggleHistory: () => void;
}

/**
 * Memoized transcript window. Re-renders ONLY when the recent-segments
 * array identity changes (i.e. on transcript.append) -- never on hint or
 * graph state updates.
 * Auto-scrolls to bottom on new content.
 */
function TranscriptViewImpl({ segments, historyLength, showHistory, onToggleHistory }: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (!el) return;
    el.scrollTop = el.scrollHeight;
  }, [segments]);

  return (
    <div className="transcript" data-testid="transcript">
      <div className="transcript__head">
        <span className="transcript__title">Transcript</span>
        <button className="linkbtn" onClick={onToggleHistory}>
          {showHistory ? "свернуть" : `история: ${historyLength}`}
        </button>
      </div>
      <div className="transcript__scroll" data-testid="transcript-scroll" ref={scrollRef}>
        {(showHistory ? segments : segments.slice(-40)).length === 0 && (
          <div className="transcript__empty">Нажмите «Начать звонок»…</div>
        )}
        {segments.map((s) => (
          <div key={s.segment_seq} className={`line line--${s.speaker}`}>
            <span className="line__who">{s.speaker === "agent" ? "Вы" : s.speaker === "customer" ? "Клиент" : "SYS"}</span>
            <span className="line__text">{s.text}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

export const TranscriptView = memo(
  TranscriptViewImpl,
  (a, b) =>
    a.segments === b.segments &&
    a.historyLength === b.historyLength &&
    a.showHistory === b.showHistory &&
    a.onToggleHistory === b.onToggleHistory,
);
