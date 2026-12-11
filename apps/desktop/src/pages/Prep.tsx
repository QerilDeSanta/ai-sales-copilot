import { useCallback, useEffect, useState } from "react";
import {
  listClients, prepBrief, formatDate,
  type Client, type PrepBrief,
} from "../lib/api";
import { Panel, EmptyState } from "../components/ui";
import type { CallParams } from "../App";

interface Props {
  onStartCall: (params: CallParams) => void;
  initialClientId?: string | null;
}

/** Подготовка к звонку: контекст клиента + выдержки из базы знаний (RAG). */
export default function Prep({ onStartCall, initialClientId }: Props) {
  const [clients, setClients] = useState<Client[]>([]);
  const [clientId, setClientId] = useState<string>(initialClientId ?? "");
  const [query, setQuery] = useState("");
  const [brief, setBrief] = useState<PrepBrief | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    listClients()
      .then((d) => setClients(d.clients))
      .catch((e) => setError(`Не удалось загрузить клиентов: ${String(e)}`));
  }, []);

  const build = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await prepBrief({
        client_id: clientId || null,
        query,
      });
      setBrief(data);
    } catch (e) {
      setError(`Не удалось собрать бриф: ${String(e)}`);
    } finally {
      setLoading(false);
    }
  }, [clientId, query]);

  const selected = brief?.client ?? clients.find((c) => c.id === clientId) ?? null;

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Подготовка к звонку</h1>
          <p>Соберите контекст клиента и подсказки из базы знаний</p>
        </div>
        {selected && (
          <button
            className="btn-primary btn-sm"
            onClick={() => onStartCall({ client_id: selected.id, client_name: selected.name })}
            data-testid="prep-call"
          >
            Позвонить клиенту
          </button>
        )}
      </header>

      <div className="prep-layout">
        <div>
          <Panel title="Параметры брифа">
            <div className="form-grid" style={{ gridTemplateColumns: "1fr" }}>
              <label className="form-field">
                <span>Клиент</span>
                <select value={clientId} onChange={(e) => setClientId(e.target.value)}
                  data-testid="prep-client">
                  <option value="">Без привязки к клиенту</option>
                  {clients.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}{c.company ? ` — ${c.company}` : ""}</option>
                  ))}
                </select>
              </label>
              <label className="form-field">
                <span>О чём звонок / что нужно узнать</span>
                <textarea rows={4} value={query} onChange={(e) => setQuery(e.target.value)}
                  placeholder="Например: обсудить стоимость, клиент считает дорого"
                  data-testid="prep-query" />
              </label>
            </div>
            <div className="form-actions">
              <button className="btn-primary btn-sm" onClick={build} disabled={loading}
                data-testid="prep-build">
                {loading ? "Собираем…" : "Собрать бриф"}
              </button>
            </div>
          </Panel>

          {selected && (
            <Panel title="Клиент">
              <div className="call-meta" style={{ marginBottom: 8 }}>
                <span><b>{selected.name}</b></span>
                {selected.company && <span>{selected.company}</span>}
                {selected.role && <span>{selected.role}</span>}
              </div>
              <div className="muted-sm" style={{ marginBottom: 8 }}>
                {[selected.phone, selected.email].filter(Boolean).join(" · ") || "контакты не указаны"}
              </div>
              {selected.notes && <div className="muted">{selected.notes}</div>}
              <div className="muted-sm" style={{ marginTop: 10 }}>
                обновлён {formatDate(selected.updated_at)}
              </div>
            </Panel>
          )}
        </div>

        <div>
          {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

          {!brief && !loading && (
            <Panel title="Бриф">
              <EmptyState text="Выберите клиента и нажмите «Собрать бриф»" />
            </Panel>
          )}

          {brief && (
            <>
              <Panel
                title="Что сказать"
                hint={brief.rag_available ? "база знаний подключена" : "RAG недоступен — общие рекомендации"}
              >
                <ul className="bullets">
                  {brief.talking_points.map((t, i) => <li key={i}>{t}</li>)}
                </ul>
              </Panel>

              <Panel
                title="Из базы знаний"
                hint={brief.knowledge.length ? `${brief.knowledge.length} фрагмента` : "ничего не найдено"}
              >
                {brief.knowledge.length === 0 ? (
                  <EmptyState text="Подходящих фрагментов нет — уточните запрос" />
                ) : (
                  brief.knowledge.map((k, i) => (
                    <div className="knowledge-card" key={i}>
                      <div className="kn-source">
                        <span>{k.source || "источник"}</span>
                        <span>релевантность {k.score}</span>
                      </div>
                      <div className="kn-text">{k.text}</div>
                    </div>
                  ))
                )}
              </Panel>

              <Panel title="Рекомендуемый сценарий" hint={brief.recommended_script}>
                <div className="muted">
                  Стартуйте со сценария «Звонок по SaaS: выявление потребностей»:
                  приветствие → выявление потребностей → боль → презентация → закрытие.
                </div>
              </Panel>
            </>
          )}
        </div>
      </div>
    </main>
  );
}
