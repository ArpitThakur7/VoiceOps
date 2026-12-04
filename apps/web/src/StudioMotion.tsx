import { useRef, type PointerEvent } from "react";
import type { VoiceEvent } from "./voice";
import { Icon } from "./StudioGraphics";

export function StudioHeading() {
  const lens = useRef<HTMLSpanElement>(null);
  function track(event: PointerEvent<HTMLDivElement>) {
    if (!lens.current || event.pointerType === "touch") return;
    const box = event.currentTarget.getBoundingClientRect();
    lens.current.style.setProperty("--x", (event.clientX - box.left) + "px");
    lens.current.style.setProperty("--y", (event.clientY - box.top) + "px");
  }
  return <div className="page-heading" onPointerMove={track}>
    <span className="liquid-lens" ref={lens} aria-hidden="true"><i /></span>
    <div><h1><span className="title-reveal">Voice studio<span className="title-period">.</span></span></h1>
      <p>Run a local voice session and follow the conversation in real time.</p></div>
    <span className="local-label"><Icon name="lock" size={14}/> On-device inference</span>
  </div>;
}

export const emptyTurn = { id: -1, input: false, transcript: false, response: false, audio: false };

export function observeTurn(previous: typeof emptyTurn, event: VoiceEvent) {
  if (event.event === "user_started") return { ...emptyTurn, input: true };
  if (event.event === "transcript") return { ...emptyTurn, input: true, transcript: true, id: event.turn_id ?? -1 };
  if (!previous.transcript || previous.id !== event.turn_id) return previous;
  if (event.event === "response_started") return { ...previous, response: true };
  if (event.event === "bot_started") return { ...previous, audio: true };
  return previous;
}

export function TurnProgress({ turn }: { turn: typeof emptyTurn }) {
  const steps = [["Input", turn.input], ["Transcript", turn.transcript], ["Response", turn.response], ["Audio", turn.audio]] as const;
  return <ol className="turn-progress" aria-label="Latest caller turn">
    {steps.map(([label, seen]) => <li key={label} data-seen={seen}><i aria-hidden="true" />{label}
      <span className="sr-only">{seen ? " observed" : " pending"}</span></li>)}
  </ol>;
}

/** Sample the visible waveform before ending the session, then release its pixels. */
export function disperseRibbon(field: HTMLElement | null) {
  if (!field || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const source = field.querySelector<HTMLCanvasElement>(".signal-art");
  const ctx = source?.getContext("2d");
  if (!source || !ctx || !source.width || !source.height) return;
  const overlay = document.createElement("canvas");
  overlay.className = "signal-dust";
  overlay.setAttribute("aria-hidden", "true");
  overlay.width = source.width;
  overlay.height = source.height;
  const painter = overlay.getContext("2d");
  if (!painter) return;
  const { width, height } = overlay;
  const pixels = ctx.getImageData(0, 0, width, height).data;
  const grains: { x: number; y: number; dx: number; dy: number; color: string }[] = [];
  const stride = Math.max(4, Math.round(width / 140));
  for (let y = 0; y < height; y += stride) {
    for (let x = 0; x < width; x += stride) {
      const offset = (y * width + x) * 4;
      if (pixels[offset + 3] < 18) continue;
      grains.push({ x, y, dx: (x / width - .45) * width * .2, dy: -height * (.12 + Math.random() * .55),
        color: `rgb(${pixels[offset]} ${pixels[offset+1]} ${pixels[offset+2]})` });
    }
  }
  if (!grains.length) return;
  field.append(overlay);
  const start = performance.now();
  const duration = 720;
  const fade = source.animate([{ opacity: .12 }, { opacity: .12, offset: .48 }, { opacity: 1 }], duration);
  function draw(now: number) {
    const t = Math.min(1, (now - start) / duration);
    if (t >= 1 || !overlay.isConnected || document.hidden || matchMedia("(prefers-reduced-motion: reduce)").matches
        || field?.closest('[data-motion="off"]')) { overlay.remove(); fade.cancel(); return; }
    painter!.clearRect(0, 0, width, height);
    painter!.globalAlpha = 1 - t;
    for (const grain of grains) {
      painter!.fillStyle = grain.color;
      painter!.fillRect(grain.x + grain.dx * t, grain.y + grain.dy * t * t, stride * .6, stride * .6);
    }
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
}
