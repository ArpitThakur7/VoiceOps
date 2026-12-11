import { useEffect, useRef, type RefObject } from "react";

export type VisualStyle = "ribbon" | "orbit" | "aurora";

type Bands = {
  energy: number;
  low: number;
  mid: number;
  high: number;
};

type Mote = {
  x: number;
  y: number;
  vx: number;
  vy: number;
  size: number;
  phase: number;
};

function createMotes(count: number): Mote[] {
  return Array.from({ length: count }, (_, i) => ({
    x: ((i * 73) % 100) / 100,
    y: ((i * 41 + 17) % 100) / 100,
    vx: ((i % 7) - 3) * 0.00018,
    vy: -0.00035 - (i % 5) * 0.00012,
    size: 1.1 + (i % 3) * 0.65,
    phase: i * 0.7,
  }));
}

function drawMotes(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  energy: number,
  phase: string,
  motes: Mote[],
  animated: boolean,
) {
  const boost = 1 + energy * 3.8;
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  for (const mote of motes) {
    if (animated) {
      mote.x = (mote.x + mote.vx * boost + 1) % 1;
      mote.y = (mote.y + mote.vy * boost + 1) % 1;
    }
    const twinkle = 0.45 + 0.55 * Math.sin(time * 2.8 + mote.phase);
    const alpha = Math.min(0.75, (0.09 + energy * 0.45) * twinkle);
    if (alpha < 0.03) continue;
    ctx.fillStyle =
      phase === "listening"
        ? `rgba(155, 232, 208, ${alpha})`
        : phase === "thinking"
          ? `rgba(248, 215, 150, ${alpha})`
          : `rgba(255, 190, 155, ${alpha})`;
    ctx.beginPath();
    ctx.arc(mote.x * width, mote.y * height, mote.size * (1 + energy * 0.7), 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function drawCorona(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  energy: number,
  phase: string,
) {
  if (energy < 0.04) return;
  const cx = width * 0.5;
  const cy = height * 0.54;
  const radius = Math.max(width, height) * (0.28 + Math.min(0.24, energy * 0.35));
  const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
  const color =
    phase === "listening"
      ? `rgba(124, 213, 185, ${Math.min(0.22, energy * 0.28)})`
      : phase === "thinking"
        ? `rgba(248, 200, 110, ${Math.min(0.2, energy * 0.26)})`
        : `rgba(255, 134, 108, ${Math.min(0.28, energy * 0.34)})`;
  glow.addColorStop(0, color);
  glow.addColorStop(0.55, "rgba(255, 140, 115, 0.04)");
  glow.addColorStop(1, "rgba(255, 140, 115, 0)");
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, width, height);
  ctx.restore();
}

function drawRibbon(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  bands: Bands,
) {
  const amp =
    Math.min(height * 0.36, width * 0.118) * (1 + Math.min(0.32, bands.energy * 0.42));
  const ripple = Math.min(0.35, bands.mid * 0.42 + bands.high * 0.25);
  const tint = ctx.createLinearGradient(0, 0, width, 0);
  tint.addColorStop(0, "#a3304a");
  tint.addColorStop(0.24, "#fc6570");
  tint.addColorStop(0.49, "#ff9d86");
  tint.addColorStop(0.72, "#ffb48d");
  tint.addColorStop(1, "#b54b54");
  ctx.strokeStyle = tint;
  ctx.lineWidth = 0.95;
  const count = 82;
  for (let band = 0; band < count; band++) {
    const angle = (band / count) * Math.PI * 2;
    ctx.globalAlpha = 0.28 + 0.52 * (0.5 + 0.5 * Math.sin(angle));
    ctx.beginPath();
    for (let i = 0; i <= 205; i++) {
      const u = i / 205;
      const envelope = Math.sin(Math.PI * u) ** 0.82;
      const twist = angle + u * (7.5 + ripple * 1.4) + 0.21 * Math.sin(time + u * 5.2);
      const center =
        (0.58 + bands.low * 0.16) * Math.sin(u * 8.6 - 2.4 + 0.18 * Math.sin(time)) +
        ripple * 0.14 * Math.sin(u * 19 - time * 3.4);
      const fold = Math.cos(twist) * (0.57 + 0.24 * Math.cos(u * 9 + time * 0.24));
      const x = width * (0.018 + 0.964 * u) + amp * 0.42 * envelope * Math.sin(twist);
      const y = height * 0.52 + amp * envelope * (center + fold + 0.48 * Math.sin(twist + u * 8));
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    }
    ctx.stroke();
  }
  if (bands.energy > 0.08) {
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    ctx.strokeStyle = "#ffd6ba";
    ctx.lineWidth = 1.35 + bands.energy * 1.2;
    ctx.globalAlpha = Math.min(0.42, bands.energy * 0.48);
    for (let k = 0; k < 3; k++) {
      const phaseOffset = k * 2.1;
      ctx.beginPath();
      for (let i = 0; i <= 140; i++) {
        const u = i / 140;
        const env = Math.sin(Math.PI * u) ** 0.9;
        const y =
          height * 0.52 +
          amp *
            env *
            (0.62 * Math.sin(u * 9.2 - 2.2 + phaseOffset * 0.1 + time * 1.2) +
              ripple * 0.38 * Math.cos(u * 17 + time * 2.9 + phaseOffset));
        const x = width * (0.02 + 0.96 * u);
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.stroke();
    }
    ctx.restore();
  }
  ctx.globalAlpha = 1;
}

function drawOrbit(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  bands: Bands,
) {
  const radius = Math.min(width * 0.24, height * 0.51);
  const tilt = 0.46 + 0.12 * Math.sin(time * 0.72) + bands.low * 0.08;
  const tube = 0.24 + Math.min(0.22, bands.energy * 0.34);
  ctx.save();
  ctx.translate(width / 2, height / 2);

  if (bands.energy > 0.08) {
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (let r = 0; r < 3; r++) {
      const pulse = (time * 0.65 + r / 3) % 1;
      const ringR = radius * (0.95 + pulse * (0.95 + bands.energy * 0.6));
      ctx.strokeStyle = "#ffaa88";
      ctx.lineWidth = 1.2;
      ctx.globalAlpha = (1 - pulse) * Math.min(0.32, bands.energy * 0.36);
      ctx.beginPath();
      ctx.ellipse(0, 0, ringR * 1.62, ringR * 0.58, -0.16, 0, Math.PI * 2);
      ctx.stroke();
    }
    ctx.restore();
  }

  ctx.rotate(-0.16);
  ctx.lineWidth = 1;
  for (let ring = 0; ring < 84; ring++) {
    const a = (ring * Math.PI) / 42 + time * (0.16 + bands.mid * 0.08);
    const front = (Math.sin(a) + 1) / 2;
    ctx.strokeStyle = front > 0.52 ? "#ffd4b6" : front > 0.32 ? "#ff9f84" : "#d45d72";
    ctx.globalAlpha = 0.24 + front * (0.55 + Math.min(0.2, bands.energy * 0.22));
    ctx.beginPath();
    for (let j = 0; j <= 40; j++) {
      const b = (j * Math.PI) / 20;
      const r = 1 + tube * Math.cos(b) + bands.high * 0.06 * Math.sin(b * 3 + time * 4);
      const x = radius * r * Math.cos(a) * 1.65;
      const y = radius * (r * Math.sin(a) * tilt + tube * Math.sin(b));
      if (j) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    }
    ctx.stroke();
  }

  ctx.globalCompositeOperation = "lighter";
  for (let node = 0; node < 8; node++) {
    const theta = (node / 8) * Math.PI * 2 + time * (0.45 + bands.energy * 0.5);
    const nx = radius * 1.65 * Math.cos(theta);
    const ny = radius * tilt * Math.sin(theta);
    const depth = (Math.sin(theta) + 1) / 2;
    ctx.fillStyle = "#ffe2c6";
    ctx.globalAlpha = 0.18 + depth * (0.35 + bands.energy * 0.45);
    ctx.beginPath();
    ctx.arc(nx, ny, 1.8 + depth * 1.6 + bands.energy * 2.2, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function drawAurora(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  bands: Bands,
) {
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  const layers = [
    { color: "#ff7461", freq: 4.5, speed: 1.35, gain: 0.26 + bands.low * 0.35, yBias: 0.49 },
    { color: "#ffb48d", freq: 7.2, speed: -1.65, gain: 0.24 + bands.mid * 0.42, yBias: 0.51 },
    { color: "#8ee6cb", freq: 10.5, speed: 2.1, gain: 0.18 + bands.high * 0.45, yBias: 0.53 },
  ];
  for (const layer of layers) {
    const span = height * layer.gain;
    const grad = ctx.createLinearGradient(0, height * 0.15, 0, height * 0.85);
    grad.addColorStop(0, "transparent");
    grad.addColorStop(0.5, layer.color);
    grad.addColorStop(1, "transparent");
    ctx.strokeStyle = grad;
    ctx.lineWidth = 1.6;
    for (let strand = 0; strand < 14; strand++) {
      const offset = strand * 0.28;
      ctx.globalAlpha = 0.08 + (1 - strand / 14) * (0.14 + bands.energy * 0.22);
      ctx.beginPath();
      for (let i = 0; i <= 140; i++) {
        const u = i / 140;
        const env = Math.sin(Math.PI * u) ** 0.85;
        const wave =
          Math.sin(u * layer.freq + time * layer.speed + offset) * 0.65 +
          Math.cos(u * (layer.freq * 1.8) - time * 1.1 + offset) * 0.35;
        const x = width * (0.02 + 0.96 * u);
        const y = height * layer.yBias + span * env * wave;
        if (i) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.stroke();
    }
  }
  ctx.restore();
}

function attachAnalyser(
  stream: MediaStream | null | undefined,
  target: { current: AnalyserNode | null },
) {
  if (!stream) return;
  const audio = new AudioContext();
  const analyser = audio.createAnalyser();
  analyser.fftSize = 256;
  audio.createMediaStreamSource(stream).connect(analyser);
  void audio.resume().catch(() => {});
  target.current = analyser;
  return () => {
    target.current = null;
    void audio.close();
  };
}

function readBands(analyser: AnalyserNode | null, bins: Uint8Array<ArrayBuffer>): Bands {
  if (!analyser) return { energy: 0, low: 0, mid: 0, high: 0 };
  analyser.getByteFrequencyData(bins);
  let total = 0;
  let low = 0;
  let mid = 0;
  let high = 0;
  for (let i = 0; i < bins.length; i++) {
    const v = bins[i];
    total += v;
    if (i < 12) low += v;
    else if (i < 44) mid += v;
    else high += v;
  }
  return {
    energy: total / bins.length / 96,
    low: low / 12 / 140,
    mid: mid / 32 / 115,
    high: high / (bins.length - 44) / 90,
  };
}

export function VoiceVisual({
  stream,
  remoteStream,
  phase,
  moving,
  visual,
  onMicLevel,
  energyTarget,
}: {
  stream: MediaStream | null;
  remoteStream?: MediaStream | null;
  phase: string;
  moving: boolean;
  visual: VisualStyle;
  onMicLevel?: (level: number) => void;
  energyTarget?: RefObject<HTMLElement | null>;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const microphone = useRef<AnalyserNode | null>(null);
  const remote = useRef<AnalyserNode | null>(null);
  const micCallback = useRef(onMicLevel);
  micCallback.current = onMicLevel;
  const targetRef = useRef(energyTarget);
  targetRef.current = energyTarget;

  useEffect(() => attachAnalyser(stream, microphone), [stream]);
  useEffect(() => attachAnalyser(remoteStream, remote), [remoteStream]);
  useEffect(() => {
    if (!stream) {
      micCallback.current?.(0);
      return;
    }
    const timeBins = new Uint8Array(128);
    const timer = window.setInterval(() => {
      const analyser = microphone.current;
      if (!analyser) return;
      analyser.getByteTimeDomainData(timeBins);
      let peak = 0;
      for (let i = 0; i < timeBins.length; i++) {
        const dev = Math.abs(timeBins[i] - 128);
        if (dev > peak) peak = dev;
      }
      micCallback.current?.(Math.min(100, Math.round((peak / 48) * 100)));
    }, 120);
    return () => {
      window.clearInterval(timer);
      micCallback.current?.(0);
    };
  }, [stream]);

  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const bins = new Uint8Array(128);
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    const motes = createMotes(28);
    let width = 1;
    let height = 1;
    let frame = 0;
    let last = 0;
    let time = 0;
    let visible = true;
    const smooth: Bands = { energy: 0, low: 0, mid: 0, high: 0 };

    function publishEnergy(value: number) {
      targetRef.current?.current?.style.setProperty("--voice-energy", value.toFixed(3));
    }

    function paint(animated: boolean) {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      const micBands = readBands(microphone.current, bins);
      const botBands = readBands(remote.current, bins);
      const activeBands =
        phase === "speaking"
          ? {
              energy: Math.max(botBands.energy, micBands.energy * 0.35),
              low: Math.max(botBands.low, micBands.low * 0.35),
              mid: Math.max(botBands.mid, micBands.mid * 0.35),
              high: Math.max(botBands.high, micBands.high * 0.35),
            }
          : {
              energy: Math.max(micBands.energy, botBands.energy * 0.5),
              low: Math.max(micBands.low, botBands.low * 0.5),
              mid: Math.max(micBands.mid, botBands.mid * 0.5),
              high: Math.max(micBands.high, botBands.high * 0.5),
            };
      if (moving && !motion.matches) {
        if (phase === "speaking") {
          activeBands.energy = Math.max(
            activeBands.energy,
            0.22 + 0.12 * Math.abs(Math.sin(time * 5.2)),
          );
          activeBands.mid = Math.max(activeBands.mid, 0.2 + 0.1 * Math.cos(time * 4.1));
        } else if (phase === "thinking") {
          activeBands.energy = Math.max(activeBands.energy, 0.12 + 0.07 * Math.sin(time * 3.4));
        }
      }
      const lerp = animated ? 0.28 : 1;
      smooth.energy += (activeBands.energy - smooth.energy) * lerp;
      smooth.low += (activeBands.low - smooth.low) * lerp;
      smooth.mid += (activeBands.mid - smooth.mid) * lerp;
      smooth.high += (activeBands.high - smooth.high) * lerp;

      publishEnergy(moving && !motion.matches ? Math.min(1, smooth.energy * 1.45) : 0);
      drawCorona(ctx, width, height, smooth.energy, phase);
      if (visual === "orbit") {
        drawOrbit(ctx, width, height, time, smooth);
      } else if (visual === "aurora") {
        drawAurora(ctx, width, height, time, smooth);
      } else {
        drawRibbon(ctx, width, height, time, smooth);
      }
      drawMotes(ctx, width, height, time, smooth.energy, phase, motes, animated);
    }

    function animate(now: number) {
      if (!last || now - last >= 22) {
        const dt = last ? Math.min(now - last, 100) : 0;
        const speed = phase === "speaking" ? 0.0017 : phase === "thinking" ? 0.001 : 0.0006;
        time += dt * speed;
        last = now;
        paint(true);
      }
      frame = requestAnimationFrame(animate);
    }

    function sync() {
      cancelAnimationFrame(frame);
      last = 0;
      paint(false);
      if (moving && visible && !document.hidden && !motion.matches) {
        frame = requestAnimationFrame(animate);
      } else {
        publishEnergy(0);
      }
    }

    const resize = new ResizeObserver(() => {
      width = canvas.clientWidth;
      height = canvas.clientHeight;
      const scale = Math.min(devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(height * scale);
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      sync();
    });
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    resize.observe(canvas);
    observer.observe(canvas);
    motion.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      cancelAnimationFrame(frame);
      resize.disconnect();
      observer.disconnect();
      motion.removeEventListener("change", sync);
      document.removeEventListener("visibilitychange", sync);
      publishEnergy(0);
    };
  }, [visual, phase, moving]);

  return <canvas ref={ref} className="signal-art" aria-hidden="true" />;
}
