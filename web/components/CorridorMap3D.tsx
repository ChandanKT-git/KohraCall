"use client";

import { useEffect, useRef, useState } from "react";

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface Projected {
  sx: number;
  sy: number;
  scale: number;
  depth: number;
}

interface MapStop {
  code: string;
  label: string;
  pos: Vec3;
  fog: boolean;
}

const MAP_STOPS: MapStop[] = [
  { code: "PRYJ", label: "Prayagraj", pos: { x: -2.4, y: 0.04, z: 0.72 }, fog: false },
  { code: "FTP", label: "Fatehpur", pos: { x: -1.35, y: 0.06, z: 0.18 }, fog: false },
  { code: "CNB", label: "Kanpur", pos: { x: -0.35, y: 0.14, z: -0.22 }, fog: true },
  { code: "ETW", label: "Etawah", pos: { x: 0.72, y: 0.14, z: -0.42 }, fog: true },
  { code: "ALJN", label: "Aligarh", pos: { x: 1.65, y: 0.06, z: 0.08 }, fog: false },
  { code: "NDLS", label: "New Delhi", pos: { x: 2.45, y: 0.05, z: -0.36 }, fog: false },
];

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function sampleSpline(nodes: Vec3[], t: number): { pos: Vec3; tan: Vec3 } {
  const n = nodes.length;
  const scaled = clamp(t, 0, 1) * (n - 1);
  const idx = Math.min(n - 2, Math.floor(scaled));
  const f = scaled - idx;
  const p0 = nodes[Math.max(0, idx - 1)];
  const p1 = nodes[idx];
  const p2 = nodes[idx + 1];
  const p3 = nodes[Math.min(n - 1, idx + 2)];
  const f2 = f * f;
  const f3 = f2 * f;

  const interp = (a: number, b: number, c: number, d: number) =>
    0.5 *
    (2 * b +
      (-a + c) * f +
      (2 * a - 5 * b + 4 * c - d) * f2 +
      (-a + 3 * b - 3 * c + d) * f3);

  const deriv = (a: number, b: number, c: number, d: number) =>
    0.5 *
    ((-a + c) +
      2 * (2 * a - 5 * b + 4 * c - d) * f +
      3 * (-a + 3 * b - 3 * c + d) * f2);

  return {
    pos: {
      x: interp(p0.x, p1.x, p2.x, p3.x),
      y: interp(p0.y, p1.y, p2.y, p3.y),
      z: interp(p0.z, p1.z, p2.z, p3.z),
    },
    tan: {
      x: deriv(p0.x, p1.x, p2.x, p3.x),
      y: deriv(p0.y, p1.y, p2.y, p3.y),
      z: deriv(p0.z, p1.z, p2.z, p3.z),
    },
  };
}

export function CorridorMap3D() {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [paused, setPaused] = useState(false);

  const cameraRef = useRef({ yaw: -0.14, pitch: 0.56 });
  const dragRef = useRef({ active: false, lastX: 0, lastY: 0 });
  const timeRef = useRef(0.36);
  const pausedRef = useRef(false);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (media.matches) {
      pausedRef.current = true;
    }
    const onChange = (e: MediaQueryListEvent) => setPaused(e.matches);
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const wrap = wrapRef.current;
    const canvas = canvasRef.current;
    if (!wrap || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const nodes = MAP_STOPS.map((s) => s.pos);
    const totalSamples = 72;
    const track: Vec3[] = [];
    for (let i = 0; i <= totalSamples; i += 1) {
      track.push(sampleSpline(nodes, i / totalSamples).pos);
    }

    let width = 620;
    let height = 340;
    let dpr = 1;

    function resize() {
      if (!wrap || !canvas || !ctx) return;
      width = Math.max(260, Math.round(wrap.clientWidth));
      height = Math.max(200, Math.round(wrap.clientHeight));
      dpr = Math.min(2, window.devicePixelRatio || 1);
      if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
        canvas.width = Math.round(width * dpr);
        canvas.height = Math.round(height * dpr);
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function project(p: Vec3, yaw: number, pitch: number): Projected {
      const cy = Math.cos(yaw);
      const sy = Math.sin(yaw);
      const x1 = p.x * cy - p.z * sy;
      const z1 = p.x * sy + p.z * cy;
      const cp = Math.cos(pitch);
      const sp = Math.sin(pitch);
      const y2 = p.y * cp - z1 * sp;
      const z2 = p.y * sp + z1 * cp;
      const dist = 5.9;
      const fov = Math.min(width * 0.94, height * 1.92);
      const depth = dist + z2;
      const scale = fov / Math.max(1.2, depth);
      return {
        sx: width * 0.49 + x1 * scale,
        sy: height * 0.56 - y2 * scale,
        scale,
        depth,
      };
    }

    function drawFrame(t: number) {
      if (!ctx) return;
      const sway = pausedRef.current || dragRef.current.active ? 0 : Math.sin(t * 0.5) * 0.055;
      const yaw = cameraRef.current.yaw + sway;
      const pitch = cameraRef.current.pitch;

      // Warm sandstone cartographic background
      const bg = ctx.createRadialGradient(
        width * 0.52,
        height * 0.42,
        18,
        width * 0.5,
        height * 0.5,
        Math.max(width, height) * 0.72,
      );
      bg.addColorStop(0, "#f8f5ed");
      bg.addColorStop(1, "#e7dfd0");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, width, height);

      // Subtle tilted 3D cartographic grid lines
      ctx.lineWidth = 1;
      ctx.strokeStyle = "rgba(38, 34, 28, 0.075)";
      const cols = 12;
      const rows = 8;
      for (let r = 0; r <= rows; r += 1) {
        const gz = (r / rows - 0.5) * 2.9;
        ctx.beginPath();
        for (let c = 0; c <= cols; c += 1) {
          const gx = (c / cols - 0.5) * 6.4;
          const pr = project({ x: gx, y: 0, z: gz }, yaw, pitch);
          if (c === 0) ctx.moveTo(pr.sx, pr.sy);
          else ctx.lineTo(pr.sx, pr.sy);
        }
        ctx.stroke();
      }
      for (let c = 0; c <= cols; c += 1) {
        const gx = (c / cols - 0.5) * 6.4;
        ctx.beginPath();
        for (let r = 0; r <= rows; r += 1) {
          const gz = (r / rows - 0.5) * 2.9;
          const pr = project({ x: gx, y: 0, z: gz }, yaw, pitch);
          if (r === 0) ctx.moveTo(pr.sx, pr.sy);
          else ctx.lineTo(pr.sx, pr.sy);
        }
        ctx.stroke();
      }

      // Soft topographic contour rings around the fog basin (CNB - ETW)
      const cnbCenter = project({ x: 0.16, y: 0.02, z: -0.32 }, yaw, pitch);
      for (let k = 1; k <= 3; k += 1) {
        ctx.beginPath();
        ctx.ellipse(
          cnbCenter.sx,
          cnbCenter.sy,
          (0.65 + k * 0.42) * cnbCenter.scale,
          (0.32 + k * 0.18) * cnbCenter.scale,
          -0.08,
          0,
          Math.PI * 2,
        );
        ctx.strokeStyle = k === 1 ? "rgba(200, 16, 46, 0.2)" : "rgba(38, 34, 28, 0.075)";
        ctx.stroke();
      }

      // Soft drifting mist haze over Kanpur - Etawah
      const mistOffset = pausedRef.current ? 0 : Math.sin(t * 0.7) * 8;
      const fogGrad = ctx.createRadialGradient(
        cnbCenter.sx + mistOffset,
        cnbCenter.sy - 10,
        10,
        cnbCenter.sx + mistOffset,
        cnbCenter.sy - 6,
        1.55 * cnbCenter.scale,
      );
      fogGrad.addColorStop(0, "rgba(214, 40, 57, 0.22)");
      fogGrad.addColorStop(0.55, "rgba(235, 228, 214, 0.45)");
      fogGrad.addColorStop(1, "rgba(235, 228, 214, 0)");
      ctx.fillStyle = fogGrad;
      ctx.beginPath();
      ctx.ellipse(
        cnbCenter.sx + mistOffset,
        cnbCenter.sy - 8,
        1.58 * cnbCenter.scale,
        0.72 * cnbCenter.scale,
        -0.08,
        0,
        Math.PI * 2,
      );
      ctx.fill();

      // Track shadow
      ctx.beginPath();
      track.forEach((p, i) => {
        const pr = project({ x: p.x, y: 0.01, z: p.z }, yaw, pitch);
        if (i === 0) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      });
      ctx.strokeStyle = "rgba(20, 18, 16, 0.14)";
      ctx.lineWidth = 8;
      ctx.lineCap = "round";
      ctx.stroke();

      // Clear slate base track
      ctx.beginPath();
      track.forEach((p, i) => {
        const pr = project(p, yaw, pitch);
        if (i === 0) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      });
      ctx.strokeStyle = "#8a857b";
      ctx.lineWidth = 3.2;
      ctx.stroke();

      // Dense fog crimson highlighted segment (FTP -> ETW -> ALJN)
      const fogStart = Math.floor(totalSamples * 0.28);
      const fogEnd = Math.floor(totalSamples * 0.72);
      ctx.beginPath();
      for (let i = fogStart; i <= fogEnd; i += 1) {
        const pr = project(track[i], yaw, pitch);
        if (i === fogStart) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      }
      ctx.strokeStyle = "rgba(214, 40, 57, 0.28)";
      ctx.lineWidth = 11;
      ctx.lineCap = "round";
      ctx.stroke();

      ctx.beginPath();
      for (let i = fogStart; i <= fogEnd; i += 1) {
        const pr = project(track[i], yaw, pitch);
        if (i === fogStart) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      }
      ctx.strokeStyle = "#d62839";
      ctx.lineWidth = 4;
      ctx.stroke();

      // Station dots & labels
      MAP_STOPS.forEach((st) => {
        const pr = project(st.pos, yaw, pitch);
        ctx.beginPath();
        ctx.arc(pr.sx, pr.sy, st.fog ? 5.5 : 4.2, 0, Math.PI * 2);
        ctx.fillStyle = st.fog ? "#d62839" : "#ffffff";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = st.fog ? "#ffffff" : "#5e5a53";
        ctx.stroke();

        ctx.font = '600 11px "IBM Plex Mono", ui-monospace, monospace';
        ctx.textAlign = "center";
        ctx.fillStyle = st.fog ? "#9e1424" : "#3a3731";
        ctx.fillText(st.code, pr.sx, pr.sy + 18);
      });

      // Extruded 3D crimson express train moving along spline
      const trainT = pausedRef.current ? 0.44 : 0.14 + ((t * 0.085) % 0.72);
      const { pos: tp, tan } = sampleSpline(nodes, trainT);
      const len = Math.hypot(tan.x, tan.z) || 1;
      const dx = (tan.x / len) * 0.26;
      const dz = (tan.z / len) * 0.26;
      const nx = (-tan.z / len) * 0.11;
      const nz = (tan.x / len) * 0.11;
      const th = 0.24;

      const base: Vec3[] = [
        { x: tp.x - dx - nx, y: tp.y + 0.02, z: tp.z - dz - nz },
        { x: tp.x + dx - nx, y: tp.y + 0.02, z: tp.z + dz - nz },
        { x: tp.x + dx + nx, y: tp.y + 0.02, z: tp.z + dz + nz },
        { x: tp.x - dx + nx, y: tp.y + 0.02, z: tp.z - dz + nz },
      ];
      const top: Vec3[] = base.map((v) => ({ x: v.x, y: v.y + th, z: v.z }));
      const pb = base.map((v) => project(v, yaw, pitch));
      const pt = top.map((v) => project(v, yaw, pitch));

      const poly = (pts: Projected[], fill: string, stroke?: string) => {
        ctx.beginPath();
        pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.sx, p.sy) : ctx.lineTo(p.sx, p.sy)));
        ctx.closePath();
        ctx.fillStyle = fill;
        ctx.fill();
        if (stroke) {
          ctx.strokeStyle = stroke;
          ctx.lineWidth = 0.9;
          ctx.stroke();
        }
      };

      poly([pb[0], pb[1], pt[1], pt[0]], "#9e1424");
      poly([pb[3], pb[2], pt[2], pt[3]], "#c8102e");
      poly([pb[1], pb[2], pt[2], pt[1]], "#e0283f", "rgba(255,255,255,0.45)");
      poly([pt[0], pt[1], pt[2], pt[3]], "#f8f4ec", "rgba(200,16,46,0.35)");

      // Subtle red location pin hovering over CNB
      const cnbPin = project({ x: -0.35, y: 0.42, z: -0.22 }, yaw, pitch);
      const cnbBase = project({ x: -0.35, y: 0.14, z: -0.22 }, yaw, pitch);

      ctx.beginPath();
      ctx.moveTo(cnbBase.sx, cnbBase.sy);
      ctx.lineTo(cnbPin.sx, cnbPin.sy + 6);
      ctx.strokeStyle = "rgba(214, 40, 57, 0.55)";
      ctx.lineWidth = 1.6;
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cnbPin.sx, cnbPin.sy, 11, 0, Math.PI * 2);
      ctx.fillStyle = "#c8102e";
      ctx.fill();
      ctx.lineWidth = 2.5;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();

      ctx.beginPath();
      ctx.arc(cnbPin.sx, cnbPin.sy, 3.6, 0, Math.PI * 2);
      ctx.fillStyle = "#ffffff";
      ctx.fill();
    }

    resize();
    drawFrame(timeRef.current);

    let raf = 0;
    let lastTs = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;
      if (!pausedRef.current) timeRef.current += dt;
      drawFrame(timeRef.current);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);

    const ro = new ResizeObserver(() => {
      resize();
      drawFrame(timeRef.current);
    });
    ro.observe(wrap);

    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
    };
  }, []);

  function onPointerDown(e: React.PointerEvent<HTMLCanvasElement>) {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = { active: true, lastX: e.clientX, lastY: e.clientY };
  }

  function onPointerMove(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.lastX;
    const dy = e.clientY - dragRef.current.lastY;
    dragRef.current.lastX = e.clientX;
    dragRef.current.lastY = e.clientY;
    cameraRef.current.yaw = clamp(cameraRef.current.yaw + dx * 0.008, -0.68, 0.68);
    cameraRef.current.pitch = clamp(cameraRef.current.pitch + dy * 0.006, 0.28, 0.88);
  }

  function onPointerUp(e: React.PointerEvent<HTMLCanvasElement>) {
    if (dragRef.current.active) {
      e.currentTarget.releasePointerCapture(e.pointerId);
      dragRef.current.active = false;
    }
  }

  return (
    <div className="kc-map3d-card">
      <div className="kc-map3d-bar">
        <div className="kc-map3d-callout">
          <span className="kc-map3d-callout__dot" aria-hidden="true" />
          <div>
            <strong>High fog</strong>
            <span>Visibility: 40 m · CNB to ETW</span>
          </div>
        </div>
        <button
          type="button"
          className="kc-map3d-toggle"
          aria-label={paused ? "Play 3D map motion" : "Pause 3D map motion"}
          onClick={() => setPaused((p) => !p)}
        >
          {paused ? (
            <svg viewBox="0 0 16 16" width="12" height="12" fill="currentColor" aria-hidden="true">
              <path d="M4 2.5 13 8l-9 5.5V2.5Z" />
            </svg>
          ) : (
            <svg viewBox="0 0 16 16" width="12" height="12" fill="currentColor" aria-hidden="true">
              <rect x="3.5" y="2.5" width="3" height="11" rx="0.8" />
              <rect x="9.5" y="2.5" width="3" height="11" rx="0.8" />
            </svg>
          )}
        </button>
      </div>
      <div ref={wrapRef} className="kc-map3d-wrap">
        <canvas
          ref={canvasRef}
          className="kc-map3d-canvas"
          aria-label="Interactive 3D topographic fog map showing Kanpur to Etawah dense fog corridor. Drag to tilt."
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        />
      </div>
    </div>
  );
}
