import { create } from "zustand";
import { shallow } from "zustand/shallow";
import type {
  TranscriptSegment, HintPayload, HintStatus, QueueStatus, LatencyReport,
  CompiledScript, CopilotEvent,
} from "@copilot/contracts";

/** Maximum live transcript window rendered by UI (requirement: 30-50). */
export const RECENT_LIMIT = 40;

export interface GraphNodeSpec {
  id: string;
  title: string;
  type: string;
  body: string;
  knowledgeCategories: string[];
}
export interface GraphEdgeSpec {
  id: string;
  from: string;
  to: string;
  condition: string | null;
}
export interface GraphSpec {
  nodes: GraphNodeSpec[];
  edges: GraphEdgeSpec[];
  scriptName: string;
  version: string;
}

export interface HintState {
  status: HintStatus | "idle";
  payload: HintPayload | null;
  latency: LatencyReport | null;
  staleCount: number;
}

export interface SettingsState {
  hintProvider: "mock" | "giga" | "groq";
  proxyUrl: string;
  audioInputDeviceId: string;
  audioLoopbackDeviceId: string;
}

interface CopilotState {
  // -- transcript: two slices so history growth never re-renders live views --
  recentSegments: TranscriptSegment[];
  fullHistory: TranscriptSegment[];
  // -- hint lifecycle --
  hint: HintState;
  // -- graph (Dagre input); changed ONLY on snapshot, never on transcript --
  graph: GraphSpec | null;
  graphKey: string; // stable identity of the loaded graph JSON
  activeNodeId: string | null;
  visitedPath: string[]; // chronological script path for the progressive map
  // -- transport status --
  queue: QueueStatus | null;
  miniMode: boolean;
  connected: boolean;
  // -- settings mirror (persisted on the backend) --
  settings: SettingsState;
}

interface CopilotActions {
  applyEvent: (evt: CopilotEvent) => void;
  setConnected: (v: boolean) => void;
  setActiveNode: (id: string | null) => void;
  toggleMini: () => void;
  updateSettings: (patch: Partial<SettingsState>) => void;
}

export type CopilotStore = CopilotState & CopilotActions;

function graphFromScript(script: CompiledScript): GraphSpec {
  const nodes = Object.values(script.nodes).map((n) => ({
    id: n.id,
    title: n.title,
    type: n.type as string,
    body: n.body,
    knowledgeCategories: n.knowledge_categories ?? [],
  }));
  const edges = Object.values(script.edges).map((e) => ({
    id: e.id,
    from: e.from_node,
    to: e.to_node,
    condition: e.condition,
  }));
  return { nodes, edges, scriptName: script.name, version: script.version };
}

function mergeSegments(
  recentSegments: TranscriptSegment[],
  fullHistory: TranscriptSegment[],
  fresh: TranscriptSegment[],
): { recentSegments: TranscriptSegment[]; fullHistory: TranscriptSegment[] } {
  const known = new Set(fullHistory.map((s) => s.segment_seq));
  const add = fresh.filter((s) => !known.has(s.segment_seq));
  if (add.length === 0) return { recentSegments, fullHistory };
  const nextFull = fullHistory.concat(add);
  // full history is ever-growing; only the live window is trimmed
  const nextRecent = recentSegments.concat(add).slice(-RECENT_LIMIT);
  return { recentSegments: nextRecent, fullHistory: nextFull };
}

const initialState: CopilotState = {
  recentSegments: [],
  fullHistory: [],
  hint: { status: "idle", payload: null, latency: null, staleCount: 0 },
  graph: null,
  graphKey: "",
  activeNodeId: null,
  visitedPath: [],
  queue: null,
  miniMode: false,
  connected: false,
  settings: {
    hintProvider: "mock",
    proxyUrl: "",
    audioInputDeviceId: "",
    audioLoopbackDeviceId: "",
  },
};

export const useCopilotStore = create<CopilotStore>((set) => ({
  ...initialState,

  setConnected: (v) => set({ connected: v }),

  setActiveNode: (id) => {
    if (!id) return;
    set((s) => ({
      activeNodeId: id,
      visitedPath:
        s.visitedPath[s.visitedPath.length - 1] === id
          ? s.visitedPath
          : [...s.visitedPath, id],
    }));
  },

  toggleMini: () => set((s) => ({ miniMode: !s.miniMode })),

  updateSettings: (patch) =>
    set((s) => ({ settings: { ...s.settings, ...patch } })),

  applyEvent: (evt) => {
    switch (evt.type) {
      case "session.snapshot": {
        const script = evt.payload.script;
        const graph = graphFromScript(script);
        const graphKey = JSON.stringify(graph);
        const full = evt.payload.transcript;
        set((s) => ({
          recentSegments: full.slice(-RECENT_LIMIT),
          fullHistory: [...full],
          hint: {
            ...s.hint,
            payload: evt.payload.latest_hint,
            status: evt.payload.latest_hint ? ("final" as const) : s.hint.status,
          },
          queue: evt.payload.queue,
          graph,
          graphKey,
          activeNodeId: script.entry_node,
          visitedPath: [script.entry_node],
        }));
        break;
      }
      case "transcript.append": {
        set((s) =>
          mergeSegments(s.recentSegments, s.fullHistory, evt.payload.segments),
        );
        break;
      }
      case "hint.draft": {
        set((s) => ({ hint: { ...s.hint, status: "draft", payload: evt.payload } }));
        break;
      }
      case "hint.final": {
        set((s) => ({
          hint: { status: "final", payload: evt.payload, latency: evt.latency, staleCount: s.hint.staleCount },
        }));
        // follow the script: current node becomes the hint's node, append to path
        const nodeId = evt.payload.script_node_id;
        if (nodeId) {
          set((s) => ({
            activeNodeId: nodeId,
            visitedPath:
              s.visitedPath[s.visitedPath.length - 1] === nodeId
                ? s.visitedPath
                : [...s.visitedPath, nodeId],
          }));
        }
        break;
      }
      case "hint.stale": {
        set((s) => ({
          hint: {
            ...s.hint,
            status: "stale",
            staleCount: s.hint.staleCount + 1,
          },
        }));
        break;
      }
      case "queue.status": {
        set({ queue: evt.payload });
        break;
      }
    }
  },
}));

// -- selectors (stable, sliced; memo components rely on identity) --

export const selectRecentSegments = (s: CopilotStore) => s.recentSegments;
export const selectFullHistoryLen = (s: CopilotStore) => s.fullHistory.length;
export const selectHint = (s: CopilotStore) => s.hint;
export const selectQueue = (s: CopilotStore) => s.queue;
export const selectGraph = (s: CopilotStore) => s.graph;
export const selectGraphKey = (s: CopilotStore) => s.graphKey;
export const selectActiveNodeId = (s: CopilotStore) => s.activeNodeId;
export const selectMiniMode = (s: CopilotStore) => s.miniMode;
export const selectConnected = (s: CopilotStore) => s.connected;
export const selectSettings = (s: CopilotStore) => s.settings;

export const shallowSelector = shallow;
