"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import { ChevronDown, RotateCcw } from "lucide-react";
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from "@/components/collapsible-root";
import { SquashPillToggle } from "@/components/site-nav";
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

const EXAMPLE_ITEMS = EXAMPLES.map(({ label }) => ({ value: label, label }));
const HEIGHTS = [
  { value: "Ground Pass", label: "Ground" },
  { value: "Low Pass", label: "Low" },
  { value: "High Pass", label: "High" },
] satisfies { value: XPassHeight; label: string }[];
const DELIVERIES = [
  { value: "regular", label: "Regular" },
  { value: "cross", label: "Cross" },
] as const;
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
    <ResultDisclosure title="What changes this estimate?">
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
    </ResultDisclosure>
  );
}

function ModelDetails({ models }: { models: XPassPredictResponse[] }) {
  return (
    <ResultDisclosure title="Model details">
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
    </ResultDisclosure>
  );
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

  function loadPass(next: XPassPredictRequest) {
    setPass(next);
    setPitchRevision((revision) => revision + 1);
  }

  function drawPass(geometry: PassGeometry) {
    setPass((current) => ({ ...current, ...geometry }));
  }

  return (
    <div className="h-full overflow-y-auto px-4 pt-16 pb-10 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-6xl">
        <header className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">Pass completion simulator</h1>
          <SimulatorDropdown
            label="Load an example"
            align="end"
            items={EXAMPLE_ITEMS}
            value={null}
            onChange={(value) => {
              const example = EXAMPLES.find(({ label }) => label === value);
              if (example) loadPass(example.pass);
            }}
          />
        </header>

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.9fr)_minmax(290px,1fr)]">
          <section aria-label="Pass setup" className="rounded-xl border border-border bg-card p-3 sm:p-4">
            <div role="group" aria-label="Pass settings" className="mb-3 flex flex-wrap items-end gap-x-4 gap-y-2">
              <div className="basis-full sm:basis-auto">
                <span className="block text-xs font-medium text-muted-foreground">Ball height</span>
                <div className="flex h-10 items-center">
                  <SquashPillToggle<XPassHeight>
                    size="sm"
                    ariaLabel="Ball height"
                    value={pass.height_name}
                    items={HEIGHTS}
                    onChange={(height_name) => setPass((current) => ({ ...current, height_name }))}
                  />
                </div>
              </div>
              <div>
                <span className="mb-0.5 block text-xs font-medium text-muted-foreground">Delivery</span>
                <SimulatorDropdown
                  label="Delivery"
                  value={pass.is_cross ? "cross" : "regular"}
                  items={DELIVERIES}
                  onChange={(delivery) => setPass((current) => ({ ...current, is_cross: delivery === "cross" }))}
                />
              </div>
              <button
                type="button"
                aria-pressed={pass.under_pressure}
                onClick={() => setPass((current) => ({ ...current, under_pressure: !current.under_pressure }))}
                className="group flex h-10 cursor-pointer items-center gap-2 rounded-lg px-1.5 text-sm font-medium hover:bg-secondary"
              >
                <span aria-hidden="true" className="flex h-4 w-7 shrink-0 items-center rounded-full border border-input bg-secondary px-0.5 group-aria-pressed:border-primary group-aria-pressed:bg-primary">
                  <span className="size-2.5 shrink-0 rounded-full bg-muted-foreground motion-safe:transition-transform group-aria-pressed:translate-x-3 group-aria-pressed:bg-primary-foreground" />
                </span>
                Under pressure
              </button>
            </div>
            <PassPitch key={pitchRevision} pass={pass} onChange={drawPass} />
            <div className="mt-2 flex min-h-10 items-center justify-between gap-2">
              <p className="text-sm font-semibold tabular-nums">{distance.toFixed(1)} yd</p>
              <Button type="button" variant="ghost" className="text-muted-foreground" onClick={() => loadPass(DEFAULT_PASS)}>
                <RotateCcw aria-hidden="true" /> Reset
              </Button>
            </div>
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
