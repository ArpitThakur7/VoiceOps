export type Point3D = {
  x: number;
  y: number;
  z: number;
};

export type SphereVertex = Point3D & {
  theta: number;
  phi: number;
};

export type ProjectedPoint3D = {
  sx: number;
  sy: number;
  z: number;
  scale: number;
  depth: number;
};

export type OrbitSpec = {
  radius: number;
  inclination: number;
  speed: number;
  phase: number;
};

export type PipelineStageSpec = {
  key: string;
  short: string;
  name: string;
  icon: "wave" | "mic" | "chip" | "sound" | "layers" | "lock";
  device: "CPU" | "GPU";
  color: string;
  fallbackModel: string;
  detail: string;
  orbit: OrbitSpec;
};

export const PIPELINE_STAGES_3D: readonly PipelineStageSpec[] = [
  {
    key: "dsp",
    short: "DSP",
    name: "Audio Denoiser Gate",
    icon: "wave",
    device: "CPU",
    color: "#52e5c1",
    fallbackModel: "Adaptive spectral gate",
    detail:
      "Tracks background noise floors and filters low-frequency hum so Hindi and English speech remain clear.",
    orbit: { radius: 1.44, inclination: 0.36, speed: 0.42, phase: 0.2 },
  },
  {
    key: "turn",
    short: "TURN",
    name: "SmartTurn + VAD",
    icon: "lock",
    device: "CPU",
    color: "#7cd5b9",
    fallbackModel: "Hysteresis + semantic turn",
    detail:
      "Holds brief thinking pauses while halting stale synthesized audio immediately when the caller interrupts.",
    orbit: { radius: 1.44, inclination: 0.36, speed: 0.42, phase: 2.35 },
  },
  {
    key: "stt",
    short: "STT",
    name: "Speech recognition",
    icon: "mic",
    device: "CPU",
    color: "#58b6f7",
    fallbackModel: "Whisper bilingual",
    detail:
      "Whisper transcribes finalized bilingual Hindi and English speech with confidence gating before the turn starts.",
    orbit: { radius: 1.56, inclination: -0.46, speed: -0.34, phase: 1.05 },
  },
  {
    key: "rag",
    short: "RAG",
    name: "Hybrid Manual RAG",
    icon: "layers",
    device: "CPU",
    color: "#ffbd59",
    fallbackModel: "Multilingual E5 + FTS5",
    detail:
      "Reciprocal-rank vector and full-text manual retrieval checks appliance citations before generating service advice.",
    orbit: { radius: 1.56, inclination: -0.46, speed: -0.34, phase: 4.18 },
  },
  {
    key: "llm",
    short: "LLM",
    name: "Language model",
    icon: "chip",
    device: "GPU",
    color: "#ff6b58",
    fallbackModel: "Qwen local GPU",
    detail:
      "Qwen interprets the request, validates service tool arguments against strict schemas, and checks booking consent.",
    orbit: { radius: 1.66, inclination: 0.16, speed: 0.26, phase: 3.1 },
  },
  {
    key: "tts",
    short: "TTS",
    name: "Speech synthesis",
    icon: "sound",
    device: "CPU",
    color: "#d58cff",
    fallbackModel: "Kokoro + Outbox",
    detail:
      "Kokoro streams spoken replies over WebRTC while PostgreSQL transactional outbox ensures durable booking commits.",
    orbit: { radius: 1.66, inclination: 0.16, speed: 0.26, phase: 5.5 },
  },
] as const;

function clamp(value: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, value));
}

export function project3D(
  point: Point3D,
  yaw: number,
  pitch: number,
  fov: number,
  centerX: number,
  centerY: number,
  scale: number,
): ProjectedPoint3D {
  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const cosX = Math.cos(pitch);
  const sinX = Math.sin(pitch);

  const x1 = point.x * cosY - point.z * sinY;
  const z1 = point.x * sinY + point.z * cosY;
  const y2 = point.y * cosX - z1 * sinX;
  const z2 = point.y * sinX + z1 * cosX;

  const perspective = fov / Math.max(0.38, fov - z2);
  return {
    sx: centerX + x1 * scale * perspective,
    sy: centerY + y2 * scale * perspective,
    z: z2,
    scale: perspective,
    depth: clamp((z2 + 1.6) / 3.2, 0, 1),
  };
}

export function fibonacciSpherePoints(count: number): SphereVertex[] {
  if (count <= 0) return [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  const vertices: SphereVertex[] = [];
  for (let i = 0; i < count; i++) {
    const y = count === 1 ? 0 : 1 - (i / (count - 1)) * 2;
    const radial = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    const x = Math.cos(theta) * radial;
    const z = Math.sin(theta) * radial;
    vertices.push({
      x,
      y,
      z,
      theta,
      phi: Math.acos(clamp(y, -1, 1)),
    });
  }
  return vertices;
}

export function computeOrbitPoint(orbit: OrbitSpec, time: number, motionScale = 1): Point3D {
  const angle = orbit.phase + time * orbit.speed * motionScale;
  const lx = Math.cos(angle) * orbit.radius;
  const lz = Math.sin(angle) * orbit.radius;
  const cosInc = Math.cos(orbit.inclination);
  const sinInc = Math.sin(orbit.inclination);
  return {
    x: lx,
    y: lz * sinInc,
    z: lz * cosInc,
  };
}

export type CardTilt = {
  rotateX: number;
  rotateY: number;
  glareX: number;
  glareY: number;
};

export function computeCardTilt(
  offsetX: number,
  offsetY: number,
  width: number,
  height: number,
  maxDeg = 4.2,
): CardTilt {
  if (width <= 0 || height <= 0 || maxDeg <= 0) {
    return { rotateX: 0, rotateY: 0, glareX: 50, glareY: 50 };
  }
  const nx = clamp(offsetX / width - 0.5, -0.5, 0.5) * 2;
  const ny = clamp(offsetY / height - 0.5, -0.5, 0.5) * 2;
  return {
    rotateX: Number((-ny * maxDeg).toFixed(2)),
    rotateY: Number((nx * maxDeg).toFixed(2)),
    glareX: Number((50 + nx * 50).toFixed(1)),
    glareY: Number((50 + ny * 50).toFixed(1)),
  };
}

export type PickableNode = {
  key: string;
  sx: number;
  sy: number;
  z: number;
};

export function pickNearestNode<T extends PickableNode>(
  nodes: readonly T[],
  x: number,
  y: number,
  hitRadius: number,
): T | null {
  const maxDist2 = hitRadius * hitRadius;
  let winner: T | null = null;
  let bestRank = -Infinity;
  for (const node of nodes) {
    const dx = node.sx - x;
    const dy = node.sy - y;
    const d2 = dx * dx + dy * dy;
    if (d2 > maxDist2) continue;
    const rank = node.z * 25 - (d2 / Math.max(1, maxDist2)) * 12;
    if (rank > bestRank) {
      bestRank = rank;
      winner = node;
    }
  }
  return winner;
}

export function stepDrumRotation(selected: number, target: number, count: number): number {
  if (count <= 0) return 0;
  const half = Math.floor(count / 2);
  let delta = (((target - selected) % count) + count) % count;
  if (delta > half) delta -= count;
  return delta;
}
