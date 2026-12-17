// Shared API contract between web/ and backend/.
// Python mirror: backend/kohracall/models.py. Change both together.

export type Verdict = "GREEN" | "AMBER" | "RED";
export type ConnectionRisk = "LOW" | "MEDIUM" | "HIGH";
export type StepSource = "open-meteo" | "scenario" | "schedule" | "bedrock" | "polly";

export interface LegInput {
  trainNo: string;
  from: string; // station code, e.g. "HWH"
  to: string; // station code, e.g. "NDLS"
  date: string; // YYYY-MM-DD, journey start date
}

export interface BriefingRequest {
  mode: "scenario" | "custom";
  scenarioId?: string; // required when mode === "scenario"
  legs: LegInput[]; // 1 or 2
  pickup?: { travelMinutes: number };
  alert?: { email?: string };
}

export interface BriefingAccepted {
  briefingId: string;
}

export interface Step {
  n: number;
  kind: "tool" | "reasoning" | "verdict" | "audio";
  title: string;
  detail: string;
  source?: StepSource;
  ms: number;
  at: string; // ISO timestamp
}

export interface VerdictResult {
  level: Verdict;
  headline: string;
  scheduledArrival: string; // ISO timestamp
  predictedArrival: string; // ISO timestamp
  delayMinutes: number;
  connection?: { trainNo: string; bufferMinutes: number; risk: ConnectionRisk };
  pickupAdvice: string;
  confidence: "low" | "medium" | "high";
}

export interface BriefingResult {
  id: string;
  status: "running" | "done" | "error";
  steps: Step[];
  verdict?: VerdictResult;
  script?: { en: string; hi: string };
  audio?: { en: string; hi: string }; // presigned S3 URLs
  error?: string;
}

export interface TrainSummary {
  trainNo: string;
  name: string;
  stops: { code: string; name: string }[];
}

export interface TrainCatalog {
  trains: TrainSummary[];
  scenarios: { id: string; title: string }[];
}
