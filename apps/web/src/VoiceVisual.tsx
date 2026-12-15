import {
  useEffect,
  useRef,
  useState,
  type PointerEvent as ReactPointerEvent,
  type RefObject,
} from "react";
import {
  PIPELINE_STAGES_3D,
  computeOrbitPoint,
  fibonacciSpherePoints,
  pickNearestNode,
  project3D,
  type PipelineStageSpec,
} from "./spatial3d";

export type VisualStyle = "core3d" | "ribbon" | "orbit" | "aurora";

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

type Shockwave = {
  age: number;
  color: string;
};

type ProjectedSatellite = {
  key: string;
  spec: PipelineStageSpec;
  sx: number;
  sy: number;
  z: number;
  scale: number;
  depth: number;
};

type CameraState = {
  yaw: number;
  pitch: number;
  vx: number;
  vy: number;
  zoom: number;
  simTime: number;
  dragging: boolean;
  pointerId: number | null;
  downX: number;
  downY: number;
  lastX: number;
  lastY: number;
  pointerX: number;
  pointerY: number;
  pointerInside: boolean;
  hoveredKey: string | null;
  satellites: ProjectedSatellite[];
  shockwaves: Shockwave[];
};

const SPHERE_VERTICES = fibonacciSpherePoints(144);
const CORE_EDGES: readonly [number, number][] = (() => {
  const edges: [number, number][] = [];
  for (let i = 0; i < SPHERE_VERTICES.length; i++) {
    const a = SPHERE_VERTICES[i];
    for (let j = i + 1; j < SPHERE_VERTICES.length; j++) {
      const b = SPHERE_VERTICES[j];
      const d2 = (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2;
      if (d2 < 0.145) {
        edges.push([i, j]);
      }
    }
  }
  return edges;
})();

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

function phaseRgb(phase: string): { main: string; glow: string; soft: string } {
  if (phase === "listening") {
    return { main: "110, 232, 198", glow: "#6ee8c6", soft: "#2f8b75" };
  }
  if (phase === "thinking") {
    return { main: "248, 206, 120", glow: "#f8ce78", soft: "#9e742d" };
  }
  if (phase === "speaking") {
    return { main: "255, 134, 108", glow: "#ff866c", soft: "#b94a3f" };
  }
  return { main: "228, 178, 162", glow: "#f0bca8", soft: "#647292" };
}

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
  if (energy < 0.03) return;
  const cx = width * 0.5;
  const cy = height * 0.5;
  const radius = Math.max(width, height) * (0.28 + Math.min(0.24, energy * 0.35));
  const glow = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
  const { main } = phaseRgb(phase);
  glow.addColorStop(0, `rgba(${main}, ${Math.min(0.3, energy * 0.36)})`);
  glow.addColorStop(0.55, "rgba(255, 140, 115, 0.04)");
  glow.addColorStop(1, "rgba(255, 140, 115, 0)");
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, width, height);
  ctx.restore();
}

function drawCore3D(
  ctx: CanvasRenderingContext2D,
  width: number,
  height: number,
  time: number,
  bands: Bands,
  phase: string,
  camera: CameraState,
  selectedKey: string | null,
) {
  const cx = width * 0.5;
  const cy = height * 0.48;
  const baseRadius = Math.min(width * 0.25, height * 0.36) * camera.zoom;
  const fov = 4.1;
  const palette = phaseRgb(phase);

  // Subtle 3D equatorial perspective grid beneath the voice orb
  ctx.save();
  ctx.strokeStyle = "rgba(182, 202, 232, 0.1)";
  ctx.lineWidth = 1;
  for (const ringRadius of [1.22, 1.66]) {
    ctx.beginPath();
    for (let i = 0; i <= 48; i++) {
      const angle = (i / 48) * Math.PI * 2;
      const p = project3D(
        {
          x: Math.cos(angle) * ringRadius,
          y: 0.72,
          z: Math.sin(angle) * ringRadius,
        },
        camera.yaw * 0.35,
        camera.pitch * 0.45 + 0.16,
        fov,
        cx,
        cy,
        baseRadius,
      );
      if (i) ctx.lineTo(p.sx, p.sy);
      else ctx.moveTo(p.sx, p.sy);
    }
    ctx.stroke();
  }
  ctx.restore();

  // Tilted 3D gyroscope orbital tracks matching satellite stage planes
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  const ringPlanes = [
    { radius: 1.44, inclination: 0.36, color: "82, 229, 193", phaseShift: time * 0.18 },
    { radius: 1.56, inclination: -0.46, color: "255, 189, 89", phaseShift: -time * 0.14 },
    { radius: 1.66, inclination: 0.16, color: "255, 107, 88", phaseShift: time * 0.11 },
  ];
  for (const plane of ringPlanes) {
    const cosInc = Math.cos(plane.inclination);
    const sinInc = Math.sin(plane.inclination);
    ctx.strokeStyle = `rgba(${plane.color}, ${0.15 + Math.min(0.24, bands.energy * 0.25)})`;
    ctx.lineWidth = 1.1;
    ctx.beginPath();
    for (let i = 0; i <= 72; i++) {
      const a = (i / 72) * Math.PI * 2 + plane.phaseShift;
      const lx = Math.cos(a) * plane.radius;
      const lz = Math.sin(a) * plane.radius;
      const p = project3D(
        { x: lx, y: lz * sinInc, z: lz * cosInc },
        camera.yaw,
        camera.pitch,
        fov,
        cx,
        cy,
        baseRadius,
      );
      if (i) ctx.lineTo(p.sx, p.sy);
      else ctx.moveTo(p.sx, p.sy);
    }
    ctx.stroke();
  }
  ctx.restore();

  // Shockwaves emitted on barge-in or assistant reply phase transitions
  if (camera.shockwaves.length > 0) {
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (const wave of camera.shockwaves) {
      const progress = clamp(wave.age / 1.1, 0, 1);
      const radiusFactor = 0.85 + progress * 1.45;
      const alpha = (1 - progress) * 0.45;
      ctx.strokeStyle = wave.color;
      ctx.globalAlpha = alpha;
      ctx.lineWidth = 1.8 * (1 - progress * 0.5);
      ctx.beginPath();
      for (let i = 0; i <= 60; i++) {
        const a = (i / 60) * Math.PI * 2;
        const p = project3D(
          { x: Math.cos(a) * radiusFactor, y: 0, z: Math.sin(a) * radiusFactor },
          camera.yaw,
          camera.pitch,
          fov,
          cx,
          cy,
          baseRadius,
        );
        if (i) ctx.lineTo(p.sx, p.sy);
        else ctx.moveTo(p.sx, p.sy);
      }
      ctx.stroke();
    }
    ctx.restore();
  }

  // Transform sphere vertices with audio spectrum displacement
  const projectedVertices = SPHERE_VERTICES.map((v, idx) => {
    const wave =
      Math.sin(v.theta * 3 + time * 2.5) * (0.045 + bands.mid * 0.24) +
      Math.cos(v.phi * 4 - time * 3.1) * (0.03 + bands.low * 0.2) +
      Math.sin(idx * 0.8 + time * 6.5) * (bands.high * 0.14);
    const radialScale = 0.94 + bands.energy * 0.22 + wave;
    return {
      idx,
      proj: project3D(
        {
          x: v.x * radialScale,
          y: v.y * radialScale,
          z: v.z * radialScale,
        },
        camera.yaw,
        camera.pitch,
        fov,
        cx,
        cy,
        baseRadius,
      ),
    };
  });

  // Compute satellite 3D positions
  const satellites: ProjectedSatellite[] = PIPELINE_STAGES_3D.map((spec) => {
    const pt = computeOrbitPoint(spec.orbit, time, 1);
    const proj = project3D(pt, camera.yaw, camera.pitch, fov, cx, cy, baseRadius);
    return {
      key: spec.key,
      spec,
      sx: proj.sx,
      sy: proj.sy,
      z: proj.z,
      scale: proj.scale,
      depth: proj.depth,
    };
  });
  camera.satellites = satellites;

  // Inner luminous plasma core
  const coreRadius = baseRadius * (0.58 + bands.energy * 0.18);
  const coreGrad = ctx.createRadialGradient(
    cx - coreRadius * 0.22,
    cy - coreRadius * 0.22,
    coreRadius * 0.08,
    cx,
    cy,
    coreRadius * 1.15,
  );
  coreGrad.addColorStop(0, `rgba(255, 245, 232, ${0.42 + bands.energy * 0.24})`);
  coreGrad.addColorStop(0.45, `rgba(${palette.main}, ${0.26 + bands.energy * 0.25})`);
  coreGrad.addColorStop(1, "rgba(18, 29, 52, 0)");
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.fillStyle = coreGrad;
  ctx.beginPath();
  ctx.arc(cx, cy, coreRadius * 1.15, 0, Math.PI * 2);
  ctx.fill();

  // Back-to-front geodesic mesh edges
  ctx.lineWidth = 0.85;
  for (const [i, j] of CORE_EDGES) {
    const a = projectedVertices[i].proj;
    const b = projectedVertices[j].proj;
    const avgDepth = (a.depth + b.depth) * 0.5;
    if (avgDepth < 0.25) continue;
    ctx.strokeStyle = `rgba(${palette.main}, ${(avgDepth * 0.32 + bands.energy * 0.14).toFixed(3)})`;
    ctx.beginPath();
    ctx.moveTo(a.sx, a.sy);
    ctx.lineTo(b.sx, b.sy);
    ctx.stroke();
  }

  // Satellite tether beams from sphere core
  for (const sat of satellites) {
    const isSelected = sat.key === selectedKey;
    const isHovered = sat.key === camera.hoveredKey;
    ctx.save();
    ctx.strokeStyle = sat.spec.color;
    ctx.globalAlpha = isSelected || isHovered ? 0.65 : 0.16 + sat.depth * 0.18;
    ctx.lineWidth = isSelected ? 1.5 : 0.8;
    ctx.setLineDash(isSelected ? [] : [3, 4]);
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(sat.sx, sat.sy);
    ctx.stroke();
    ctx.restore();
  }

  // Combine vertices and satellites in unified painter's z-sort order for true 3D occlusion
  type RenderItem =
    | { kind: "vertex"; z: number; sx: number; sy: number; depth: number; scale: number }
    | { kind: "satellite"; z: number; sat: ProjectedSatellite };

  const items: RenderItem[] = [
    ...projectedVertices.map((entry) => ({
      kind: "vertex" as const,
      z: entry.proj.z,
      sx: entry.proj.sx,
      sy: entry.proj.sy,
      depth: entry.proj.depth,
      scale: entry.proj.scale,
    })),
    ...satellites.map((sat) => ({
      kind: "satellite" as const,
      z: sat.z,
      sat,
    })),
  ];
  items.sort((a, b) => a.z - b.z);

  for (const item of items) {
    if (item.kind === "vertex") {
      const alpha = 0.18 + item.depth * 0.72;
      const dotR = (1.1 + item.depth * 1.5 + bands.energy * 1.1) * clamp(item.scale, 0.75, 1.35);
      ctx.fillStyle =
        item.depth > 0.7
          ? `rgba(255, 240, 224, ${alpha})`
          : `rgba(${palette.main}, ${alpha})`;
      ctx.beginPath();
      ctx.arc(item.sx, item.sy, dotR, 0, Math.PI * 2);
      ctx.fill();
    } else {
      const { sat } = item;
      const active = sat.key === selectedKey || sat.key === camera.hoveredKey;
      const radius = (active ? 8.2 : 6.0) * clamp(sat.scale, 0.78, 1.28);
      ctx.save();
      ctx.globalCompositeOperation = "source-over";

      // Glow aura behind satellite sphere
      const aura = ctx.createRadialGradient(sat.sx, sat.sy, 1, sat.sx, sat.sy, radius * 2.5);
      aura.addColorStop(0, sat.spec.color);
      aura.addColorStop(1, "rgba(17, 29, 52, 0)");
      ctx.globalAlpha = active ? 0.85 : 0.25 + sat.depth * 0.35;
      ctx.fillStyle = aura;
      ctx.beginPath();
      ctx.arc(sat.sx, sat.sy, radius * 2.5, 0, Math.PI * 2);
      ctx.fill();

      // Solid satellite jewel + specular highlight
      ctx.globalAlpha = 0.48 + sat.depth * 0.52;
      ctx.fillStyle = sat.spec.color;
      ctx.beginPath();
      ctx.arc(sat.sx, sat.sy, radius, 0, Math.PI * 2);
      ctx.fill();

      ctx.strokeStyle = active ? "#fff6e9" : "rgba(255, 246, 233, 0.45)";
      ctx.lineWidth = active ? 1.8 : 1;
      ctx.stroke();

      // Compact stage tag near satellite
      if (sat.depth > 0.24 || active) {
        ctx.font = `600 ${Math.round(9.5 + sat.depth * 1.5)}px "Cascadia Mono", Consolas, monospace`;
        ctx.textAlign = "center";
        ctx.fillStyle = active ? "#fff8ed" : "rgba(244, 237, 224, 0.82)";
        ctx.fillText(sat.spec.short, sat.sx, sat.sy - radius - 5);
      }
      ctx.restore();
    }
  }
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
    Math.min(height * 0.32, width * 0.118) * (1 + Math.min(0.32, bands.energy * 0.42));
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
  const radius = Math.min(width * 0.24, height * 0.42);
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
    { color: "#ff7461", freq: 4.5, speed: 1.35, gain: 0.24 + bands.low * 0.35, yBias: 0.49 },
    { color: "#ffb48d", freq: 7.2, speed: -1.65, gain: 0.22 + bands.mid * 0.42, yBias: 0.51 },
    { color: "#8ee6cb", freq: 10.5, speed: 2.1, gain: 0.16 + bands.high * 0.45, yBias: 0.53 },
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
  models,
}: {
  stream: MediaStream | null;
  remoteStream?: MediaStream | null;
  phase: string;
  moving: boolean;
  visual: VisualStyle;
  onMicLevel?: (level: number) => void;
  energyTarget?: RefObject<HTMLElement | null>;
  models?: Record<string, string>;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const microphone = useRef<AnalyserNode | null>(null);
  const remote = useRef<AnalyserNode | null>(null);
  const micCallback = useRef(onMicLevel);
  const targetRef = useRef(energyTarget);
  const [selectedStageKey, setSelectedStageKey] = useState<string | null>(null);
  const selectedRef = useRef<string | null>(null);
  const repaintRef = useRef<() => void>(() => {});
  const prevPhaseRef = useRef(phase);

  const cameraRef = useRef<CameraState>({
    yaw: 0.45,
    pitch: 0.24,
    vx: 0,
    vy: 0,
    zoom: 1,
    simTime: 0,
    dragging: false,
    pointerId: null,
    downX: 0,
    downY: 0,
    lastX: 0,
    lastY: 0,
    pointerX: 0,
    pointerY: 0,
    pointerInside: false,
    hoveredKey: null,
    satellites: [],
    shockwaves: [],
  });

  useEffect(() => {
    selectedRef.current = selectedStageKey;
  }, [selectedStageKey]);

  useEffect(() => {
    micCallback.current = onMicLevel;
  }, [onMicLevel]);

  useEffect(() => {
    targetRef.current = energyTarget;
  }, [energyTarget]);

  useEffect(() => attachAnalyser(stream, microphone), [stream]);
  useEffect(() => attachAnalyser(remoteStream, remote), [remoteStream]);

  useEffect(() => {
    const previous = prevPhaseRef.current;
    prevPhaseRef.current = phase;
    if (previous !== phase && (phase === "listening" || phase === "speaking")) {
      cameraRef.current.shockwaves.push({
        age: 0,
        color: phaseRgb(phase).glow,
      });
    }
  }, [phase]);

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
    let dpr = 1;
    let frame = 0;
    let last = 0;
    let time = cameraRef.current.simTime;
    let visible = true;
    const smooth: Bands = { energy: 0, low: 0, mid: 0, high: 0 };

    function publishEnergy(value: number) {
      targetRef.current?.current?.style.setProperty("--voice-energy", value.toFixed(3));
    }

    function paint(animated: boolean, dt = 0.016) {
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, height);

      const cam = cameraRef.current;
      if (animated && !cam.dragging) {
        const spin = phase === "thinking" ? 0.34 : phase === "speaking" ? 0.28 : 0.16;
        cam.yaw += dt * spin + cam.vx;
        cam.pitch = clamp(cam.pitch + cam.vy, -1.05, 1.05);
        cam.vx *= 0.92;
        cam.vy *= 0.92;
      }
      cam.shockwaves = cam.shockwaves
        .map((wave) => ({ ...wave, age: wave.age + dt }))
        .filter((wave) => wave.age < 1.1);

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
      if (visual === "core3d") {
        drawCore3D(ctx, width, height, time, smooth, phase, cam, selectedRef.current);
      } else if (visual === "orbit") {
        drawOrbit(ctx, width, height, time, smooth);
      } else if (visual === "aurora") {
        drawAurora(ctx, width, height, time, smooth);
      } else {
        drawRibbon(ctx, width, height, time, smooth);
      }
      drawMotes(ctx, width, height, time, smooth.energy, phase, motes, animated);
    }

    function loop(now: number) {
      if (document.hidden || !visible || !moving || motion.matches) {
        last = 0;
        frame = 0;
        return;
      }
      const step = Math.min(0.05, last ? (now - last) / 1000 : 0.016);
      last = now;
      const rate =
        phase === "idle" || phase === "muted" || phase === "paused"
          ? 0.55
          : phase === "thinking"
            ? 1.55
            : 2.15;
      time += step * rate;
      cameraRef.current.simTime = time;
      paint(true, step);
      frame = requestAnimationFrame(loop);
    }

    function sync() {
      cancelAnimationFrame(frame);
      frame = 0;
      last = 0;
      if (moving && !motion.matches && !document.hidden && visible) {
        frame = requestAnimationFrame(loop);
      } else {
        publishEnergy(0);
        paint(false, 0);
      }
    }

    function size() {
      const box = canvas.getBoundingClientRect();
      width = Math.max(1, box.width);
      height = Math.max(1, box.height);
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.max(1, Math.round(width * dpr));
      canvas.height = Math.max(1, Math.round(height * dpr));
      paint(false, 0);
    }

    const resizer = new ResizeObserver(size);
    resizer.observe(canvas);
    const visibility = new IntersectionObserver((entries) => {
      visible = entries[0]?.isIntersecting ?? true;
      sync();
    });
    visibility.observe(canvas);
    size();
    repaintRef.current = () => paint(false, 0);
    sync();
    document.addEventListener("visibilitychange", sync);
    motion.addEventListener("change", sync);
    return () => {
      repaintRef.current = () => {};
      cancelAnimationFrame(frame);
      resizer.disconnect();
      visibility.disconnect();
      document.removeEventListener("visibilitychange", sync);
      motion.removeEventListener("change", sync);
      publishEnergy(0);
    };
  }, [visual, phase, moving]);

  function localCoords(event: ReactPointerEvent<HTMLCanvasElement>) {
    const rect = event.currentTarget.getBoundingClientRect();
    return { x: event.clientX - rect.left, y: event.clientY - rect.top };
  }

  function handlePointerDown(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (visual !== "core3d") return;
    const { x, y } = localCoords(event);
    const cam = cameraRef.current;
    cam.dragging = true;
    cam.pointerId = event.pointerId;
    cam.downX = x;
    cam.downY = y;
    cam.lastX = x;
    cam.lastY = y;
    cam.vx = 0;
    cam.vy = 0;
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function handlePointerMove(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (visual !== "core3d") return;
    const { x, y } = localCoords(event);
    const cam = cameraRef.current;
    cam.pointerX = x;
    cam.pointerY = y;
    cam.pointerInside = true;

    if (cam.dragging && cam.pointerId === event.pointerId) {
      const dx = x - cam.lastX;
      const dy = y - cam.lastY;
      cam.yaw += dx * 0.009;
      cam.pitch = clamp(cam.pitch + dy * 0.008, -1.05, 1.05);
      cam.vx = dx * 0.0032;
      cam.vy = dy * 0.0028;
      cam.lastX = x;
      cam.lastY = y;
      if (!moving) repaintRef.current();
    } else {
      const hit = pickNearestNode(cam.satellites, x, y, 26);
      const nextHover = hit ? hit.key : null;
      if (nextHover !== cam.hoveredKey) {
        cam.hoveredKey = nextHover;
        if (!moving) repaintRef.current();
      }
      event.currentTarget.style.cursor = hit ? "pointer" : "grab";
    }
  }

  function handlePointerUp(event: ReactPointerEvent<HTMLCanvasElement>) {
    if (visual !== "core3d") return;
    const { x, y } = localCoords(event);
    const cam = cameraRef.current;
    const moved = Math.hypot(x - cam.downX, y - cam.downY);
    if (cam.dragging && cam.pointerId === event.pointerId) {
      cam.dragging = false;
      cam.pointerId = null;
      if (moved < 8) {
        const hit = pickNearestNode(cam.satellites, x, y, 28);
        setSelectedStageKey((current) => {
          const next = hit ? (current === hit.key ? null : hit.key) : null;
          selectedRef.current = next;
          return next;
        });
        repaintRef.current();
      }
    }
  }

  function handlePointerLeave() {
    const cam = cameraRef.current;
    cam.pointerInside = false;
    cam.hoveredKey = null;
  }

  function resetCamera() {
    const cam = cameraRef.current;
    cam.yaw = 0.45;
    cam.pitch = 0.24;
    cam.vx = 0;
    cam.vy = 0;
    cam.zoom = 1;
    repaintRef.current();
  }

  function adjustZoom(delta: number) {
    cameraRef.current.zoom = clamp(cameraRef.current.zoom + delta, 0.78, 1.38);
    repaintRef.current();
  }

  const selectedStage = PIPELINE_STAGES_3D.find((item) => item.key === selectedStageKey) ?? null;

  return (
    <>
      <canvas
        ref={ref}
        className="signal-art"
        data-interactive={visual === "core3d" ? "true" : undefined}
        aria-hidden="true"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={handlePointerUp}
        onPointerLeave={handlePointerLeave}
        onDoubleClick={() => visual === "core3d" && resetCamera()}
      />
      {visual === "core3d" && (
        <>
          <div className="core-zoom" role="group" aria-label="3D view zoom">
            <button type="button" aria-label="Zoom out 3D core" onClick={() => adjustZoom(-0.12)}>
              -
            </button>
            <button type="button" aria-label="Reset 3D camera" onClick={resetCamera}>
              Reset
            </button>
            <button type="button" aria-label="Zoom in 3D core" onClick={() => adjustZoom(0.12)}>
              +
            </button>
          </div>

          <div className="core-hud-bar">
            {selectedStage ? (
              <div className="core-inspector" role="status" aria-live="polite">
                <span
                  className="core-badge"
                  style={{ background: selectedStage.color }}
                  aria-hidden="true"
                />
                <div className="core-inspector-copy">
                  <strong>
                    {selectedStage.name}{" "}
                    <span className="mono">
                      ({selectedStage.device} ·{" "}
                      {models?.[selectedStage.key] ?? selectedStage.fallbackModel})
                    </span>
                  </strong>
                  <p>{selectedStage.detail}</p>
                </div>
                <button
                  type="button"
                  className="core-close"
                  aria-label="Close stage details"
                  onClick={() => {
                    selectedRef.current = null;
                    setSelectedStageKey(null);
                    repaintRef.current();
                  }}
                >
                  ×
                </button>
              </div>
            ) : (
              <div className="core-stage-bar" role="group" aria-label="Inspect 3D runtime nodes">
                <span className="core-drag-hint">Drag 3D orb · Select node:</span>
                {PIPELINE_STAGES_3D.map((stage) => (
                  <button
                  type="button"
                  key={stage.key}
                  className="core-stage-pill"
                  onClick={() => {
                    selectedRef.current = stage.key;
                    setSelectedStageKey(stage.key);
                    repaintRef.current();
                  }}
                >
                    <i style={{ background: stage.color }} aria-hidden="true" />
                    {stage.short}
                  </button>
                ))}
              </div>
            )}
          </div>
        </>
      )}
    </>
  );
}
