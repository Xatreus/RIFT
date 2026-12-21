"use client";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  Network,
  Search,
  Layers3,
  Database,
  Plus,
  ChevronDown,
  ArrowRight,
  Folder,
  RefreshCw,
  X,
  FileText,
  KeyRound,
  Boxes,
  LoaderCircle,
  Check,
} from "lucide-react";
import {
  BarChart,
  Bar,
  ResponsiveContainer,
  XAxis,
  YAxis,
  Tooltip,
} from "recharts";
import { Button } from "../components/ui/button";
import { MapView, type Graph } from "./network";
type Doc = {
  id: string;
  source: string;
  version: number;
  chunks: number;
  sha256: string;
};
type Hit = {
  source: string;
  text: string;
  version: number;
  score: number;
  cosine: number;
  bm25: number;
  path: string[];
};
type SearchResult = {
  hits: Hit[];
  insufficient: boolean;
  latency_ms: number;
  queries: string[];
  reranker: string | null;
};
type Answer = {
  conversation_id: string | null;
  answer: string;
  strategy: string;
  cached: boolean;
  context: {
    usage: Record<string, number>;
    remaining: number;
    prompt: string;
    discarded: unknown[];
  };
};
type Fact = {
  id: string;
  key: string;
  text: string;
  tier: string;
  version: number;
};
const tabs = ["Graph", "Retrieval", "Context", "Memory", "Sources"] as const;
const icons = [Network, Search, Layers3, Database, Folder];
const sample = [
  [
    "gateway.md",
    "Atlas uses Orion. Atlas routes to Beacon. Meridian owns Atlas.",
  ],
  ["compute.md", "Orion runs on Delta. Orion uses Quartz. Delta hosts Quartz."],
  [
    "services.md",
    "Beacon uses Nimbus. Nimbus runs on Delta. Meridian manages Beacon.",
  ],
];
const titles = [
  "Knowledge graph",
  "Retrieval explorer",
  "Context & inference",
  "Memory",
  "Source documents",
];
async function readDocument(file: File) {
  const format = file.name.split(".").pop()?.toLowerCase();
  if (!format || !["txt", "md", "html", "json", "csv", "pdf"].includes(format))
    throw new Error("Choose a TXT, MD, HTML, JSON, CSV or PDF file.");
  if (!file.size || file.size > 4000000)
    throw new Error("Choose a non-empty file up to 4 MB.");
  const bytes = new Uint8Array(await file.arrayBuffer());
  let content = "";
  if (format === "pdf") {
    if (new TextDecoder().decode(bytes.slice(0, 5)) !== "%PDF-")
      throw new Error("Invalid PDF header.");
    const parts: string[] = [];
    for (let i = 0; i < bytes.length; i += 16384)
      parts.push(String.fromCharCode(...bytes.subarray(i, i + 16384)));
    content = btoa(parts.join(""));
  } else {
    try {
      content = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch {
      throw new Error("Save this document as UTF-8 and try again.");
    }
  }
  return { source: file.name, format, content };
}

export default function Home() {
  const [tab, go] = useState(0);
  const [space, setSpace] = useState("default");
  const [key, setKey] = useState("");
  const [docs, setDocs] = useState<Doc[]>([]);
  const [g, setGraph] = useState<Graph>();
  const [query, setQuery] = useState("");
  const [file, setFile] = useState<File>();
  const [formVersion, refreshForm] = useState(0);
  const [strategy, setStrategy] = useState("auto");
  const [budget, setBudget] = useState("4096");
  const [mode, change] = useState("hybrid");
  const [hops, setHops] = useState("2");
  const [relation, setRelation] = useState("");
  const [result, setResult] = useState<SearchResult>();
  const [answer, setAnswer] = useState<Answer>();
  const [remember, setRemember] = useState(false);
  const [chat, setChat] = useState<string | null>(null);
  const [facts, setFacts] = useState<Fact[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [modal, setModal] = useState("document");
  const dialog = useRef<HTMLDialogElement>(null);
  const sequence = useRef(0);
  async function request<T>(
    path: string,
    body?: object,
    method?: "DELETE",
  ): Promise<T> {
    const r = await fetch("/api/v1/" + space + "/" + path, {
      method: method ?? (body ? "POST" : "GET"),
      headers: {
        "Content-Type": "application/json",
        ...(key ? { Authorization: "Bearer " + key } : {}),
      },
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
    if (!r.ok)
      throw new Error(
        (await r.json().catch(() => null))?.error?.message ||
          "API unavailable. Check RIFT_URL and credentials.",
      );
    return r.status === 204 ? (undefined as T) : r.json();
  }
  async function execute(fn: (valid: () => boolean) => Promise<void>) {
    const current = ++sequence.current;
    const valid = () => current === sequence.current;
    setError("");
    setBusy(true);
    try {
      await fn(valid);
    } catch (e) {
      if (valid()) setError(String(e instanceof Error ? e.message : e));
    } finally {
      if (valid()) setBusy(false);
    }
  }
  async function load(valid: () => boolean) {
    const [documents, network, memories] = await Promise.all([
      request<Doc[]>("documents"),
      request<Graph>("graph", {}),
      request<Fact[]>("memory/search", { k: 50 }),
    ]);
    if (valid()) {
      setDocs(documents);
      setGraph(network);
      setFacts(memories);
    }
  }
  useEffect(() => {
    setDocs([]);
    setChat(null);
    setRemember(false);
    setGraph(undefined);
    setFacts([]);
    setAnswer(undefined);
    setResult(undefined);
    setQuery("");
    setRelation("");
    void execute(load);
  }, [space, key]);
  function open(name: string) {
    setError("");
    setFile(undefined);
    refreshForm((n) => n + 1);
    setModal(name);
    dialog.current?.showModal();
  }
  function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    const field = (name: string) => String(data.get(name) || "");
    if (modal === "connection") {
      setKey(field("key").trim());
      setSpace(field("space"));
      dialog.current?.close();
      return;
    }
    void execute(async (valid) => {
      if (modal === "document")
        await request(
          "documents",
          file
            ? await readDocument(file)
            : {
                source: field("source"),
                format: field("format"),
                content: field("content"),
              },
        );
      else
        await request("memory", {
          key: field("name"),
          text: field("content"),
          tier: field("tier"),
          approved: field("approved") === "on",
        });
      if (valid()) {
        dialog.current?.close();
        await load(valid);
        setQuery("");
        setAnswer(undefined);
        setResult(undefined);
      }
    });
  }
  function remove(doc: Doc) {
    if (
      !window.confirm(
        "Remove all indexed versions of " +
          doc.source +
          " from " +
          space +
          "? This cannot be undone.",
      )
    )
      return;
    void execute(async (valid) => {
      await request("documents/" + doc.id, undefined, "DELETE");
      if (valid()) {
        setChat(null);
        setAnswer(undefined);
        setResult(undefined);
        await load(valid);
      }
    });
  }
  function run(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    void execute(async (valid) => {
      if (tab === 0) {
        const data = await request<Graph>("graph", {
          query,
          hops: Number(hops),
          mode: query ? "traverse" : relation ? "relationship" : "global",
          relation: relation || null,
        });
        if (valid()) setGraph(data);
      } else if (tab === 1) {
        const data = await request<SearchResult>("search", { query, mode });
        if (valid()) setResult(data);
      } else if (tab === 2) {
        const data = await request<Answer>("infer", {
          query,
          remember,
          conversation_id: remember ? chat : null,
          route: strategy,
          window: Number(budget),
        });
        if (valid()) {
          setAnswer(data);
          setChat(data.conversation_id);
        }
      } else if (tab === 3) {
        const data = await request<Fact[]>("memory/search", { query, k: 50 });
        if (valid()) setFacts(data);
      }
    });
  }
  return (
    <>
      <header className="bg-white line">
        <div className="wrap flex flex-wrap items-center gap-x-6">
          <div className="flex items-center gap-2.5 mr-4 h-16">
            <svg width="33" height="34" viewBox="0 0 34 34" aria-hidden>
              <path
                fill="#5146e5"
                d="M2 3h19l-6 7H9v5l-7 8zM2 31 26 3h6v6L13 31z"
              />
              <path fill="#16234b" d="m19 24 6-7 8 14h-9z" />
            </svg>
            <b className="text-2xl tracking-wider">RIFT</b>
          </div>
          <nav className="flex gap-2">
            {tabs.map((name, i) => {
              const Icon = icons[i];
              return (
                <button
                  key={name}
                  className={tab === i ? "active" : ""}
                  onClick={() => {
                    if (busy) return;
                    setResult(undefined);
                    setAnswer(undefined);
                    go(i);
                    setQuery("");
                    setRelation("");
                    if (!i || i === 3) void execute(load);
                  }}
                >
                  <Icon size={17} />
                  {name}
                </button>
              );
            })}
          </nav>
          <Button
            variant="outline"
            className="ml-auto"
            onClick={() => open("connection")}
          >
            <Boxes size={16} />
            {space}
            <ChevronDown size={14} />
          </Button>
        </div>
      </header>
      <main className="wrap pb-9">
        <div className="bar justify-between py-7">
          <div>
            <h1>{titles[tab]}</h1>
            <p>
              {tab === 0
                ? "Explore entities and trace relationships back to their sources."
                : tab === 1
                  ? "Compare ranking methods on the current index."
                  : tab === 2
                    ? "Inspect the evidence, memory and token allocation behind a response."
                    : tab === 3
                      ? "Recall working notes, episodes and approved facts."
                      : "Inspect active versions and content hashes."}
            </p>
          </div>
          <div className="bar">
            <Button
              variant="outline"
              aria-label="Refresh"
              disabled={busy}
              className="px-3"
              onClick={() => {
                setQuery("");
                setRelation("");
                void execute(load);
              }}
            >
              <RefreshCw size={16} className={busy ? "animate-spin" : ""} />
            </Button>
            <Button onClick={() => open(tab === 3 ? "memory" : "document")}>
              <Plus size={17} />
              {tab === 3 ? "Add memory" : "Add document"}
            </Button>
          </div>
        </div>
        {error && (
          <p role="alert" className="panel mb-4 p-4 text-rose-700">
            {error}
          </p>
        )}
        {tab !== 4 && (
          <form onSubmit={run} className="bar panel p-3 mb-4">
            <div className="relative grow min-w-44">
              <Search
                className="absolute top-3 left-3 text-slate-500"
                size={17}
              />
              <input
                aria-label="Query"
                placeholder={
                  tab === 0
                    ? "Find an entity or trace a path…"
                    : tab === 3
                      ? "Search memories…"
                      : "Enter a query…"
                }
                className="w-full pl-10"
                value={query}
                required={tab === 1 || tab === 2}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setAnswer(undefined);
                  setResult(undefined);
                }}
              />
            </div>
            {tab === 0 && (
              <>
                <input
                  aria-label="Relationship"
                  value={relation}
                  onChange={(e) => setRelation(e.target.value)}
                  placeholder="All relationships"
                  className="w-44"
                  list="links"
                />
                <datalist id="links">
                  {[...new Set(g?.edges.map((e) => e.relation))].map((s) => (
                    <option key={s}>{s}</option>
                  ))}
                </datalist>
                <select
                  aria-label="Depth"
                  value={hops}
                  onChange={(e) => setHops(e.target.value)}
                >
                  {[1, 2, 3, 4, 5].map((n) => (
                    <option value={n} key={n}>
                      {n} hop{n === 1 ? "" : "s"}
                    </option>
                  ))}
                </select>
              </>
            )}
            {tab === 1 && (
              <select
                aria-label="Mode"
                value={mode}
                onChange={(e) => change(e.target.value)}
              >
                {["hybrid", "bm25", "dense", "graph", "adaptive", "rerank"].map(
                  (m) => (
                    <option key={m}>{m}</option>
                  ),
                )}
              </select>
            )}
            {tab === 2 && (
              <>
                <select
                  aria-label="Local strategy"
                  value={strategy}
                  onChange={(e) => {
                    setStrategy(e.target.value);
                    setAnswer(undefined);
                  }}
                >
                  <option value="auto">Automatic</option>
                  <option value="extractive">Single passage</option>
                  <option value="fusion">Fuse passages</option>
                </select>
                <select
                  aria-label="Context window"
                  value={budget}
                  onChange={(e) => {
                    setBudget(e.target.value);
                    setAnswer(undefined);
                  }}
                >
                  {[1024, 2048, 4096, 8192, 16384].map((n) => (
                    <option key={n} value={n}>
                      {n} bytes
                    </option>
                  ))}
                </select>
              </>
            )}
            <Button disabled={busy} className="bg-slate-900 hover:bg-slate-700">
              {tab === 0 ? "Explore" : tab === 2 ? "Run inference" : "Search"}
              <ArrowRight size={16} />
            </Button>
          </form>
        )}
        {tab === 2 && (
          <div className="flex items-center gap-4 flex-wrap mt-3 text-sm">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={remember}
                disabled={busy}
                onChange={(e) => {
                  setRemember(e.target.checked);
                  setAnswer(undefined);
                }}
              />
              Save up to four exchanges in this namespace for follow-ups
            </label>
            {chat && (
              <button
                className="underline"
                disabled={busy}
                onClick={() => {
                  const id = chat;
                  setChat(null);
                  setQuery("");
                  setAnswer(undefined);
                  void execute(async () => {
                    await request("conversations/forget", {
                      conversation_id: id,
                    });
                  });
                }}
              >
                New chat
              </button>
            )}
          </div>
        )}
        {tab === 0 &&
          (!g ? (
            busy && <LoaderCircle className="animate-spin mx-auto mt-20" />
          ) : docs.length ? (
            <MapView
              g={g}
              key={g.revision + JSON.stringify(g.nodes.map((n) => n.id))}
            />
          ) : (
            <div className="panel graph flex flex-col items-center justify-center text-center p-7">
              <svg viewBox="0 0 260 122" width="240">
                <path
                  d="M30 60 90 20 130 65 201 29 235 90 130 65 78 103 30 60h100"
                  stroke="#b0b8ea"
                  strokeWidth="2"
                  fill="none"
                />
                {[
                  [30, 60],
                  [90, 20],
                  [130, 65],
                  [201, 29],
                  [235, 90],
                  [78, 103],
                ].map(([x, y], i) => (
                  <circle
                    cx={x}
                    cy={y}
                    key={x}
                    r={i === 2 ? 17 : 9}
                    strokeWidth="6"
                    stroke="#e2e3fc"
                    fill={i % 3 === 0 ? "#069987" : "#5548df"}
                  />
                ))}
              </svg>
              <h2 className="text-xl mt-5 mb-2">Map your first document</h2>
              <p className="max-w-sm mb-5">
                Add text with named relationships, or index three fictional
                service notes to try the explorer.
              </p>
              <Button
                disabled={busy}
                onClick={() =>
                  void execute(async (valid) => {
                    for (const [source, content] of sample)
                      await request("documents", {
                        source,
                        content,
                        format: "md",
                        metadata: { fixture: "demo" },
                      });
                    await load(valid);
                  })
                }
              >
                <Network size={16} />
                Index sample notes
              </Button>
            </div>
          ))}
        {tab === 1 && result && (
          <section className="panel">
            <div className="p-5 line bar">
              <strong>{result.hits.length} results</strong>
              <span className="chip">{result.latency_ms.toFixed(1)} ms</span>
              {result.reranker && (
                <span className="chip">{result.reranker}</span>
              )}
              {result.insufficient && <span>Insufficient evidence</span>}
            </div>
            {result.hits.map((h, i) => (
              <article className="p-5 line" key={i}>
                <div className="bar mb-2">
                  <FileText size={16} />
                  <h3>
                    {h.source} · v{h.version}
                  </h3>
                  <code>
                    Score {h.score.toFixed(3)} / BM25 {h.bm25.toFixed(3)} /
                    cosine {h.cosine.toFixed(3)}
                  </code>
                </div>
                <p>{h.text}</p>
                <code>{h.path.join(" → ")}</code>
              </article>
            ))}
          </section>
        )}
        {tab === 2 && answer && (
          <div className="layout">
            <section className="panel p-6 grid gap-4">
              <small>
                {answer.strategy} ·{" "}
                {answer.cached ? "cache hit" : "fresh response"}
              </small>
              <pre>{answer.answer}</pre>
              <h2>Assembled prompt</h2>
              <pre className="p-4 bg-slate-50 rounded-lg">
                {answer.context.prompt}
              </pre>
            </section>
            <section className="panel p-5">
              <h2>Input budget</h2>
              <p>UTF-8 bytes · {answer.context.remaining} remaining</p>
              <div className="h-60 mt-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    layout="vertical"
                    data={Object.entries(answer.context.usage).map(
                      ([name, value]) => ({ name, value }),
                    )}
                  >
                    <XAxis type="number" />
                    <YAxis
                      dataKey="name"
                      type="category"
                      width={85}
                      fontSize={12}
                    />
                    <Tooltip />
                    <Bar dataKey="value" fill="#5045df" radius={5} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p>{answer.context.discarded.length} items discarded</p>
            </section>
          </div>
        )}
        {tab === 3 && (
          <section className="panel">
            {!facts.length && <p className="p-6">No matching memories.</p>}
            {facts.map((f) => (
              <article key={f.id} className="line p-5">
                <div className="bar mb-2">
                  <h3>{f.key}</h3>
                  <span className="chip">
                    {f.tier} · v{f.version}
                  </span>
                </div>
                <p>{f.text}</p>
              </article>
            ))}
          </section>
        )}
        {tab === 4 && (
          <section className="panel">
            {!docs.length && <p className="p-6">No sources indexed.</p>}
            {docs.map((d) => (
              <article key={d.source} className="line p-5">
                <div className="bar mb-2">
                  <FileText size={16} />
                  <h3 className="break-all">{d.source}</h3>
                  <span className="chip">
                    v{d.version} · {d.chunks} chunks
                  </span>
                  <Button
                    variant="outline"
                    disabled={busy}
                    className="ml-auto text-rose-700"
                    onClick={() => remove(d)}
                  >
                    Remove source
                  </Button>
                </div>
                <code className="break-all">{d.sha256}</code>
              </article>
            ))}
          </section>
        )}
        {((tab === 1 && !result) || (tab === 2 && !answer)) && (
          <div className="panel text-center p-10">
            <p>
              Enter a query to inspect{" "}
              {tab === 1 ? "ranking scores" : "the assembled prompt"} across{" "}
              {docs.length} indexed documents.
            </p>
          </div>
        )}
      </main>
      <dialog
        ref={dialog}
        onClose={() => {
          setError("");
          setFile(undefined);
          refreshForm((n) => n + 1);
          setModal("document");
        }}
      >
        <form key={formVersion} onSubmit={submit} className="grid gap-4">
          <div className="bar justify-between">
            <h2>
              {modal === "connection"
                ? "Connect to a namespace"
                : modal === "document"
                  ? "Add document"
                  : "Add memory"}
            </h2>
            <Button
              variant="ghost"
              type="button"
              aria-label="Close"
              onClick={() => dialog.current?.close()}
            >
              <X size={18} />
            </Button>
          </div>
          {modal === "connection" ? (
            <>
              <label>
                Namespace
                <input
                  name="space"
                  pattern="[a-z0-9][a-z0-9_\-]{0,62}"
                  defaultValue={space}
                  required
                />
              </label>
              <label>
                RIFT access key · held in this tab
                <input
                  name="key"
                  type="password"
                  autoComplete="off"
                  defaultValue={key}
                />
              </label>
            </>
          ) : (
            <>
              {modal === "document" ? (
                <>
                  <label>
                    Import a file
                    <input
                      type="file"
                      accept=".txt,.md,.html,.json,.csv,.pdf"
                      onChange={(e) => {
                        setFile(e.target.files?.[0]);
                        setError("");
                      }}
                    />
                  </label>
                  <p className="text-sm">
                    TXT, MD, HTML, JSON, CSV or text PDF up to 4 MB. Reusing a
                    source name creates a new version.
                  </p>
                  {file ? (
                    <Button
                      variant="outline"
                      type="button"
                      onClick={() => open("document")}
                    >
                      Paste text instead
                    </Button>
                  ) : (
                    <>
                      <label>
                        Source name
                        <input
                          name="source"
                          required
                          placeholder="architecture.md"
                        />
                      </label>
                      <label>
                        Content format
                        <select name="format">
                          {["md", "txt", "html", "json", "csv"].map((f) => (
                            <option key={f}>{f}</option>
                          ))}
                        </select>
                      </label>
                    </>
                  )}
                </>
              ) : (
                <>
                  <label>
                    Key
                    <input name="name" required />
                  </label>
                  <label>
                    Tier
                    <select name="tier">
                      {["working", "episodic", "semantic"].map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                  </label>
                  <span className="text-sm">
                    <input name="approved" type="checkbox" /> Approve long-term
                    retention
                  </span>
                </>
              )}
              {!file && (
                <label>
                  Content
                  <textarea name="content" required rows={4} />
                </label>
              )}
            </>
          )}
          {error && <p className="text-rose-700">{error}</p>}
          <Button disabled={busy}>
            {modal === "connection" ? (
              <KeyRound size={16} />
            ) : (
              <Check size={16} />
            )}
            {modal === "connection"
              ? "Connect"
              : modal === "document"
                ? "Index document"
                : "Save memory"}
          </Button>
        </form>
      </dialog>
    </>
  );
}
