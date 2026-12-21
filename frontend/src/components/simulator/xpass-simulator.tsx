"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronDown, RotateCcw } from "lucide-react";
import { CollapsibleContent, CollapsibleRoot, CollapsibleTrigger } from "@/components/collapsible-root";
import { Button } from "@/components/ui/button";
import { PassPitch, type PassGeometry } from "@/components/simulator/pass-pitch";
import { SimulatorDropdown } from "@/components/simulator/simulator-dropdown";
import {
  fetchXPassModels,
  predictXPass,
  type XPassHeight,
  type XPassModelInfo,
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
const SMOOTH_EASE = "ease-[cubic-bezier(0.22,1,0.36,1)]";

// V1 maps to the external challenger trained first; V2 maps to the WC 2022 champion.
const MODEL_V1_ALIAS = "challenger";
const MODEL_V2_ALIAS = "champion";

// Fixed feature order prevents rows from swapping places when toggling V1, V2, or Both.
const FEATURE_ORDER = [
  "dx",
  "length",
  "ends_in_box",
  "under_pressure",
  "height_name",
  "is_cross",
  "end_zone",
] as const;

const FEATURE_LABELS: Record<string, string> = {
  length: "Typical distance",
  ends_in_box: "Aim short of box",
  under_pressure: "Without pressure",
  height_name: "On the ground",
  is_cross: "Regular delivery",
  dx: "Aim across pitch",
  end_zone: "Toward center",
};

const FAMILY_LABELS: Record<string, string> = {
  lightgbm: "LightGBM",
  logistic_regression: "Logistic Regression",
};

type ViewMode = "v1" | "v2" | "both";
const MODES: readonly { value: ViewMode; label: string }[] = [
  { value: "v1", label: "V1" },
  { value: "v2", label: "V2" },
  { value: "both", label: "Both" },
];

type Score = { prediction: XPassPredictResponse; failed?: never } | { failed: true; prediction?: never };

function useAnimatedNumber(target: number | undefined, durationMs = 240): number | undefined {
  const [display, setDisplay] = useState<number | undefined>(target);
  const currentRef = useRef<number | undefined>(target);

  useEffect(() => {
    if (target === undefined) return;
    const reducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (currentRef.current === undefined || reducedMotion) {
      currentRef.current = target;
      const frame = requestAnimationFrame(() => setDisplay(target));
      return () => cancelAnimationFrame(frame);
    }

    const from = currentRef.current;
    if (Math.abs(target - from) < 0.0001) return;
    const startedAt = performance.now();
    let rafId = 0;

    const tick = (now: number) => {
      const progress = Math.min(1, (now - startedAt) / durationMs);
      const eased = 1 - (1 - progress) ** 3;
      const next = from + (target - from) * eased;
      currentRef.current = next;
      setDisplay(next);
      if (progress < 1) rafId = requestAnimationFrame(tick);
    };

    rafId = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(rafId);
  }, [target, durationMs]);

  return target === undefined ? undefined : (display ?? target);
}

function usePassScore(pass: XPassPredictRequest, alias: string, attempt: number) {
  const [score, setScore] = useState<Score>();
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      setPending(true);
      let next: Score;
      try {
        next = { prediction: await predictXPass({ ...pass, model_alias: alias }, controller.signal) };
      } catch {
        next = { failed: true };
      }
      if (!controller.signal.aborted) {
        setScore(next);
        setPending(false);
      }
    }, 60);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [pass, alias, attempt]);

  return { score, pending };
}

function useModelCatalog() {
  const [models, setModels] = useState<Record<string, XPassModelInfo>>({});

  useEffect(() => {
    const controller = new AbortController();
    fetchXPassModels(controller.signal)
      .then((res) => {
        if (controller.signal.aborted) return;
        const map: Record<string, XPassModelInfo> = {};
        for (const model of res.models) map[model.model_alias] = model;
        setModels(map);
      })
      .catch(() => {
        // Leave catalog empty; prediction responses still carry core counts.
      });
    return () => controller.abort();
  }, []);

  return models;
}

function displayedPercent(probability: number) {
  return (probability * 100).toFixed(1);
}

function formatPoints(points: number) {
  return `${SIGNED_POINTS.format(points).replace("-", "−")} pp`;
}

function featurePointsMap(score?: XPassPredictResponse): Map<string, { label: string; points: number }> {
  const map = new Map<string, { label: string; points: number }>();
  if (!score) return map;
  for (const item of score.contributions) {
    // API reports actual minus alternative; flip sign to show effect of trying the alternative.
    const points = Math.round(-item.delta * 1000) / 10;
    if (points === 0) continue;
    map.set(item.feature, { label: FEATURE_LABELS[item.feature] ?? item.label, points });
  }
  return map;
}

function ModelReadoutColumn({
  label,
  score,
  failed,
  active,
  pending,
}: {
  label: "V1" | "V2";
  score?: XPassPredictResponse;
  failed?: boolean;
  active: boolean;
  pending: boolean;
}) {
  const animatedProb = useAnimatedNumber(score?.probability);

  return (
    <div
      aria-hidden={!active}
      className={cn(
        "min-w-0 origin-left motion-safe:transition-[opacity,transform] motion-safe:duration-200",
        SMOOTH_EASE,
        active ? "opacity-100 scale-100" : "opacity-25 scale-[0.985]",
      )}
    >
      <div className="mb-1 flex items-center gap-1.5">
        <span
          aria-hidden="true"
          className={cn(
            "size-1.5 rounded-full motion-safe:transition-[background-color,transform] motion-safe:duration-200",
            active ? "scale-100 bg-foreground" : "scale-75 bg-muted-foreground/40",
          )}
        />
        <p className={cn("text-sm font-medium motion-safe:transition-colors motion-safe:duration-200", active ? "text-foreground" : "text-muted-foreground")}>
          {label}
        </p>
      </div>
      {score && animatedProb !== undefined ? (
        <div className={cn("min-h-[58px] motion-safe:transition-opacity motion-safe:duration-150", pending && "opacity-65")}>
          <strong className="block text-[2.15rem] leading-none font-semibold tracking-tight tabular-nums sm:text-[2.35rem]">
            {displayedPercent(animatedProb)}%
          </strong>
          <span className="mt-1.5 block text-xs text-muted-foreground">{score.difficulty_band}</span>
        </div>
      ) : (
        <p className="flex min-h-[58px] items-center text-xs text-muted-foreground">
          {failed ? `${label} unavailable` : "Scoring…"}
        </p>
      )}
    </div>
  );
}

function ResultDisclosure({
  title,
  defaultOpen = false,
  children,
}: {
  title: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  return (
    <CollapsibleRoot defaultOpen={defaultOpen} className="border-t border-border">
      <CollapsibleTrigger className="group flex min-h-11 w-full cursor-pointer items-center justify-between gap-2 rounded-sm text-left text-sm font-medium motion-safe:transition-colors hover:text-foreground/80">
        {title}
        <ChevronDown
          aria-hidden="true"
          className={cn(
            "size-4 shrink-0 text-muted-foreground motion-safe:transition-transform motion-safe:duration-200 group-data-panel-open:rotate-180",
            SMOOTH_EASE,
          )}
        />
      </CollapsibleTrigger>
      <CollapsibleContent
        className={cn(
          "h-(--collapsible-panel-height) overflow-hidden motion-safe:transition-[height,opacity] motion-safe:duration-200 data-starting-style:h-0 data-starting-style:opacity-0 data-ending-style:h-0 data-ending-style:opacity-0",
          SMOOTH_EASE,
        )}
      >
        {children}
      </CollapsibleContent>
    </CollapsibleRoot>
  );
}

function ImportantFeatures({
  mode,
  v1Score,
  v2Score,
}: {
  mode: ViewMode;
  v1Score?: XPassPredictResponse;
  v2Score?: XPassPredictResponse;
}) {
  const v1Map = featurePointsMap(v1Score);
  const v2Map = featurePointsMap(v2Score);
  const v1Active = mode === "v1" || mode === "both";
  const v2Active = mode === "v2" || mode === "both";

  const presentKeys = new Set([...v1Map.keys(), ...v2Map.keys()]);
  const orderedKeys = [
    ...FEATURE_ORDER.filter((key) => presentKeys.has(key)),
    ...Array.from(presentKeys).filter((key) => !(FEATURE_ORDER as readonly string[]).includes(key)),
  ];

  return (
    <ResultDisclosure title="Important features" defaultOpen>
      <div className="pb-4 text-xs sm:text-[13px]">
        {orderedKeys.length ? (
          <div className="space-y-2">
            <div className="grid grid-cols-[minmax(0,1fr)_58px_58px] gap-2 text-[11px] font-medium text-muted-foreground">
              <span>Feature</span>
              <span className={cn("text-right motion-safe:transition-opacity motion-safe:duration-200", v1Active ? "text-foreground opacity-100" : "opacity-30")}>
                V1
              </span>
              <span className={cn("text-right motion-safe:transition-opacity motion-safe:duration-200", v2Active ? "text-foreground opacity-100" : "opacity-30")}>
                V2
              </span>
            </div>
            <div className="space-y-2">
              {orderedKeys.map((key) => {
                const label = FEATURE_LABELS[key] ?? v2Map.get(key)?.label ?? v1Map.get(key)?.label ?? key;
                const v1Points = v1Map.get(key)?.points;
                const v2Points = v2Map.get(key)?.points;
                return (
                  <div
                    key={key}
                    className="grid grid-cols-[minmax(0,1fr)_58px_58px] items-baseline gap-2"
                  >
                    <span className="truncate text-foreground">{label}</span>
                    <span
                      className={cn(
                        "text-right font-medium tabular-nums motion-safe:transition-opacity motion-safe:duration-200",
                        !v1Active ? "opacity-25" : v1Points === undefined ? "text-muted-foreground opacity-60" : "opacity-100",
                      )}
                    >
                      {v1Points !== undefined ? formatPoints(v1Points) : "—"}
                    </span>
                    <span
                      className={cn(
                        "text-right font-medium tabular-nums motion-safe:transition-opacity motion-safe:duration-200",
                        !v2Active ? "opacity-25" : v2Points === undefined ? "text-muted-foreground opacity-60" : "opacity-100",
                      )}
                    >
                      {v2Points !== undefined ? formatPoints(v2Points) : "—"}
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">
            {v1Score || v2Score ? "No measurable feature changes." : "Available when the pass has an estimate."}
          </p>
        )}
      </div>
    </ResultDisclosure>
  );
}

type InfoEntry = { label: string; v1?: string; v2?: string };

function sourceLabel(info?: XPassModelInfo, score?: XPassPredictResponse): string | undefined {
  const key = info?.dataset_key ?? score?.dataset_key;
  if (key === "wc2022") return "World Cup 2022";
  if (key === "external") return "External data";
  return undefined;
}

function modelInfoRows(
  v1Info: XPassModelInfo | undefined,
  v2Info: XPassModelInfo | undefined,
  v1Score: XPassPredictResponse | undefined,
  v2Score: XPassPredictResponse | undefined,
): InfoEntry[] {
  const fmtInt = (n?: number | null) => (n != null ? n.toLocaleString("en-US") : undefined);
  const fmtNum = (n?: number) => (n != null ? n.toFixed(3) : undefined);
  const fmtFamily = (f?: string | null) => (f ? (FAMILY_LABELS[f] ?? f) : undefined);
  const fmtVersion = (v?: string) => (v ? v.replace(/^soccer-xpass-/, "") : undefined);
  const fmtRun = (r?: string) => (r ? r.slice(0, 8) : undefined);

  return [
    { label: "Training source", v1: sourceLabel(v1Info, v1Score), v2: sourceLabel(v2Info, v2Score) },
    { label: "Algorithm", v1: fmtFamily(v1Info?.model_family), v2: fmtFamily(v2Info?.model_family) },
    { label: "Matches trained on", v1: fmtInt(v1Info?.train_match_count ?? v1Score?.train_match_count), v2: fmtInt(v2Info?.train_match_count ?? v2Score?.train_match_count) },
    { label: "Passes trained on", v1: fmtInt(v1Info?.train_pass_count ?? v1Score?.train_pass_count), v2: fmtInt(v2Info?.train_pass_count ?? v2Score?.train_pass_count) },
    { label: "Feature count", v1: fmtInt(v1Info?.feature_count), v2: fmtInt(v2Info?.feature_count) },
    { label: "ROC-AUC", v1: fmtNum(v1Info?.cv_metrics?.cv_roc_auc), v2: fmtNum(v2Info?.cv_metrics?.cv_roc_auc) },
    { label: "Brier score", v1: fmtNum(v1Info?.cv_metrics?.cv_brier_score), v2: fmtNum(v2Info?.cv_metrics?.cv_brier_score) },
    { label: "Calibration error", v1: fmtNum(v1Info?.cv_metrics?.cv_ece_10bin), v2: fmtNum(v2Info?.cv_metrics?.cv_ece_10bin) },
    { label: "Registry version", v1: fmtVersion(v1Info?.model_version ?? v1Score?.model_version), v2: fmtVersion(v2Info?.model_version ?? v2Score?.model_version) },
    { label: "Run ID", v1: fmtRun(v1Info?.mlflow_run_id ?? v1Score?.mlflow_run_id), v2: fmtRun(v2Info?.mlflow_run_id ?? v2Score?.mlflow_run_id) },
  ];
}

function ModelInfoSection({
  mode,
  catalog,
  v1Score,
  v2Score,
}: {
  mode: ViewMode;
  catalog: Record<string, XPassModelInfo>;
  v1Score?: XPassPredictResponse;
  v2Score?: XPassPredictResponse;
}) {
  const v1Active = mode === "v1" || mode === "both";
  const v2Active = mode === "v2" || mode === "both";
  const visible = modelInfoRows(catalog[MODEL_V1_ALIAS], catalog[MODEL_V2_ALIAS], v1Score, v2Score)
    .filter((row) => row.v1 !== undefined || row.v2 !== undefined);

  return (
    <ResultDisclosure title="Model info">
      <div className="pb-4 text-xs">
        {visible.length ? (
          <div className="space-y-2">
            <div className="grid grid-cols-[minmax(0,1fr)_88px_88px] gap-2 text-[11px] font-medium text-muted-foreground">
              <span>Metric</span>
              <span className={cn("text-right motion-safe:transition-opacity motion-safe:duration-200", v1Active ? "text-foreground opacity-100" : "opacity-30")}>
                V1
              </span>
              <span className={cn("text-right motion-safe:transition-opacity motion-safe:duration-200", v2Active ? "text-foreground opacity-100" : "opacity-30")}>
                V2
              </span>
            </div>
            <div className="space-y-2">
              {visible.map((row) => (
                <div key={row.label} className="grid grid-cols-[minmax(0,1fr)_88px_88px] items-baseline gap-2">
                  <span className="truncate text-muted-foreground">{row.label}</span>
                  <span
                    className={cn(
                      "text-right font-medium text-foreground tabular-nums motion-safe:transition-opacity motion-safe:duration-200",
                      v1Active ? "opacity-100" : "opacity-25",
                    )}
                  >
                    {row.v1 ?? "—"}
                  </span>
                  <span
                    className={cn(
                      "text-right font-medium text-foreground tabular-nums motion-safe:transition-opacity motion-safe:duration-200",
                      v2Active ? "opacity-100" : "opacity-25",
                    )}
                  >
                    {row.v2 ?? "—"}
                  </span>
                </div>
              ))}
            </div>
          </div>
        ) : (
          <p className="text-muted-foreground">Model info appears with the estimate.</p>
        )}
      </div>
    </ResultDisclosure>
  );
}

export function XPassSimulator() {
  const [pass, setPass] = useState(DEFAULT_PASS);
  const [pitchRevision, setPitchRevision] = useState(0);
  const [mode, setMode] = useState<ViewMode>("v2");
  const [retry, setRetry] = useState(0);
  const catalog = useModelCatalog();
  // Always keep both models scored so toggling V1, V2, and Both is instant with zero text flicker.
  const v1 = usePassScore(pass, MODEL_V1_ALIAS, retry);
  const v2 = usePassScore(pass, MODEL_V2_ALIAS, retry);
  const v1Score = v1.score?.prediction;
  const v2Score = v2.score?.prediction;
  const distance = Math.hypot(pass.end_x - pass.start_x, pass.end_y - pass.start_y);
  const modeIndex = mode === "v1" ? 0 : mode === "v2" ? 1 : 2;
  const rawDiff =
    v1Score && v2Score
      ? Number(displayedPercent(v2Score.probability)) - Number(displayedPercent(v1Score.probability))
      : undefined;
  const animatedDiff = useAnimatedNumber(rawDiff);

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

        <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1.75fr)_minmax(350px,1fr)]">
          <section aria-label="Pass setup" className="rounded-xl border border-border bg-card p-3 sm:p-4">
            <div role="group" aria-label="Pass settings" className="mb-3 grid grid-cols-2 gap-x-3 gap-y-2.5 sm:grid-cols-3">
              <div className="col-span-2 sm:col-span-1">
                <span className={SETTING_LABEL}>Ball height</span>
                <div role="group" aria-label="Ball height" className="relative grid h-10 grid-cols-3 rounded-lg border border-border bg-card p-0.5">
                  <span
                    aria-hidden="true"
                    className={cn(
                      "pointer-events-none absolute top-0.5 bottom-0.5 left-0.5 w-[calc((100%-4px)/3)] rounded-[calc(var(--radius-lg)-3px)] bg-secondary motion-safe:transition-transform motion-safe:duration-200",
                      SMOOTH_EASE,
                    )}
                    style={{
                      transform: `translateX(${HEIGHTS.findIndex((h) => h.value === pass.height_name) * 100}%)`,
                    }}
                  />
                  {HEIGHTS.map(({ value, label }) => (
                    <button
                      key={value}
                      type="button"
                      aria-pressed={pass.height_name === value}
                      onClick={() => setPass((current) => ({ ...current, height_name: value }))}
                      className="relative z-10 cursor-pointer rounded-[calc(var(--radius-lg)-3px)] px-1 text-sm text-muted-foreground motion-safe:transition-colors motion-safe:duration-150 hover:text-foreground aria-pressed:font-medium aria-pressed:text-foreground"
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
                  className="group flex h-10 w-full cursor-pointer items-center justify-between gap-2 rounded-lg border border-border bg-card px-2.5 text-sm font-medium motion-safe:transition-colors hover:border-foreground/40"
                >
                  {pass.under_pressure ? "On" : "Off"}
                  <span aria-hidden="true" className="flex h-4 w-7 shrink-0 items-center rounded-full border border-input bg-secondary px-0.5 motion-safe:transition-colors group-aria-pressed:border-primary group-aria-pressed:bg-primary">
                    <span className={cn("size-2.5 shrink-0 rounded-full bg-muted-foreground motion-safe:transition-transform motion-safe:duration-200 group-aria-pressed:translate-x-3 group-aria-pressed:bg-primary-foreground", SMOOTH_EASE)} />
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

            <div className="mt-4" aria-live="polite" aria-atomic="true">
              <div className="grid grid-cols-2 gap-4">
                <ModelReadoutColumn
                  label="V1"
                  score={v1Score}
                  failed={v1.score?.failed}
                  active={mode === "v1" || mode === "both"}
                  pending={v1.pending}
                />
                <div className="border-l border-border pl-4">
                  <ModelReadoutColumn
                    label="V2"
                    score={v2Score}
                    failed={v2.score?.failed}
                    active={mode === "v2" || mode === "both"}
                    pending={v2.pending}
                  />
                </div>
              </div>

              {/* Keep the Difference row mounted so toggling Both never shifts the switcher below. */}
              <div
                aria-hidden={mode !== "both"}
                className={cn(
                  "mt-3 flex h-8 items-center justify-between border-t border-border pt-2 text-sm text-muted-foreground motion-safe:transition-[opacity,transform] motion-safe:duration-200",
                  SMOOTH_EASE,
                  mode === "both" && animatedDiff !== undefined
                    ? "translate-y-0 opacity-100"
                    : "pointer-events-none -translate-y-0.5 opacity-0",
                )}
              >
                <span>Difference</span>
                <strong className="font-semibold text-foreground tabular-nums">
                  {animatedDiff !== undefined ? formatPoints(animatedDiff) : "0.0 pp"}
                </strong>
              </div>
            </div>

            <div className="mt-2.5 mb-4 flex flex-wrap items-center gap-1">
              <div
                role="group"
                aria-label="Scoring model"
                className="relative grid h-10 w-full grid-cols-3 rounded-lg border border-border p-0.5"
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "pointer-events-none absolute top-0.5 bottom-0.5 left-0.5 w-[calc((100%-4px)/3)] rounded-[calc(var(--radius-lg)-3px)] bg-secondary motion-safe:transition-transform motion-safe:duration-250",
                    SMOOTH_EASE,
                  )}
                  style={{ transform: `translateX(${modeIndex * 100}%)` }}
                />
                {MODES.map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={mode === value}
                    onClick={() => setMode(value)}
                    className="relative z-10 cursor-pointer rounded-[calc(var(--radius-lg)-3px)] px-1 text-sm text-muted-foreground motion-safe:transition-colors motion-safe:duration-150 hover:text-foreground aria-pressed:font-medium aria-pressed:text-foreground"
                  >
                    {label}
                  </button>
                ))}
              </div>
              {(v1.score?.failed || v2.score?.failed) && (
                <Button type="button" variant="ghost" onClick={() => setRetry((attempt) => attempt + 1)}>
                  Try again
                </Button>
              )}
            </div>

            <ImportantFeatures mode={mode} v1Score={v1Score} v2Score={v2Score} />
            <ModelInfoSection mode={mode} catalog={catalog} v1Score={v1Score} v2Score={v2Score} />
          </aside>
        </div>
      </div>
    </div>
  );
}
