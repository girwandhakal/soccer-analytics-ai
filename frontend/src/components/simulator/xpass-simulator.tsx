"use client";

import { useEffect, useId, useState } from "react";
import { ChevronDown, RotateCcw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { PassPitch, type Endpoint } from "@/components/simulator/pass-pitch";
import {
  predictXPass,
  type XPassHeight,
  type XPassPredictRequest,
  type XPassPredictResponse,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const DEFAULT_PASS: XPassPredictRequest = {
  start_x: 48, start_y: 28, end_x: 56, end_y: 40,
  under_pressure: false, height_name: "Ground Pass", is_cross: false,
};

const EXAMPLES = [
  { label: "Short pass to keep possession", pass: DEFAULT_PASS },
  {
    label: "Forward pass under pressure",
    pass: {
      start_x: 72, start_y: 34, end_x: 104, end_y: 46,
      under_pressure: true, height_name: "Low Pass", is_cross: false,
    },
  },
  {
    label: "High cross into the box",
    pass: {
      start_x: 98, start_y: 12, end_x: 112, end_y: 38,
      under_pressure: true, height_name: "High Pass", is_cross: true,
    },
  },
] satisfies { label: string; pass: XPassPredictRequest }[];

const HEIGHTS: Record<XPassHeight, string> = {
  "Ground Pass": "Ground",
  "Low Pass": "Low",
  "High Pass": "High",
};

const POINTS = [
  { key: "start_x", label: "Start X", endpoint: "start", axis: "x", max: 120 },
  { key: "start_y", label: "Start Y", endpoint: "start", axis: "y", max: 80 },
  { key: "end_x", label: "Target X", endpoint: "end", axis: "x", max: 120 },
  { key: "end_y", label: "Target Y", endpoint: "end", axis: "y", max: 80 },
] as const;

const CONTROL = "min-h-10 w-full rounded-md border border-input bg-background px-2.5 text-sm text-foreground";
const SUMMARY = "group flex min-h-11 cursor-pointer list-none items-center justify-between gap-2 text-sm font-medium [&::-webkit-details-marker]:hidden";
const DISCLOSURE_ICON = "size-4 shrink-0 text-muted-foreground group-open:rotate-180";
const SIGNED_POINTS = new Intl.NumberFormat("en-US", {
  signDisplay: "exceptZero", minimumFractionDigits: 1, maximumFractionDigits: 1,
});

type Score = { prediction: XPassPredictResponse; failed?: never } | { failed: true; prediction?: never };

function usePassScore(pass: XPassPredictRequest | null, alias: string, attempt: number) {
  const [result, setResult] = useState<{ pass: XPassPredictRequest; attempt: number; score: Score }>();

  useEffect(() => {
    if (!pass) return;
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      let score: Score;
      try {
        score = { prediction: await predictXPass({ ...pass, model_alias: alias }, controller.signal) };
      } catch {
        score = { failed: true };
      }
      if (!controller.signal.aborted) setResult({ pass, attempt, score });
    }, 80);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [pass, alias, attempt]);

  return result?.pass === pass && result.attempt === attempt ? result.score : undefined;
}

function displayedPercent(probability: number) {
  return (probability * 100).toFixed(1);
}

function Probability({ score, compact = false }: { score: XPassPredictResponse; compact?: boolean }) {
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <strong className={(compact ? "text-4xl" : "text-5xl sm:text-6xl") + " font-semibold tracking-tight tabular-nums"}>
        {displayedPercent(score.probability)}%
      </strong>
      <span className={cn("text-muted-foreground", compact ? "text-xs" : "text-sm")}>{score.difficulty_band}</span>
    </div>
  );
}

function EstimateChanges({ score }: { score?: XPassPredictResponse }) {
  const alternatives: Record<string, string> = {
    length: "Use a typical pass distance",
    ends_in_box: "Aim short of the box",
    under_pressure: "Play without pressure",
    height_name: "Keep the ball on the ground",
    is_cross: "Use regular delivery",
    dx: "Aim across the pitch",
    end_zone: "Aim toward the center",
  };
  const changes = score?.contributions
    // The API reports actual minus alternative. Show the change when trying the alternative.
    .map((item) => ({ ...item, points: Math.round(-item.delta * 1000) / 10 }))
    .filter((item) => item.points !== 0);

  return (
    <details className="border-t border-border">
      <summary className={SUMMARY}>
        What changes this estimate?
        <ChevronDown aria-hidden="true" className={DISCLOSURE_ICON} />
      </summary>
      <div className="space-y-3 pb-4 text-sm">
        <p className="text-xs leading-relaxed text-muted-foreground">
          World Cup 2022 estimate for each alternative. The changes overlap and can’t be added together.
        </p>
        {changes?.length ? (
          <dl className="space-y-2">
            {changes.map((item) => (
              <div key={item.feature} className="flex items-baseline justify-between gap-2">
                <dt>{alternatives[item.feature] ?? item.label}</dt>
                <dd className="shrink-0 font-medium tabular-nums">
                  {SIGNED_POINTS.format(item.points).replace("-", "−")} pp
                </dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-muted-foreground">
            {score ? "No measurable changes for the alternatives tested." : "Available when the pass has an estimate."}
          </p>
        )}
      </div>
    </details>
  );
}

function ModelDetails({ models }: { models: XPassPredictResponse[] }) {
  return (
    <details className="border-t border-border">
      <summary className={SUMMARY}>
        Model details
        <ChevronDown aria-hidden="true" className={DISCLOSURE_ICON} />
      </summary>
      <div className="space-y-3 pb-4 text-xs leading-relaxed text-muted-foreground">
        {!models.length && <p>Model information appears with the estimate.</p>}
        {models.map((model) => (
          <div key={model.model_alias}>
            <p className="font-medium text-foreground">{model.display_label ?? model.model_version}</p>
            {model.train_pass_count != null && <p>{model.train_pass_count.toLocaleString("en-US")} open-play passes</p>}
            <p>{model.model_version}</p>
            <p className="break-all">Run {model.mlflow_run_id}</p>
          </div>
        ))}
      </div>
    </details>
  );
}

function movePoint(pass: XPassPredictRequest, endpoint: Endpoint, x: number, y: number) {
  const round = (value: number, max: number) => Math.round(Math.max(0, Math.min(max, value)) * 2) / 2;
  const nextX = round(x, 120);
  const nextY = round(y, 80);
  const start = endpoint === "start";
  const [oldX, oldY, otherX, otherY] = start
    ? [pass.start_x, pass.start_y, pass.end_x, pass.end_y]
    : [pass.end_x, pass.end_y, pass.start_x, pass.start_y];
  if ((nextX === oldX && nextY === oldY) || (nextX === otherX && nextY === otherY)) return pass;
  return start ? { ...pass, start_x: nextX, start_y: nextY } : { ...pass, end_x: nextX, end_y: nextY };
}

export function XPassSimulator() {
  const comparisonId = useId();
  const [pass, setPass] = useState(DEFAULT_PASS);
  const [pitchRevision, setPitchRevision] = useState(0);
  const [compare, setCompare] = useState(false);
  const [retry, setRetry] = useState(0);
  const champion = usePassScore(pass, "champion", retry);
  const challenger = usePassScore(compare ? pass : null, "challenger", retry);
  const score = champion?.prediction;
  const external = challenger?.prediction;
  const distance = Math.hypot(pass.end_x - pass.start_x, pass.end_y - pass.start_y);
  const height = HEIGHTS[pass.height_name];
  const delivery = height + (pass.is_cross ? " cross" : " pass");
  const pressure = pass.under_pressure ? "Under pressure" : "No pressure";

  function loadPass(next: XPassPredictRequest) {
    setPass(next);
    setPitchRevision((revision) => revision + 1);
  }

  function moveEndpoint(endpoint: Endpoint, x: number, y: number) {
    setPass((current) => movePoint(current, endpoint, x, y));
  }

  return (
    <div className="h-full overflow-y-auto px-4 pt-16 pb-10 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-6xl">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Pass completion simulator</h1>
          <label className="relative">
            <span className="sr-only">Load an example</span>
            <select
              value=""
              onChange={(event) => {
                const example = EXAMPLES.find(({ label }) => label === event.target.value);
                if (example) loadPass(example.pass);
              }}
              className={CONTROL + " cursor-pointer appearance-none pr-8 font-medium"}
            >
              <option value="" disabled>Load an example</option>
              {EXAMPLES.map(({ label }) => <option key={label}>{label}</option>)}
            </select>
            <ChevronDown aria-hidden="true" className="pointer-events-none absolute top-1/2 right-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          </label>
        </header>

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.9fr)_minmax(290px,1fr)]">
          <section aria-label="Pass setup" className="rounded-xl border border-border bg-card p-3 sm:p-4">
            <PassPitch key={pitchRevision} pass={pass} onMove={moveEndpoint} />
            <div className="mt-2 flex min-h-11 items-center justify-between gap-2">
              <p className="text-sm text-muted-foreground">
                <strong className="font-semibold text-foreground tabular-nums">{distance.toFixed(1)} yd</strong>
                {" · "}{delivery}{" · "}{pressure}
              </p>
              <Button type="button" variant="ghost" className="text-muted-foreground" onClick={() => loadPass(DEFAULT_PASS)}>
                <RotateCcw aria-hidden="true" /> Reset
              </Button>
            </div>
            <details className="border-t border-border">
              <summary className={SUMMARY}>
                Edit pass
                <ChevronDown aria-hidden="true" className={DISCLOSURE_ICON} />
              </summary>
              <div className="grid gap-3 pb-4 text-sm sm:grid-cols-3">
                <label className="space-y-1.5">
                  <span className="block font-medium">Ball height</span>
                  <select
                    value={pass.height_name}
                    onChange={(event) => {
                      const height_name = event.target.value as XPassHeight;
                      setPass((current) => ({ ...current, height_name }));
                    }}
                    className={CONTROL}
                  >
                    {Object.entries(HEIGHTS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                  </select>
                </label>
                <label className="space-y-1.5">
                  <span className="block font-medium">Delivery</span>
                  <select
                    value={pass.is_cross ? "cross" : "regular"}
                    onChange={(event) => {
                      const is_cross = event.target.value === "cross";
                      setPass((current) => ({ ...current, is_cross }));
                    }}
                    className={CONTROL}
                  >
                    <option value="regular">Regular pass</option>
                    <option value="cross">Cross from wide</option>
                  </select>
                  <span className="block text-xs text-muted-foreground">A cross can be on the ground or in the air.</span>
                </label>
                <label className="space-y-1.5">
                  <span className="block font-medium">Pressure on passer</span>
                  <select
                    value={pass.under_pressure ? "yes" : "no"}
                    onChange={(event) => {
                      const under_pressure = event.target.value === "yes";
                      setPass((current) => ({ ...current, under_pressure }));
                    }}
                    className={CONTROL}
                  >
                    <option value="no">No pressure</option>
                    <option value="yes">Under pressure</option>
                  </select>
                </label>
              </div>
            </details>
            <details className="border-t border-border">
              <summary className={SUMMARY}>
                Edit coordinates
                <ChevronDown aria-hidden="true" className={DISCLOSURE_ICON} />
              </summary>
              <div className="grid grid-cols-2 gap-3 pb-4 text-sm sm:grid-cols-4">
                {POINTS.map(({ key, label, endpoint, axis, max }) => (
                  <label key={key} className="space-y-1.5">
                    <span className="block font-medium">{label}</span>
                    <input
                      key={pass[key]}
                      type="number"
                      min={0}
                      max={max}
                      step={0.5}
                      defaultValue={pass[key]}
                      className={CONTROL + " tabular-nums"}
                      onBlur={(event) => {
                        const value = event.currentTarget.valueAsNumber;
                        event.currentTarget.value = String(pass[key]);
                        if (!Number.isFinite(value)) return;
                        const x = endpoint === "start" ? pass.start_x : pass.end_x;
                        const y = endpoint === "start" ? pass.start_y : pass.end_y;
                        moveEndpoint(endpoint, axis === "x" ? value : x, axis === "y" ? value : y);
                      }}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") event.currentTarget.blur();
                      }}
                    />
                  </label>
                ))}
              </div>
            </details>
          </section>

          <aside aria-label="Estimated completion" className="rounded-xl border border-border bg-card px-5 pt-5 pb-1 sm:px-6">
            <h2 className="text-lg font-semibold tracking-tight">Estimated completion</h2>
            <div className="mt-4 mb-4 min-h-24" aria-live="polite" aria-atomic="true">
              <div className={cn(compare && "grid grid-cols-2 gap-3")}>
                <div>
                  <p className="mb-1 text-sm font-medium text-muted-foreground">World Cup 2022</p>
                  {score ? (
                    <Probability score={score} compact={compare} />
                  ) : (
                    <p className="py-3 text-sm text-muted-foreground">
                      {champion?.failed ? "World Cup estimate unavailable." : "Scoring pass…"}
                    </p>
                  )}
                </div>
                <div id={comparisonId} hidden={!compare} className="border-l border-border pl-3">
                  {compare && <>
                    <p className="mb-1 text-sm font-medium text-muted-foreground">External</p>
                    {external ? (
                      <Probability score={external} compact />
                    ) : (
                      <p className="py-3 text-sm text-muted-foreground">
                        {challenger?.failed ? "External estimate unavailable." : "Scoring pass…"}
                      </p>
                    )}
                  </>}
                </div>
              </div>
              {score && external && (
                <p className="mt-3 flex flex-wrap justify-between gap-1 border-t border-border pt-3 text-sm text-muted-foreground">
                  <span>World Cup 2022 − External</span>
                  <strong className="font-semibold text-foreground tabular-nums">
                    {SIGNED_POINTS.format(
                      Number(displayedPercent(score.probability)) - Number(displayedPercent(external.probability)),
                    ).replace("-", "−")} pp
                  </strong>
                </p>
              )}
            </div>
            <div className="mb-4 flex flex-wrap items-center gap-1">
              <Button
                type="button"
                variant="outline"
                className="min-h-10"
                aria-expanded={compare}
                aria-controls={comparisonId}
                onClick={() => setCompare(!compare)}
              >
                {compare ? "Hide external comparison" : "Compare with external model"}
              </Button>
              {(champion?.failed || challenger?.failed) && (
                <Button type="button" variant="ghost" onClick={() => setRetry((attempt) => attempt + 1)}>Try again</Button>
              )}
            </div>
            <EstimateChanges score={score} />
            <ModelDetails models={[score, external].filter((model) => model != null)} />
          </aside>
        </div>
      </div>
    </div>
  );
}
