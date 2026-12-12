import {
  Background,
  BackgroundVariant,
  BaseEdge,
  Controls,
  EdgeLabelRenderer,
  getStraightPath,
  Handle,
  Position,
  ReactFlow,
  useNodesState,
  useReactFlow,
  type Edge,
  type EdgeProps,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { memo, useCallback, useEffect, useMemo } from "react";
import { describeDist, label } from "../line";
import { pct, num } from "../format";
import { share, STATE_COLORS, STATES } from "../palette";
import type { Selection } from "../selection";
import type { Line, Station, StationSummary, Summary } from "../types";

const GAP = 252;
const CARD_W = 172;
const Y = 0;

type StationData = {
  station: Station;
  index: number;
  result?: StationSummary;
  bottleneck: boolean;
  error: boolean;
  selected: boolean;
  onSelect: (s: Selection) => void;
};
type EndData = {
  kind: "source" | "sink";
  line: Line;
  summary?: Summary;
  selected: boolean;
  error: boolean;
  onSelect: (s: Selection) => void;
};
type AddData = { onAdd: () => void };
type BufferEdgeData = {
  capacity: number | null | undefined;
  queue?: number | null;
  index: number;
  onSelect: (s: Selection) => void;
  showCapacity: boolean;
};

type StationNode = Node<StationData, "station">;
type EndNode = Node<EndData, "end">;
type AddNode = Node<AddData, "add">;
type AnyNode = StationNode | EndNode | AddNode;

const StationCard = memo(function StationCard({ data }: NodeProps<StationNode>) {
  const { station: s, result: r, bottleneck, error, selected, index } = data;
  const m = s.machines ?? 1;
  return (
    <div
      className={`node station${selected ? " is-selected" : ""}${bottleneck ? " is-bottleneck" : ""}${error ? " is-error" : ""}`}
      onClick={() => data.onSelect({ kind: "station", index })}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          data.onSelect({ kind: "station", index });
        }
      }}
      role="button"
      aria-label={`Station ${label(s)}${bottleneck ? ", bottleneck" : ""}`}
    >
      <Handle type="target" position={Position.Left} isConnectable={false} />
      {bottleneck && <div className="tag tag-bottleneck">● Bottleneck</div>}
      <div className="node-head">
        <span className="node-id">{String(index + 1).padStart(2, "0")}</span>
        <span className="node-name">{label(s)}</span>
        {m > 1 && <span className="node-machines">×{m}</span>}
      </div>
      <div className="node-sub" title="Process time in minutes: exp = exponential(mean), LN = lognormal(mean, sd), N = normal(mean, sd), T = triangular(min, mode, max), U = uniform(min, max)">
        {describeDist(s.process_time)}
      </div>
      <div className="node-flags">
        {s.failures ? <span title="Breakdowns">⚠ breakdowns</span> : null}
        {s.scrap ? <span title="Scrap">{pct(s.scrap, 0)} scrap</span> : null}
      </div>
      {r && (
        <>
          <div className="mini-bar" aria-hidden>
            {STATES.map((k) => {
              const v = share(r, k).mean ?? 0;
              return v > 0.001 ? (
                <span key={k} style={{ width: `${v * 100}%`, background: STATE_COLORS[k] }} />
              ) : null;
            })}
          </div>
          <div className="node-stats">
            <span title={r.off_shift.mean ? "Share of working time" : undefined}>
              {pct((r.utilisation.mean ?? 0) / Math.max(1e-9, 1 - (r.off_shift.mean ?? 0)), 0)} busy
            </span>
            <span>OEE {pct(r.oee.mean, 0)}</span>
          </div>
        </>
      )}
      <Handle type="source" position={Position.Right} isConnectable={false} />
    </div>
  );
});

const EndCard = memo(function EndCard({ data }: NodeProps<EndNode>) {
  const { kind, line, summary, selected, error } = data;
  const src = line.source ?? { type: "saturated" };
  const text =
    kind === "sink"
      ? summary
        ? `${num(summary.throughput_per_hour.mean)} / h`
        : "Finished goods"
      : src.type === "saturated"
        ? "Material always ready"
        : src.type === "conwip"
          ? `CONWIP ${src.wip}`
          : `every ${describeDist(src.interarrival)}`;
  return (
    <div
      className={`node end${selected ? " is-selected" : ""}${error ? " is-error" : ""}`}
      onClick={kind === "source" ? () => data.onSelect({ kind: "source" }) : undefined}
      role={kind === "source" ? "button" : undefined}
    >
      {kind === "sink" && <Handle type="target" position={Position.Left} isConnectable={false} />}
      <div className="node-kicker">{kind === "source" ? "Release" : "Ship"}</div>
      <div className="node-sub">{text}</div>
      {kind === "source" && (
        <Handle type="source" position={Position.Right} isConnectable={false} />
      )}
    </div>
  );
});

function AddCard({ data }: NodeProps<AddNode>) {
  return (
    <button className="node add" onClick={data.onAdd} aria-label="Add station">
      +
    </button>
  );
}

function BufferEdge(props: EdgeProps<Edge<BufferEdgeData, "buffer">>) {
  const { sourceX, sourceY, targetX, targetY, data } = props;
  const [path, lx, ly] = getStraightPath({ sourceX, sourceY, targetX, targetY });
  const cap = data?.capacity;
  return (
    <>
      <BaseEdge path={path} className="flow-edge" />
      {data?.showCapacity && (
        <EdgeLabelRenderer>
          <button
            className="buffer-chip nodrag nopan"
            style={{ transform: `translate(-50%, -50%) translate(${lx}px, ${ly}px)` }}
            onClick={() => data.onSelect({ kind: "station", index: data.index, focus: "buffer" })}
            title={`Buffer: up to ${cap === null || cap === undefined ? "unlimited" : cap} jobs can wait here${data.queue !== undefined && data.queue !== null ? `; q = ${num(data.queue, 1)} waiting on average` : ""}. Click to edit.`}
          >
            <span className="buffer-cap">{cap === null || cap === undefined ? "∞" : cap}</span>
            {data.queue !== undefined && data.queue !== null && (
              <span className="buffer-q">q {num(data.queue, 1)}</span>
            )}
          </button>
        </EdgeLabelRenderer>
      )}
    </>
  );
}

const nodeTypes = { station: StationCard, end: EndCard, add: AddCard };
const edgeTypes = { buffer: BufferEdge };

export interface CanvasProps {
  line: Line;
  summary?: Summary;
  selection: Selection;
  errorStations: Set<number>;
  sourceError: boolean;
  onSelect: (s: Selection) => void;
  onAdd: () => void;
  onReorder: (from: number, to: number) => void;
}

function layout(p: CanvasProps): AnyNode[] {
  const { line, summary, selection, onSelect } = p;
  const n = line.stations.length;
  const nodes: AnyNode[] = [
    {
      id: "__source",
      type: "end",
      position: { x: 0, y: Y + 20 },
      draggable: false,
      data: {
        kind: "source",
        line,
        summary,
        selected: selection?.kind === "source",
        error: p.sourceError,
        onSelect,
      },
    },
  ];
  line.stations.forEach((s, i) => {
    nodes.push({
      id: `st:${i}`,
      type: "station",
      position: { x: 170 + i * GAP, y: Y },
      data: {
        station: s,
        index: i,
        result: summary?.stations[i]?.id === s.id ? summary.stations[i] : undefined,
        bottleneck: summary?.bottleneck === s.id,
        error: p.errorStations.has(i),
        selected: selection?.kind === "station" && selection.index === i,
        onSelect,
      },
    });
  });
  nodes.push({
    id: "__add",
    type: "add",
    position: { x: 170 + n * GAP + 10, y: Y + 34 },
    draggable: false,
    selectable: false,
    style: { pointerEvents: "all" },
    data: { onAdd: p.onAdd },
  });
  nodes.push({
    id: "__sink",
    type: "end",
    position: { x: 170 + n * GAP + 110, y: Y + 20 },
    draggable: false,
    data: { kind: "sink", line, summary, selected: false, error: false, onSelect },
  });
  return nodes;
}

function edgesFor(p: CanvasProps): Edge<BufferEdgeData>[] {
  const ids = ["__source", ...p.line.stations.map((_s, i) => `st:${i}`), "__sink"];
  const showFirst = p.line.source?.type === "arrivals";
  return ids.slice(0, -1).map((a, k) => {
    const st = p.line.stations[k];
    const res = st && p.summary?.stations[k]?.id === st.id ? p.summary.stations[k] : undefined;
    return {
      id: `e${k}`,
      source: a,
      target: ids[k + 1],
      type: "buffer",
      selectable: false,
      data: {
        capacity: st?.buffer,
        queue: res?.avg_queue.mean,
        index: k,
        onSelect: p.onSelect,
        showCapacity: !!st && (k > 0 || showFirst),
      },
    };
  });
}

export function Canvas(p: CanvasProps) {
  const [nodes, setNodes, onNodesChange] = useNodesState<AnyNode>(layout(p));
  const edges = useMemo(() => edgesFor(p), [p]);
  const { fitView, getViewport, setViewport } = useReactFlow();

  useEffect(() => {
    setNodes(layout(p));
  }, [p, setNodes]);

  const count = p.line.stations.length;
  useEffect(() => {
    // fit, but never so small that cards become unreadable: a long line starts
    // at the left edge and pans
    const t = setTimeout(async () => {
      await fitView({ padding: 0.12, minZoom: 0.72, maxZoom: 1.15 });
      const vp = getViewport();
      if (vp.zoom <= 0.721) setViewport({ x: 24, y: vp.y, zoom: vp.zoom });
    }, 30);
    return () => clearTimeout(t);
  }, [count, fitView, getViewport, setViewport]);

  const onDragStop = useCallback(
    (_: unknown, node: AnyNode) => {
      if (node.type !== "station") return;
      const from = (node as StationNode).data.index;
      // new index = number of other stations whose centre is left of the dragged card's centre
      const centre = node.position.x + CARD_W / 2;
      let to = 0;
      p.line.stations.forEach((_s, i) => {
        if (i !== from && 170 + i * GAP + CARD_W / 2 < centre) to++;
      });
      if (to !== from) p.onReorder(from, to);
      else setNodes(layout(p));
    },
    [p, setNodes],
  );

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onNodesChange}
      onNodeDragStop={onDragStop}
      onPaneClick={() => p.onSelect(null)}
      nodesConnectable={false}
      deleteKeyCode={null}
      edgesFocusable={false}
      minZoom={0.2}
      maxZoom={1.6}
      proOptions={{ hideAttribution: false }}
    >
      <Background variant={BackgroundVariant.Dots} gap={16} size={1} color="#3a3a3a" />
      <Controls showInteractive={false} position="bottom-right" />
    </ReactFlow>
  );
}
