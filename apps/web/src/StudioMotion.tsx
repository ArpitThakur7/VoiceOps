import { useRef, type PointerEvent } from "react";
import type { VoiceEvent } from "./voice";
import { Icon } from "./StudioGraphics";
import { computeCardTilt } from "./spatial3d";

/** Returns lightweight pointer handlers driving --tilt-x / --tilt-y / --glare-x / --glare-y CSS vars. */
export function tilt3DProps(maxDeg = 2.2) {
  return {
    onPointerMove(event: PointerEvent<HTMLElement>) {
      if (event.pointerType === "touch") return;
      const el = event.currentTarget;
      if (el.closest('[data-motion="off"]')) return;
      const rect = el.getBoundingClientRect();
      const tilt = computeCardTilt(
        event.clientX - rect.left,
        event.clientY - rect.top,
        rect.width,
        rect.height,
        maxDeg,
      );
      el.style.setProperty("--tilt-x", `${tilt.rotateX}deg`);
      el.style.setProperty("--tilt-y", `${tilt.rotateY}deg`);
      el.style.setProperty("--glare-x", `${tilt.glareX}%`);
      el.style.setProperty("--glare-y", `${tilt.glareY}%`);
    },
    onPointerLeave(event: PointerEvent<HTMLElement>) {
      const el = event.currentTarget;
      el.style.setProperty("--tilt-x", "0deg");
      el.style.setProperty("--tilt-y", "0deg");
      el.style.setProperty("--glare-x", "50%");
      el.style.setProperty("--glare-y", "50%");
    },
  };
}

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

/** Sample the visible waveform before ending the session, then release glowing embers. */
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
  const grains: {
    x: number;
    y: number;
    dx: number;
    dy: number;
    size: number;
    phase: number;
    color: string;
  }[] = [];
  const stride = Math.max(4, Math.round(width / 148));
  for (let y = 0; y < height; y += stride) {
    for (let x = 0; x < width; x += stride) {
      const offset = (y * width + x) * 4;
      if (pixels[offset + 3] < 18) continue;
      const spread = (x / width - 0.5) * width * (0.28 + Math.random() * 0.16);
      const lift = -height * (0.14 + Math.random() * 0.62);
      grains.push({
        x,
        y,
        dx: spread,
        dy: lift,
        size: stride * (0.45 + Math.random() * 0.55),
        phase: Math.random() * Math.PI * 2,
        color: `rgb(${pixels[offset]} ${pixels[offset + 1]} ${pixels[offset + 2]})`,
      });
    }
  }
  if (!grains.length) return;
  field.append(overlay);
  const start = performance.now();
  const duration = 840;
  const fade = source.animate([{ opacity: 0.1 }, { opacity: 0.1, offset: 0.52 }, { opacity: 1 }], duration);
  function draw(now: number) {
    const t = Math.min(1, (now - start) / duration);
    if (
      t >= 1 ||
      !overlay.isConnected ||
      document.hidden ||
      matchMedia("(prefers-reduced-motion: reduce)").matches ||
      field?.closest('[data-motion="off"]')
    ) {
      overlay.remove();
      fade.cancel();
      return;
    }
    const ease = 1 - (1 - t) * (1 - t);
    painter!.clearRect(0, 0, width, height);
    painter!.save();
    painter!.globalCompositeOperation = "lighter";
    for (const grain of grains) {
      const shimmer = 0.65 + 0.35 * Math.sin(t * 14 + grain.phase);
      painter!.globalAlpha = (1 - t) * shimmer;
      painter!.fillStyle = grain.color;
      const px = grain.x + grain.dx * ease + Math.sin(t * 6 + grain.phase) * 4;
      const py = grain.y + grain.dy * ease;
      painter!.beginPath();
      painter!.arc(px, py, grain.size * (1 - t * 0.35), 0, Math.PI * 2);
      painter!.fill();
    }
    painter!.restore();
    requestAnimationFrame(draw);
  }
  requestAnimationFrame(draw);
}
