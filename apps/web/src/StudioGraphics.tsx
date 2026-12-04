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

export function Pipeline({ models }: { models: Record<string, string> }) {
  const stages = [
    { key: "stt", name: "Speech recognition", icon: "mic", device: "CPU" },
    { key: "llm", name: "Language model", icon: "chip", device: "GPU" },
    { key: "tts", name: "Speech synthesis", icon: "sound", device: "CPU" },
  ] as const;
  return <section className="pipeline" aria-label="Local inference pipeline">
    <div className="section-title"><h2>Inference pipeline</h2><span className="mono">3 LOCAL MODELS</span></div>
    <div className="stages">{stages.map(stage => <article key={stage.key} className={"stage " + stage.key}>
      <div className="stage-top"><span className="stage-icon"><Icon name={stage.icon} size={19} /></span>
        <span className="device">{stage.device}</span></div>
      <p>{stage.name}</p><strong>{models[stage.key]}</strong>
    </article>)}</div>
  </section>;
}
