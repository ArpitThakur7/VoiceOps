import { useState, type CSSProperties } from "react";

const paths = {
  wave: "M3 10v4m4-8v12m5-16v20m5-17v14m4-10v6",
  mic: "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0z M5 11v1a7 7 0 0 0 14 0v-1 M12 19v3m-4 0h8",
  chat: "M4 4h16v12H9l-5 4z M8 8h8m-8 4h5",
  chip: "M6 6h12v12H6z M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4 M10 10h4v4h-4z",
  sound: "M3 9h4l5-5v16l-5-5H3z M16 8q4 4 0 8m3-11q7 7 0 14",
  lock: "M6 10h12v11H6z M8 10V7a4 4 0 0 1 8 0v3 M12 14v3",
  clock: "M12 3a9 9 0 1 0 .1 0 M12 7v5l3 2",
  pause: "M8 5v14m8-14v14",
  play: "M7 4l12 8-12 8z",
  calendar: "M4 5h16v16H4z M4 10h16M8 3v4m8-4v4",
  layers: "M2 8l10-5 10 5-10 5z M2 12l10 5 10-5M2 16l10 5 10-5",
  inbox: "M3 13l3-9h12l3 9v7H3z M3 13h5l2 3h4l2-3h5",
  history: "M4 10a8 8 0 1 1 1 8M4 4v6h6M12 7v5l3 2",
  arrow: "M4 12h15m-6-6 6 6-6 6",
} as const;
export function Icon({ name, size = 18 }: { name: keyof typeof paths; size?: number }) {
  return <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none"
    stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}

const stages = [
  { key: "stt", name: "Speech recognition", icon: "mic", device: "CPU", detail: "Whisper transcribes the caller’s finalized speech into the text used for the next turn." },
  { key: "llm", name: "Language model", icon: "chip", device: "GPU", detail: "Qwen interprets the request and selects service tools. VoiceOps validates the arguments and checks booking consent." },
  { key: "tts", name: "Speech synthesis", icon: "sound", device: "CPU", detail: "Kokoro turns the reply into audio. The studio plays it over WebRTC and stops stale audio when the caller interrupts." },
] as const;

export function Pipeline({ models }: { models: Record<string, string> }) {
  const [position, setPosition] = useState(0);
  const [flipped, setFlipped] = useState(false);
  const selected = ((position % stages.length) + stages.length) % stages.length;
  function rotate(delta: number) {
    setFlipped(false);
    setPosition(p => p + delta);
  }
  return <section className="pipeline" aria-label="Local inference pipeline">
    <div className="section-title"><h2>Inference pipeline</h2><span className="mono">3 LOCAL MODELS</span></div>
    <div className="model-explorer">
      <div className="model-index" aria-label="Select a pipeline stage">
        {stages.map((stage, i) => <button type="button" key={stage.key} className={stage.key}
          aria-pressed={selected === i} onClick={() => rotate((i - selected + 4) % 3 - 1)}>
          <span className="stage-icon"><Icon name={stage.icon}/></span>{stage.name}
        </button>)}
      </div>
      <div className="model-viewport">
        <div className="model-drum" style={{ "--angle": (-position * 120) + "deg" } as CSSProperties}>
          {stages.map((stage, i) => <div className="model-slot" key={stage.key} inert={selected !== i} aria-hidden={selected !== i}
            style={{ "--slot": (i * 120) + "deg" } as CSSProperties}>
            <button type="button" className="model-flip" data-flipped={selected === i && flipped}
              aria-label={flipped ? "Show model overview" : "Show model details"} aria-pressed={selected === i && flipped}
              aria-describedby={stage.key + (flipped ? "-detail" : "-model")}
              onClick={() => setFlipped(f => !f)}>
              <span className="model-side model-front" aria-hidden={flipped}>
                <span className="mono">{stage.device} · {stage.name}</span>
                <strong id={stage.key + "-model"}>{models[stage.key]}</strong><span className="flip-hint">Model details ↻</span>
                <span className="model-coil" aria-hidden="true">{Array.from({length: 12}, (_, n) =>
                  <i key={n} style={{ "--n": n } as CSSProperties} />)}</span>
              </span>
              <span className="model-side model-back" aria-hidden={!flipped}>
                <strong>{stage.name}</strong><span id={stage.key + "-detail"}>{stage.detail}</span><span className="flip-hint">Model overview ↻</span>
              </span>
            </button>
          </div>)}
        </div>
      </div>
      <div className="model-pager">
        <button type="button" aria-label="Previous model" onClick={() => rotate(-1)}>←</button>
        <span aria-live="polite">{selected + 1} / {stages.length}<span className="sr-only"> · {stages[selected].name}</span></span>
        <button type="button" aria-label="Next model" onClick={() => rotate(1)}>→</button>
      </div>
    </div>
  </section>;
}
