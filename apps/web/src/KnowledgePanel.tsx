import { useEffect, useMemo, useState, type ReactNode } from "react";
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
  const [generation, refresh] = useState(0);
  const [docs, setDocs] = useState<KnowledgeSummary[]>([]);
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<KnowledgeDetail | null>(null);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");
  const [error, setError] = useState("");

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

  const activePath = detail?.path ?? (selected || filtered[0]?.path || "");
  const samplePrompt = detail ? samplePromptFor(detail) : null;

  return (
    <details id="knowledge" className="booking-panel replay" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>
        Knowledge base (OKF)
        <span>{docs.length ? `${docs.length} docs` : "Verified manuals & policies"}</span>
      </summary>
      {open && (
        <>
          <div className="operation-heading">
            <p className="booking-hint">
              Open Knowledge Format (OKF) Markdown documents synced with PDF checksum verification.
            </p>
            <button type="button" className="secondary" onClick={() => refresh(n => n + 1)}>Refresh OKF</button>
          </div>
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
    </details>
  );
}
