import type {
  BriefingAccepted,
  BriefingRequest,
  BriefingResult,
  TrainCatalog,
} from "@contract/types";
import mockBriefing from "@contract/fixtures/briefing-red.json";
import mockTrains from "@contract/fixtures/trains.json";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "";
const USE_MOCK = process.env.NEXT_PUBLIC_USE_MOCK === "1" || !API_URL;

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, {
    ...init,
    headers: { "content-type": "application/json", ...init?.headers },
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export function getTrains(): Promise<TrainCatalog> {
  if (USE_MOCK) return Promise.resolve(mockTrains as TrainCatalog);
  return call("/trains");
}

export function createBriefing(req: BriefingRequest): Promise<BriefingAccepted> {
  if (USE_MOCK) return Promise.resolve({ briefingId: "fixture-red" });
  return call("/briefings", { method: "POST", body: JSON.stringify(req) });
}

export function getBriefing(id: string): Promise<BriefingResult> {
  if (USE_MOCK) return Promise.resolve(mockBriefing as BriefingResult);
  return call(`/briefings/${encodeURIComponent(id)}`);
}

// TODO(frontend): pollBriefing(id, onUpdate) with ~1 s interval until status !== "running".
