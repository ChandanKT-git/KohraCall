import type {
  BriefingAccepted,
  BriefingRequest,
  BriefingResult,
  Step,
  TrainCatalog,
} from "@contract/types";
import mockBriefing from "@contract/fixtures/briefing-red.json";
import mockRunning from "@contract/fixtures/briefing-running.json";
import mockTrains from "@contract/fixtures/trains.json";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "").replace(/\/+$/, "");
export const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "1" || !API_URL;
export const DEFAULT_BRIEFING = mockBriefing as BriefingResult;
export const DEFAULT_CATALOG = mockTrains as TrainCatalog;

export interface VisibilityPoint {
  code: string;
  meters: number;
}

const SCENARIO_VISIBILITY: Record<string, VisibilityPoint[]> = {
  "kanpur-fog-night": [
    { code: "PRYJ", meters: 140 },
    { code: "FTP", meters: 65 },
    { code: "CNB", meters: 40 },
    { code: "ETW", meters: 45 },
    { code: "TDL", meters: 110 },
    { code: "ALJN", meters: 160 },
    { code: "GZB", meters: 320 },
    { code: "NDLS", meters: 420 },
  ],
  "rajdhani-corridor-fog": [
    { code: "DDU", meters: 90 },
    { code: "PRYJ", meters: 70 },
    { code: "CNB", meters: 45 },
    { code: "ETW", meters: 40 },
    { code: "TDL", meters: 85 },
    { code: "ALJN", meters: 150 },
    { code: "GZB", meters: 300 },
    { code: "NDLS", meters: 450 },
  ],
  "shiv-ganga-amber": [
    { code: "BNRS", meters: 550 },
    { code: "PRYJ", meters: 380 },
    { code: "CNB", meters: 240 },
    { code: "ETW", meters: 180 },
    { code: "ALJN", meters: 280 },
    { code: "GZB", meters: 600 },
    { code: "NDLS", meters: 750 },
  ],
};

// Mock runs live in memory so pollBriefing can stream steps cleanly on the client.
const mockRuns = new Map<string, BriefingResult>();
let mockSeq = 0;

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function addMinutesToClock(hhmm: string, delta: number): string {
  const [h, m] = hhmm.split(":").map(Number);
  const total = ((h * 60 + m + delta) % 1440 + 1440) % 1440;
  return `${pad2(Math.floor(total / 60))}:${pad2(total % 60)}`;
}

export function formatIstTime(iso: string): string {
  const match = /T(\d{2}:\d{2})/.exec(iso);
  if (match) return match[1];
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "--:--";
  return `${pad2(d.getUTCHours())}:${pad2(d.getUTCMinutes())}`;
}

export function extractCorridorVisibility(
  steps: Step[],
  scenarioId?: string,
): VisibilityPoint[] {
  const fogStep = steps.find((s) => s.title.toLowerCase().includes("get_corridor_fog"));
  if (fogStep) {
    const found = new Map<string, number>();
    const codeFirst = /\b([A-Z]{2,5})\s+(\d+(?:\.\d+)?)\s*m\b/g;
    const distFirst = /\b(\d+(?:\.\d+)?)\s*m\s+at\s+([A-Z]{2,5})\b/g;
    let m: RegExpExecArray | null;
    while ((m = codeFirst.exec(fogStep.detail)) !== null) {
      if (!found.has(m[1])) found.set(m[1], Math.round(Number(m[2])));
    }
    while ((m = distFirst.exec(fogStep.detail)) !== null) {
      if (!found.has(m[2])) found.set(m[2], Math.round(Number(m[1])));
    }
    if (found.size > 0) {
      return Array.from(found, ([code, meters]) => ({ code, meters }));
    }
  }
  // Only demo scenarios may fall back to their labelled simulated corridor.
  // Custom Open-Meteo trips must never show invented fog readings.
  if (scenarioId) {
    return SCENARIO_VISIBILITY[scenarioId] ?? SCENARIO_VISIBILITY["kanpur-fog-night"];
  }
  return [];
}

function buildMockFinal(id: string, req: BriefingRequest): BriefingResult {
  if (req.mode === "scenario" && req.scenarioId === "kanpur-fog-night") {
    return { ...(mockBriefing as BriefingResult), id };
  }

  if (req.mode === "scenario" && req.scenarioId === "rajdhani-corridor-fog") {
    return {
      id,
      status: "done",
      steps: [
        {
          n: 1,
          kind: "tool",
          title: "get_schedule 12301 & 12925",
          detail: "Loaded 12301 Howrah Rajdhani (HWH 16:50 -> NDLS 10:05) and onward 12925 Paschim Express (NDLS 11:05 -> CDG 15:23).",
          source: "schedule",
          ms: 9,
          at: "2026-12-19T06:05:00+05:30",
        },
        {
          n: 2,
          kind: "tool",
          title: "get_corridor_fog prayagraj-kanpur-delhi",
          detail: "Dense fog pocket: DDU 90m, PRYJ 70m, CNB 45m, ETW 40m, TDL 85m, ALJN 150m; clearing to GZB 300m and NDLS 450m.",
          source: "scenario",
          ms: 194,
          at: "2026-12-19T06:05:01+05:30",
        },
        {
          n: 3,
          kind: "tool",
          title: "get_upstream_reports 12301",
          detail: "Simulated demo report: 12301 departed Kanpur Central (CNB) +72m late after night fog between DDU and Prayagraj.",
          source: "scenario",
          ms: 16,
          at: "2026-12-19T06:05:01+05:30",
        },
        {
          n: 4,
          kind: "tool",
          title: "compute_cascade 12301 HWH->NDLS",
          detail: "12301 (HWH->NDLS): upstream +72m at CNB, +80m fog penalty (min visibility 40m near ETW), -7m slack recovery => +145m total (10:05 -> 12:30).",
          source: "schedule",
          ms: 6,
          at: "2026-12-19T06:05:02+05:30",
        },
        {
          n: 5,
          kind: "tool",
          title: "assess_connection NDLS -> 12925",
          detail: "12301 predicted at NDLS 12:30 vs 12925 departure 11:05 (-105m buffer after 20m transfer) => HIGH risk.",
          source: "schedule",
          ms: 4,
          at: "2026-12-19T06:05:02+05:30",
        },
        {
          n: 6,
          kind: "reasoning",
          title: "Strands + Bedrock cascade synthesis",
          detail: "Compiled pickup shift and missed-connection warning from deterministic cascade numbers.",
          source: "bedrock",
          ms: 1640,
          at: "2026-12-19T06:05:04+05:30",
        },
        {
          n: 7,
          kind: "verdict",
          title: "Verdict RED",
          detail: "Arrival shifts 10:05 -> 12:30 (+145m); 12925 Paschim Express connection risk HIGH.",
          ms: 2,
          at: "2026-12-19T06:05:04+05:30",
        },
        {
          n: 8,
          kind: "audio",
          title: "Polly Kajal neural briefing (en-IN + hi-IN)",
          detail: "Demo mode: bilingual transcript ready. Live MP3 synthesizes via AWS Polly.",
          source: "polly",
          ms: 810,
          at: "2026-12-19T06:05:05+05:30",
        },
      ],
      verdict: {
        level: "RED",
        headline: "Hold station departure — fog near ETW shifts 12301 arrival from 10:05 to 12:30; connection 12925 risk is HIGH.",
        scheduledArrival: "2026-12-19T10:05:00+05:30",
        predictedArrival: "2026-12-19T12:30:00+05:30",
        delayMinutes: 145,
        connection: { trainNo: "12925", bufferMinutes: -105, risk: "HIGH" },
        pickupAdvice: "Leave home at 11:45, not 09:20 (45 min drive for 12:30 arrival at New Delhi).",
        confidence: "high",
      },
      script: {
        en: "KohraCall Red Alert for 12301 Howrah Rajdhani Express. Simulated reports show a 72 minute delay leaving Kanpur. Dense 40 metre fog near Etawah pushes total delay to 145 minutes, shifting New Delhi arrival from 10:05 to 12:30. Onward 12925 Paschim Express at 11:05 will be missed. For pickup, leave at 11:45.",
        hi: "कोहरा-कॉल रेड अलर्ट: ट्रेन 12301 हावड़ा राजधानी एक्सप्रेस को कानपुर से 72 मिनट देरी की सिमुलेटेड रिपोर्ट मिली है। इटावा के पास 40 मीटर दृश्यता वाले घने कोहरे से कुल देरी 145 मिनट हो सकती है और नई दिल्ली आगमन 10:05 के बजाय 12:30 बजे संभावित है। 11:05 की पश्चिम एक्सप्रेस छूटने का जोखिम अधिक है। पिकअप के लिए 11:45 बजे निकलें।",
      },
      audio: { en: "", hi: "" },
    };
  }

  if (req.mode === "scenario" && req.scenarioId === "shiv-ganga-amber") {
    return {
      id,
      status: "done",
      steps: [
        {
          n: 1,
          kind: "tool",
          title: "get_schedule 12559",
          detail: "Loaded 12559 Shiv Ganga Express (BNRS 22:15 -> NDLS 08:30), single-leg journey.",
          source: "schedule",
          ms: 7,
          at: "2026-12-19T03:20:00+05:30",
        },
        {
          n: 2,
          kind: "tool",
          title: "get_corridor_fog prayagraj-kanpur-delhi",
          detail: "Moderate river-belt mist: BNRS 550m, PRYJ 380m, CNB 240m, ETW 180m, ALJN 280m, GZB 600m, NDLS 750m.",
          source: "scenario",
          ms: 175,
          at: "2026-12-19T03:20:01+05:30",
        },
        {
          n: 3,
          kind: "tool",
          title: "get_upstream_reports 12559",
          detail: "Simulated demo report: 12559 departed Kanpur Central (CNB) +28m late in moderate mist.",
          source: "scenario",
          ms: 14,
          at: "2026-12-19T03:20:01+05:30",
        },
        {
          n: 4,
          kind: "tool",
          title: "compute_cascade 12559 BNRS->NDLS",
          detail: "12559 (BNRS->NDLS): upstream +28m at CNB, +29m mist penalty (min visibility 180m near ETW), -5m recovery => +52m total (08:30 -> 09:22).",
          source: "schedule",
          ms: 5,
          at: "2026-12-19T03:20:02+05:30",
        },
        {
          n: 5,
          kind: "reasoning",
          title: "Strands + Bedrock cascade synthesis",
          detail: "Prepared concise pickup delay notice for single-leg arrival.",
          source: "bedrock",
          ms: 1420,
          at: "2026-12-19T03:20:03+05:30",
        },
        {
          n: 6,
          kind: "verdict",
          title: "Verdict AMBER",
          detail: "Arrival shifts 08:30 -> 09:22 (+52m); no onward connection selected.",
          ms: 2,
          at: "2026-12-19T03:20:03+05:30",
        },
        {
          n: 7,
          kind: "audio",
          title: "Polly Kajal neural briefing (en-IN + hi-IN)",
          detail: "Demo mode: bilingual transcript ready. Live MP3 synthesizes via AWS Polly.",
          source: "polly",
          ms: 760,
          at: "2026-12-19T03:20:04+05:30",
        },
      ],
      verdict: {
        level: "AMBER",
        headline: "Delay pickup by 52 min — moderate mist near ETW shifts 12559 arrival from 08:30 to 09:22.",
        scheduledArrival: "2026-12-19T08:30:00+05:30",
        predictedArrival: "2026-12-19T09:22:00+05:30",
        delayMinutes: 52,
        pickupAdvice: "Leave home at 08:47, not 07:55 (35 min drive for 09:22 arrival at New Delhi).",
        confidence: "medium",
      },
      script: {
        en: "KohraCall Amber Advisory for 12559 Shiv Ganga Express. Simulated reports show a 28 minute delay at Kanpur. Moderate 180 metre mist near Etawah adds 29 minutes, with 5 minutes recovered. Arrival at New Delhi shifts from 08:30 to 09:22. Leave home for pickup at 08:47.",
        hi: "कोहरा-कॉल एम्बर सूचना: ट्रेन 12559 शिव गंगा एक्सप्रेस को कानपुर पर 28 मिनट देरी की सिमुलेटेड रिपोर्ट मिली है। इटावा के पास 180 मीटर दृश्यता वाले कोहरे से कुल देरी 52 मिनट हो सकती है। नई दिल्ली आगमन 08:30 के बजाय 09:22 बजे संभावित है। पिकअप के लिए घर से 08:47 बजे निकलें।",
      },
      audio: { en: "", hi: "" },
    };
  }

  const leg = req.legs[0] ?? { trainNo: "12417", from: "PRYJ", to: "NDLS", date: "2026-12-19" };
  const train = DEFAULT_CATALOG.trains.find((t) => t.trainNo === leg.trainNo);
  const pickupMin = req.pickup?.travelMinutes ?? 40;
  const schedClock = "07:00";
  const leaveClock = addMinutesToClock(schedClock, -pickupMin);

  return {
    id,
    status: "done",
    steps: [
      {
        n: 1,
        kind: "tool",
        title: `get_schedule ${leg.trainNo}`,
        detail: `Loaded ${leg.trainNo} ${train?.name ?? "Express"} (${leg.from} -> ${leg.to}) for ${leg.date}.`,
        source: "schedule",
        ms: 6,
        at: `${leg.date}T04:00:00+05:30`,
      },
      {
        n: 2,
        kind: "tool",
        title: "get_corridor_fog custom",
        detail: `Clear preview conditions: ${leg.from} 2000m, CNB 1800m, GZB 1900m, ${leg.to} 2000m.`,
        source: "open-meteo",
        ms: 215,
        at: `${leg.date}T04:00:01+05:30`,
      },
      {
        n: 3,
        kind: "tool",
        title: `compute_cascade ${leg.trainNo} ${leg.from}->${leg.to}`,
        detail: `${leg.trainNo} (${leg.from}->${leg.to}): no fog penalty detected in preview mode => +0m delay (${schedClock} -> ${schedClock}).`,
        source: "schedule",
        ms: 4,
        at: `${leg.date}T04:00:01+05:30`,
      },
      {
        n: 4,
        kind: "verdict",
        title: "Verdict GREEN",
        detail: `Arrival stays on schedule at ${schedClock} (+0m); ${pickupMin} min drive to ${leg.to}.`,
        ms: 2,
        at: `${leg.date}T04:00:02+05:30`,
      },
    ],
    verdict: {
      level: "GREEN",
      headline: `On schedule in mock preview — ${leg.trainNo} arrival stays at ${schedClock} at ${leg.to}.`,
      scheduledArrival: `${leg.date}T${schedClock}:00+05:30`,
      predictedArrival: `${leg.date}T${schedClock}:00+05:30`,
      delayMinutes: 0,
      pickupAdvice: `Leave home at ${leaveClock} (${pickupMin} min drive for ${schedClock} arrival at ${leg.to}).`,
      confidence: "medium",
    },
    script: {
      en: `KohraCall Green Status for ${leg.trainNo} ${train?.name ?? "Express"}. Mock preview shows clear 2000 metre visibility from ${leg.from} to ${leg.to}. Arrival stays at ${schedClock}. Leave home at ${leaveClock} for a ${pickupMin} minute drive. Connect the AWS API for live Open-Meteo hourly checks.`,
      hi: `कोहरा-कॉल ग्रीन स्थिति: ट्रेन ${leg.trainNo} के लिए मॉक प्रीव्यू में ${leg.from} से ${leg.to} तक 2000 मीटर साफ़ दृश्यता है। आगमन समय ${schedClock} बजे रहने का अनुमान है। पिकअप के लिए घर से ${leaveClock} बजे निकलें। लाइव Open-Meteo जांच के लिए AWS API जोड़ें।`,
    },
    audio: { en: "", hi: "" },
  };
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) {
    const text = await res.text();
    let message = text;
    try {
      const parsed = JSON.parse(text) as { error?: string };
      if (parsed.error) message = parsed.error;
    } catch {
      // Keep raw response text.
    }
    throw new Error(`${res.status}: ${message || "Request failed"}`);
  }
  return res.json() as Promise<T>;
}

export function getTrains(): Promise<TrainCatalog> {
  if (USE_MOCK) return Promise.resolve(DEFAULT_CATALOG);
  return call("/trains");
}

export function createBriefing(req: BriefingRequest): Promise<BriefingAccepted> {
  if (USE_MOCK) {
    mockSeq += 1;
    const id =
      req.mode === "scenario" && req.scenarioId === "kanpur-fog-night"
        ? `fixture-red-${mockSeq}`
        : `mock-${mockSeq}`;
    mockRuns.set(id, buildMockFinal(id, req));
    return Promise.resolve({ briefingId: id });
  }
  return call("/briefings", { method: "POST", body: JSON.stringify(req) });
}

export function getBriefing(id: string): Promise<BriefingResult> {
  if (USE_MOCK) {
    const found = mockRuns.get(id);
    if (found) return Promise.resolve(found);
    return Promise.resolve(DEFAULT_BRIEFING);
  }
  return call(`/briefings/${encodeURIComponent(id)}`);
}

export function watchBriefing(
  id: string,
  email: string,
): Promise<{ subscribed: boolean }> {
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) {
    return Promise.reject(new Error("Write an email address with an @."));
  }
  if (USE_MOCK) return Promise.resolve({ subscribed: true });
  return call(`/briefings/${encodeURIComponent(id)}/watch`, {
    method: "POST",
    body: JSON.stringify({ email: email.trim() }),
  });
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

export async function pollBriefing(
  id: string,
  onUpdate: (result: BriefingResult) => void,
  signal?: AbortSignal,
): Promise<BriefingResult> {
  if (USE_MOCK) {
    const target = mockRuns.get(id) ?? DEFAULT_BRIEFING;
    const isKanpurFixture = id.startsWith("fixture-red");
    const initialSteps = isKanpurFixture
      ? (mockRunning.steps as Step[])
      : target.steps.slice(0, Math.min(2, target.steps.length));

    let shownCount = initialSteps.length;
    const first: BriefingResult = {
      id,
      status: "running",
      steps: initialSteps,
    };
    onUpdate(first);

    while (shownCount < target.steps.length) {
      await sleep(320, signal);
      shownCount = Math.min(target.steps.length, shownCount + 1);
      const isLast = shownCount >= target.steps.length;
      const snapshot: BriefingResult = isLast
        ? target
        : {
            id,
            status: "running",
            steps: target.steps.slice(0, shownCount),
          };
      onUpdate(snapshot);
      if (isLast) return target;
    }

    onUpdate(target);
    return target;
  }

  const deadline = Date.now() + 90_000;
  while (Date.now() < deadline) {
    if (signal?.aborted) throw new DOMException("Aborted", "AbortError");
    const result = await getBriefing(id);
    onUpdate(result);
    if (result.status !== "running") return result;
    await sleep(1000, signal);
  }
  throw new Error("Briefing timed out after 90 seconds. Try again.");
}
