/**
 * Page tests for the CRM / history / progress screens.
 * `fetch` is mocked per-endpoint so the pages are tested without the API.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import Clients from "../pages/Clients";
import Notes from "../pages/Notes";
import Prep from "../pages/Prep";
import Training from "../pages/Training";
import Analytics from "../pages/Analytics";
import Progress from "../pages/Progress";
import Home from "../pages/Home";

const CLIENT = {
  id: "c1", name: "Сергей Петров", company: "ООО Вектор", role: "Директор",
  phone: "+7 900", email: "s@vector.ru", notes: "любит цифры",
  created_at: "2026-12-01T10:00:00Z", updated_at: "2026-12-01T10:00:00Z",
};

const CALL = {
  id: "call-1", script_id: "default", script_name: "SaaS Discovery Call",
  client_id: "c1", client_name: "Сергей Петров", is_training: false,
  started_at: "2026-12-01T10:00:00Z", ended_at: "2026-12-01T10:10:00Z",
  duration_ms: 600000, hint_count: 7, transcript_len: 12,
  score: {
    overall: 82,
    skills: { questions: 90, objections: 40 },
    metrics: { talk_ratio: 0.44, questions: 6, discovery_nodes: 3, reached_close: true },
    summary: "Сильный разговор.",
  },
  summary: "Сильный разговор.",
};

const CALL_DETAIL = {
  ...CALL,
  transcript: [
    { speaker: "agent", text: "Здравствуйте!" },
    { speaker: "customer", text: "Добрый день, слушаю." },
  ],
};

const STATS = {
  total_calls: 3,
  avg_score: 71.5,
  best_score: 91,
  total_duration_ms: 1800000,
  by_script: [{ script: "SaaS Discovery Call", count: 3, avg_score: 71.5 }],
  recent_scores: [
    { id: "call-1", started_at: "2026-12-01T10:00:00Z", script_name: "SaaS", overall: 82 },
    { id: "call-2", started_at: "2026-11-30T10:00:00Z", script_name: "SaaS", overall: 61 },
  ],
  skill_breakdown: { objections: 45, discovery: 62, questions: 70 },
};

const SCRIPTS = {
  scripts: [
    { script_id: "default", name: "SaaS Discovery Call", version: "2.0.0", is_training: false, node_count: 20 },
    { script_id: "training_price", name: "Тренировка: дорого", version: "1.0.0", is_training: true, node_count: 5 },
  ],
};

const PREP = {
  client: CLIENT,
  query: "дорого",
  rag_available: true,
  knowledge: [{ text: "Сравните цену с потерей лида.", source: "objections.md", score: 0.87 }],
  talking_points: ["Начните с открытого вопроса.", "Уточните размер команды."],
  recommended_script: "default",
};

type Handler = (url: string, init?: RequestInit) => unknown;

function mockFetch(handler: Handler) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const body = handler(url, init);
    if (body === undefined) throw new Error(`unhandled ${url}`);
    return {
      ok: true,
      status: 200,
      statusText: "OK",
      json: async () => body,
      text: async () => JSON.stringify(body),
    } as Response;
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

beforeEach(() => {
  vi.spyOn(window, "confirm").mockReturnValue(true);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("Clients page", () => {
  it("lists clients from the API and creates a new one", async () => {
    const fetchMock = mockFetch((url, init) => {
      if (url.includes("/clients?") || url.endsWith("/clients")) {
        if (init?.method === "POST") {
          return { ...CLIENT, id: "c2", name: "Новый клиент" };
        }
        return { clients: [CLIENT] };
      }
      return undefined;
    });

    render(<Clients onStartCall={() => undefined} onOpenNotes={() => undefined} />);
    expect(await screen.findByText("Сергей Петров")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("client-add"));
    fireEvent.change(screen.getByTestId("client-name"), { target: { value: "Новый клиент" } });
    fireEvent.click(screen.getByTestId("client-save"));

    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining("/clients"),
        expect.objectContaining({ method: "POST" }),
      ),
    );
    expect(await screen.findByText("Новый клиент")).toBeInTheDocument();
  });

  it("starts a call with the selected client", async () => {
    mockFetch((url) => (url.includes("/clients") ? { clients: [CLIENT] } : undefined));
    const onStartCall = vi.fn();
    render(<Clients onStartCall={onStartCall} onOpenNotes={() => undefined} />);

    const row = await screen.findByText("Сергей Петров");
    fireEvent.click(row);
    fireEvent.click(screen.getByText("Позвонить"));

    expect(onStartCall).toHaveBeenCalledWith({ client_id: "c1", client_name: "Сергей Петров" });
  });
});

describe("Notes page", () => {
  it("renders notes and filters by client", async () => {
    const fetchMock = mockFetch((url) => {
      if (url.includes("/notes")) {
        return {
          notes: [{
            id: "n1", client_id: "c1", title: "Про цену",
            body: "боится переплатить", created_at: "", updated_at: "",
          }],
        };
      }
      if (url.includes("/clients")) return { clients: [CLIENT] };
      return undefined;
    });

    render(<Notes initialClientId="c1" />);
    expect(await screen.findByText("Про цену")).toBeInTheDocument();

    fireEvent.change(screen.getByTestId("note-filter"), { target: { value: "" } });
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/notes"), undefined),
    );
  });
});

describe("Prep page", () => {
  it("builds a brief with RAG knowledge and talking points", async () => {
    mockFetch((url) => {
      if (url.includes("/clients")) return { clients: [CLIENT] };
      if (url.includes("/prep-brief")) return PREP;
      return undefined;
    });

    render(<Prep onStartCall={() => undefined} initialClientId="c1" />);
    await screen.findByText("Сергей Петров");
    fireEvent.click(screen.getByTestId("prep-build"));

    expect(await screen.findByText("Начните с открытого вопроса.")).toBeInTheDocument();
    expect(await screen.findByText("Сравните цену с потерей лида.")).toBeInTheDocument();
    expect(screen.getByText("база знаний подключена")).toBeInTheDocument();
  });
});

describe("Training page", () => {
  it("starts a training call with its script id", async () => {
    mockFetch((url) => (url.includes("/scripts") ? SCRIPTS : undefined));
    const onStartCall = vi.fn();
    render(<Training onStartCall={onStartCall} />);

    fireEvent.click(await screen.findByTestId("training-start-training_price"));
    expect(onStartCall).toHaveBeenCalledWith({ script_id: "training_price" });
  });
});

describe("Analytics page", () => {
  it("opens call details with score, skills and transcript", async () => {
    mockFetch((url) => {
      if (url.includes("/calls-stats")) return STATS;
      if (url.match(/\/calls\/[^?]+$/)) return CALL_DETAIL;
      if (url.includes("/calls")) return { calls: [CALL] };
      return undefined;
    });

    render(<Analytics />);
    const row = await screen.findByText("Сергей Петров");
    fireEvent.click(row);

    expect(await screen.findByText("Добрый день, слушаю.")).toBeInTheDocument();
    expect(screen.getByText("Открытые вопросы")).toBeInTheDocument();
    expect(screen.getByText("Работа с возражениями")).toBeInTheDocument();
    expect(screen.getAllByText("82%").length).toBeGreaterThan(0);
  });
});

describe("Progress page", () => {
  it("shows aggregated KPIs from call stats", async () => {
    mockFetch((url) => (url.includes("/calls-stats") ? STATS : undefined));
    render(<Progress />);

    expect((await screen.findAllByText("Средняя оценка")).length).toBeGreaterThan(0);
    expect(screen.getByText("30:00")).toBeInTheDocument(); // total duration
    expect(screen.getByText("Выявление потребностей")).toBeInTheDocument();
    // avg score is rendered as "72" + "%" text nodes -> match by textContent
    expect(
      screen.getByText((_, el) => el?.classList.contains("stat-value") === true
        && el.textContent === "72%"),
    ).toBeInTheDocument();
  });
});

describe("Home page", () => {
  it("shows real recent conversations and progress", async () => {
    mockFetch((url) => {
      if (url.includes("/calls-stats")) return STATS;
      if (url.includes("/calls")) return { calls: [CALL] };
      return undefined;
    });

    render(<Home onNavigate={() => undefined} onStartCall={() => undefined} />);
    expect(await screen.findByText("Сергей Петров")).toBeInTheDocument();
    expect(screen.getByText("82%")).toBeInTheDocument();
    expect(screen.getByText(/Уровень: Уверенный/)).toBeInTheDocument();
  });
});
