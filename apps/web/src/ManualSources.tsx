import { useEffect, useState } from "react";
import type { ManualSource, ManualSupportSummary } from "./voice";

function Passage({ source }: { source: ManualSource }) {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    const abort = new AbortController();
    async function load() {
      try {
        if (source.okf_path) {
          const encoded = source.okf_path.split("/").map(encodeURIComponent).join("/");
          const response = await fetch("/api/rag/okf/" + encoded, { signal: abort.signal });
          if (!response.ok) throw new Error();
          const doc = await response.json();
          if (doc.sha256 !== source.checksum || !doc.body) throw new Error();
          if (!abort.signal.aborted) setText(doc.body);
          return;
        }
        const response = await fetch(
          "/api/manuals/passages/" + encodeURIComponent(source.passage_id),
          { signal: abort.signal },
        );
        if (!response.ok) throw new Error();
        const passage = await response.json();
        if (passage.sha256 !== source.checksum || passage.passage_id !== source.passage_id || !passage.text)
          throw new Error();
        if (!abort.signal.aborted) setText(passage.text);
      } catch {
        if (!abort.signal.aborted)
          setError("Could not load this verified source revision. Close and reopen the source to retry.");
      }
    }
    void load();
    return () => abort.abort();
  }, [source.passage_id, source.checksum, source.okf_path]);
  return text ? <blockquote>{text}</blockquote> : <p role="status">{error || "Loading passage…"}</p>;
}

function Source({ source }: { source: ManualSource }) {
  const [open, setOpen] = useState(false);
  return (
    <details className="manual-source" onToggle={event => setOpen(event.currentTarget.open)}>
      <summary>
        {source.section}{" "}
        <small>
          {source.model_id} · {source.okf_path ? `OKF ${source.checksum.slice(0, 10)}` : `Rev. ${source.revision} · p. ${source.page}`}
        </small>
      </summary>
      {open && (
        <>
          <Passage source={source} />
          {source.okf_path ? (
            <small className="okf-tag">
              Verified OKF · {source.okf_path} (sha256 {source.checksum.slice(0, 12)})
            </small>
          ) : (
            <a
              href={"/api/manuals/passages/" + encodeURIComponent(source.passage_id) + "/pdf#page=" + source.page}
              target="_blank"
              rel="noopener noreferrer"
            >
              Open PDF at page {source.page} ↗
            </a>
          )}
        </>
      )}
    </details>
  );
}

export function ManualSources({ sources }: { sources?: ManualSource[] }) {
  if (!sources?.length) return null;
  return <div className="manual-sources" aria-label="Cited manual passages">
    {sources.map(source => <Source key={source.passage_id} source={source} />)}
  </div>;
}

export function SupportAtTransfer({ support }: { support?: ManualSupportSummary | null }) {
  if (!support) return null;
  const groups = [["Offered", support.offered], ["Tried", support.attempted],
    ["Skipped", support.skipped], ["Resolved the issue", support.resolved]] as const;
  return <section className="manual-summary" aria-label="Troubleshooting at transfer">
    <h3>Troubleshooting at transfer</h3>
    <p>{support.model_id || "Model unidentified"} · {support.status.replaceAll("_", " ")}</p>
    {support.question && <p>{support.question}</p>}
    <dl>{groups.map(([label, steps]) => <div key={label}><dt>{label}</dt>
      <dd>{steps.length ? <ul>{steps.map(step => <li key={step.step_id}>{step.step_text}</li>)}</ul> : "None recorded"}</dd>
    </div>)}</dl>
    <ManualSources sources={support.sources} />
    {support.previous_cases?.length ? <details>
      <summary>Earlier troubleshooting ({support.previous_cases.length})</summary>
      {support.previous_cases.map((previous, index) =>
        <SupportAtTransfer key={index} support={previous} />)}
    </details> : null}
  </section>;
}
