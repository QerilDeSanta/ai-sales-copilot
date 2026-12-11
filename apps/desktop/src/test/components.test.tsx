/**
 * Component tests: HintView renders exact phrase + <=3 bullets and
 * draft/final/stale visuals; TranscriptView caps and speakers.
 */
import { describe, expect, it } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { HintView } from "../components/HintView";
import { TranscriptView } from "../components/TranscriptView";
import { parseHint } from "../lib/hintText";
import type { HintPayload, TranscriptSegment } from "@copilot/contracts";

function hint(body: string, status: "draft" | "final" | "stale" = "final"): HintPayload {
  return {
    hint_id: "h1", revision: 1, status,
    title: "[DISCOVERY] Выявление потребностей",
    body, script_node_id: "discovery_1", confidence: 0.87,
  };
}

describe("parseHint", () => {
  it("extracts exact phrase, up to 3 bullets, knowledge count", () => {
    const p = parseHint(hint(
      "Script: SaaS (node: Discovery)\n" +
      "Context: agent: привет | customer: здравствуйте\n" +
      "Next step: Задайте открытый вопрос о текущем процессе продаж.\n" +
      "Knowledge (RAG):\n- [pricing.md|0.87] Тариф Team 12000 руб/мес.\n" +
      "- [faq.txt|0.85] amoCRM интеграция из коробки.\n- [playbook.md|0.83] Три блока discovery.\n- [лишний|0.1] четвёртый отбрасывается",
    ));
    expect(p.exact).toContain("Задайте открытый вопрос");
    expect(p.bullets.length).toBe(3);
    expect(p.knowledgeCount).toBe(4);
    expect(p.bullets[0]).not.toContain("pricing.md|");
  });
});

describe("HintView", () => {
  it("renders exact phrase and bullets", () => {
    render(
      <HintView
        status="final"
        payload={hint("Next step: Спросите про срок закрытия сделки.", "final")}
        latencyTotalMs={12.4}
        staleCount={0}
      />,
    );
    expect(screen.getByTestId("hint-exact")).toHaveTextContent("Спросите про срок закрытия сделки");
  });

  it("stale state is marked", () => {
    render(
      <HintView status="stale" payload={hint("Next step: x", "stale")} latencyTotalMs={null} staleCount={2} />,
    );
    expect(screen.getByTestId("hint").dataset.status).toBe("stale");
    expect(screen.getByText("↻ 2")).toBeInTheDocument();
  });

  it("idle shows placeholder", () => {
    render(<HintView status="idle" payload={null} latencyTotalMs={null} staleCount={0} />);
    expect(screen.getByTestId("hint")).toHaveTextContent("Подсказки появятся после начала звонка");
  });
});

describe("TranscriptView", () => {
  function seg(i: number, speaker: TranscriptSegment["speaker"] = "agent"): TranscriptSegment {
    return { segment_seq: i, speaker, text: `msg-${i}`, start_ms: 0, end_ms: 1, confidence: 1 };
  }

  it("renders agent/customer labels", () => {
    render(
      <TranscriptView
        segments={[seg(1, "agent"), seg(2, "customer")]}
        historyLength={2}
        showHistory={false}
        onToggleHistory={() => {}}
      />,
    );
    expect(screen.getByText("msg-1")).toBeInTheDocument();
    expect(screen.getByText("Клиент")).toBeInTheDocument();
  });

  it("history toggle button reflects the count", () => {
    render(
      <TranscriptView
        segments={[seg(1)]} historyLength={55} showHistory={false}
        onToggleHistory={() => {}}
      />,
    );
    const btn = screen.getByText(/история: 55/);
    fireEvent.click(btn); // must not crash
    expect(btn).toBeInTheDocument();
  });
});
