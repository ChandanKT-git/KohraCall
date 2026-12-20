"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import type {
  BriefingRequest,
  BriefingResult,
  LegInput,
  TrainCatalog,
  TrainSummary,
  Verdict,
} from "@contract/types";
import {
  DEFAULT_BRIEFING,
  DEFAULT_CATALOG,
  USE_MOCK,
  createBriefing,
  extractCorridorVisibility,
  formatIstTime,
  getTrains,
  pollBriefing,
  watchBriefing,
} from "@/lib/api";
import { CorridorFog3D } from "@/components/CorridorFog3D";
import { RUN_SCENARIO_EVENT } from "@/components/ScenarioCta";

function formatBriefingLines(text: string | undefined): string[] {
  const trimmed = (text ?? "").trim();
  if (!trimmed) return [];
  return trimmed
    .split(/(?<=[.!?।])\s+/)
    .map((line) => line.trim())
    .filter(Boolean);
}

const SCRIPT_EMPH_RE =
  /(\b\d{2}:\d{2}\b|-?\d+\s*(?:minutes?|mins?|min|metres?|meters?|m|मिनट|मीटर)|\b(?:HIGH|MEDIUM|LOW|RED|AMBER|GREEN)\b|रेड अलर्ट|अधिक)/gi;

function renderEmphasizedText(line: string) {
  const parts = line.split(SCRIPT_EMPH_RE);
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <strong key={idx} className="kc-script-emph">
        {part}
      </strong>
    ) : (
      part
    ),
  );
}

const DEFAULT_DATE = "2026-12-20";

function nextIsoDate(isoDate: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!m) return "2026-12-21";
  const dt = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]) + 1));
  return dt.toISOString().slice(0, 10);
}

const SCENARIO_PRESETS: Record<string, { legs: LegInput[]; travelMinutes: number }> = {
  "kanpur-fog-night": {
    legs: [
      { trainNo: "12417", from: "PRYJ", to: "NDLS", date: "2026-12-18" },
      { trainNo: "12011", from: "NDLS", to: "CDG", date: "2026-12-19" },
    ],
    travelMinutes: 40,
  },
  "rajdhani-corridor-fog": {
    legs: [
      { trainNo: "12301", from: "HWH", to: "NDLS", date: "2026-12-18" },
      { trainNo: "12925", from: "NDLS", to: "CDG", date: "2026-12-19" },
    ],
    travelMinutes: 45,
  },
  "shiv-ganga-amber": {
    legs: [{ trainNo: "12559", from: "BNRS", to: "NDLS", date: "2026-12-18" }],
    travelMinutes: 35,
  },
};

function todayFallback(): string {
  return DEFAULT_DATE;
}

function verdictTone(level?: Verdict): "red" | "amber" | "green" {
  if (level === "GREEN") return "green";
  if (level === "AMBER") return "amber";
  return "red";
}

function validToStops(train: TrainSummary | undefined, fromCode: string) {
  if (!train) return [];
  const idx = train.stops.findIndex((s) => s.code === fromCode);
  if (idx < 0) return train.stops.slice(1);
  return train.stops.slice(idx + 1);
}

function FogIcon() {
  return (
    <svg className="kc-cap-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M5 14a4 4 0 0 1 .9-7.9A5.5 5.5 0 0 1 16.6 5.4a4.2 4.2 0 0 1 .9 8.6H5Z" />
      <path d="M4 17.5h13" />
      <path d="M7 20.5h10" />
    </svg>
  );
}

function TrainIcon() {
  return (
    <svg className="kc-cap-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="6" y="3.5" width="12" height="13.5" rx="2.5" />
      <path d="M6 10.5h12" />
      <path d="M9.5 14h.01M14.5 14h.01" />
      <path d="M8.5 17 6 20.5M15.5 17l2.5 3.5" />
    </svg>
  );
}

function BoltIcon() {
  return (
    <svg className="kc-cap-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M13 2.5 4.8 13.5h6.5L10.5 21.5 19.2 10.5h-6.5L13 2.5Z" />
    </svg>
  );
}

function MicIcon() {
  return (
    <svg className="kc-cap-icon" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="10.5" rx="3" />
      <path d="M5.5 10.5a6.5 6.5 0 0 0 13 0" />
      <path d="M12 17v3.5M9 20.5h6" />
    </svg>
  );
}

function SearchIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <circle cx="11" cy="11" r="6.5" />
      <path d="m16 16 4.5 4.5" />
    </svg>
  );
}

function GridIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="3.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" />
      <rect x="13.5" y="13.5" width="7" height="7" rx="1.5" />
    </svg>
  );
}

function BellIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M18 9a6 6 0 0 0-12 0c0 6-2.5 7.5-2.5 7.5h17S18 15 18 9Z" />
      <path d="M10.2 20a2 2 0 0 0 3.6 0" />
    </svg>
  );
}

function HeadphonesIcon() {
  return (
    <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M4 13a8 8 0 0 1 16 0" />
      <rect x="3" y="13" width="4" height="6.5" rx="1.6" />
      <rect x="17" y="13" width="4" height="6.5" rx="1.6" />
    </svg>
  );
}

function PlayIcon() {
  return (
    <svg viewBox="0 0 16 16" width="13" height="13" fill="currentColor" aria-hidden="true">
      <path d="M4 2.5 13 8l-9 5.5V2.5Z" />
    </svg>
  );
}

function PauseIcon() {
  return (
    <svg viewBox="0 0 16 16" width="13" height="13" fill="currentColor" aria-hidden="true">
      <rect x="3.5" y="2.5" width="3" height="11" rx="0.8" />
      <rect x="9.5" y="2.5" width="3" height="11" rx="0.8" />
    </svg>
  );
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 20 20" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="m4.5 10.5 3.6 3.5 7.4-8" />
    </svg>
  );
}

const WAVE_BARS = [6, 12, 20, 14, 24, 18, 10, 22, 16, 8, 25, 19, 11, 21, 15, 9, 23, 14, 10, 18, 12, 7, 15, 8];

const SCENARIO_ROWS = [
  { id: "kanpur-fog-night", trainNo: "12417", name: "Prayagraj Exp", badge: "+135 min", tone: "red" as const },
  { id: "rajdhani-corridor-fog", trainNo: "12301", name: "Howrah Rajdhani", badge: "+145 min", tone: "red" as const },
  { id: "shiv-ganga-amber", trainNo: "12559", name: "Shiv Ganga Exp", badge: "+52 min", tone: "amber" as const },
];

export function KohraApp() {
  const [catalog, setCatalog] = useState<TrainCatalog>(DEFAULT_CATALOG);
  const [briefing, setBriefing] = useState<BriefingResult>(DEFAULT_BRIEFING);
  const [activeScenarioId, setActiveScenarioId] = useState<string>("kanpur-fog-night");
  const [mode, setMode] = useState<"scenario" | "custom">("scenario");
  const [dashTab, setDashTab] = useState<"dashboard" | "search" | "alerts">("dashboard");

  const [leg1Train, setLeg1Train] = useState("12417");
  const [leg1From, setLeg1From] = useState("PRYJ");
  const [leg1To, setLeg1To] = useState("NDLS");
  const [leg1Date, setLeg1Date] = useState(todayFallback());

  const [hasLeg2, setHasLeg2] = useState(false);
  const [leg2Train, setLeg2Train] = useState("12011");
  const [leg2From, setLeg2From] = useState("NDLS");
  const [leg2To, setLeg2To] = useState("CDG");
  const [leg2Date, setLeg2Date] = useState(() => nextIsoDate(DEFAULT_DATE));

  const [pickupMinutes, setPickupMinutes] = useState("40");
  const [alertEmail, setAlertEmail] = useState("");
  const [formErrors, setFormErrors] = useState<Record<string, string>>({});

  const [lang, setLang] = useState<"en" | "hi">("en");
  const [askQuery, setAskQuery] = useState("");
  const [isRunning, setIsRunning] = useState(false);
  const [errorMsg, setErrorMsg] = useState("");

  const [watchEmail, setWatchEmail] = useState("");
  const [watchStatus, setWatchStatus] = useState<{ kind: "idle" | "ok" | "err"; text: string }>({
    kind: "idle",
    text: "",
  });

  const [isPlaying, setIsPlaying] = useState(false);
  const [audioTime, setAudioTime] = useState(0);
  const [audioDuration, setAudioDuration] = useState(0);
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const pollAbortRef = useRef<AbortController | null>(null);
  const runScenarioRef = useRef<(scenarioId: string) => void>(() => {});

  useEffect(() => {
    let alive = true;
    if (!USE_MOCK) {
      getTrains()
        .then((cat) => {
          if (alive && cat.trains.length > 0) setCatalog(cat);
        })
        .catch(() => {
          // Keep fallback catalog so the checker stays usable.
        });
    }
    return () => {
      alive = false;
      pollAbortRef.current?.abort();
    };
  }, []);

  // Nav/footer "Try live fog scenario" buttons run the same live scenario as the hero CTA.
  useEffect(() => {
    function onRunScenario(event: Event) {
      const scenarioId =
        (event as CustomEvent<{ scenarioId?: string }>).detail?.scenarioId ??
        "kanpur-fog-night";
      runScenarioRef.current(scenarioId);
    }
    window.addEventListener(RUN_SCENARIO_EVENT, onRunScenario);
    return () => window.removeEventListener(RUN_SCENARIO_EVENT, onRunScenario);
  }, []);

  const audioSrc = briefing.audio?.[lang] ?? "";

  useEffect(() => {
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      if (audioSrc) audioRef.current.load();
    }
  }, [audioSrc]);

  const train1 = useMemo(
    () => catalog.trains.find((t) => t.trainNo === leg1Train),
    [catalog, leg1Train],
  );
  const train2 = useMemo(
    () => catalog.trains.find((t) => t.trainNo === leg2Train),
    [catalog, leg2Train],
  );

  const leg1ToOptions = useMemo(() => validToStops(train1, leg1From), [train1, leg1From]);
  const leg2ToOptions = useMemo(() => validToStops(train2, leg2From), [train2, leg2From]);

  const visibilityPoints = useMemo(
    () => extractCorridorVisibility(briefing.steps, mode === "scenario" ? activeScenarioId : undefined),
    [briefing.steps, mode, activeScenarioId],
  );

  const verdict = briefing.verdict;
  const tone = verdictTone(verdict?.level);
  const schedTime = verdict ? formatIstTime(verdict.scheduledArrival) : "07:00";
  const predTime = verdict ? formatIstTime(verdict.predictedArrival) : "--:--";
  const totalStepMs = briefing.steps.reduce((acc, s) => acc + s.ms, 0);

  const fogSource = briefing.steps.find((s) => s.title.toLowerCase().includes("get_corridor_fog"))?.source;
  const fogLabel = fogSource === "open-meteo" ? "Open-Meteo live" : "Simulated demo";

  const worstStop =
    visibilityPoints.length > 0
      ? visibilityPoints.reduce((min, p) => (p.meters < min.meters ? p : min), visibilityPoints[0])
      : null;

  const activeRoute =
    mode === "scenario" && activeScenarioId === "rajdhani-corridor-fog"
      ? { trainNo: "12301", name: "Howrah Rajdhani", from: "HWH", to: "NDLS" }
      : mode === "scenario" && activeScenarioId === "shiv-ganga-amber"
        ? { trainNo: "12559", name: "Shiv Ganga Exp", from: "BNRS", to: "NDLS" }
        : mode === "custom"
          ? {
              trainNo: leg1Train,
              name: train1?.name ?? "Custom Train",
              from: leg1From,
              to: leg1To,
            }
          : { trainNo: "12417", name: "Prayagraj Express", from: "PRYJ", to: "NDLS" };

  async function runRequest(req: BriefingRequest) {
    pollAbortRef.current?.abort();
    const controller = new AbortController();
    pollAbortRef.current = controller;

    setErrorMsg("");
    setWatchStatus({ kind: "idle", text: "" });
    setIsPlaying(false);
    setAudioTime(0);
    setAudioDuration(0);
    setIsRunning(true);

    try {
      const accepted = await createBriefing(req);
      const finalResult = await pollBriefing(
        accepted.briefingId,
        (snapshot) => {
          setBriefing(snapshot);
        },
        controller.signal,
      );
      setBriefing(finalResult);
      if (finalResult.status === "error") {
        setErrorMsg(finalResult.error ?? "Briefing failed on the backend.");
      }
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") return;
      setErrorMsg(err instanceof Error ? err.message : "Could not run fog briefing.");
    } finally {
      if (pollAbortRef.current === controller) {
        setIsRunning(false);
      }
    }
  }

  function handleRunScenario(scenarioId: string) {
    setActiveScenarioId(scenarioId);
    setMode("scenario");
    setDashTab("dashboard");
    const preset = SCENARIO_PRESETS[scenarioId] ?? SCENARIO_PRESETS["kanpur-fog-night"];
    void runRequest({
      mode: "scenario",
      scenarioId,
      legs: preset.legs,
      pickup: { travelMinutes: preset.travelMinutes },
    });
  }

  useEffect(() => {
    runScenarioRef.current = handleRunScenario;
  });

  function handleTrain1Change(no: string) {
    setLeg1Train(no);
    const t = catalog.trains.find((item) => item.trainNo === no);
    if (t && t.stops.length >= 2) {
      setLeg1From(t.stops[0].code);
      setLeg1To(t.stops[t.stops.length - 1].code);
    }
  }

  function handleLeg1FromChange(code: string) {
    setLeg1From(code);
    const options = validToStops(train1, code);
    if (options.length > 0 && !options.some((s) => s.code === leg1To)) {
      setLeg1To(options[options.length - 1].code);
    }
  }

  function handleTrain2Change(no: string) {
    setLeg2Train(no);
    const t = catalog.trains.find((item) => item.trainNo === no);
    if (t && t.stops.length >= 2) {
      setLeg2From(t.stops[0].code);
      setLeg2To(t.stops[t.stops.length - 1].code);
    }
  }

  function handleLeg2FromChange(code: string) {
    setLeg2From(code);
    const options = validToStops(train2, code);
    if (options.length > 0 && !options.some((s) => s.code === leg2To)) {
      setLeg2To(options[options.length - 1].code);
    }
  }

  function handleCustomSubmit(e: React.FormEvent) {
    e.preventDefault();
    const errs: Record<string, string> = {};
    const pickupNum = Number(pickupMinutes);
    if (!Number.isFinite(pickupNum) || pickupNum < 0 || pickupNum > 600) {
      errs.pickup = "Enter a drive time between 0 and 600 minutes.";
    }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(leg1Date)) {
      errs.leg1Date = "Choose a valid YYYY-MM-DD journey date.";
    }
    if (hasLeg2 && !/^\d{4}-\d{2}-\d{2}$/.test(leg2Date)) {
      errs.leg2Date = "Choose a valid YYYY-MM-DD connection date.";
    }
    if (alertEmail.trim() && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(alertEmail.trim())) {
      errs.email = "Write an email address with an @.";
    }
    setFormErrors(errs);
    if (Object.keys(errs).length > 0) return;

    const legs: LegInput[] = [{ trainNo: leg1Train, from: leg1From, to: leg1To, date: leg1Date }];
    if (hasLeg2) {
      legs.push({ trainNo: leg2Train, from: leg2From, to: leg2To, date: leg2Date });
    }
    void runRequest({
      mode: "custom",
      legs,
      pickup: { travelMinutes: Math.round(pickupNum) },
      alert: alertEmail.trim() ? { email: alertEmail.trim() } : undefined,
    });
    setMode("custom");
    setDashTab("dashboard");
  }

  async function handleWatchSubmit(e: React.FormEvent) {
    e.preventDefault();
    const email = watchEmail.trim();
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      setWatchStatus({ kind: "err", text: "Write an email address with an @." });
      return;
    }
    try {
      await watchBriefing(briefing.id, email);
      setWatchStatus({
        kind: "ok",
        text: USE_MOCK
          ? "Watch saved in preview mode. Connect AWS API for SNS emails."
          : "Alert subscription requested. Confirm the SNS email in your inbox.",
      });
    } catch (err) {
      setWatchStatus({
        kind: "err",
        text: err instanceof Error ? err.message : "Could not subscribe email.",
      });
    }
  }

  function handleAskSubmit(e: React.FormEvent) {
    e.preventDefault();
    const q = askQuery.trim().toLowerCase();
    if (q.includes("12301") || q.includes("rajdhani")) {
      handleRunScenario("rajdhani-corridor-fog");
      return;
    }
    if (q.includes("12559") || q.includes("shiv") || q.includes("banaras")) {
      handleRunScenario("shiv-ganga-amber");
      return;
    }
    if (q.includes("12451") || q.includes("shram")) {
      handleTrain1Change("12451");
      setMode("custom");
      setDashTab("search");
      document.getElementById("board")?.scrollIntoView({ behavior: "smooth" });
      return;
    }
    handleRunScenario("kanpur-fog-night");
  }

  function handleSwitchLang(next: "en" | "hi") {
    setLang(next);
    setIsPlaying(false);
    setAudioTime(0);
    setAudioDuration(0);
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
    }
  }

  function togglePlay() {
    const el = audioRef.current;
    if (!el || !audioSrc) return;
    if (el.paused) {
      el.play()
        .then(() => setIsPlaying(true))
        .catch(() => setIsPlaying(false));
    } else {
      el.pause();
      setIsPlaying(false);
    }
  }

  function fmtSec(sec: number): string {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${String(s).padStart(2, "0")}`;
  }

  return (
    <>
      {/* HERO: full-bleed atmospheric winter fog locomotive photo */}
      <section
        className="hero hero--photo kc-hero"
        data-enter
        data-box="none"
        data-tone="dark"
        data-calm="left"
        aria-labelledby="hero-h"
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          className="hero__bg kc-hero__bg"
          src="/images/hero-locomotive.jpg"
          srcSet="/images/hero-locomotive-640.jpg 640w, /images/hero-locomotive.jpg 1344w"
          sizes="(max-width: 639px) 100vw, 1440px"
          alt="Indian Railways electric locomotive emerging from winter corridor fog"
          width={1344}
          height={756}
          fetchPriority="high"
        />
        <div className="wrap">
          <div className="hero-text kc-hero-inner">
            <div className="hero__text kc-hero__text">
              <h1 id="hero-h" className="kc-hero__h1" suppressHydrationWarning>
                <span className="kc-hero__brand">
                  Kohra<span className="kc-brand-red">Call</span>
                </span>
                <span className="kc-hero__tagline">Fog delay copilot for overnight trains</span>
              </h1>
              <p className="hero__lead kc-hero__lead">
                Live visibility checks, connection risk, and station pickup timing across 16 Indian
                rail stations with English and Hindi audio briefings.
              </p>
              <div className="btn-row kc-hero__btns">
                <a
                  className="btn btn--primary"
                  href="#board"
                  onClick={() => handleRunScenario("kanpur-fog-night")}
                >
                  Try live fog scenario
                </a>
                <a
                  className="btn btn--secondary kc-hero__secondary"
                  href="#board"
                  onClick={() => {
                    setMode("custom");
                    setDashTab("search");
                  }}
                >
                  Check custom trip
                </a>
              </div>
            </div>

            <div className="hero__facts kc-hero-strip" aria-label="Core capabilities">
              <div className="kc-hero-strip__item">
                <FogIcon />
                <div>
                  <strong>Fog visibility</strong>
                  <span>16 stations</span>
                </div>
              </div>
              <div className="kc-hero-strip__item">
                <TrainIcon />
                <div>
                  <strong>Train delays</strong>
                  <span>6 overnight routes</span>
                </div>
              </div>
              <div className="kc-hero-strip__item">
                <BoltIcon />
                <div>
                  <strong>Step trace</strong>
                  <span>Bedrock + cascade</span>
                </div>
              </div>
              <div className="kc-hero-strip__item">
                <MicIcon />
                <div>
                  <strong>Voice briefing</strong>
                  <span className="kc-hindi">English &amp; हिन्दी</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 2: Obsidian Live Train Dashboard + 3D Fog Corridor */}
      <section
        className="section ground-inverse kc-dash-section"
        id="board"
        aria-labelledby="board-h"
        data-visual
      >
        <div className="wrap">
          <div className="kc-dash-head">
            <h2 id="board-h">Live train dashboard</h2>
            <span className="kc-dash-head__meta">
              {mode === "custom" ? "Open-Meteo hourly visibility" : "Simulated demo delays"}
            </span>
          </div>

          <div className="kc-dash" role="region" aria-label="Live train fog dashboard">
            {/* Compact single-row rail: tabs + live status + fog alert */}
            <aside className="kc-dash__rail">
              <div className="kc-dash__nav" role="tablist" aria-label="Dashboard views">
                <button
                  type="button"
                  role="tab"
                  aria-selected={dashTab === "dashboard"}
                  className={`kc-dash__nav-btn${dashTab === "dashboard" ? " is-active" : ""}`}
                  onClick={() => setDashTab("dashboard")}
                >
                  <GridIcon />
                  <span>Dashboard</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={dashTab === "search"}
                  className={`kc-dash__nav-btn${dashTab === "search" ? " is-active" : ""}`}
                  onClick={() => {
                    setDashTab("search");
                    setMode("custom");
                  }}
                >
                  <SearchIcon />
                  <span>Search</span>
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={dashTab === "alerts"}
                  className={`kc-dash__nav-btn${dashTab === "alerts" ? " is-active" : ""}`}
                  onClick={() => setDashTab("alerts")}
                >
                  <BellIcon />
                  <span>Alerts</span>
                </button>
              </div>

              <div className="kc-dash__rail-right">
                <span className="kc-pill-live">
                  <span className={`kc-live-dot${isRunning ? " is-pulse" : ""}`} />
                  {isRunning ? "Checking" : "Live"}
                </span>
                <div className={`kc-fog-alert kc-fog-alert--${tone}`}>
                  <span className="kc-fog-alert__val">
                    Fog: {worstStop ? `${worstStop.meters} m` : "—"}
                  </span>
                  <span className="kc-mono kc-fog-alert__code">
                    {worstStop?.code ?? "N/A"}
                  </span>
                </div>
              </div>
            </aside>

            {/* Main workspace */}
            <div className="kc-dash__main">
              {errorMsg ? (
                <p className="kc-error-banner" role="alert">
                  {errorMsg}
                </p>
              ) : null}

              {dashTab === "dashboard" ? (
                <div className="kc-dash__grid" role="tabpanel" aria-label="Dashboard overview">
                  <div className="kc-dash__left">
                    {/* Active Train Card */}
                    <div className="kc-train-card">
                      <div className="kc-train-card__top">
                        <div>
                          <div className="kc-train-card__title">
                            <span className="kc-mono kc-train-card__no">{activeRoute.trainNo}</span>
                            <span>{activeRoute.name}</span>
                          </div>
                          <div className="kc-mono kc-train-card__route">
                            {activeRoute.from} → {activeRoute.to}
                          </div>
                        </div>
                        <span className={`kc-status-pill kc-status-pill--${tone}`}>
                          {isRunning
                            ? "Checking"
                            : verdict
                              ? verdict.delayMinutes > 0
                                ? `+${verdict.delayMinutes} min`
                                : "On time"
                              : "Ready"}
                        </span>
                      </div>

                      <div className="kc-route-track" aria-label={`Route ${activeRoute.from} to ${activeRoute.to}`}>
                        <div className="kc-route-track__line">
                          <span className="kc-route-dot" />
                          <span className={`kc-route-bar kc-route-bar--${tone}`} />
                          <span className={`kc-route-dot kc-route-dot--${tone}`} />
                          <span className="kc-route-bar kc-route-bar--muted" />
                          <span className="kc-route-dot" />
                        </div>
                        <div className="kc-route-track__stops">
                          <div>
                            <strong className="kc-mono">{activeRoute.from}</strong>
                            <span>Scheduled</span>
                          </div>
                          <div className="kc-center">
                            <strong className="kc-mono">{worstStop?.code ?? "—"}</strong>
                            <span>
                              {worstStop ? `${worstStop.meters} m fog` : "Visibility pending"}
                            </span>
                          </div>
                          <div className="kc-right">
                            <strong className="kc-mono">{activeRoute.to}</strong>
                            <span className="kc-mono">
                              {schedTime} → {predTime}
                            </span>
                          </div>
                        </div>
                      </div>

                      <div className="kc-train-card__foot">
                        <div>
                          <span className="kc-meta-k">Pickup</span>
                          <span className="kc-meta-v">
                            {verdict?.pickupAdvice ?? "Computing departure window..."}
                          </span>
                        </div>
                        <div>
                          <span className="kc-meta-k">Connection</span>
                          <span className="kc-meta-v kc-mono">
                            {verdict?.connection
                              ? `${verdict.connection.trainNo} · ${verdict.connection.bufferMinutes}m · ${verdict.connection.risk}`
                              : "Single leg"}
                          </span>
                        </div>
                      </div>
                    </div>

                    {/* Interactive 3D Fog Corridor Card */}
                    <div className="kc-corridor-3d-card">
                      <div className="kc-corridor-3d-card__head">
                        <span>3D fog corridor</span>
                        <span className="kc-mono kc-corridor-3d-card__hint">
                          Drag to tilt · {fogLabel}
                        </span>
                      </div>
                      <CorridorFog3D
                        points={visibilityPoints}
                        trainLabel={activeRoute.trainNo}
                        tone={tone}
                      />
                    </div>
                  </div>

                  {/* Right Column: Quick Train Switcher */}
                  <div className="kc-others-card">
                    <div className="kc-others-card__head">
                      <span>Trains</span>
                      <button
                        type="button"
                        className="kc-text-link"
                        onClick={() => {
                          setMode("custom");
                          setDashTab("search");
                        }}
                      >
                        Search →
                      </button>
                    </div>

                    <div className="kc-others-list">
                      {SCENARIO_ROWS.map((row) => {
                        const isSelected = mode === "scenario" && activeScenarioId === row.id;
                        return (
                          <button
                            key={row.id}
                            type="button"
                            className={`kc-other-row${isSelected ? " is-selected" : ""}`}
                            onClick={() => handleRunScenario(row.id)}
                            disabled={isRunning}
                          >
                            <div className="kc-other-row__info">
                              <span className="kc-mono kc-other-row__no">{row.trainNo}</span>
                              <span className="kc-other-row__name">{row.name}</span>
                            </div>
                            <span className={`kc-mini-pill kc-mini-pill--${row.tone}`}>
                              {row.badge}
                            </span>
                          </button>
                        );
                      })}
                      <button
                        type="button"
                        className="kc-other-row"
                        onClick={() => {
                          handleTrain1Change("12451");
                          setMode("custom");
                          setDashTab("search");
                        }}
                      >
                        <div className="kc-other-row__info">
                          <span className="kc-mono kc-other-row__no">12451</span>
                          <span className="kc-other-row__name">Shram Shakti Exp</span>
                        </div>
                        <span className="kc-mini-pill kc-mini-pill--neutral">Check</span>
                      </button>
                    </div>

                    <p className="kc-others-note">Demo upstream delays are simulated.</p>
                  </div>
                </div>
              ) : null}

              {dashTab === "search" ? (
                <div className="kc-panel-box" role="tabpanel" aria-label="Custom train search">
                  <div className="kc-panel-box__head">
                    <h3>Custom trip check</h3>
                    <span className="kc-panel-box__sub">Pulls hourly visibility from Open-Meteo</span>
                  </div>
                  <form className="kc-form" onSubmit={handleCustomSubmit} noValidate>
                    <div className="kc-form-row kc-form-row--2">
                      <div className="kc-field">
                        <label htmlFor="leg1-train">Train</label>
                        <select
                          id="leg1-train"
                          value={leg1Train}
                          onChange={(e) => handleTrain1Change(e.target.value)}
                        >
                          {catalog.trains.map((t) => (
                            <option key={t.trainNo} value={t.trainNo}>
                              {t.trainNo} · {t.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="kc-field">
                        <label htmlFor="leg1-date">Journey date</label>
                        <input
                          id="leg1-date"
                          type="date"
                          value={leg1Date}
                          onChange={(e) => {
                            const val = e.target.value;
                            setLeg1Date(val);
                            if (/^\d{4}-\d{2}-\d{2}$/.test(val)) {
                              setLeg2Date(nextIsoDate(val));
                            }
                          }}
                        />
                        {formErrors.leg1Date ? (
                          <p className="field__error">{formErrors.leg1Date}</p>
                        ) : null}
                      </div>
                    </div>

                    <div className="kc-form-row kc-form-row--2">
                      <div className="kc-field">
                        <label htmlFor="leg1-from">From station</label>
                        <select
                          id="leg1-from"
                          value={leg1From}
                          onChange={(e) => handleLeg1FromChange(e.target.value)}
                        >
                          {(train1?.stops ?? []).slice(0, -1).map((s) => (
                            <option key={s.code} value={s.code}>
                              {s.code} · {s.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="kc-field">
                        <label htmlFor="leg1-to">To station</label>
                        <select
                          id="leg1-to"
                          value={leg1To}
                          onChange={(e) => setLeg1To(e.target.value)}
                        >
                          {leg1ToOptions.map((s) => (
                            <option key={s.code} value={s.code}>
                              {s.code} · {s.name}
                            </option>
                          ))}
                        </select>
                      </div>
                    </div>

                    <div className="kc-form-row kc-form-row--2">
                      <div className="kc-field">
                        <label htmlFor="pickup-min">Pickup drive (min)</label>
                        <input
                          id="pickup-min"
                          type="text"
                          inputMode="numeric"
                          value={pickupMinutes}
                          onChange={(e) => setPickupMinutes(e.target.value)}
                        />
                        {formErrors.pickup ? (
                          <p className="field__error">{formErrors.pickup}</p>
                        ) : null}
                      </div>
                      <div className="kc-field">
                        <label htmlFor="alert-email">Alert email (optional)</label>
                        <input
                          id="alert-email"
                          type="email"
                          value={alertEmail}
                          onChange={(e) => setAlertEmail(e.target.value)}
                          autoComplete="email"
                        />
                        {formErrors.email ? (
                          <p className="field__error">{formErrors.email}</p>
                        ) : null}
                      </div>
                    </div>

                    <div className="kc-leg2-toggle">
                      <label htmlFor="toggle-leg2" className="kc-check-label">
                        <input
                          id="toggle-leg2"
                          type="checkbox"
                          checked={hasLeg2}
                          onChange={(e) => setHasLeg2(e.target.checked)}
                        />
                        Add connecting train (leg 2)
                      </label>
                    </div>

                    {hasLeg2 ? (
                      <div className="kc-form-row kc-form-row--3">
                        <div className="kc-field">
                          <label htmlFor="leg2-train">Leg 2 train</label>
                          <select
                            id="leg2-train"
                            value={leg2Train}
                            onChange={(e) => handleTrain2Change(e.target.value)}
                          >
                            {catalog.trains.map((t) => (
                              <option key={t.trainNo} value={t.trainNo}>
                                {t.trainNo} · {t.name}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="kc-field">
                          <label htmlFor="leg2-from">From</label>
                          <select
                            id="leg2-from"
                            value={leg2From}
                            onChange={(e) => handleLeg2FromChange(e.target.value)}
                          >
                            {(train2?.stops ?? []).slice(0, -1).map((s) => (
                              <option key={s.code} value={s.code}>
                                {s.code}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="kc-field">
                          <label htmlFor="leg2-to">To</label>
                          <select
                            id="leg2-to"
                            value={leg2To}
                            onChange={(e) => setLeg2To(e.target.value)}
                          >
                            {leg2ToOptions.map((s) => (
                              <option key={s.code} value={s.code}>
                                {s.code}
                              </option>
                            ))}
                          </select>
                        </div>
                        <div className="kc-field">
                          <label htmlFor="leg2-date">Leg 2 date</label>
                          <input
                            id="leg2-date"
                            type="date"
                            value={leg2Date}
                            onChange={(e) => setLeg2Date(e.target.value)}
                          />
                          {formErrors.leg2Date ? (
                            <p className="field__error">{formErrors.leg2Date}</p>
                          ) : null}
                        </div>
                      </div>
                    ) : null}

                    <div className="kc-control-actions">
                      <button type="submit" className="btn btn--primary" disabled={isRunning}>
                        {isRunning ? "Checking..." : "Check train"}
                      </button>
                    </div>
                  </form>
                </div>
              ) : null}

              {dashTab === "alerts" ? (
                <div className="kc-panel-box" role="tabpanel" aria-label="Email alert watch">
                  <div className="kc-panel-box__head">
                    <h3>Email alerts</h3>
                    <span className="kc-panel-box__sub">
                      Re-checks every 15 min via EventBridge and SNS
                    </span>
                  </div>
                  <form className="kc-watch-form kc-watch-form--plain" onSubmit={handleWatchSubmit} noValidate>
                    <div className="kc-watch-form__field">
                      <label htmlFor="watch-email">Alert me if {activeRoute.trainNo} worsens</label>
                      <div className="kc-watch-form__row">
                        <input
                          id="watch-email"
                          type="email"
                          value={watchEmail}
                          onChange={(e) => setWatchEmail(e.target.value)}
                          autoComplete="email"
                        />
                        <button type="submit" className="btn btn--primary">
                          Watch trip
                        </button>
                      </div>
                    </div>
                    <p
                      className={`kc-watch-status${watchStatus.kind === "err" ? " is-err" : ""}`}
                      role="status"
                    >
                      {watchStatus.text}
                    </p>
                  </form>
                </div>
              ) : null}
            </div>
          </div>
        </div>
      </section>

      {/* SECTION 3: Ask KohraCall Banner + AI-Powered Insights */}
      <section
        className="section ground-base kc-briefing-section"
        id="briefing"
        aria-labelledby="briefing-h"
      >
        <div className="wrap kc-briefing-wrap">
          {audioSrc ? (
            <audio
              key={audioSrc}
              ref={audioRef}
              src={audioSrc}
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onTimeUpdate={(e) => setAudioTime(e.currentTarget.currentTime)}
              onLoadedMetadata={(e) => setAudioDuration(e.currentTarget.duration)}
              onEnded={() => setIsPlaying(false)}
            />
          ) : null}

          <div className="kc-briefing-head">
            <h2 id="briefing-h">Bilingual voice briefing</h2>
            <span className="kc-briefing-head__meta">Amazon Polly Kajal · EN / HI</span>
          </div>

          {/* Top warm sandstone Ask KohraCall banner */}
          <div className="kc-ask-card">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              className="kc-ask-card__bg"
              src="/images/ask-locomotive-light.jpg"
              srcSet="/images/ask-locomotive-light-640.jpg 640w, /images/ask-locomotive-light.jpg 1344w"
              sizes="(max-width: 639px) 100vw, 1280px"
              alt=""
              width={1344}
              height={756}
              loading="lazy"
              aria-hidden="true"
            />
            <div className="kc-ask-card__top">
              <div className="kc-ask-card__brand">
                <div>
                  <strong className="kc-ask-title">Ask KohraCall</strong>
                  <p>Instant delay answers in English and Hindi.</p>
                </div>
              </div>

              <div className="kc-ask-lang" role="group" aria-label="Briefing language">
                <button
                  type="button"
                  aria-pressed={lang === "en"}
                  className={`kc-ask-lang__btn${lang === "en" ? " is-active" : ""}`}
                  onClick={() => handleSwitchLang("en")}
                >
                  EN
                </button>
                <button
                  type="button"
                  aria-pressed={lang === "hi"}
                  className={`kc-ask-lang__btn kc-hindi${lang === "hi" ? " is-active" : ""}`}
                  onClick={() => handleSwitchLang("hi")}
                >
                  हिन्दी
                </button>
              </div>
            </div>

            <div className="kc-ask-card__body">
              <label htmlFor="ask-query" className="kc-ask-label">
                Ask about a train or fog delay
              </label>
              <form className="kc-ask-bar" onSubmit={handleAskSubmit}>
                <input
                  id="ask-query"
                  type="text"
                  value={askQuery}
                  onChange={(e) => setAskQuery(e.target.value)}
                  placeholder="Will my train be delayed due to fog?"
                />
                <button
                  type="submit"
                  className="kc-ask-bar__submit"
                  aria-label="Check train status"
                  disabled={isRunning}
                >
                  <svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M6 3.5 10.5 8 6 12.5" />
                  </svg>
                </button>
              </form>

              <div className="kc-ask-chips" aria-label="Quick prompts">
                <button
                  type="button"
                  className="kc-ask-chip"
                  onClick={() => {
                    setAskQuery("Check 12417 status");
                    handleRunScenario("kanpur-fog-night");
                  }}
                >
                  Check 12417 status
                </button>
                <button
                  type="button"
                  className="kc-ask-chip"
                  onClick={() => {
                    setAskQuery("12301 Rajdhani fog");
                    handleRunScenario("rajdhani-corridor-fog");
                  }}
                >
                  12301 Rajdhani fog
                </button>
                <button
                  type="button"
                  className="kc-ask-chip"
                  onClick={() => {
                    setAskQuery("12559 morning mist");
                    handleRunScenario("shiv-ganga-amber");
                  }}
                >
                  12559 morning mist
                </button>
              </div>
            </div>

            <button
              type="button"
              className="btn btn--secondary kc-ask-status-pill"
              onClick={togglePlay}
              disabled={!audioSrc}
              title={audioSrc ? "Play or pause Polly Kajal audio" : "Connect AWS API for live MP3 audio"}
            >
              <HeadphonesIcon />
              <span>
                {audioSrc
                  ? isPlaying
                    ? `Playing ${fmtSec(audioTime)}`
                    : `Play audio ${audioDuration > 0 ? fmtSec(audioDuration) : ""}`
                  : "Transcript ready"}
              </span>
            </button>
          </div>

          {/* Bottom 2-column split: Bilingual Transcript + AI-Powered Insights */}
          <div className="kc-briefing-split">
            <div className="kc-script-card">
              <div className="kc-script-card__head">
                <div className="kc-script-head__left">
                  <span className={`kc-script-lang-pill${lang === "hi" ? " kc-hindi" : ""}`}>
                    {lang === "hi" ? "हिन्दी · hi-IN" : "English · en-IN"}
                  </span>
                  <span className="kc-script-voice">Amazon Polly Kajal</span>
                </div>
                <span className={`kc-script-state${audioSrc ? " is-ready" : ""}`}>
                  {audioSrc ? "MP3 ready" : "Script preview"}
                </span>
              </div>

              <div className="kc-brief-metrics">
                <div className="kc-brief-metric">
                  <span className="kc-brief-metric__k">Arrival</span>
                  <strong className="kc-mono kc-brief-metric__v">
                    {schedTime} → {predTime}
                  </strong>
                </div>
                <div className="kc-brief-metric">
                  <span className="kc-brief-metric__k">Delay</span>
                  <strong className={`kc-mono kc-brief-metric__v is-${tone}`}>
                    {verdict
                      ? verdict.delayMinutes > 0
                        ? `+${verdict.delayMinutes} min`
                        : "On time"
                      : "--"}
                  </strong>
                </div>
                <div className="kc-brief-metric">
                  <span className="kc-brief-metric__k">Connection</span>
                  <strong className="kc-mono kc-brief-metric__v">
                    {verdict?.connection
                      ? `${verdict.connection.trainNo} · ${verdict.connection.risk}`
                      : "Single leg"}
                  </strong>
                </div>
              </div>

              <div
                className={`kc-brief-quote-box${lang === "hi" ? " kc-hindi" : ""}`}
                lang={lang === "hi" ? "hi" : "en"}
              >
                <span className="kc-brief-quote-label">
                  <svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                    <path d="M11 5 6 9H3v6h3l5 4V5Z" />
                    <path d="M15.5 8.5a5 5 0 0 1 0 7" />
                  </svg>
                  Spoken announcement
                </span>
                {(() => {
                  const lines = formatBriefingLines(briefing.script?.[lang]);
                  if (lines.length === 0) {
                    return (
                      <p className="kc-script-lead">
                        Waiting for the agent to finish the bilingual script.
                      </p>
                    );
                  }
                  return (
                    <>
                      <p className="kc-script-lead">{renderEmphasizedText(lines[0])}</p>
                      {lines.length > 1 ? (
                        <ul className="kc-script-lines">
                          {lines.slice(1).map((line, i) => (
                            <li key={i}>{renderEmphasizedText(line)}</li>
                          ))}
                        </ul>
                      ) : null}
                    </>
                  );
                })()}
              </div>

              <div className="kc-script-card__foot">
                <span className="kc-script-pickup">
                  <strong>Pickup:</strong>{" "}
                  {verdict?.pickupAdvice ?? "Computing departure window..."}
                </span>
                <span className="kc-script-honesty">
                  Open-Meteo visibility is live · Demo delays are simulated.
                </span>
              </div>
            </div>

            <div
              className="kc-insights-card"
              role="region"
              aria-label="Live AWS agent reasoning timeline"
            >
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                className="kc-insights-card__bg"
                src="/images/insights-backdrop.jpg"
                srcSet="/images/insights-backdrop-640.jpg 640w, /images/insights-backdrop.jpg 1344w"
                sizes="(max-width: 639px) 100vw, 640px"
                alt=""
                width={1344}
                height={756}
                loading="lazy"
                aria-hidden="true"
              />
              <div className="kc-insights-card__inner">
                <div className="kc-insights-card__head">
                  <h3>Agent reasoning trace</h3>
                  <span className="kc-mono kc-insights-meta">
                    {briefing.status === "running"
                      ? `Running · ${briefing.steps.length} steps`
                      : `${briefing.status.toUpperCase()} · ${briefing.steps.length} steps · ${totalStepMs} ms`}
                  </span>
                </div>

                <ol className="kc-insight-steps" aria-live="polite">
                  {briefing.steps.map((step) => (
                    <li key={`${step.n}-${step.title}`} className="kc-insight-step">
                      <span className="kc-insight-dot" aria-hidden="true" />
                      <span className="kc-insight-step__title">{step.title}</span>
                      <span className="kc-mono kc-insight-step__ms">{step.ms} ms</span>
                    </li>
                  ))}
                </ol>

                <div className={`kc-insight-verdict kc-insight-verdict--${tone}`}>
                  <span className="kc-insight-check" aria-hidden="true">
                    <CheckIcon />
                  </span>
                  <div>
                    <strong>
                      {verdict
                        ? verdict.delayMinutes > 0
                          ? `Expected delay: +${verdict.delayMinutes} min`
                          : "Expected delay: On time"
                        : "Calculating corridor impact"}
                    </strong>
                    <span>
                      {schedTime} → {predTime} at {activeRoute.to}
                      {worstStop
                        ? ` · ${worstStop.code} ${worstStop.meters} m fog`
                        : " · Visibility pending"}
                    </span>
                  </div>
                </div>

                <div className="kc-insight-audio">
                  <button
                    type="button"
                    className="kc-insight-play"
                    onClick={togglePlay}
                    disabled={!audioSrc}
                    aria-label={isPlaying ? "Pause briefing audio" : "Play briefing audio"}
                    title={audioSrc ? "Play or pause audio" : "Live audio plays when AWS API is connected"}
                  >
                    {isPlaying ? <PauseIcon /> : <PlayIcon />}
                  </button>

                  <div
                    className={`kc-waveform${isPlaying ? " is-playing" : ""}`}
                    aria-hidden="true"
                  >
                    {WAVE_BARS.map((h, idx) => (
                      <span key={idx} style={{ height: `${h}px` }} />
                    ))}
                  </div>

                  <button
                    type="button"
                    className="btn btn--secondary kc-listen-toggle"
                    onClick={() => handleSwitchLang(lang === "en" ? "hi" : "en")}
                  >
                    <HeadphonesIcon />
                    <span>{lang === "en" ? "Listen in Hindi" : "Listen in English"}</span>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>
    </>
  );
}
