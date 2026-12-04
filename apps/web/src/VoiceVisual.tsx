import { useEffect, useRef } from "react";

/** Cross-sections of a twisted ribbon. Microphone energy expands its envelope. */
export function VoiceVisual({ stream, phase, moving }: {
  stream: MediaStream | null; phase: string; moving: boolean;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const audio = stream ? new AudioContext() : null;
    const analyser = audio?.createAnalyser();
    if (audio && analyser && stream) {
      analyser.fftSize = 256;
      audio.createMediaStreamSource(stream).connect(analyser);
    }
    const bins = new Uint8Array(128);
    const motion = matchMedia("(prefers-reduced-motion: reduce)");
    let width = 1, height = 1, frame = 0, last = 0, time = 0, visible = true;
    function paint() {
      if (!ctx) return;
      ctx.clearRect(0, 0, width, height);
      let energy = 0;
      if (analyser) {
        analyser.getByteFrequencyData(bins);
        energy = bins.reduce((n, v) => n + v, 0) / bins.length / 100;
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
      void audio?.close();
    };
  }, [stream, phase, moving]);
  return <canvas ref={ref} className="signal-art" aria-hidden="true" />;
}
