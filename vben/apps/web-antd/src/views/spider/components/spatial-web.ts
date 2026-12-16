import type { WebNode } from '../types';

export interface Vec3 { x: number; y: number; z: number }
export interface Camera { yaw: number; pitch: number; zoom: number }
export interface Viewport { width: number; height: number; unit: number }
export interface ProjectedPoint { x: number; y: number; depth: number; scale: number }
export interface SceneNode extends WebNode, ProjectedPoint { color: string }
export interface SceneTheme {
  dark: boolean;
  accent: string;
  cyan: string;
  text: string;
  background: string;
  status: Record<string, string>;
}

const TAU = Math.PI * 2;

/** Rotate actual world coordinates around the vertical axis, then apply camera elevation and perspective. */
export function projectPoint(point: Vec3, camera: Camera, viewport: Viewport): ProjectedPoint {
  const x = point.x * Math.cos(camera.yaw) + point.z * Math.sin(camera.yaw);
  const z = -point.x * Math.sin(camera.yaw) + point.z * Math.cos(camera.yaw);
  const y = point.y * Math.cos(camera.pitch) + z * Math.sin(camera.pitch);
  const depth = -point.y * Math.sin(camera.pitch) + z * Math.cos(camera.pitch);
  const scale = 5 / Math.max(1, 5 + depth);
  const size = viewport.unit * camera.zoom * scale;
  return { x: viewport.width / 2 + x * size, y: viewport.height * 0.55 - y * size, depth, scale };
}

export function nodePosition(index: number, count: number): Vec3 {
  const angle = -Math.PI / 2 + index / Math.max(count, 1) * TAU;
  return { x: Math.cos(angle) * 1.12, y: 0.13 + index % 3 * 0.12, z: Math.sin(angle) * 1.12 };
}

function mix(a: Vec3, b: Vec3, t: number): Vec3 {
  return { x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t, z: a.z + (b.z - a.z) * t };
}

function curve(a: Vec3, b: Vec3, t: number): Vec3 {
  const point = mix(a, b, t);
  point.y += Math.sin(t * Math.PI) * 0.22;
  return point;
}

export class SpatialWebScene {
  readonly camera: Camera = { yaw: -0.24, pitch: 0.78, zoom: 1 };
  viewport: Viewport = { width: 900, height: 560, unit: 240 };
  theme: SceneTheme;
  nodes: WebNode[] = [];
  active = false;
  selected = '';
  reducedMotion = false;
  intensity = 0.9;
  private readonly ctx: CanvasRenderingContext2D;

  constructor(ctx: CanvasRenderingContext2D, theme: SceneTheme) {
    this.ctx = ctx;
    this.theme = theme;
  }

  private project(point: Vec3) { return projectPoint(point, this.camera, this.viewport); }

  private path(points: Vec3[], color: string, opacity: number, width = 1, closed = false) {
    const ctx = this.ctx;
    if (!points.length) return;
    ctx.beginPath();
    points.forEach((point, index) => {
      const screen = this.project(point);
      if (index === 0) ctx.moveTo(screen.x, screen.y);
      else ctx.lineTo(screen.x, screen.y);
    });
    if (closed) ctx.closePath();
    ctx.strokeStyle = color;
    ctx.globalAlpha = Math.max(0, Math.min(1, opacity));
    ctx.lineWidth = width;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  private ring(radius: number, y: number, color: string, opacity: number, start = 0, length = TAU, width = 1) {
    const segments = Math.max(16, Math.ceil(length * 18));
    const points = Array.from({ length: segments + 1 }, (_, index) => {
      const angle = start + index / segments * length;
      return { x: Math.cos(angle) * radius, y, z: Math.sin(angle) * radius };
    });
    this.path(points, color, opacity, width);
  }

  private glow(point: ProjectedPoint, color: string, radius: number, opacity: number) {
    const ctx = this.ctx;
    const gradient = ctx.createRadialGradient(point.x, point.y, 0, point.x, point.y, radius);
    gradient.addColorStop(0, color);
    gradient.addColorStop(1, 'transparent');
    ctx.globalAlpha = opacity;
    ctx.fillStyle = gradient;
    ctx.fillRect(point.x - radius, point.y - radius, radius * 2, radius * 2);
    ctx.globalAlpha = 1;
  }

  private background(time: number) {
    const { ctx, theme } = this;
    const { width, height } = this.viewport;
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = theme.background;
    ctx.fillRect(0, 0, width, height);
    const center = this.project({ x: 0, y: 0, z: 0 });
    this.glow(center, theme.accent, Math.max(width, height) * 0.65, theme.dark ? 0.14 : 0.065);
    this.glow({ ...center, x: width * 0.75, y: height * 0.25 }, theme.cyan, width * 0.48, theme.dark ? 0.055 : 0.025);
    const stars = Math.round(65 * Math.max(0.2, Math.min(1.5, this.intensity)));
    for (let index = 0; index < stars; index += 1) {
      const x = ((index * 137.508 + 31) % 997) / 997 * width;
      const y = ((index * 97.17 + 13) % 751) / 751 * height;
      ctx.globalAlpha = theme.dark ? 0.12 + Math.sin(time * 0.5 + index) ** 2 * 0.28 : 0.12;
      ctx.fillStyle = index % 4 === 0 ? theme.accent : theme.cyan;
      ctx.beginPath();
      ctx.arc(x, y, index % 5 === 0 ? 1.2 : 0.65, 0, TAU);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  private floor(time: number) {
    const { theme } = this;
    for (let index = -7; index <= 7; index += 1) {
      const distance = index * 0.21;
      const extent = Math.sqrt(Math.max(0, 1.48 ** 2 - distance ** 2));
      this.path([{ x: distance, y: -0.3, z: -extent }, { x: distance, y: -0.3, z: extent }], theme.cyan, theme.dark ? 0.08 : 0.09);
      this.path([{ x: -extent, y: -0.3, z: distance }, { x: extent, y: -0.3, z: distance }], theme.cyan, theme.dark ? 0.08 : 0.09);
    }
    this.ring(1.46, -0.3, theme.cyan, 0.22);
    this.ring(1.4, -0.3, theme.accent, 0.15);
    this.ring(1.49, -0.3, theme.cyan, 0.7, time * 0.09, 0.32, 2);
    this.ring(1.49, -0.3, theme.accent, 0.55, time * 0.09 + Math.PI, 0.6, 2);
    for (let index = 0; index < 64; index += 1) {
      const angle = index / 64 * TAU;
      const length = index % 8 === 0 ? 1.55 : 1.515;
      this.path([{ x: Math.cos(angle) * 1.49, y: -0.3, z: Math.sin(angle) * 1.49 }, { x: Math.cos(angle) * length, y: -0.3, z: Math.sin(angle) * length }], theme.cyan, index % 8 === 0 ? 0.45 : 0.18);
    }
  }

  private web(time: number) {
    const { theme } = this;
    const count = Math.max(12, this.nodes.length * 2);
    for (let ring = 1; ring <= 7; ring += 1) {
      const radius = ring / 7 * 1.25;
      const points = Array.from({ length: count }, (_, index) => {
        const angle = index / count * TAU;
        return { x: Math.cos(angle) * radius, y: 0.02 + Math.sin(angle * 3 + ring * 0.7 + time * 0.35) * 0.025, z: Math.sin(angle) * radius };
      });
      this.path(points, ring % 2 ? theme.cyan : theme.accent, theme.dark ? 0.21 : 0.19, 0.8, true);
    }
    for (let index = 0; index < count; index += 1) {
      const angle = index / count * TAU;
      this.path([{ x: 0, y: 0.04, z: 0 }, { x: Math.cos(angle) * 1.25, y: 0.02, z: Math.sin(angle) * 1.25 }], theme.cyan, 0.2, 0.85);
    }
  }

  private links(time: number) {
    const origin = { x: 0, y: 0.34, z: 0 };
    this.nodes.forEach((node, index) => {
      const target = nodePosition(index, this.nodes.length);
      const color = this.theme.status[node.status ?? 'idle'] ?? this.theme.cyan;
      const active = this.active && node.status === 'running';
      const selected = this.selected === node.id;
      this.path(Array.from({ length: 25 }, (_, step) => curve(origin, target, step / 24)), selected || active ? color : this.theme.cyan, selected ? 0.8 : active ? 0.55 : 0.14, active || selected ? 1.4 : 0.75);
      if (active && !this.reducedMotion) {
        for (let packet = 0; packet < 3; packet += 1) {
          const progress = (time * 0.22 + packet / 3 + index * 0.11) % 1;
          this.path(Array.from({ length: 8 }, (_, step) => curve(origin, target, Math.max(0, progress - step * 0.009))), color, 0.9, 2);
          const point = this.project(curve(origin, target, progress));
          this.glow(point, color, 12, 0.45);
          this.ctx.fillStyle = color;
          this.ctx.beginPath();
          this.ctx.arc(point.x, point.y, 2.3, 0, TAU);
          this.ctx.fill();
        }
      }
    });
  }

  private core(time: number) {
    const { theme, ctx } = this;
    this.ring(0.3, 0.015, theme.cyan, 0.7, -time * 0.18, TAU * 0.76, 1.4);
    this.ring(0.37, -0.13, theme.accent, 0.6, time * 0.12, TAU * 0.78, 1.3);
    this.ring(0.22, 0.22, theme.cyan, 0.22);
    const center = this.project({ x: 0, y: 0.34, z: 0 });
    this.glow(center, theme.accent, 85 * this.camera.zoom, theme.dark ? 0.23 : 0.12);
    // Eight jointed legs in world space make the central spider rotate with the camera.
    for (const side of [-1, 1]) {
      for (let leg = 0; leg < 4; leg += 1) {
        const z = (leg - 1.5) * 0.065;
        const sway = this.active && !this.reducedMotion ? Math.sin(time * 4 + leg) * 0.014 : 0;
        this.path([{ x: side * 0.04, y: 0.35, z }, { x: side * (0.17 + (leg % 2) * 0.045), y: 0.42, z: z * 1.6 + sway }, { x: side * (0.25 + (leg % 2) * 0.035), y: 0.17, z: z * 2.1 }], theme.cyan, 0.85, 1.4);
      }
    }
    const body = ctx.createRadialGradient(center.x - 4, center.y - 5, 1, center.x, center.y, 21 * center.scale * this.camera.zoom);
    body.addColorStop(0, theme.dark ? '#e0faff' : '#ffffff');
    body.addColorStop(0.35, theme.cyan);
    body.addColorStop(1, theme.accent);
    ctx.shadowColor = theme.cyan;
    ctx.shadowBlur = theme.dark ? 16 : 6;
    ctx.fillStyle = body;
    ctx.beginPath();
    ctx.ellipse(center.x, center.y, 11 * center.scale * this.camera.zoom, 16 * center.scale * this.camera.zoom, this.camera.yaw, 0, TAU);
    ctx.fill();
    ctx.shadowBlur = 0;
    const head = this.project({ x: 0, y: 0.36, z: -0.07 });
    ctx.fillStyle = theme.cyan;
    ctx.beginPath();
    ctx.arc(head.x, head.y, 6 * head.scale * this.camera.zoom, 0, TAU);
    ctx.fill();
    this.ring(0.15 + Math.sin(time * 0.9) * 0.012, 0.34, theme.cyan, 0.22);
  }

  private node(node: WebNode, index: number, time: number): SceneNode {
    const { ctx, theme } = this;
    const position = nodePosition(index, this.nodes.length);
    const base = { ...position, y: -0.28 };
    const point = this.project(position);
    const color = theme.status[node.status ?? 'idle'] ?? theme.status.idle!;
    const selected = this.selected === node.id;
    const running = node.status === 'running';
    const r = (running ? 7 : 5.5) * point.scale * this.camera.zoom;
    this.ring(0.11, -0.28, color, 0.35);
    this.path([base, position], color, running || selected ? 0.7 : 0.25);
    if (running || selected || node.status === 'error') {
      const left = this.project({ ...base, x: base.x - 0.05 });
      const right = this.project({ ...base, x: base.x + 0.05 });
      const beam = ctx.createLinearGradient(point.x, point.y, left.x, left.y);
      beam.addColorStop(0, color);
      beam.addColorStop(1, 'transparent');
      ctx.globalAlpha = theme.dark ? 0.18 : 0.1;
      ctx.fillStyle = beam;
      ctx.beginPath(); ctx.moveTo(point.x, point.y); ctx.lineTo(left.x, left.y); ctx.lineTo(right.x, right.y); ctx.closePath(); ctx.fill();
      ctx.globalAlpha = 1;
    }
    this.glow(point, color, running || selected ? 28 : 17, theme.dark ? 0.3 : 0.14);
    ctx.shadowColor = color;
    ctx.shadowBlur = theme.dark ? 14 : 0;
    const orb = ctx.createRadialGradient(point.x - r * 0.3, point.y - r * 0.4, 0, point.x, point.y, r);
    orb.addColorStop(0, theme.dark ? '#edfbff' : '#ffffff'); orb.addColorStop(0.45, color); orb.addColorStop(1, color);
    ctx.fillStyle = orb;
    ctx.beginPath(); ctx.arc(point.x, point.y, r, 0, TAU); ctx.fill();
    ctx.shadowBlur = 0;
    if (running || selected) {
      ctx.globalAlpha = 0.5;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath(); ctx.arc(point.x, point.y, r + 5 + Math.sin(time * 2.5) * 2, 0, TAU); ctx.stroke();
      ctx.globalAlpha = 1;
    }
    return { ...node, ...point, color };
  }

  draw(time: number): SceneNode[] {
    const { ctx } = this;
    ctx.save();
    this.background(time);
    this.floor(time);
    this.web(time);
    this.links(time);
    const ordered = this.nodes.map((node, index) => ({ node, index, point: this.project(nodePosition(index, this.nodes.length)) }))
      .sort((a, b) => b.point.depth - a.point.depth);
    const projected: SceneNode[] = [];
    ordered.filter(({ point }) => point.depth > 0).forEach(({ node, index }) => projected.push(this.node(node, index, time)));
    this.core(time);
    ordered.filter(({ point }) => point.depth <= 0).forEach(({ node, index }) => projected.push(this.node(node, index, time)));
    ctx.restore();
    return projected;
  }
}
