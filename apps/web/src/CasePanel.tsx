import { useEffect, useState } from "react";
import type { VoiceConnection, ManualSupportSummary } from "./voice";
import { ManualSources } from "./ManualSources";

type CaseRow = { id: string; model_id: string | null; appliance: string | null; question: string; status: string };
type CaseDetail = { id: string; facts: ManualSupportSummary;
  events: {version: number; recorded_at: string; session_id: string; action: string}[];
  visits: {id: string; status: string; starts_at: string; brief: ManualSupportSummary}[] };

export function LabelPhoto({connection}: {connection: VoiceConnection}) {
  const [notice,setNotice] = useState("");
  const [busy,setBusy] = useState(false);
  return <div className="handoff-request"><label>Read a label or control-panel photo on this PC
    <input type="file" accept="image/jpeg,image/png" disabled={busy} onChange={async event => {
      const file = event.target.files?.[0];
      event.target.value = "";
      if (!file) return;
      if (file.size > 5*1024*1024) { setNotice("Choose a JPEG or PNG smaller than 5 MB."); return; }
      setBusy(true); setNotice("Reading the photo…");
      try {
        const label = await connection.readLabel(file);
        const reading = [label.model_id, label.error_code].filter(Boolean).join(" · ");
        setNotice(`Read ${reading}. If correct, say “Use that photo.”`);
      } catch (error) {setNotice(error instanceof Error ? error.message : "Could not read the label.");}
      finally {setBusy(false);}
    }}/></label><p role="status">{notice}</p></div>;
}

export function CasePanel({connection}: {connection: VoiceConnection | null}) {
  const [open,setOpen] = useState(false);
  const [generation,refresh] = useState(0);
  const [rows,setRows] = useState<CaseRow[]>([]);
  const [selected,select] = useState("");
  const [detail,setDetail] = useState<CaseDetail|null>(null);
  const [error,setError] = useState("");
  const [notice,setNotice] = useState("");
  useEffect(() => {
    if (!open) return;
    const abort = new AbortController();
    async function load() {
      try {
        setError("");
        const response = await fetch("/api/cases", {signal:abort.signal});
        if (!response.ok) throw new Error();
        const {cases} = await response.json();
        setRows(cases);
        const id = selected || cases[0]?.id;
        if (!id) {setDetail(null); return;}
        const found = await fetch("/api/cases/"+encodeURIComponent(id), {signal:abort.signal});
        if (!found.ok) throw new Error();
        const next = await found.json();
        if (!abort.signal.aborted) setDetail(next);
      } catch {if (!abort.signal.aborted) setError("Could not load case history. Refresh to retry.");}
    }
    void load(); return () => abort.abort();
  },[open,selected,generation]);
  return <details className="booking-panel replay" onToggle={e=>setOpen(e.currentTarget.open)}>
    <summary>Support cases</summary>
    {open && <><p>To resume a call, say “Continue my dishwasher case.”</p>
      <button className="secondary" onClick={()=>refresh(n=>n+1)}>Refresh cases</button>
      {error && <p role="alert">{error}</p>}
      {rows.length ? <label>Saved case<select value={selected || rows[0].id} onChange={e=>{setDetail(null);select(e.target.value);}}>
        {rows.map(r=><option key={r.id} value={r.id}>{r.model_id || r.appliance || "Appliance"} · {r.question} · {r.id.slice(0,8)}</option>)}
      </select></label> : <p>No saved cases yet.</p>}
      {detail && <article className="replay-entry"><h3>{detail.facts.model_id || "Appliance case"}</h3>
        {connection && !["resolved","closed"].includes(detail.facts.status) &&
          <button className="secondary" onClick={async()=>{
            try {setNotice(await connection.resumeCase(detail.id)); refresh(n=>n+1);}
            catch(e) {setNotice(e instanceof Error ? e.message : "Could not resume this case.");}
          }}>Continue this case in the call</button>}
        {connection && notice && <p role="status">{notice}</p>}
        <p>{detail.facts.question}</p><p>{detail.facts.status.replaceAll("_"," ")} · {detail.facts.attempted.length} steps reported tried</p>
        <ManualSources sources={detail.facts.sources}/>
        <h4>Case timeline</h4><ol>{detail.events.map(e=><li key={e.version}>{e.action} · {new Date(e.recorded_at).toLocaleString()} · Call {e.session_id.slice(0,8)}</li>)}</ol>
        {detail.visits.map(v=><section key={v.id}><h4>Technician brief · {v.status} visit</h4>
          <p>{new Date(v.starts_at).toLocaleString()} · {v.brief.model_id}</p><p>{v.brief.question}</p>
          <p>Reported tried: {v.brief.attempted.map(s=>s.step_text).join(" ") || "None recorded"}</p>
          <ManualSources sources={v.brief.sources}/></section>)}
      </article>}</>}
  </details>;
}
