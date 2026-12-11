/**
 * ScriptGraph -- growing script map ("alive notebook" model).
 *
 * - Passed stages NEVER move: every node keeps the position it got when
 *   it first appeared; the tree simply grows to the right.
 * - On transition: edges DRAW themselves from the current block to its
 *   branch options (SVG stroke animation), then empty dark-gray cards
 *   pop in and the stage title is TYPED character by character.
 * - Camera: deterministic setCenter gliding toward the new frontier.
 *
 * No Dagre needed: positions are simple tree arithmetic, assigned once.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import ReactFlow, {
  Background,
  BackgroundVariant,
  useReactFlow,
  ReactFlowProvider,
  getSmoothStepPath,
  MarkerType,
  type Edge,
  type Node,
  type EdgeProps,
  type NodeProps,
} from "reactflow";
import "reactflow/dist/style.css";
import {
  useCopilotStore,
  selectGraph,
  selectActiveNodeId,
  type GraphNodeSpec,
} from "../store/copilotStore";

const CUR_W = 240;
const CUR_H = 68;
const OPT_W = 200;
const OPT_H = 52;
const COL_X = 320; // horizontal distance parent -> children
const ROW_H = 96; // vertical distance between sibling branches

const TYPE_GLYPH: Record<string, string> = {
  opening: "▸",
  discovery: "?",
  pitch: "◆",
  objection: "!",
  close: "■",
};

/* ---------- custom edge: draws itself when it first mounts ---------- */

function DrawEdge({
  id, sourceX, sourceY, targetX, targetY,
  sourcePosition, targetPosition, style, markerEnd, label,
}: EdgeProps) {
  const [path, labelX, labelY] = getSmoothStepPath({
    sourceX, sourceY, sourcePosition, targetX, targetY, targetPosition,
  });
  return (
    <>
      <path
        id={id}
        className="react-flow__edge-path edge-draw"
        d={path}
        style={style}
        markerEnd={markerEnd}
        pathLength={1}
      />
      {label ? (
        <text x={labelX} y={labelY - 6} className="rf-edge-label" textAnchor="middle">
          {label}
        </text>
      ) : null}
    </>
  );
}

/* ---------- custom node: types its title on mount ---------- */

function TypedNode({ data }: NodeProps) {
  const full: string = data.title;
  const glyph: string = data.glyph ?? "";
  const rag: boolean = Boolean(data.rag);
  const reveal: boolean = data.reveal;
  const [shown, setShown] = useState(reveal ? 0 : full.length);
  const [typing, setTyping] = useState(reveal);

  useEffect(() => {
    if (!reveal) return;
    let i = 0;
    const timer = setInterval(() => {
      i += 1;
      setShown(i);
      if (i >= full.length) {
        clearInterval(timer);
        setTyping(false);
      }
    }, 42);
    return () => clearInterval(timer);
    // mount-only: typing must not restart on style/role updates
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="typed-label">
      {glyph ? <span className="node-glyph" aria-hidden="true">{glyph}</span> : null}
      <span className={`node-title ${typing ? "node-title--typing" : ""}`}>
        {full.slice(0, shown)}
      </span>
      {rag ? <span className="node-rag" title="Есть материалы в базе знаний">БЗ</span> : null}
    </div>
  );
}

/* stable registries (React Flow requirement: define outside the component) */
const nodeTypes = { typed: TypedNode };
const edgeTypes = { drawn: DrawEdge };

/* ---------- zoom controls: own buttons so every tooltip is Russian ---------- */

function GraphControls() {
  const { zoomIn, zoomOut, fitView } = useReactFlow();
  return (
    <div className="graph-controls">
      <button type="button" title="Приблизить" aria-label="Приблизить"
        onClick={() => zoomIn({ duration: 200 })}>+</button>
      <button type="button" title="Отдалить" aria-label="Отдалить"
        onClick={() => zoomOut({ duration: 200 })}>−</button>
      <button type="button" title="Показать всю карту" aria-label="Показать всю карту"
        onClick={() => fitView({ duration: 300, padding: 0.15 })}>⤢</button>
    </div>
  );
}

/* ---------- main graph ---------- */

function ScriptGraphInner() {
  const graph = useCopilotStore(selectGraph);
  const activeNodeId = useCopilotStore(selectActiveNodeId);
  const visitedPath = useCopilotStore((s) => s.visitedPath);
  const { setCenter } = useReactFlow();

  /** persistent layout registry: assigned once, never moved */
  const posRef = useRef<Map<string, { x: number; y: number }>>(new Map());
  const metaRef = useRef<Map<string, { reveal: boolean }>>(new Map());
  const prevActiveRef = useRef<string | null>(null);
  const prevOptionsRef = useRef<string[]>([]);

  const [fadingIds, setFadingIds] = useState<Set<string>>(new Set());

  const nodeById = useMemo(() => {
    const m = new Map<string, GraphNodeSpec>();
    graph?.nodes.forEach((n) => m.set(n.id, n));
    return m;
  }, [graph]);

  const edgeCond = useMemo(() => {
    const m = new Map<string, string | null>(); // from->to -> condition
    graph?.edges.forEach((e) => m.set(`${e.from}->${e.to}`, e.condition));
    return m;
  }, [graph]);

  const optionIds = useMemo(() => {
    if (!graph || !activeNodeId) return [];
    return graph.edges.filter((e) => e.from === activeNodeId).map((e) => e.to);
  }, [graph, activeNodeId]);

  /* -- position assignment: place new nodes relative to their parent -- */
  useEffect(() => {
    if (!graph || !activeNodeId) return;
    const prevActive = prevActiveRef.current;
    const isInit = prevActive === null;

    if (!posRef.current.has(activeNodeId)) {
      if (isInit) {
        posRef.current.set(activeNodeId, { x: 0, y: 0 });
        metaRef.current.set(activeNodeId, { reveal: true });
      } else {
        // was an option card already placed when it first appeared
        const slot = optionIds.indexOf(activeNodeId);
        if (slot >= 0) {
          // option positions are assigned below; give it a default here
          posRef.current.set(activeNodeId, { x: COL_X, y: 0 });
        } else {
          posRef.current.set(activeNodeId, { x: COL_X, y: 0 });
        }
        metaRef.current.set(activeNodeId, { reveal: false }); // already typed as option
      }
    }

    // place option cards of the CURRENT node (once each)
    const parent = posRef.current.get(activeNodeId) ?? { x: 0, y: 0 };
    optionIds.forEach((id, i) => {
      if (!posRef.current.has(id)) {
        posRef.current.set(id, {
          x: parent.x + COL_X,
          y: parent.y + (i - (optionIds.length - 1) / 2) * ROW_H,
        });
        metaRef.current.set(id, { reveal: true });
      } else if (!metaRef.current.has(id)) {
        metaRef.current.set(id, { reveal: false });
      }
    });

    prevActiveRef.current = activeNodeId;

    // unchosen options of the PREVIOUS stage fade out and leave the map
    const gone = prevOptionsRef.current.filter(
      (id) => !optionIds.includes(id) && id !== activeNodeId,
    );
    prevOptionsRef.current = [...optionIds];
    if (gone.length) {
      setFadingIds((prevSet) => new Set([...prevSet, ...gone]));
      const timer = setTimeout(() => {
        setFadingIds((prevSet) => {
          const next = new Set(prevSet);
          gone.forEach((g) => next.delete(g));
          return next;
        });
      }, 900);
      return () => clearTimeout(timer);
    }
  }, [graph, activeNodeId, optionIds]);

  /* -- visible set: walked path + current + options + fading ghosts -- */
  const visibleIds = useMemo(() => {
    const set = new Set<string>(visitedPath);
    if (activeNodeId) set.add(activeNodeId);
    optionIds.forEach((id) => set.add(id));
    return [...set];
  }, [visitedPath, activeNodeId, optionIds]);

  const nodes: Node[] = useMemo(() => {
    return visibleIds
      .filter((id) => nodeById.has(id) && posRef.current.has(id))
      .map((id) => {
        const n = nodeById.get(id)!;
        const pos = posRef.current.get(id)!;
        const role =
          id === activeNodeId ? "current" : visitedPath.includes(id) ? "trail" : "option";
        const isRag = n.knowledgeCategories.length > 0;
        const fading = fadingIds.has(id);

        const style: Record<string, string | number> =
          role === "current"
            ? {
              width: CUR_W, minHeight: CUR_H, borderRadius: 12, padding: "10px 12px",
              fontSize: 13.5, fontWeight: 650,
              background: "linear-gradient(160deg,#9284f8,#7a6af0)",
              border: "1px solid #a99cff", color: "#ffffff",
              boxShadow: "0 8px 22px rgba(122,106,240,0.35)",
            }
            : role === "option"
              ? {
                width: OPT_W, minHeight: OPT_H, borderRadius: 10, padding: "8px 10px",
                fontSize: 12,
                background: "#252a42", border: "1px solid #3f4568", color: "#e8eaf2",
              }
              : {
                width: 176, minHeight: 46, borderRadius: 9, padding: "6px 9px",
                fontSize: 11,
                background: "#1a1d2e", border: "1px solid #2a2e45", color: "#9ca0b8",
              };

        return {
          id,
          type: "typed" as const,
          position: pos,
          draggable: false,
          data: {
            glyph: TYPE_GLYPH[n.type] ?? "",
            title: n.title,
            rag: isRag,
            reveal: metaRef.current.get(id)?.reveal ?? false,
          },
          className: [
            "rfnode",
            `rfnode--${role}`,
            fading ? "rfnode--fading" : "",
          ].join(" "),
          style: {
            ...style,
            display: "flex", alignItems: "center", justifyContent: "center",
            textAlign: "left",
            opacity: fading ? 0 : 1,
            transition:
              "background 1.1s ease, color 1.1s ease, border-color 1.1s ease, width 1.1s ease, min-height 1.1s ease, opacity .8s ease",
          },
        };
      });
  }, [visibleIds, activeNodeId, visitedPath, nodeById, fadingIds]);

  const edges: Edge[] = useMemo(() => {
    const out: Edge[] = [];
    // walked path: consecutive visited pairs
    for (let i = 0; i < visitedPath.length - 1; i++) {
      out.push({
        id: `walk-${visitedPath[i]}-${visitedPath[i + 1]}`,
        source: visitedPath[i],
        target: visitedPath[i + 1],
        type: "drawn",
        style: { stroke: "#3a3f5c", strokeWidth: 1.5 },
        markerEnd: { type: MarkerType.ArrowClosed, color: "#3a3f5c" },
      });
    }
    // current -> options: drawn in bright white on top of the map
    if (activeNodeId) {
      for (const id of optionIds) {
        const cond = edgeCond.get(`${activeNodeId}->${id}`);
        out.push({
          id: `opt-${activeNodeId}-${id}`,
          source: activeNodeId,
          target: id,
          type: "drawn",
          label: cond ?? undefined,
          style: { stroke: "#8b7cf6", strokeWidth: 1.6 },
          markerEnd: { type: MarkerType.ArrowClosed, color: "#8b7cf6" },
        });
      }
    }
    return out;
  }, [visitedPath, activeNodeId, optionIds, edgeCond]);

  /* -- camera: glide toward the frontier (current block + its options) -- */
  useEffect(() => {
    if (!activeNodeId) return;
    const cur = posRef.current.get(activeNodeId);
    if (!cur) return;
    const frontierX = cur.x + COL_X * 0.55;
    setCenter(frontierX, cur.y, { zoom: 1.0, duration: 1400 });
  }, [activeNodeId, graph, setCenter]);

  if (!graph) return null;

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      nodesDraggable={false}
      nodesConnectable={false}
      elementsSelectable
      panOnScroll
      zoomOnScroll={false}
      minZoom={0.4}
      maxZoom={1.6}
      onNodeClick={(_, node) => {
        if (node.id !== activeNodeId) useCopilotStore.getState().setActiveNode(node.id);
      }}
    >
      <Background color="#262b45" gap={20} variant={BackgroundVariant.Dots} />
      <GraphControls />
    </ReactFlow>
  );
}

export default function ScriptGraph() {
  return (
    <ReactFlowProvider>
      <ScriptGraphInner />
    </ReactFlowProvider>
  );
}

