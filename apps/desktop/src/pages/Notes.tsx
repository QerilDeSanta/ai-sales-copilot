import { useCallback, useEffect, useMemo, useState } from "react";
import {
  listNotes, createNote, updateNote, deleteNote,
  listClients, formatDate,
  type Note, type Client,
} from "../lib/api";
import { Panel, EmptyState } from "../components/ui";

interface Props {
  /** Preselected client (coming from the Clients screen). */
  initialClientId?: string | null;
}

/** Заметки: CRUD с привязкой к клиенту. */
export default function Notes({ initialClientId }: Props) {
  const [notes, setNotes] = useState<Note[]>([]);
  const [clients, setClients] = useState<Client[]>([]);
  const [filter, setFilter] = useState<string>(initialClientId ?? "");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState({ title: "", body: "", client_id: initialClientId ?? "" });
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const clientName = useMemo(() => {
    const map = new Map(clients.map((c) => [c.id, c.name]));
    return (id: string | null) => (id ? map.get(id) ?? "клиент удалён" : "без клиента");
  }, [clients]);

  const load = useCallback(async (clientId: string) => {
    setLoading(true);
    try {
      const [n, c] = await Promise.all([
        listNotes(clientId || undefined),
        listClients(),
      ]);
      setNotes(n.notes);
      setClients(c.clients);
      setError("");
    } catch (e) {
      setError(`Не удалось загрузить заметки: ${String(e)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(filter);
  }, [load, filter]);

  const openCreate = () => {
    setEditingId(null);
    setForm({ title: "", body: "", client_id: filter });
    setFormOpen(true);
  };

  const openEdit = (n: Note) => {
    setEditingId(n.id);
    setForm({ title: n.title, body: n.body, client_id: n.client_id ?? "" });
    setFormOpen(true);
  };

  const submit = async () => {
    if (!form.title.trim()) {
      setError("Укажите заголовок заметки");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        title: form.title,
        body: form.body,
        client_id: form.client_id || null,
      };
      if (editingId) {
        const updated = await updateNote(editingId, payload);
        setNotes((prev) => prev.map((n) => (n.id === updated.id ? updated : n)));
      } else {
        const created = await createNote(payload);
        setNotes((prev) => [created, ...prev]);
      }
      setFormOpen(false);
      setEditingId(null);
      setError("");
    } catch (e) {
      setError(`Не удалось сохранить заметку: ${String(e)}`);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (n: Note) => {
    if (!window.confirm(`Удалить заметку «${n.title}»?`)) return;
    try {
      await deleteNote(n.id);
      setNotes((prev) => prev.filter((x) => x.id !== n.id));
    } catch (e) {
      setError(`Не удалось удалить: ${String(e)}`);
    }
  };

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Заметки</h1>
          <p>Что важно помнить о клиентах и разговорах</p>
        </div>
        <button className="btn-primary btn-sm" onClick={openCreate} data-testid="note-add">
          + Новая заметка
        </button>
      </header>

      <div className="page-toolbar">
        <select value={filter} onChange={(e) => setFilter(e.target.value)} data-testid="note-filter">
          <option value="">Все клиенты</option>
          {clients.map((c) => (
            <option key={c.id} value={c.id}>{c.name}</option>
          ))}
        </select>
        <span className="muted-sm">заметок: {notes.length}</span>
      </div>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      {formOpen && (
        <Panel title={editingId ? "Редактирование заметки" : "Новая заметка"}>
          <div className="form-grid">
            <label className="form-field">
              <span>Заголовок *</span>
              <input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })}
                data-testid="note-title" />
            </label>
            <label className="form-field">
              <span>Клиент</span>
              <select value={form.client_id}
                onChange={(e) => setForm({ ...form, client_id: e.target.value })}>
                <option value="">Без клиента</option>
                {clients.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </label>
            <label className="form-field span-2">
              <span>Текст</span>
              <textarea rows={5} value={form.body}
                onChange={(e) => setForm({ ...form, body: e.target.value })} />
            </label>
          </div>
          <div className="form-actions">
            <button className="btn btn-sm" onClick={() => setFormOpen(false)}>Отмена</button>
            <button className="btn-primary btn-sm" onClick={submit} disabled={saving}
              data-testid="note-save">
              {saving ? "Сохранение…" : "Сохранить"}
            </button>
          </div>
        </Panel>
      )}

      <Panel title="Все заметки" hint={loading ? "загрузка…" : `${notes.length} записей`}>
        {notes.length === 0 && !loading ? (
          <EmptyState text="Заметок нет — создайте первую" />
        ) : (
          <table className="list-table" data-testid="notes-table">
            <thead>
              <tr>
                <th>Заголовок</th>
                <th>Клиент</th>
                <th>Обновлена</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {notes.map((n) => (
                <tr key={n.id} onClick={() => openEdit(n)}>
                  <td className="cell-strong">{n.title}</td>
                  <td className="muted-sm">{clientName(n.client_id)}</td>
                  <td className="muted-sm">{formatDate(n.updated_at)}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <div className="cell-actions">
                      <button className="icon-btn danger" onClick={() => remove(n)}>✕</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Panel>
    </main>
  );
}
