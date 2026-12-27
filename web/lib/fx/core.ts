/**
 * Geometry and drawing of the GIS core: a sphere of 42 armour plates around a lit centre.
 * Each plate can slide out and turn on its own axis, so the shell opens and closes like a machine.
 * Plain maths on a 2D canvas: no WebGL, no library.
 */
export type Vec3 = readonly [number, number, number];

export interface Plate {
  centre: Vec3;
  corners: Vec3[];
  /** 0..1: when this plate moves within the opening wave. */
  phase: number;
}

const add = (a: Vec3, b: Vec3): Vec3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const scale = (a: Vec3, k: number): Vec3 => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a: Vec3, b: Vec3): number => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a: Vec3): Vec3 => scale(a, 1 / (Math.hypot(a[0], a[1], a[2]) || 1));
const mix = (a: number, b: number, t: number) => a + (b - a) * t;
export const clamp01 = (x: number) => Math.min(1, Math.max(0, x));
/** Slow start, firm stop. */
export const servo = (t: number) => 1 - (1 - clamp01(t)) ** 3;

/** An icosahedron with every edge split once: 42 points, 80 triangles. */
function icosphere(): { points: Vec3[]; faces: [number, number, number][] } {
  const g = (1 + Math.sqrt(5)) / 2;
  const points: Vec3[] = (
    [[-1, g, 0], [1, g, 0], [-1, -g, 0], [1, -g, 0], [0, -1, g], [0, 1, g], [0, -1, -g], [0, 1, -g], [g, 0, -1], [g, 0, 1], [-g, 0, -1], [-g, 0, 1]] as Vec3[]
  ).map(unit);
  const base: [number, number, number][] = [
    [0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
    [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1],
  ];
  const middles = new Map<string, number>();
  const middle = (a: number, b: number): number => {
    const key = a < b ? `${a}-${b}` : `${b}-${a}`;
    const known = middles.get(key);
    if (known !== undefined) return known;
    points.push(unit(add(points[a]!, points[b]!)));
    middles.set(key, points.length - 1);
    return points.length - 1;
  };
  const faces = base.flatMap(([a, b, c]): [number, number, number][] => {
    const ab = middle(a, b);
    const bc = middle(b, c);
    const ca = middle(c, a);
    return [[a, ab, ca], [b, bc, ab], [c, ca, bc], [ab, bc, ca]];
  });
  return { points, faces };
}

/** One plate per point of the icosphere: 12 pentagons and 30 hexagons. */
export function buildPlates(gap = 0.92): Plate[] {
  const { points, faces } = icosphere();
  const axis = unit([0.45, 1, 0.35]);
  return points.map((centre, i) => {
    const u = unit(cross(centre, Math.abs(centre[1]) > 0.9 ? [1, 0, 0] : [0, 1, 0]));
    const v = cross(centre, u);
    const corners = faces
      .filter((f) => f.includes(i))
      .map(([a, b, c]) => unit(add(add(points[a]!, points[b]!), points[c]!)))
      .sort((p, q) => Math.atan2(dot(p, v), dot(p, u)) - Math.atan2(dot(q, v), dot(q, u)))
      .map((p) => add(centre, scale(add(p, scale(centre, -1)), gap)));
    return { centre, corners, phase: (1 - dot(centre, axis)) / 2 };
  });
}

export interface CoreFrame {
  size: number;
  yaw: number;
  pitch: number;
  /** 0 closed, 1 open. */
  open: number;
  /** 0..1 while the plates fly in on the first view. */
  arrival: number;
  time: number;
}

const LIGHT = unit([-0.5, 0.8, 0.75]);
const RIM = unit([0.9, -0.35, 0.1]);
const CAMERA = 4.4;
const THICKNESS = 0.1;

/** Draws one frame. The canvas context is already scaled to CSS pixels. */
export function drawCore(ctx: CanvasRenderingContext2D, plates: readonly Plate[], f: CoreFrame): void {
  const { size, time } = f;
  const mid = size / 2;
  const radius = size * 0.29;
  const [sy, cy, sp, cp] = [Math.sin(f.yaw), Math.cos(f.yaw), Math.sin(f.pitch), Math.cos(f.pitch)];
  const turn = ([x, y, z]: Vec3): Vec3 => {
    const x1 = x * cy + z * sy;
    const z1 = z * cy - x * sy;
    return [x1, y * cp - z1 * sp, y * sp + z1 * cp];
  };
  const project = ([x, y, z]: Vec3): [number, number] => {
    const k = CAMERA / (CAMERA - z);
    return [mid + x * radius * k, mid - y * radius * k];
  };
  const trace = (points: readonly Vec3[]) => {
    ctx.beginPath();
    points.forEach((p, i) => {
      const [x, y] = project(p);
      if (i) ctx.lineTo(x, y);
      else ctx.moveTo(x, y);
    });
    ctx.closePath();
  };

  ctx.clearRect(0, 0, size, size);
  drawRing(ctx, f, project, 1.62, 0.42, time * 0.00012, -1);
  drawRing(ctx, f, project, 1.86, -0.3, -time * 0.00008, -1);

  const parts = plates.map((plate) => {
    const fly = servo((f.arrival - plate.phase * 0.45) / 0.55);
    const slide = servo(f.open * 1.7 - plate.phase * 0.7);
    const out = slide * 0.42 + (1 - fly) * 1.5;
    const spin = slide * 0.7 + (1 - fly) * 2.2;
    const [cs, sn] = [Math.cos(spin), Math.sin(spin)];
    const n = plate.centre;
    const place = (p: Vec3, depth: number): Vec3 => {
      const d = add(p, scale(n, -1));
      const c = cross(n, d);
      const rotated: Vec3 = [d[0] * cs + c[0] * sn, d[1] * cs + c[1] * sn, d[2] * cs + c[2] * sn];
      return turn(add(scale(add(n, rotated), depth), scale(n, out)));
    };
    const outer = plate.corners.map((p) => place(p, 1));
    const inner = plate.corners.map((p) => place(p, 1 - THICKNESS));
    const inset = plate.corners.map((p) => place(add(scale(p, 0.62), scale(n, 0.38)), 1.002));
    const normal = turn(n);
    return { outer, inner, inset, normal, alpha: clamp01(fly * 1.4), slide, z: normal[2] * (1 + out) };
  });
  parts.sort((a, b) => a.z - b.z);

  let centreDrawn = false;
  for (const part of parts) {
    if (!centreDrawn && part.z >= 0) {
      drawCentre(ctx, f, turn, project, radius);
      centreDrawn = true;
    }
    ctx.globalAlpha = part.alpha;
    const at = part.outer[0]!;
    const facing = dot(part.normal, unit([-at[0], -at[1], CAMERA - at[2]])) > 0;
    if (facing) {
      // Edges first, then the face on top of them.
      const count = part.outer.length;
      ctx.fillStyle = "#070b11";
      for (let i = 0; i < count; i++) {
        const j = (i + 1) % count;
        trace([part.outer[i]!, part.outer[j]!, part.inner[j]!, part.inner[i]!]);
        ctx.fill();
      }
      const diffuse = Math.max(0, dot(part.normal, LIGHT));
      const shine = diffuse ** 9;
      const rim = Math.max(0, dot(part.normal, RIM)) ** 2;
      const level = 0.1 + diffuse * 0.42 + shine * 0.45;
      trace(part.outer);
      ctx.fillStyle = `rgb(${Math.round(mix(16, 196, level))} ${Math.round(mix(22, 212, level) + rim * 34)} ${Math.round(mix(32, 234, level) + rim * 110)})`;
      ctx.fill();
      ctx.lineWidth = 1;
      ctx.strokeStyle = `rgb(150 200 255 / ${0.14 + diffuse * 0.3 + rim * 0.5})`;
      ctx.stroke();
      trace(part.inset);
      ctx.fillStyle = `rgb(4 9 16 / ${0.16 + (1 - level) * 0.22})`;
      ctx.fill();
      ctx.strokeStyle = `rgb(79 227 255 / ${0.1 + part.slide * 0.75})`;
      ctx.stroke();
    } else {
      // The inside of a far plate, lit by the centre.
      trace(part.inner);
      const glow = 0.35 + f.open * 0.65;
      ctx.fillStyle = `rgb(${Math.round(8 + 14 * glow)} ${Math.round(18 + 52 * glow)} ${Math.round(34 + 120 * glow)})`;
      ctx.fill();
      ctx.strokeStyle = `rgb(79 180 255 / ${0.2 + glow * 0.3})`;
      ctx.stroke();
    }
  }
  ctx.globalAlpha = 1;
  drawRing(ctx, f, project, 1.62, 0.42, time * 0.00012, 1);
  drawRing(ctx, f, project, 1.86, -0.3, -time * 0.00008, 1);
}

/** The light inside, with a ring of candlesticks around it. */
function drawCentre(
  ctx: CanvasRenderingContext2D,
  f: CoreFrame,
  turn: (p: Vec3) => Vec3,
  project: (p: Vec3) => [number, number],
  radius: number,
): void {
  const mid = f.size / 2;
  const power = clamp01(f.arrival * 1.3) * (0.55 + f.open * 0.45);
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  const glow = ctx.createRadialGradient(mid, mid, 0, mid, mid, radius * 1.15);
  glow.addColorStop(0, `rgb(205 244 255 / ${power})`);
  glow.addColorStop(0.16, `rgb(79 200 255 / ${power * 0.85})`);
  glow.addColorStop(0.5, `rgb(24 104 240 / ${power * 0.35})`);
  glow.addColorStop(1, "rgb(17 90 220 / 0)");
  ctx.fillStyle = glow;
  ctx.fillRect(mid - radius * 1.2, mid - radius * 1.2, radius * 2.4, radius * 2.4);
  ctx.restore();

  const bars = 26;
  for (let i = 0; i < bars; i++) {
    const a = (i / bars) * Math.PI * 2 + f.time * 0.0002;
    const height = 0.13 + 0.12 * Math.abs(Math.sin(i * 1.7)) + 0.06 * Math.sin(i * 0.9);
    const base = 0.16 * Math.sin(i * 0.55);
    const [x, z] = [Math.cos(a) * 0.62, Math.sin(a) * 0.62];
    const low = turn([x, base - height, z]);
    const high = turn([x, base + height, z]);
    const [lx, ly] = project(low);
    const [hx, hy] = project(high);
    const near = clamp01((low[2] + 0.7) / 1.4);
    ctx.lineCap = "butt";
    ctx.strokeStyle = `rgb(150 226 255 / ${power * (0.3 + near * 0.6)})`;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(lx, ly);
    ctx.lineTo(hx, hy);
    ctx.stroke();
    ctx.lineWidth = radius * 0.034;
    ctx.beginPath();
    ctx.moveTo(mix(lx, hx, 0.25), mix(ly, hy, 0.25));
    ctx.lineTo(mix(lx, hx, 0.75), mix(ly, hy, 0.75));
    ctx.stroke();
  }
}

/** Half of a machined ring: `side` -1 is the half behind the core, 1 the half in front. */
function drawRing(
  ctx: CanvasRenderingContext2D,
  f: CoreFrame,
  project: (p: Vec3) => [number, number],
  r: number,
  tilt: number,
  spin: number,
  side: -1 | 1,
): void {
  const reach = r + f.open * 0.1 + (1 - servo(f.arrival)) * 0.5;
  const lean = tilt + f.pitch * 0.6;
  const at = (a: number, k: number): Vec3 => {
    const x = Math.cos(a) * k;
    const z = Math.sin(a) * k;
    return [x * Math.cos(tilt * 0.5), z * Math.sin(lean) + x * Math.sin(tilt * 0.5), z * Math.cos(lean)];
  };
  const steps = 120;
  const alpha = servo(f.arrival) * (side === 1 ? 0.62 : 0.24);
  for (let i = 0; i < steps; i++) {
    const a = (i / steps) * Math.PI * 2 + spin;
    const p = at(a, reach);
    if (Math.sign(p[2]) !== side) continue;
    // Long arcs with short gaps, and a tick at every tenth step.
    const block = i % 30;
    ctx.strokeStyle = block < 9 ? `rgb(79 200 255 / ${alpha})` : `rgb(147 170 204 / ${alpha * 0.55})`;
    ctx.lineWidth = block < 9 ? 2 : 1;
    if (block < 27) {
      const [x1, y1] = project(p);
      const [x2, y2] = project(at(a + (Math.PI * 2) / steps, reach));
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    }
    if (i % 5 === 0) {
      const [x1, y1] = project(at(a, reach + 0.03));
      const [x2, y2] = project(at(a, reach + (i % 10 === 0 ? 0.1 : 0.06)));
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
    }
  }
}
