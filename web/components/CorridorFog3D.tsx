"use client";

import { useEffect, useRef, useState } from "react";
import type { VisibilityPoint } from "@/lib/api";

interface CorridorFog3DProps {
  points: VisibilityPoint[];
  trainLabel: string;
  tone: "red" | "amber" | "green";
}

interface Vec3 {
  x: number;
  y: number;
  z: number;
}

interface Projected {
  sx: number;
  sy: number;
  depth: number;
  scale: number;
}

const TONE_PALETTE = {
  red: {
    rail: "#e0283f",
    railGlow: "rgba(224, 40, 63, 0.36)",
    fogCore: "rgba(224, 40, 63, 0.38)",
    fogOuter: "rgba(210, 214, 224, 0.16)",
    pin: "#ff6b7a",
    badgeBorder: "rgba(224, 40, 63, 0.55)",
    badgeDot: "#e0283f",
  },
  amber: {
    rail: "#f2a900",
    railGlow: "rgba(242, 169, 0, 0.34)",
    fogCore: "rgba(242, 169, 0, 0.32)",
    fogOuter: "rgba(220, 215, 200, 0.16)",
    pin: "#f7c74a",
    badgeBorder: "rgba(242, 169, 0, 0.55)",
    badgeDot: "#f2a900",
  },
  green: {
    rail: "#22b562",
    railGlow: "rgba(34, 181, 98, 0.3)",
    fogCore: "rgba(34, 181, 98, 0.22)",
    fogOuter: "rgba(185, 210, 198, 0.11)",
    pin: "#55d68a",
    badgeBorder: "rgba(34, 181, 98, 0.5)",
    badgeDot: "#22b562",
  },
} as const;

function fogSeverity(meters: number): number {
  return Math.max(0, Math.min(1, 1 - meters / 700));
}

function clamp(v: number, min: number, max: number): number {
  return Math.max(min, Math.min(max, v));
}

function sampleSpline(nodes: Vec3[], t: number): { pos: Vec3; tan: Vec3 } {
  const n = nodes.length;
  if (n === 0) return { pos: { x: 0, y: 0, z: 0 }, tan: { x: 1, y: 0, z: 0 } };
  if (n === 1) return { pos: nodes[0], tan: { x: 1, y: 0, z: 0 } };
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

export function CorridorFog3D({ points, trainLabel, tone }: CorridorFog3DProps) {
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [paused, setPaused] = useState(false);

  const cameraRef = useRef({ yaw: -0.22, pitch: 0.46 });
  const dragRef = useRef({ active: false, lastX: 0, lastY: 0 });
  const timeRef = useRef(0.32);
  const pausedRef = useRef(false);

  useEffect(() => {
    pausedRef.current = paused;
  }, [paused]);

  const worstPoint =
    points.length > 0
      ? points.reduce((min, p) => (p.meters < min.meters ? p : min), points[0])
      : null;

  useEffect(() => {
    const media = window.matchMedia("(prefers-reduced-motion: reduce)");
    if (media.matches) {
      pausedRef.current = true;
    }
    const onChange = (e: MediaQueryListEvent) => {
      setPaused(e.matches);
    };
    media.addEventListener("change", onChange);
    return () => media.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    const canvas = canvasRef.current;
    const wrap = wrapRef.current;
    if (!canvas || !wrap) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const palette = TONE_PALETTE[tone];
    if (points.length === 0) {
      ctx.clearRect(0, 0, canvas.width, canvas.height);
      return;
    }
    const safePoints = points;

    const stationNodes: Vec3[] = safePoints.map((pt, idx) => {
      const u = safePoints.length === 1 ? 0.5 : idx / (safePoints.length - 1);
      const x = (u - 0.5) * 4.9;
      const z = Math.sin(u * Math.PI * 1.45 - 0.65) * 0.72 + Math.cos(u * Math.PI * 2.1) * 0.12;
      const sev = fogSeverity(pt.meters);
      return { x, y: 0.16 + sev * 0.24, z };
    });

    const worstIdx = safePoints.reduce(
      (best, p, i) => (p.meters < safePoints[best].meters ? i : best),
      0,
    );

    const railSamples: Vec3[] = [];
    const totalSamples = 54;
    for (let i = 0; i <= totalSamples; i += 1) {
      railSamples.push(sampleSpline(stationNodes, i / totalSamples).pos);
    }

    const COLS = 18;
    const ROWS = 9;
    const gridW = 6.2;
    const gridD = 2.95;

    function terrainHeight(gx: number, gz: number): number {
      let h = Math.sin(gx * 0.9) * Math.cos(gz * 1.1) * 0.05;
      for (let i = 0; i < stationNodes.length; i += 1) {
        const s = stationNodes[i];
        const sev = fogSeverity(safePoints[i].meters);
        const dx = gx - s.x;
        const dz = gz - s.z;
        h += Math.exp(-(dx * dx + dz * dz) * 1.5) * (0.08 + sev * 0.26);
      }
      return h;
    }

    let width = 640;
    let height = 220;
    let dpr = 1;

    function resize() {
      if (!wrap || !canvas || !ctx) return;
      width = Math.max(260, Math.round(wrap.clientWidth));
      height = Math.max(150, Math.round(wrap.clientHeight));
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

      const camDist = 6.2;
      const fov = Math.min(width * 0.92, height * 2.45);
      const depth = camDist + z2;
      const scale = fov / Math.max(1.2, depth);
      return {
        sx: width * 0.5 + x1 * scale,
        sy: height * 0.58 - y2 * scale,
        depth,
        scale,
      };
    }

    function drawFrame(t: number) {
      if (!ctx) return;
      const sway = pausedRef.current || dragRef.current.active ? 0 : Math.sin(t * 0.55) * 0.09;
      const yaw = cameraRef.current.yaw + sway;
      const pitch = cameraRef.current.pitch;

      ctx.clearRect(0, 0, width, height);

      // Subtle dark obsidian backdrop with soft horizon glow
      const bg = ctx.createRadialGradient(
        width * 0.52,
        height * 0.44,
        12,
        width * 0.52,
        height * 0.5,
        Math.max(width, height) * 0.72,
      );
      bg.addColorStop(0, "rgba(28, 31, 38, 0.92)");
      bg.addColorStop(1, "rgba(11, 13, 16, 0.98)");
      ctx.fillStyle = bg;
      ctx.fillRect(0, 0, width, height);

      // 3D Topographic wireframe grid
      ctx.lineWidth = 1;
      for (let r = 0; r <= ROWS; r += 1) {
        const gz = (r / ROWS - 0.5) * gridD;
        ctx.beginPath();
        for (let c = 0; c <= COLS; c += 1) {
          const gx = (c / COLS - 0.5) * gridW;
          const pr = project({ x: gx, y: terrainHeight(gx, gz) - 0.14, z: gz }, yaw, pitch);
          if (c === 0) ctx.moveTo(pr.sx, pr.sy);
          else ctx.lineTo(pr.sx, pr.sy);
        }
        const fade = 0.045 + (r / ROWS) * 0.08;
        ctx.strokeStyle = `rgba(218, 222, 232, ${fade.toFixed(3)})`;
        ctx.stroke();
      }
      for (let c = 0; c <= COLS; c += 1) {
        const gx = (c / COLS - 0.5) * gridW;
        ctx.beginPath();
        for (let r = 0; r <= ROWS; r += 1) {
          const gz = (r / ROWS - 0.5) * gridD;
          const pr = project({ x: gx, y: terrainHeight(gx, gz) - 0.14, z: gz }, yaw, pitch);
          if (r === 0) ctx.moveTo(pr.sx, pr.sy);
          else ctx.lineTo(pr.sx, pr.sy);
        }
        ctx.strokeStyle = "rgba(218, 222, 232, 0.055)";
        ctx.stroke();
      }

      // Ground shadow ribbon under track
      ctx.beginPath();
      railSamples.forEach((s, idx) => {
        const pr = project({ x: s.x, y: terrainHeight(s.x, s.z) - 0.12, z: s.z }, yaw, pitch);
        if (idx === 0) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      });
      ctx.strokeStyle = "rgba(0, 0, 0, 0.55)";
      ctx.lineWidth = 8;
      ctx.lineCap = "round";
      ctx.stroke();

      // Volumetric 3D fog columns behind stations (depth sorted)
      const fogItems = safePoints
        .map((pt, i) => ({ pt, node: stationNodes[i], pr: project(stationNodes[i], yaw, pitch), i }))
        .sort((a, b) => b.pr.depth - a.pr.depth);

      for (const item of fogItems) {
        const sev = fogSeverity(item.pt.meters);
        if (sev <= 0.12) continue;
        const base = project({ x: item.node.x, y: item.node.y - 0.04, z: item.node.z }, yaw, pitch);
        const top = project({ x: item.node.x, y: item.node.y + 0.36 + sev * 0.78, z: item.node.z }, yaw, pitch);
        const rx = (0.34 + sev * 0.42) * base.scale;
        const ry = Math.max(10, Math.abs(base.sy - top.sy));

        // Soft glowing fog column
        const grad = ctx.createRadialGradient(
          base.sx,
          base.sy - ry * 0.32,
          rx * 0.08,
          base.sx,
          base.sy - ry * 0.3,
          Math.max(rx, ry * 0.95),
        );
        grad.addColorStop(0, item.i === worstIdx ? palette.fogCore : palette.fogOuter);
        grad.addColorStop(0.55, palette.fogOuter);
        grad.addColorStop(1, "rgba(13, 15, 17, 0)");
        ctx.fillStyle = grad;
        ctx.beginPath();
        ctx.ellipse(base.sx, base.sy - ry * 0.32, rx * 1.15, ry * 0.75, 0, 0, Math.PI * 2);
        ctx.fill();

        // Thin vertical beacon stem for dense fog stops
        if (sev > 0.55) {
          ctx.beginPath();
          ctx.moveTo(base.sx, base.sy);
          ctx.lineTo(top.sx, top.sy + 10);
          ctx.strokeStyle = item.i === worstIdx ? palette.railGlow : "rgba(220,224,235,0.18)";
          ctx.lineWidth = 1.4;
          ctx.stroke();
        }
      }

      // Elevated 3D Railway Track (glow + crisp core + cross sleepers)
      ctx.beginPath();
      railSamples.forEach((s, idx) => {
        const pr = project(s, yaw, pitch);
        if (idx === 0) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      });
      ctx.strokeStyle = palette.railGlow;
      ctx.lineWidth = 9;
      ctx.lineJoin = "round";
      ctx.lineCap = "round";
      ctx.stroke();

      ctx.beginPath();
      railSamples.forEach((s, idx) => {
        const pr = project(s, yaw, pitch);
        if (idx === 0) ctx.moveTo(pr.sx, pr.sy);
        else ctx.lineTo(pr.sx, pr.sy);
      });
      ctx.strokeStyle = palette.rail;
      ctx.lineWidth = 2.6;
      ctx.stroke();

      // Animated 3D miniature express locomotive along the spline
      const trainT = pausedRef.current ? 0.42 : (0.14 + ((t * 0.08) % 0.72));
      const { pos: tp, tan } = sampleSpline(stationNodes, trainT);
      const tLen = Math.hypot(tan.x, tan.z) || 1;
      const dx = (tan.x / tLen) * 0.24;
      const dz = (tan.z / tLen) * 0.24;
      const nx = (-tan.z / tLen) * 0.1;
      const nz = (tan.x / tLen) * 0.1;
      const hLoco = 0.22;

      const cornersBase: Vec3[] = [
        { x: tp.x - dx - nx, y: tp.y + 0.02, z: tp.z - dz - nz },
        { x: tp.x + dx - nx, y: tp.y + 0.02, z: tp.z + dz - nz },
        { x: tp.x + dx + nx, y: tp.y + 0.02, z: tp.z + dz + nz },
        { x: tp.x - dx + nx, y: tp.y + 0.02, z: tp.z - dz + nz },
      ];
      const cornersTop: Vec3[] = cornersBase.map((v) => ({ x: v.x, y: v.y + hLoco, z: v.z }));
      const pb = cornersBase.map((v) => project(v, yaw, pitch));
      const pt = cornersTop.map((v) => project(v, yaw, pitch));

      // Headlight volumetric beam
      const nose = project({ x: tp.x + dx * 1.15, y: tp.y + 0.1, z: tp.z + dz * 1.15 }, yaw, pitch);
      const beamTip = project({ x: tp.x + dx * 3.8, y: tp.y + 0.06, z: tp.z + dz * 3.8 }, yaw, pitch);
      const beamGrad = ctx.createLinearGradient(nose.sx, nose.sy, beamTip.sx, beamTip.sy);
      beamGrad.addColorStop(0, "rgba(255, 224, 150, 0.55)");
      beamGrad.addColorStop(1, "rgba(255, 224, 150, 0)");
      ctx.fillStyle = beamGrad;
      ctx.beginPath();
      ctx.moveTo(nose.sx, nose.sy - 2);
      ctx.lineTo(beamTip.sx + 10, beamTip.sy - 14);
      ctx.lineTo(beamTip.sx - 6, beamTip.sy + 14);
      ctx.closePath();
      ctx.fill();

      // Draw locomotive faces (crimson body + warm cream roof)
      const drawPoly = (pts: Projected[], fill: string, stroke?: string) => {
        ctx.beginPath();
        pts.forEach((p, idx) => (idx === 0 ? ctx.moveTo(p.sx, p.sy) : ctx.lineTo(p.sx, p.sy)));
        ctx.closePath();
        ctx.fillStyle = fill;
        ctx.fill();
        if (stroke) {
          ctx.strokeStyle = stroke;
          ctx.lineWidth = 0.8;
          ctx.stroke();
        }
      };
      drawPoly([pb[0], pb[1], pt[1], pt[0]], "#9f1628", "rgba(255,255,255,0.2)");
      drawPoly([pb[3], pb[2], pt[2], pt[3]], "#b81d32", "rgba(255,255,255,0.2)");
      drawPoly([pb[1], pb[2], pt[2], pt[1]], "#d62839", "rgba(255,255,255,0.35)");
      drawPoly([pt[0], pt[1], pt[2], pt[3]], "#f3efe4", "rgba(255,255,255,0.45)");

      // Glowing headlight dot
      ctx.beginPath();
      ctx.arc(nose.sx, nose.sy, 3.2, 0, Math.PI * 2);
      ctx.fillStyle = "#ffe596";
      ctx.fill();

      // Station nodes & crisp minimal labels (skip crowding if many stations)
      const labelStep = safePoints.length > 6 ? 2 : 1;
      for (let i = 0; i < safePoints.length; i += 1) {
        const ptInfo = safePoints[i];
        const pr = project(stationNodes[i], yaw, pitch);
        const isWorst = i === worstIdx;
        const isEnd = i === 0 || i === safePoints.length - 1;

        ctx.beginPath();
        ctx.arc(pr.sx, pr.sy, isWorst ? 5.5 : 3.6, 0, Math.PI * 2);
        ctx.fillStyle = isWorst ? palette.pin : "#f5f2eb";
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = isWorst ? palette.rail : "rgba(13, 15, 17, 0.9)";
        ctx.stroke();

        if (isEnd || isWorst || i % labelStep === 0) {
          ctx.font = '600 11px "IBM Plex Mono", ui-monospace, monospace';
          ctx.textAlign = "center";
          ctx.fillStyle = isWorst ? "#ffffff" : "rgba(235, 232, 224, 0.85)";
          ctx.fillText(ptInfo.code, pr.sx, pr.sy + 17);

          ctx.font = '500 10px "IBM Plex Mono", ui-monospace, monospace';
          ctx.fillStyle = isWorst ? palette.pin : "rgba(175, 178, 186, 0.82)";
          ctx.fillText(`${ptInfo.meters}m`, pr.sx, pr.sy + 29);
        }
      }
    }

    resize();
    drawFrame(timeRef.current);

    let raf = 0;
    let lastTs = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - lastTs) / 1000);
      lastTs = now;
      if (!pausedRef.current) {
        timeRef.current += dt;
      }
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
  }, [points, tone]);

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
    cameraRef.current.yaw = clamp(cameraRef.current.yaw + dx * 0.008, -0.75, 0.75);
    cameraRef.current.pitch = clamp(cameraRef.current.pitch + dy * 0.006, 0.24, 0.86);
  }

  function onPointerUp(e: React.PointerEvent<HTMLCanvasElement>) {
    if (dragRef.current.active) {
      e.currentTarget.releasePointerCapture(e.pointerId);
      dragRef.current.active = false;
    }
  }

  const pal = TONE_PALETTE[tone];

  return (
    <div className="kc-3d-card-body">
      <div ref={wrapRef} className="kc-3d-wrap">
        <canvas
          ref={canvasRef}
          className="kc-3d-canvas"
          aria-label={`Interactive 3D fog corridor for train ${trainLabel}. Drag to tilt view.`}
          onPointerDown={onPointerDown}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
          onPointerCancel={onPointerUp}
        />
        <button
          type="button"
          className="kc-3d-toggle"
          aria-label={paused ? "Play 3D corridor motion" : "Pause 3D corridor motion"}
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
        {points.length === 0 ? (
          <div className="kc-3d-empty" role="status">
            Waiting for live station visibility readings…
          </div>
        ) : null}
      </div>
      {worstPoint ? (
        <div className="kc-3d-meta-bar">
          <div className="kc-3d-badge" style={{ borderColor: pal.badgeBorder }}>
            <span className="kc-3d-badge__dot" style={{ background: pal.badgeDot }} />
            <span>
              {worstPoint.meters < 150 ? "Dense fog" : worstPoint.meters < 400 ? "Mist" : "Clear"}{" "}
              · {worstPoint.code} {worstPoint.meters}m
            </span>
          </div>
          <span className="kc-mono kc-3d-drag-note">Drag to tilt</span>
        </div>
      ) : null}
    </div>
  );
}
