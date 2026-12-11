import { useEffect, useRef } from "react";

function drawOrbit(ctx: CanvasRenderingContext2D, width: number, height: number, time: number, energy: number) {
  const radius = Math.min(width * .24, height * .51);
  const tilt = .46 + .11 * Math.sin(time * .64);
  const tube = .25 + Math.min(.16, energy * .24);
  ctx.save();
  ctx.translate(width / 2, height / 2);
  ctx.rotate(-.16);
  ctx.lineWidth = 1;
  for (let ring = 0; ring < 80; ring++) {
    const a = ring * Math.PI / 40 + time * .14;
    const front = (Math.sin(a) + 1) / 2;
    ctx.strokeStyle = front > .45 ? "#ffb69a" : "#da6677";
    ctx.globalAlpha = .27 + front * .55;
    ctx.beginPath();
    for (let j = 0; j <= 40; j++) {
      const b = j * Math.PI / 20;
      const r = 1 + tube * Math.cos(b);
      const x = radius * r * Math.cos(a) * 1.65;
      const y = radius * (r * Math.sin(a) * tilt + tube * Math.sin(b));
      if (j) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    }
    ctx.stroke();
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

function readEnergy(analyser: AnalyserNode | null, bins: Uint8Array<ArrayBuffer>): number {
  if (!analyser) return 0;
  analyser.getByteFrequencyData(bins);
  return bins.reduce((sum, value) => sum + value, 0) / bins.length / 100;
}

export function VoiceVisual({ stream, remoteStream, phase, moving, visual, onMicLevel }: {
  stream: MediaStream | null; remoteStream?: MediaStream | null; phase: string; moving: boolean; visual: "ribbon" | "orbit";
  onMicLevel?: (level: number) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const microphone = useRef<AnalyserNode | null>(null);
  const remote = useRef<AnalyserNode | null>(null);
  const micCallback = useRef(onMicLevel);
  micCallback.current = onMicLevel;
  useEffect(() => attachAnalyser(stream, microphone), [stream]);
  useEffect(() => attachAnalyser(remoteStream, remote), [remoteStream]);
  useEffect(() => {
    if (!stream) { micCallback.current?.(0); return; }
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
    return () => { window.clearInterval(timer); micCallback.current?.(0); };
  }, [stream]);
  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const bins = new Uint8Array(128);
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    let width = 1, height = 1, frame = 0, last = 0, time = 0, visible = true;
    function paint() {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      const micEnergy = readEnergy(microphone.current, bins);
      const botEnergy = readEnergy(remote.current, bins);
      let energy = phase === "speaking" ? Math.max(botEnergy, micEnergy * 0.4) : Math.max(micEnergy, botEnergy * 0.5);
      if (moving && !motion.matches) {
        if (phase === "speaking") energy = Math.max(energy, 0.24 + 0.12 * Math.abs(Math.sin(time * 5.2)));
        else if (phase === "thinking") energy = Math.max(energy, 0.14 + 0.08 * Math.sin(time * 3.4));
      }
      if (visual === "orbit") {
        drawOrbit(ctx, width, height, time, energy);
        return;
      }
      const amp = Math.min(height * .36, width * .115) * (1 + Math.min(.18, energy * .2));
      const tint = ctx.createLinearGradient(0, 0, width, 0);
      tint.addColorStop(0, "#a3304a");
      tint.addColorStop(.24, "#fc6570");
      tint.addColorStop(.49, "#ff9d86");
      tint.addColorStop(.72, "#ffb48d");
      tint.addColorStop(1, "#b54b54");
      ctx.strokeStyle = tint;
      ctx.lineWidth = .95;
      const count = 78;
      for (let band = 0; band < count; band++) {
        const angle = band / count * Math.PI * 2;
        ctx.globalAlpha = .32 + .48 * (.5 + .5 * Math.sin(angle));
        ctx.beginPath();
        for (let i = 0; i <= 205; i++) {
          const u = i / 205;
          const envelope = Math.sin(Math.PI * u) ** .82;
          const twist = angle + u * 7.5 + .19 * Math.sin(time + u * 5);
          const center = .58 * Math.sin(u * 8.6 - 2.4 + .17 * Math.sin(time));
          const fold = Math.cos(twist) * (.57 + .24 * Math.cos(u * 9 + time * .21));
          const x = width * (.018 + .964 * u) + amp * .42 * envelope * Math.sin(twist);
          const y = height * .52 + amp * envelope * (center + fold + .48 * Math.sin(twist + u * 8));
          if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
        }
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    }
    function animate(now: number) {
      if (!last || now - last >= 40) {
        time += last ? Math.min(now - last, 100) * (phase === "speaking" ? .0014 : .00055) : 0;
        last = now;
        paint();
      }
      frame = requestAnimationFrame(animate);
    }
    function sync() {
      cancelAnimationFrame(frame);
      last = 0;
      paint();
      if (moving && visible && !document.hidden && !motion.matches) frame = requestAnimationFrame(animate);
    }
    const resize = new ResizeObserver(() => {
      width = canvas.clientWidth; height = canvas.clientHeight;
      const scale = Math.min(devicePixelRatio || 1, 2);
      canvas.width = Math.round(width * scale); canvas.height = Math.round(height * scale);
      ctx.setTransform(scale, 0, 0, scale, 0, 0);
      sync();
    });
    const observer = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; sync(); });
    resize.observe(canvas); observer.observe(canvas);
    motion.addEventListener("change", sync);
    document.addEventListener("visibilitychange", sync);
    return () => {
      cancelAnimationFrame(frame); resize.disconnect(); observer.disconnect();
      motion.removeEventListener("change", sync);
      document.removeEventListener("visibilitychange", sync);
    };
  }, [visual, phase, moving]);
  return <canvas ref={ref} className="signal-art" aria-hidden="true" />;
}
