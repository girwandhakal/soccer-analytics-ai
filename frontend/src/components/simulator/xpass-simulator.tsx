"use client";

import { useEffect, useState, type ReactNode } from "react";
import { ChevronDown, RotateCcw } from "lucide-react";
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from "@/components/collapsible-root";
import { Button } from "@/components/ui/button";
import { PassPitch, type PassGeometry } from "@/components/simulator/pass-pitch";
import { SimulatorDropdown } from "@/components/simulator/simulator-dropdown";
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

const HEIGHTS = [
  { value: "Ground Pass", label: "Ground" },
  { value: "Low Pass", label: "Low" },
  { value: "High Pass", label: "High" },
] satisfies { value: XPassHeight; label: string }[];
const DELIVERIES = [
  { value: "regular", label: "Regular" },
  { value: "cross", label: "Cross" },
] as const;
const SETTING_LABEL = "mb-1.5 block text-xs font-medium text-muted-foreground";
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

function ResultDisclosure({ title, children }: { title: string; children: ReactNode }) {
  return (
    <CollapsibleRoot className="border-t border-border">
      <CollapsibleTrigger className="group flex min-h-11 w-full cursor-pointer items-center justify-between gap-2 rounded-sm text-left text-sm font-medium">
        {title}
        <ChevronDown aria-hidden="true" className="size-4 shrink-0 text-muted-foreground motion-safe:transition-transform group-data-panel-open:rotate-180" />
      </CollapsibleTrigger>
      <CollapsibleContent className="h-(--collapsible-panel-height) overflow-hidden motion-safe:transition-[height] motion-safe:duration-150 data-starting-style:h-0 data-ending-style:h-0">
        {children}
      </CollapsibleContent>
    </CollapsibleRoot>
  );
}

function EstimateChanges({ score, dataset }: { score?: XPassPredictResponse; dataset: string }) {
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
    <ResultDisclosure title="What changes this estimate?">
      <div className="space-y-3 pb-4 text-sm">
        <p className="text-xs leading-relaxed text-muted-foreground">
          {dataset} estimate for each alternative. The changes overlap and can’t be added together.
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
    </ResultDisclosure>
  );
}

function TrainingData({ models }: { models: XPassPredictResponse[] }) {
  return (
    <ResultDisclosure title="Training data">
      <div className="space-y-3 pb-4 text-xs leading-relaxed text-muted-foreground">
        {!models.length && <p>Training data appears with the estimate.</p>}
        {models.map((model) => (
          <div key={model.model_alias}>
            <p className="font-medium text-foreground">{model.display_label ?? (model.model_alias === "champion" ? "World Cup 2022" : "External open data")}</p>
            {model.train_pass_count != null && <p>{model.train_pass_count.toLocaleString("en-US")} open-play passes</p>}
          </div>
        ))}
      </div>
    </ResultDisclosure>
  );
}

export function XPassSimulator() {
  const [pass, setPass] = useState(DEFAULT_PASS);
  const [pitchRevision, setPitchRevision] = useState(0);
  const [mode, setMode] = useState<"champion" | "challenger" | "both">("champion");
  const compare = mode === "both";
  const [retry, setRetry] = useState(0);
  const champion = usePassScore(mode === "challenger" ? null : pass, "champion", retry);
  const challenger = usePassScore(mode === "champion" ? null : pass, "challenger", retry);
  const score = champion?.prediction;
  const external = challenger?.prediction;
  const distance = Math.hypot(pass.end_x - pass.start_x, pass.end_y - pass.start_y);

  function resetPass() {
    setPass(DEFAULT_PASS);
    setPitchRevision((revision) => revision + 1);
  }

  function drawPass(geometry: PassGeometry) {
    setPass((current) => ({ ...current, ...geometry }));
  }

  return (
    <div className="h-full overflow-y-auto px-4 pt-16 pb-10 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-6xl">
        <header className="mb-5">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Pass completion simulator</h1>
        </header>

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.9fr)_minmax(290px,1fr)]">
          <section aria-label="Pass setup" className="rounded-xl border border-border bg-card p-3 sm:p-4">
            <div role="group" aria-label="Pass settings" className="mb-3 grid grid-cols-2 gap-x-3 gap-y-2.5 sm:grid-cols-3">
              <div className="col-span-2 sm:col-span-1">
                <span className={SETTING_LABEL}>Ball height</span>
                <div role="group" aria-label="Ball height" className="grid h-10 grid-cols-3 gap-0.5 rounded-lg border border-border bg-card p-0.5">
                  {HEIGHTS.map(({ value, label }) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={pass.height_name === value}
                      onClick={() => setPass((current) => ({ ...current, height_name: value }))}
                      className="cursor-pointer rounded-md px-1 text-sm text-muted-foreground hover:bg-secondary/60 aria-pressed:bg-secondary aria-pressed:font-medium aria-pressed:text-foreground"
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <div>
                <span className={SETTING_LABEL}>Delivery</span>
                <SimulatorDropdown
                  label="Delivery"
                  value={pass.is_cross ? "cross" : "regular"}
                  items={DELIVERIES}
                  onChange={(delivery) => setPass((current) => ({ ...current, is_cross: delivery === "cross" }))}
                />
              </div>
              <div>
                <span className={SETTING_LABEL}>Pressure</span>
                <button
                  type="button"
                  aria-label="Under pressure"
                  aria-pressed={pass.under_pressure}
                  onClick={() => setPass((current) => ({ ...current, under_pressure: !current.under_pressure }))}
                  className="group flex h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-lg border border-border bg-card px-2.5 text-sm font-medium hover:border-foreground/40"
                >
                  {pass.under_pressure ? "On" : "Off"}
                  <span aria-hidden="true" className="flex h-4 w-7 shrink-0 items-center rounded-full border border-input bg-secondary px-0.5 group-aria-pressed:border-primary group-aria-pressed:bg-primary">
                    <span className="size-2.5 shrink-0 rounded-full bg-muted-foreground motion-safe:transition-transform group-aria-pressed:translate-x-3 group-aria-pressed:bg-primary-foreground" />
                  </span>
                </button>
              </div>
            </div>
            <PassPitch key={pitchRevision} pass={pass} onChange={drawPass} />
            <div className="mt-2 flex min-h-10 items-center justify-between gap-2">
              <p className="text-sm font-semibold tabular-nums">{distance.toFixed(1)} yd</p>
              <Button type="button" variant="ghost" className="text-muted-foreground" onClick={resetPass}>
                <RotateCcw aria-hidden="true" /> Reset
              </Button>
            </div>
          </section>

          <aside aria-label="Estimated completion" className="rounded-xl border border-border bg-card px-5 pt-5 pb-1 sm:px-6">
            <h2 className="text-lg font-semibold tracking-tight">Estimated completion</h2>
            <div className="mt-4 mb-4 min-h-24" aria-live="polite" aria-atomic="true">
              <div className={cn(compare && "grid grid-cols-2 gap-3")}>
                {mode !== "challenger" && <div>
                  <p className="mb-1 text-sm font-medium text-muted-foreground">World Cup 2022</p>
                  {score ? (
                    <Probability score={score} compact={compare} />
                  ) : (
                    <p className="py-3 text-sm text-muted-foreground">
                      {champion?.failed ? "World Cup estimate unavailable." : "Scoring pass…"}
                    </p>
                  )}
                </div>}
                {mode !== "champion" && <div className={cn(compare && "border-l border-border pl-3")}>
                    <p className="mb-1 text-sm font-medium text-muted-foreground">External</p>
                    {external ? (
                      <Probability score={external} compact={compare} />
                    ) : (
                      <p className="py-3 text-sm text-muted-foreground">
                        {challenger?.failed ? "External estimate unavailable." : "Scoring pass…"}
                      </p>
                    )}
                </div>}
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
              <div role="group" aria-label="Scoring model" className="grid h-10 w-full grid-cols-[1.4fr_1fr_0.7fr] gap-0.5 rounded-lg border border-border p-0.5">
                {([
                  ["champion", "WC 2022"],
                  ["challenger", "External"],
                  ["both", "Both"],
                ] as const).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={mode === value}
                    onClick={() => setMode(value)}
                    className="cursor-pointer rounded-md px-1 text-sm text-muted-foreground hover:bg-secondary/60 aria-pressed:bg-secondary aria-pressed:font-medium aria-pressed:text-foreground"
                  >
                    {label}
                  </button>
                ))}
              </div>
              {(champion?.failed || challenger?.failed) && (
                <Button type="button" variant="ghost" onClick={() => setRetry((attempt) => attempt + 1)}>Try again</Button>
              )}
            </div>
            <EstimateChanges score={mode === "challenger" ? external : score} dataset={mode === "challenger" ? "External" : "World Cup 2022"} />
            <TrainingData models={[score, external].filter((model) => model != null)} />
          </aside>
        </div>
      </div>
    </div>
  );
}
