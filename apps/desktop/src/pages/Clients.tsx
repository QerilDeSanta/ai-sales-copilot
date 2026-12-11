import { useCallback, useEffect, useState } from "react";
import {
  listClients, createClient, updateClient, deleteClient,
  formatDate,
  type Client, type ClientInput,
} from "../lib/api";
import { Panel, EmptyState } from "../components/ui";
import type { CallParams } from "../App";

interface Props {
  onStartCall: (params: CallParams) => void;
  onOpenNotes: (clientId: string) => void;
}

const EMPTY: ClientInput = {
  name: "", company: "", role: "", phone: "", email: "", notes: "",
};

/** Клиенты: поиск, CRUD, быстрый звонок и переход к заметкам. */
export default function Clients({ onStartCall, onOpenNotes }: Props) {
  const [clients, setClients] = useState<Client[]>([]);
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [form, setForm] = useState<ClientInput>(EMPTY);
  const [formOpen, setFormOpen] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async (q: string) => {
    setLoading(true);
    try {
      const data = await listClients(q);
      setClients(data.clients);
      setError("");
    } catch (e) {
      setError(`Не удалось загрузить клиентов: ${String(e)}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(search);
  }, [load, search]);

  const openCreate = () => {
    setEditingId(null);
    setForm(EMPTY);
    setFormOpen(true);
  };

  const openEdit = (c: Client) => {
    setEditingId(c.id);
    setForm({
      name: c.name, company: c.company, role: c.role,
      phone: c.phone, email: c.email, notes: c.notes,
    });
    setFormOpen(true);
  };

  const submit = async () => {
    if (!form.name.trim()) {
      setError("Укажите имя клиента");
      return;
    }
    setSaving(true);
    try {
      if (editingId) {
        const updated = await updateClient(editingId, form);
        setClients((prev) => prev.map((c) => (c.id === updated.id ? updated : c)));
      } else {
        const created = await createClient(form);
        setClients((prev) => [created, ...prev]);
      }
      setFormOpen(false);
      setEditingId(null);
      setForm(EMPTY);
      setError("");
    } catch (e) {
      setError(`Не удалось сохранить: ${String(e)}`);
    } finally {
      setSaving(false);
    }
  };

  const remove = async (c: Client) => {
    if (!window.confirm(`Удалить клиента «${c.name}»?`)) return;
    try {
      await deleteClient(c.id);
      setClients((prev) => prev.filter((x) => x.id !== c.id));
    } catch (e) {
      setError(`Не удалось удалить: ${String(e)}`);
    }
  };

  const call = (c: Client) =>
    onStartCall({ client_id: c.id, client_name: c.name });

  const set = (key: keyof ClientInput) => (
    e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>,
  ) => setForm((prev) => ({ ...prev, [key]: e.target.value }));

  return (
    <main className="main-page page-scroll">
      <header className="header">
        <div className="greeting">
          <h1>Клиенты</h1>
          <p>База клиентов для подготовки и звонков</p>
        </div>
        <button className="btn-primary btn-sm" onClick={openCreate} data-testid="client-add">
          + Добавить клиента
        </button>
      </header>

      <div className="page-toolbar">
        <input
          className="grow"
          placeholder="Поиск по имени или компании…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          data-testid="client-search"
        />
        <span className="muted-sm">всего: {clients.length}</span>
      </div>

      {error && <div className="panel" style={{ borderColor: "#f87171" }}>{error}</div>}

      {formOpen && (
        <Panel
          title={editingId ? "Редактирование клиента" : "Новый клиент"}
          hint="обязательно только имя"
        >
          <div className="form-grid">
            <label className="form-field">
              <span>Имя *</span>
              <input value={form.name} onChange={set("name")} data-testid="client-name" />
            </label>
            <label className="form-field">
              <span>Компания</span>
              <input value={form.company} onChange={set("company")} />
            </label>
            <label className="form-field">
              <span>Должность</span>
              <input value={form.role} onChange={set("role")} />
            </label>
            <label className="form-field">
              <span>Телефон</span>
              <input value={form.phone} onChange={set("phone")} />
            </label>
            <label className="form-field span-2">
              <span>Email</span>
              <input value={form.email} onChange={set("email")} />
            </label>
            <label className="form-field span-2">
              <span>Заметки о клиенте</span>
              <textarea rows={3} value={form.notes} onChange={set("notes")} />
            </label>
          </div>
          <div className="form-actions">
            <button className="btn btn-sm" onClick={() => setFormOpen(false)}>Отмена</button>
            <button className="btn-primary btn-sm" onClick={submit} disabled={saving} data-testid="client-save">
              {saving ? "Сохранение…" : "Сохранить"}
            </button>
          </div>
        </Panel>
      )}

      <Panel title="Список клиентов" hint={loading ? "загрузка…" : `${clients.length} записей`}>
        {clients.length === 0 && !loading ? (
          <EmptyState text="Клиентов пока нет — добавьте первого" />
        ) : (
          <table className="list-table" data-testid="clients-table">
            <thead>
              <tr>
                <th>Имя</th>
                <th>Компания</th>
                <th>Должность</th>
                <th>Контакты</th>
                <th>Обновлён</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {clients.map((c) => (
                <tr key={c.id} onClick={() => openEdit(c)}>
                  <td className="cell-strong">{c.name}</td>
                  <td>{c.company || "—"}</td>
                  <td>{c.role || "—"}</td>
                  <td className="muted-sm">
                    {[c.phone, c.email].filter(Boolean).join(" · ") || "—"}
                  </td>
                  <td className="muted-sm">{formatDate(c.updated_at)}</td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <div className="cell-actions">
                      <button className="icon-btn" onClick={() => call(c)} title="Начать звонок">
                        Позвонить
                      </button>
                      <button className="icon-btn" onClick={() => onOpenNotes(c.id)} title="Заметки">
                        Заметки
                      </button>
                      <button className="icon-btn danger" onClick={() => remove(c)} title="Удалить">
                        ✕
                      </button>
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
