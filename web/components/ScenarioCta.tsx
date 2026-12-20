"use client";

import type { ReactNode } from "react";

export const RUN_SCENARIO_EVENT = "kohracall:run-scenario";

interface ScenarioCtaProps {
  className?: string;
  children: ReactNode;
  scenarioId?: string;
}

/**
 * Nav/footer "Try live fog scenario" button. Dispatches the same live run as the
 * hero CTA and scrolls to the dashboard instead of only jumping to the anchor.
 */
export function ScenarioCta({
  className,
  children,
  scenarioId = "kanpur-fog-night",
}: ScenarioCtaProps) {
  return (
    <button
      type="button"
      className={className}
      onClick={() => {
        window.dispatchEvent(
          new CustomEvent(RUN_SCENARIO_EVENT, { detail: { scenarioId } }),
        );
        document.getElementById("board")?.scrollIntoView({ behavior: "smooth" });
      }}
    >
      {children}
    </button>
  );
}
