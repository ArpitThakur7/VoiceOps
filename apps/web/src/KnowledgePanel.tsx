import { useEffect, useState } from "react";

type KnowledgeSummary = {
  path: string;
  doc_type: string;
  title: string;
  tags: string[];
  sha256: string;
};

type KnowledgeDetail = KnowledgeSummary & {
  metadata: Record<string, unknown>;
  body: string;
};

export function KnowledgePanel() {
  const [open, setOpen] = useState(false);
  const [generation, refresh] = useState(0);
  const [docs, setDocs] = useState<KnowledgeSummary[]>([]);
  const [selected, select] = useState("");
  const [detail, setDetail] = useState<KnowledgeDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!open) return;
    const abort = new AbortController();
    async function load() {
      try {
        setError("");
        const response = await fetch("/api/knowledge", { signal: abort.signal });
        if (!response.ok) throw new Error();
        const { documents } = await response.json();
        setDocs(documents);
        const path = selected && documents.some((d: KnowledgeSummary) => d.path === selected)
          ? selected : documents[0]?.path;
        if (!path) { setDetail(null); return; }
        const found = await fetch("/api/knowledge/" + path.split("/").map(encodeURIComponent).join("/"), {
          signal: abort.signal,
        });
        if (!found.ok) throw new Error();
        const next = await found.json();
        if (!abort.signal.aborted) setDetail(next);
      } catch {
        if (!abort.signal.aborted) setError("Could not load the OKF knowledge bundle.");
      }
    }
    void load();
    return () => abort.abort();
  }, [open, selected, generation]);

  return (
    <details id="knowledge" className="booking-panel replay" onToggle={e => setOpen(e.currentTarget.open)}>
      <summary>Knowledge base (OKF)</summary>
      {open && (
        <>
          <div className="operation-heading">
            <p className="booking-hint">
              Open Knowledge Format (OKF) Markdown documents synced with PDF checksum verification.
            </p>
            <button className="secondary" onClick={() => refresh(n => n + 1)}>Refresh OKF</button>
          </div>
          {error && <p role="alert" className="error">{error}</p>}
          {docs.length ? (
            <label>
              OKF document
              <select value={selected || docs[0].path} onChange={e => { setDetail(null); select(e.target.value); }}>
                {docs.map(doc => (
                  <option key={doc.path} value={doc.path}>
                    {doc.doc_type} · {doc.path}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            !error && <p className="booking-hint">No OKF documents synced yet.</p>
          )}
          {detail && (
            <article className="replay-entry">
              <small>{detail.doc_type} · sha256 {detail.sha256.slice(0, 12)} · {detail.tags.join(", ")}</small>
              <h3>{detail.title}</h3>
              <pre style={{ whiteSpace: "pre-wrap", fontFamily: "inherit", fontSize: "13px", lineHeight: 1.5 }}>
                {detail.body}
              </pre>
            </article>
          )}
        </>
      )}
    </details>
  );
}
