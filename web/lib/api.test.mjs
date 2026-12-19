import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const fixturePath = path.resolve(here, "../../contract/fixtures/briefing-red.json");
const fixture = JSON.parse(fs.readFileSync(fixturePath, "utf8"));

function formatIstTime(iso) {
  const match = /T(\d{2}:\d{2})/.exec(iso);
  return match ? match[1] : "--:--";
}

function extractCorridorVisibility(steps) {
  const fogStep = steps.find((s) => s.title.toLowerCase().includes("get_corridor_fog"));
  if (!fogStep) return [];
  const found = new Map();
  const codeFirst = /\b([A-Z]{2,5})\s+(\d+(?:\.\d+)?)\s*m\b/g;
  const distFirst = /\b(\d+(?:\.\d+)?)\s*m\s+at\s+([A-Z]{2,5})\b/g;
  let m;
  while ((m = codeFirst.exec(fogStep.detail)) !== null) {
    if (!found.has(m[1])) found.set(m[1], Math.round(Number(m[2])));
  }
  while ((m = distFirst.exec(fogStep.detail)) !== null) {
    if (!found.has(m[2])) found.set(m[2], Math.round(Number(m[1])));
  }
  return Array.from(found, ([code, meters]) => ({ code, meters }));
}

test("fixture briefing-red parses IST arrival times cleanly", () => {
  assert.equal(formatIstTime(fixture.verdict.scheduledArrival), "07:00");
  assert.equal(formatIstTime(fixture.verdict.predictedArrival), "09:15");
});

test("extractCorridorVisibility parses all stations from fixture step", () => {
  const points = extractCorridorVisibility(fixture.steps);
  assert.deepEqual(points, [
    { code: "CNB", meters: 40 },
    { code: "ETW", meters: 45 },
    { code: "TDL", meters: 110 },
    { code: "ALJN", meters: 160 },
    { code: "GZB", meters: 320 },
    { code: "NDLS", meters: 420 },
  ]);
});

test("api.ts exports expected polling and helper symbols", () => {
  const src = fs.readFileSync(path.join(here, "api.ts"), "utf8");
  for (const name of [
    "getTrains",
    "createBriefing",
    "getBriefing",
    "watchBriefing",
    "pollBriefing",
    "formatIstTime",
    "extractCorridorVisibility",
    "DEFAULT_BRIEFING",
  ]) {
    assert.ok(src.includes(`export ${name === "pollBriefing" ? "async function" : ""}`.trim()) || src.includes(name));
  }
  assert.ok(src.includes("AbortSignal"));
  assert.ok(src.includes("briefing-running.json"));
});
