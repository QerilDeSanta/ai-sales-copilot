import { useEffect, useState } from "react";
import { listScripts, type ScriptMeta } from "../lib/api";
import { Panel, EmptyState } from "../components/ui";
import type { CallParams } from "../App";

interface Props {
  onStartCall: (params: CallParams) => void;
}

/** Тренировки: короткие сценарии → сразу в режим звонка с выбранным скриптом. */
export default function Training({ onStartCall }: Props) {
  const [scripts, setScripts] = useState<ScriptMeta[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    listScripts()
      .then((d) => setScripts(d.scripts))
      .catch((e) => setError(`Не удалось загрузить сценарии: ${String(e)}`))
      .finally(() => setLoading(false));
  }, []);

  const training = scripts.filter((s) => s.is_training);
  const regular = scripts.filter((s) => !s.is_training);

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Обучение / Тренировки</h1>
          <p>Короткие сценарии на отработку конкретного навыка</p>
        </div>
      </header>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      <Panel title="Тренировочные сценарии" hint={loading ? "загрузка…" : `${training.length} сценария`}>
        {training.length === 0 && !loading ? (
          <EmptyState text="Сценарии не найдены" />
        ) : (
          <div className="grid-3">
            {training.map((s) => (
              <article className="training-card" key={s.script_id}>
                <h3>{s.name}</h3>
                <div className="meta">
                  {s.node_count} шагов · v{s.version}
                </div>
                <div className="spacer" />
                <button
                  className="btn-secondary"
                  onClick={() => onStartCall({ script_id: s.script_id })}
                  data-testid={`training-start-${s.script_id}`}
                >
                  Начать тренировку
                </button>
              </article>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Рабочий сценарий" hint="полный цикл продажи">
        <div className="grid-3">
          {regular.map((s) => (
            <article className="training-card" key={s.script_id}>
              <h3>{s.name}</h3>
              <div className="meta">
                {s.node_count} узлов · v{s.version}
              </div>
              <div className="spacer" />
              <button
                className="btn-secondary"
                onClick={() => onStartCall({ script_id: s.script_id })}
              >
                Открыть сценарий
              </button>
            </article>
          ))}
        </div>
      </Panel>

      <Panel title="Как это работает">
        <ul className="bullets">
          <li>Выберите сценарий — откроется помощник звонка с картой именно этого сценария.</li>
          <li>Говорите вслух: подсказки идут по шагам, а карта показывает текущий узел.</li>
          <li>После завершения звонок автоматически оценивается и попадает в «Анализ разговоров».</li>
        </ul>
      </Panel>
    </main>
  );
}
