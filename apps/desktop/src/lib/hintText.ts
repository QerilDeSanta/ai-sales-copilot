import type { HintPayload } from "@copilot/contracts";

export interface ParsedHint {
  exact: string;
  bullets: string[];
  context: string;
  knowledgeCount: number;
}

/**
 * Split a HintPayload body into the always-on-top overlay primitives:
 *   exact phrase (one imperative sentence) + 2-3 bullets.
 * Boosted by MockHint/GigaChat body formats (Russian labels, English kept
 * for backwards compatibility with older stored hints):
 *   "Сценарий: ...\nКонтекст: ...\nСледующий шаг: ...\nЗнания (RAG):\n- [src|score] text"
 */
export function parseHint(payload: HintPayload): ParsedHint {
  const lines = payload.body.split("\n").map((l) => l.trim()).filter(Boolean);
  let exact = "";
  const bullets: string[] = [];
  let context = "";
  let knowledgeCount = 0;

  for (const line of lines) {
    if (line.startsWith("Знания (RAG)") || line.startsWith("Knowledge (RAG)")) continue;
    if (line.startsWith("Сценарий:") || line.startsWith("Script:")) continue; // meta line
    if (line.startsWith("- ")) {
      knowledgeCount += 1;
      if (bullets.length < 3) {
        // strip "[source|score] " decoration
        bullets.push(line.slice(2).replace(/^\[[^\]]+\]\s*/, ""));
      }
      continue;
    }
    const stepPrefix = ["Следующий шаг:", "Next step:"].find((p) => line.startsWith(p));
    if (stepPrefix && !exact) {
      exact = line.slice(stepPrefix.length).trim();
      continue;
    }
    const contextPrefix = ["Контекст:", "Context:"].find((p) => line.startsWith(p));
    if (contextPrefix) {
      context = line.slice(contextPrefix.length).trim();
      continue;
    }
    if (!exact) exact = line;
  }

  if (!exact && payload.body) exact = payload.body.slice(0, 140);
  // keep the exact phrase truly atomic: first sentence only
  const m = exact.match(/^(.{10,220}?[.!?](?=\s|$))/);
  if (m) exact = m[1];

  return { exact, bullets, context, knowledgeCount };
}
