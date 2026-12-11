import { memo } from "react";
import type { QueueStatus } from "@copilot/contracts";

interface Props {
  queue: QueueStatus | null;
  connected: boolean;
}

/** Queue + connection strip. Memoized on (queue, connected) identity. */
function QueueStatusBarImpl({ queue, connected }: Props) {
  return (
    <div className="queuebar" data-testid="queuebar">
      <span className={`badge ${connected ? "badge-green" : "badge-gray"}`}>
        {connected ? "● Подключено" : "○ Отключено"}
      </span>
      {queue && (
        <>
          <span className="qstat">в очереди: {queue.pending}</span>
          <span className="qstat">генерация: {queue.active ? `ревизия ${queue.active_revision}` : "—"}</span>
          <span className="qstat">объединено: {queue.coalesced_count}</span>
          <span className="qstat">отброшено: {queue.discarded_count}</span>
          <span className="qstat">готово: {queue.completed_count}</span>
        </>
      )}
    </div>
  );
}

export const QueueStatusBar = memo(QueueStatusBarImpl, (a, b) => a.queue === b.queue && a.connected === b.connected);
