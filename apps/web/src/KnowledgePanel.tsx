import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { fetchJson } from "./http";

type KnowledgeSummary = {
  path: string;
  doc_type: string;
  title: string;
  tags: string[];
  metadata: Record<string, unknown>;
  sha256: string;
};

type KnowledgeDetail = KnowledgeSummary & {
  body: string;
};

type RagStats = {
  ready: boolean;
  engine: string;
  vector_index?: string;
  fts_index?: string;
  encoder?: string;
  dimension?: number;
  total_chunks: number;
  total_docs: number;
  categories: Record<string, number>;
  sources: Record<string, number>;
  disk_mb: number;
};

type RagHit = {
  chunk_id: string;
  doc_id: string;
  source: string;
  category: string;
  model: string;
  title: string;
  section: string;
  language: string;
  url: string;
  text: string;
  steps: string[];
  tools: string[];
  score: number;
  mode: string;
};

type RagSearchResponse = {
  ready: boolean;
  hits: RagHit[];
  latency_ms: number;
  mode: "hybrid" | "vector" | "fts";
  total_matches: number;
};

const RAG_PRESETS = [
  "Kenmore washer door lock relay",
  "वाशिंग मशीन स्पिन दिक्कत",
  "फ्रिज ठंडा नहीं कर रहा",
  "Dyson vacuum suction roller",
  "Microwave turntable not spinning",
  "Coffee maker pump descaling",
] as const;

function resolveOkfPath(currentPath: string, href: string, paths: Set<string>): string | null {
  const clean = href.split("#")[0].trim();
  if (!clean) return null;
  if (paths.has(clean)) return clean;
  const segments = currentPath.split("/").slice(0, -1);
  for (const part of clean.split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") segments.pop();
    else segments.push(part);
  }
  const resolved = segments.join("/");
  return paths.has(resolved) ? resolved : null;
}

function renderInline(
  text: string,
  currentPath: string,
  paths: Set<string>,
  onNavigate: (path: string) => void,
): ReactNode[] {
  const pattern = /(\[([^\]]+)\]\(([^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*)/g;
  const nodes: ReactNode[] = [];
  let cursor = 0;
  let key = 0;
  for (const match of text.matchAll(pattern)) {
    const start = match.index ?? 0;
    if (start > cursor) nodes.push(text.slice(cursor, start));
    if (match[2] !== undefined && match[3] !== undefined) {
      const target = resolveOkfPath(currentPath, match[3], paths);
      nodes.push(
        target ? (
          <button key={key++} type="button" className="okf-link" onClick={() => onNavigate(target)}>
            {match[2]}
          </button>
        ) : (
          <span key={key++} className="okf-ref">{match[2]}</span>
        ),
      );
    } else if (match[4] !== undefined) {
      nodes.push(<code key={key++} className="okf-code">{match[4]}</code>);
    } else if (match[5] !== undefined) {
      nodes.push(<strong key={key++}>{match[5]}</strong>);
    }
    cursor = start + match[0].length;
  }
  if (cursor < text.length) nodes.push(text.slice(cursor));
  return nodes;
}

function renderMarkdown(
  body: string,
  currentPath: string,
  paths: Set<string>,
  onNavigate: (path: string) => void,
): ReactNode[] {
  const lines = body.split(/\r?\n/);
  const blocks: ReactNode[] = [];
  let index = 0;
  let key = 0;
  while (index < lines.length) {
    const line = lines[index].trim();
    if (!line) {
      index++;
      continue;
    }
    const heading = /^(#{1,3})\s+(.+)$/.exec(line);
    if (heading) {
      const Tag = heading[1].length <= 2 ? "h4" : "h5";
      blocks.push(<Tag key={key++}>{renderInline(heading[2], currentPath, paths, onNavigate)}</Tag>);
      index++;
      continue;
    }
    if (line.startsWith("> ")) {
      const quote: string[] = [];
      while (index < lines.length && lines[index].trim().startsWith("> ")) {
        quote.push(lines[index].trim().slice(2));
        index++;
      }
      blocks.push(
        <blockquote key={key++} className="okf-quote">
          {renderInline(quote.join(" "), currentPath, paths, onNavigate)}
        </blockquote>,
      );
      continue;
    }
    if (/^[-*]\s+/.test(line)) {
      const items: string[] = [];
      while (index < lines.length && /^[-*]\s+/.test(lines[index].trim())) {
        items.push(lines[index].trim().replace(/^[-*]\s+/, ""));
        index++;
      }
      blocks.push(
        <ul key={key++} className="okf-list">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item, currentPath, paths, onNavigate)}</li>
          ))}
        </ul>,
      );
      continue;
    }
    if (/^\d+\.\s+/.test(line)) {
      const items: string[] = [];
      while (index < lines.length && /^\d+\.\s+/.test(lines[index].trim())) {
        items.push(lines[index].trim().replace(/^\d+\.\s+/, ""));
        index++;
      }
      blocks.push(
        <ol key={key++} className="okf-list">
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item, currentPath, paths, onNavigate)}</li>
          ))}
        </ol>,
      );
      continue;
    }
    const paragraph: string[] = [];
    while (
      index < lines.length &&
      lines[index].trim() &&
      !/^(#{1,3}\s+|>\s+|[-*]\s+|\d+\.\s+)/.test(lines[index].trim())
    ) {
      paragraph.push(lines[index].trim());
      index++;
    }
    blocks.push(<p key={key++}>{renderInline(paragraph.join(" "), currentPath, paths, onNavigate)}</p>);
  }
  return blocks;
}

function samplePromptFor(doc: KnowledgeSummary): string | null {
  const meta = doc.metadata ?? {};
  const model = typeof meta.model_id === "string" ? meta.model_id : "";
  const appliance = typeof meta.appliance === "string" ? meta.appliance : "dishwasher";
  const code = typeof meta.error_code === "string" ? meta.error_code : "";
  if (model && code) return `My ${model} ${appliance} shows ${code}.`;
  if (typeof meta.prompt === "string" && model) return `My ${model} ${appliance} has an issue.`;
  return null;
}

export function KnowledgePanel({ onSelectPrompt }: { onSelectPrompt?: (phrase: string) => void }) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<"rag" | "okf">("rag");
  const [generation, refresh] = useState(0);
  const [docs, setDocs] = useState<KnowledgeSummary[]>([]);
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<KnowledgeDetail | null>(null);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");
  const [error, setError] = useState("");

  const [ragStats, setRagStats] = useState<RagStats | null>(null);
  const [ragQuery, setRagQuery] = useState("washing machine door lock control board");
  const [ragCategory, setRagCategory] = useState("all");
  const [ragMode, setRagMode] = useState<"hybrid" | "vector" | "fts">("hybrid");
  const [ragHits, setRagHits] = useState<RagHit[]>([]);
  const [ragLatency, setRagLatency] = useState<number | null>(null);
  const [ragLoading, setRagLoading] = useState(false);
  const [ragError, setRagError] = useState("");

  useEffect(() => {
    const abort = new AbortController();
    fetchJson<RagStats>("/api/rag/stats", { signal: abort.signal }, "Could not load RAG database stats.")
      .then((stats) => {
        if (!abort.signal.aborted) setRagStats(stats);
      })
      .catch(() => {
        /* Handled gracefully inside panel when opened */
      });
    return () => abort.abort();
  }, [generation]);

  async function runRagSearch(
    nextQuery: string,
    nextCategory = ragCategory,
    nextMode = ragMode,
  ) {
    if (!nextQuery.trim()) {
      setRagHits([]);
      setRagLatency(null);
      return;
    }
    setRagLoading(true);
    setRagError("");
    try {
      const params = new URLSearchParams({
        q: nextQuery.trim(),
        mode: nextMode,
        limit: "8",
      });
      if (nextCategory !== "all") params.set("category", nextCategory);
      const result = await fetchJson<RagSearchResponse>(
        "/api/rag/search?" + params.toString(),
        undefined,
        "Could not query the RAG vector database.",
      );
      setRagHits(result.hits);
      setRagLatency(result.latency_ms);
    } catch (err) {
      setRagError(err instanceof Error ? err.message : "Could not query the RAG vector database.");
    } finally {
      setRagLoading(false);
    }
  }

  useEffect(() => {
    if (!open || tab !== "rag" || !ragStats?.ready) return;
    void runRagSearch(ragQuery, ragCategory, ragMode);
    // Re-run when opening or switching category/mode filters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, tab, ragStats?.ready, ragCategory, ragMode]);

  useEffect(() => {
    if (!open) return;
    const abort = new AbortController();
    async function load() {
      try {
        setError("");
        const { documents } = await fetchJson<{ documents: KnowledgeSummary[] }>(
          "/api/knowledge",
          { signal: abort.signal },
          "Could not load the OKF knowledge bundle.",
        );
        setDocs(documents);
        const path = selected && documents.some((d: KnowledgeSummary) => d.path === selected)
          ? selected : documents[0]?.path;
        if (!path) { setDetail(null); return; }
        const next = await fetchJson<KnowledgeDetail>(
          "/api/knowledge/" + path.split("/").map(encodeURIComponent).join("/"),
          { signal: abort.signal },
          "Could not load OKF document.",
        );
        if (!abort.signal.aborted) setDetail(next);
      } catch {
        if (!abort.signal.aborted) setError("Could not load the OKF knowledge bundle.");
      }
    }
    void load();
    return () => abort.abort();
  }, [open, selected, generation]);

  const docPaths = useMemo(() => new Set(docs.map(doc => doc.path)), [docs]);
  const docTypes = useMemo(() => {
    const counts = new Map<string, number>();
    for (const doc of docs) counts.set(doc.doc_type, (counts.get(doc.doc_type) ?? 0) + 1);
    return Array.from(counts.entries());
  }, [docs]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return docs.filter(doc => {
      if (kind !== "all" && doc.doc_type !== kind) return false;
      if (!needle) return true;
      const metaValues = Object.values(doc.metadata ?? {}).map(v => String(v ?? "")).join(" ");
      const haystack = `${doc.title} ${doc.path} ${doc.doc_type} ${doc.tags.join(" ")} ${metaValues}`.toLowerCase();
      return haystack.includes(needle);
    });
  }, [docs, kind, query]);

  const ragCategories = useMemo(
    () => Object.entries(ragStats?.categories ?? {}).slice(0, 10),
    [ragStats],
  );

  const activePath = detail?.path ?? (selected || filtered[0]?.path || "");
  const samplePrompt = detail ? samplePromptFor(detail) : null;

  function onSubmitRag(event: FormEvent) {
    event.preventDefault();
    void runRagSearch(ragQuery, ragCategory, ragMode);
  }

  return (
    <details id="knowledge" className="booking-panel replay" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        Knowledge &amp; Vector RAG database
        <span>
          {ragStats?.ready
            ? `${ragStats.total_chunks.toLocaleString()} chunks · ${docs.length || 20} OKF docs`
            : docs.length ? `${docs.length} OKF docs` : "Vector RAG & verified OKF manuals"}
        </span>
      </summary>
      {open && (
        <>
          <div className="operation-heading">
            <div className="chip-row" role="tablist" aria-label="Knowledge store views">
              <button
                type="button"
                role="tab"
                className="filter-chip"
                aria-selected={tab === "rag"}
                aria-pressed={tab === "rag"}
                onClick={() => setTab("rag")}
              >
                Vector RAG DB
                {ragStats?.ready && <span>{ragStats.total_chunks.toLocaleString()}</span>}
              </button>
              <button
                type="button"
                role="tab"
                className="filter-chip"
                aria-selected={tab === "okf"}
                aria-pressed={tab === "okf"}
                onClick={() => setTab("okf")}
              >
                Verified OKF Bundle
                <span>{docs.length || 20}</span>
              </button>
            </div>
            <button type="button" className="secondary" onClick={() => refresh(n => n + 1)}>
              Refresh index
            </button>
          </div>

          {tab === "rag" ? (
            <div className="rag-workspace">
              {ragStats?.ready ? (
                <>
                  <div className="rag-stats-strip" aria-label="Vector database statistics">
                    <span className="telemetry-pill">
                      Chunks: <strong>{ragStats.total_chunks.toLocaleString()}</strong>
                    </span>
                    <span className="telemetry-pill">
                      Guides: <strong>{ragStats.total_docs.toLocaleString()}</strong>
                    </span>
                    <span className="telemetry-pill">
                      Disk: <strong>{ragStats.disk_mb} MB</strong>
                    </span>
                    <span className="telemetry-pill">
                      Index: <strong>{ragStats.vector_index ?? "IVF_HNSW_SQ"} + BM25</strong>
                    </span>
                    {ragLatency !== null && (
                      <span className="telemetry-pill">
                        Search: <strong>{ragLatency} ms</strong>
                      </span>
                    )}
                  </div>

                  <form className="okf-toolbar" onSubmit={onSubmitRag}>
                    <div className="rag-search-row">
                      <input
                        type="search"
                        className="operator-input rag-search-input"
                        value={ragQuery}
                        aria-label="Search large RAG database"
                        placeholder="Search 11,000+ repair guides in English or Hinglish…"
                        onChange={e => setRagQuery(e.target.value)}
                      />
                      <button type="submit" className="start-call" disabled={ragLoading}>
                        {ragLoading ? "Searching…" : "Search RAG"}
                      </button>
                    </div>

                    <div className="rag-controls-row">
                      <div className="chip-row" role="group" aria-label="RAG retrieval mode">
                        {([
                          ["hybrid", "Hybrid (E5 + BM25 RRF)"],
                          ["vector", "Vector (E5)"],
                          ["fts", "Keyword (BM25)"],
                        ] as const).map(([key, label]) => (
                          <button
                            key={key}
                            type="button"
                            className="filter-chip"
                            aria-pressed={ragMode === key}
                            onClick={() => setRagMode(key)}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                      <div className="chip-row" role="group" aria-label="Example RAG queries">
                        {RAG_PRESETS.map((preset) => (
                          <button
                            key={preset}
                            type="button"
                            className="filter-chip rag-preset"
                            onClick={() => {
                              setRagQuery(preset);
                              void runRagSearch(preset, ragCategory, ragMode);
                            }}
                          >
                            {preset}
                          </button>
                        ))}
                      </div>
                    </div>

                    {ragCategories.length > 0 && (
                      <div className="chip-row" role="group" aria-label="Filter RAG categories">
                        <button
                          type="button"
                          className="filter-chip"
                          aria-pressed={ragCategory === "all"}
                          onClick={() => setRagCategory("all")}
                        >
                          All categories <span>{ragStats.total_chunks.toLocaleString()}</span>
                        </button>
                        {ragCategories.map(([cat, count]) => (
                          <button
                            key={cat}
                            type="button"
                            className="filter-chip"
                            aria-pressed={ragCategory === cat}
                            onClick={() => setRagCategory(cat)}
                          >
                            {cat} <span>{count.toLocaleString()}</span>
                          </button>
                        ))}
                      </div>
                    )}
                  </form>

                  {ragError && <p role="alert" className="error">{ragError}</p>}

                  <div className="rag-results" aria-live="polite">
                    {ragHits.length ? (
                      ragHits.map((hit) => (
                        <article key={hit.chunk_id} className="replay-entry rag-card">
                          <div className="okf-meta-row">
                            <span className="booking-status">{hit.category}</span>
                            <span className="booking-status">{hit.source}</span>
                            <span className="booking-status okf-code-chip">
                              Score {hit.score.toFixed(3)}
                            </span>
                            {hit.url && (
                              <a
                                href={hit.url}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="okf-link"
                              >
                                Guide source ↗
                              </a>
                            )}
                          </div>
                          <h3>{hit.title}</h3>
                          <small>{hit.model} · {hit.section}</small>
                          {hit.tools.length > 0 && (
                            <div className="okf-tags">
                              {hit.tools.slice(0, 6).map((tool) => (
                                <span key={tool} className="okf-tag">{tool}</span>
                              ))}
                            </div>
                          )}
                          {hit.steps.length > 0 ? (
                            <ol className="okf-list">
                              {hit.steps.slice(0, 3).map((step, idx) => (
                                <li key={idx}>{step}</li>
                              ))}
                            </ol>
                          ) : (
                            <p>{hit.text}</p>
                          )}
                          {onSelectPrompt && (
                            <div className="booking-actions">
                              <button
                                type="button"
                                className="secondary"
                                onClick={() => {
                                  onSelectPrompt(`How do I fix ${hit.model}: ${hit.title}?`);
                                  document.getElementById("studio")?.scrollIntoView({ behavior: "smooth" });
                                }}
                              >
                                Ask in voice studio
                              </button>
                            </div>
                          )}
                        </article>
                      ))
                    ) : (
                      !ragLoading && (
                        <p className="booking-hint">
                          No RAG passages matched “{ragQuery}”. Try another symptom or choose All categories.
                        </p>
                      )
                    )}
                  </div>
                </>
              ) : (
                <div className="setup-note">
                  Local LanceDB RAG index is not built yet. Populate <code>runtime/rag/lancedb</code> with{" "}
                  <code>.venv\Scripts\python.exe scripts\setup_rag_database.py --benchmark</code>.
                </div>
              )}
            </div>
          ) : (
            <>
              <p className="booking-hint">
                Open Knowledge Format (OKF) Markdown documents synced with PDF checksum verification.
              </p>
              {error && <p role="alert" className="error">{error}</p>}
              {docs.length > 0 && (
                <div className="okf-toolbar">
                  <label className="okf-search-label">
                    Search OKF bundle
                    <input
                      type="search"
                      className="operator-input okf-search"
                      value={query}
                      placeholder="Filter by model, error code, tag, or title…"
                      onChange={e => setQuery(e.target.value)}
                    />
                  </label>
                  <div className="chip-row" role="group" aria-label="Filter OKF document types">
                    <button
                      type="button"
                      className="filter-chip"
                      aria-pressed={kind === "all"}
                      onClick={() => setKind("all")}
                    >
                      All <span>{docs.length}</span>
                    </button>
                    {docTypes.map(([docType, count]) => (
                      <button
                        key={docType}
                        type="button"
                        className="filter-chip"
                        aria-pressed={kind === docType}
                        onClick={() => setKind(docType)}
                      >
                        {docType.replaceAll("_", " ")} <span>{count}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {docs.length ? (
                <div className="okf-grid">
                  <div className="slot-list okf-doc-list" role="region" aria-label="Matching OKF documents">
                    {filtered.length ? filtered.map(doc => (
                      <button
                        key={doc.path}
                        type="button"
                        className="slot-option okf-doc-item"
                        aria-pressed={activePath === doc.path}
                        onClick={() => { setDetail(null); select(doc.path); }}
                      >
                        <span>
                          <strong>{doc.title}</strong>
                          <small>{doc.doc_type.replaceAll("_", " ")} · {doc.path}</small>
                        </span>
                        {typeof doc.metadata?.error_code === "string" && (
                          <span className="booking-status">{doc.metadata.error_code}</span>
                        )}
                      </button>
                    )) : (
                      <p className="booking-hint">No OKF documents match “{query}”.</p>
                    )}
                  </div>
                  {detail && (
                    <article className="replay-entry okf-reader">
                      <div className="okf-meta-row">
                        <span className="booking-status">{detail.doc_type}</span>
                        {typeof detail.metadata?.model_id === "string" && (
                          <span className="booking-status">{detail.metadata.model_id}</span>
                        )}
                        {typeof detail.metadata?.revision === "string" && (
                          <span className="booking-status">Rev {detail.metadata.revision}</span>
                        )}
                        {detail.metadata?.page !== undefined && detail.metadata?.page !== null && (
                          <span className="booking-status">Page {String(detail.metadata.page)}</span>
                        )}
                        {typeof detail.metadata?.error_code === "string" && (
                          <span className="booking-status okf-code-chip">{detail.metadata.error_code}</span>
                        )}
                        <small>sha256 {detail.sha256.slice(0, 12)}</small>
                      </div>
                      <h3>{detail.title}</h3>
                      {detail.tags.length > 0 && (
                        <div className="okf-tags">
                          {detail.tags.map(tag => <span key={tag} className="okf-tag">#{tag}</span>)}
                        </div>
                      )}
                      <div className="okf-markdown">
                        {renderMarkdown(detail.body, detail.path, docPaths, nextPath => {
                          setDetail(null);
                          setKind("all");
                          setQuery("");
                          select(nextPath);
                        })}
                      </div>
                      {samplePrompt && onSelectPrompt && (
                        <div className="booking-actions">
                          <button
                            type="button"
                            className="secondary"
                            onClick={() => {
                              onSelectPrompt(samplePrompt);
                              document.getElementById("studio")?.scrollIntoView({ behavior: "smooth" });
                            }}
                          >
                            Try prompt in studio
                          </button>
                        </div>
                      )}
                    </article>
                  )}
                </div>
              ) : (
                !error && <p className="booking-hint">No OKF documents synced yet.</p>
              )}
            </>
          )}
        </>
      )}
    </details>
  );
}
