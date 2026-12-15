import {
  Handle,
  Position,
  ReactFlow,
  Background,
  Controls,
  MarkerType,
  Panel,
  ConnectionMode,
} from "@xyflow/react";
import { Boxes, FileText, GitBranch, Network } from "lucide-react";
import { useMemo, useState } from "react";

type Entity = {
  id: string;
  label: string;
  kind: string;
  community: number;
  path: string[];
  sources: string[];
};
type Link = {
  start: string;
  end: string;
  relation: string;
  evidence: string;
  source: string;
  version: number;
  chunk: string;
};
export type Graph = {
  nodes: Entity[];
  edges: Link[];
  revision: number;
  summaries: string[];
  truncated: boolean;
};
const palette = [
  "#5146e5",
  "#008779",
  "#bb6817",
  "#b8437a",
  "#2669bc",
  "#7048a8",
];
function color(n: Entity) {
  return palette[n.community % palette.length];
}
function Vertex({ data }: { data: { n: Entity; active: boolean } }) {
  const c = color(data.n);
  return (
    <div
      className="entity"
      style={{
        borderColor: data.active ? c : c + "55",
        boxShadow: data.active
          ? "0 0 0 5px " + c + "17,0 8px 20px " + c + "22"
          : undefined,
      }}
    >
      {[Position.Left, Position.Top, Position.Right, Position.Bottom].map(
        (p) => (
          <Handle
            key={p}
            id={p}
            type="source"
            position={p}
            isConnectable={false}
          />
        ),
      )}
      <span className="tag" style={{ color: c, background: c + "12" }}>
        <Boxes size={19} />
      </span>
      {data.n.label}
    </div>
  );
}
const nodeTypes = { entity: Vertex };
function side(x: number, y: number) {
  return Math.abs(x) > Math.abs(y) * 1.4
    ? x > 0
      ? "right"
      : "left"
    : y > 0
      ? "bottom"
      : "top";
}
export function MapView({ g }: { g: Graph }) {
  const [id, pick] = useState("");
  const ordered = useMemo(() => {
    const degree = (n: Entity) =>
      g.edges.filter((e) => e.start === n.id || e.end === n.id).length;
    const sorted = [...g.nodes].sort((a, b) => degree(b) - degree(a));
    if (sorted.length < 4) return sorted;
    // Place a hub at the origin and minimize lengths of edges around the ring.
    const rest = sorted.slice(1);
    const cost = () => {
      let sum = 0;
      const indices = new Map(rest.map((n, i) => [n.id, i]));
      for (const { start, end } of g.edges) {
        const a = indices.get(start),
          b = indices.get(end);
        if (a == null || b == null) continue;
        const delta = Math.abs(a - b);
        sum += Math.min(delta, rest.length - delta) ** 2;
      }
      return sum;
    };
    if (rest.length <= 24) {
      let best = cost();
      for (let pass = 0; pass < 4; pass++)
        for (let i = 0; i < rest.length; i++)
          for (let j = i + 1; j < rest.length; j++) {
            [rest[i], rest[j]] = [rest[j], rest[i]];
            const score = cost();
            if (score < best) best = score;
            else [rest[i], rest[j]] = [rest[j], rest[i]];
          }
    } else rest.sort((a, b) => a.community - b.community);
    return [sorted[0], ...rest];
  }, [g]);
  const selected = ordered.find((n) => n.id === id) || ordered[0];
  if (!selected)
    return (
      <div className="panel p-12 text-center">
        <Network size={34} className="mx-auto text-indigo-500 mb-4" />
        <h2>No matching entities</h2>
        <p>Try another name or clear the relationship filter.</p>
      </div>
    );
  const related = g.edges.filter((e) => [e.start, e.end].includes(selected.id));
  const label = (key: string) =>
    g.nodes.find((n) => n.id === key)?.label || key;
  const nodes = ordered.map((n, i) => {
    const ring = Math.ceil(Math.sqrt(1 + i / 2) - 1);
    const prev = 1 + 2 * (ring - 1) * (ring + 1);
    const count = Math.max(
      1,
      Math.min(ordered.length, 1 + 2 * ring * (ring + 2)) - prev,
    );
    const angle = ((i - prev) * Math.PI * 2) / count - 0.12;
    const position = i
      ? { x: Math.cos(angle) * ring * 268, y: Math.sin(angle) * ring * 174 }
      : { x: 0, y: 0 };
    return {
      id: n.id,
      type: "entity",
      position,
      data: { n, active: selected.id === n.id },
    };
  });
  const pos = (id: string) => nodes.find((n) => n.id === id)!.position;
  const edges = g.edges.map((e, i) => {
    const active = related.includes(e);
    const dx = pos(e.end).x - pos(e.start).x,
      dy = pos(e.end).y - pos(e.start).y;
    const stroke = active ? "#685ce7" : "#aebcd6";
    return {
      id: String(i),
      source: e.start,
      target: e.end,
      sourceHandle: side(dx, dy),
      targetHandle: side(-dx, -dy),
      type: "default",
      label: active || nodes.length < 12 ? e.relation : "",
      labelStyle: { fill: active ? "#5046b9" : "#556887" },
      labelBgStyle: { fill: "#fafbfe" },
      style: { stroke, strokeWidth: active ? 2 : 1.45 },
      markerEnd: { type: MarkerType.ArrowClosed, color: stroke },
    };
  });
  return (
    <div className="layout">
      <div className="panel graph">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          fitView
          fitViewOptions={{ padding: 0.18, maxZoom: 1.15 }}
          minZoom={0.05}
          nodeTypes={nodeTypes}
          connectionMode={ConnectionMode.Loose}
          nodesConnectable={false}
          nodesDraggable={false}
          onNodeClick={(_, n) => pick(n.id)}
        >
          <Background gap={19} color="#cdd6e5" size={1.1} />
          <Controls showInteractive={false} />
          <Panel
            position="top-left"
            className="bar bg-white/90 border border-slate-200 rounded-lg px-3 py-2 text-xs text-slate-600"
          >
            <GitBranch size={15} />
            {g.nodes.length} entities <span>·</span> {g.edges.length}{" "}
            relationships {g.truncated && "· partial view"}
          </Panel>
        </ReactFlow>
      </div>
      <aside className="panel inspector">
        <div className="p-5 line">
          <div className="bar mb-4">
            <small>Entity details</small>
          </div>
          <div className="bar mb-3">
            <span
              className="tag"
              style={{
                background: color(selected) + "12",
                color: color(selected),
              }}
            >
              <Boxes size={21} />
            </span>
            <h2>{selected.label}</h2>
          </div>
          <div className="bar">
            <span className="chip">
              <span
                className="size-2 rounded-full"
                style={{ background: color(selected) }}
              />
              Community {selected.community + 1}
            </span>
            <span className="chip">{selected.kind}</span>
          </div>
          {selected.path.length > 1 && (
            <p className="mt-3 text-indigo-600">
              {selected.path.map(label).join(" → ")}
            </p>
          )}
        </div>
        <div className="line p-5 grid gap-2">
          <small>Relationships · {related.length}</small>
          {related.map((e, i) => {
            const other = e.start === selected.id ? e.end : e.start;
            return (
              <button
                key={i}
                className="text-left text-sm hover:bg-slate-50 py-1"
                onClick={() => pick(other)}
              >
                <div className="bar justify-between">
                  <span className="text-slate-500">
                    {e.start === selected.id
                      ? e.relation + " →"
                      : "← " + e.relation}
                  </span>
                  <strong className="font-semibold">{label(other)}</strong>
                </div>
                <p className="text-xs mt-1">{e.evidence}</p>
              </button>
            );
          })}
        </div>
        <div className="line p-5 grid gap-2">
          <small>Source documents</small>
          {selected.sources.map((s) => (
            <div className="bar text-sm break-all" key={s}>
              <FileText size={15} />
              {s}
            </div>
          ))}
        </div>
        <div className="p-5 grid gap-2">
          <small>Community summary</small>
          <p>{g.summaries[selected.community]}</p>
        </div>
      </aside>
    </div>
  );
}
