"use client";

import { useCallback, useEffect, useId, useRef, useState, type MouseEvent } from "react";
import { RotateCcw } from "lucide-react";
import { SoccerPitch } from "@/components/charts/soccer-pitch";
import { SquashPillToggle } from "@/components/site-nav";
import {
  fetchXPassModels,
  predictXPass,
  type XPassDifficultyBand,
  type XPassHeight,
  type XPassModelInfo,
  type XPassPredictRequest,
  type XPassPredictResponse,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const HEIGHT_TOGGLE_ITEMS = [
  { value: "Ground Pass" as const, label: "Ground" },
  { value: "Low Pass" as const, label: "Low" },
  { value: "High Pass" as const, label: "High" },
] as const;

const MODEL_TOGGLE_ITEMS = [
  { value: "champion", label: "WC 2022" },
  { value: "challenger", label: "External" },
  { value: "compare", label: "Compare both" },
] as const;

type ModelMode = (typeof MODEL_TOGGLE_ITEMS)[number]["value"];
type ScoreResult = {
  mode: ModelMode;
  params: XPassPredictRequest;
} & ({ predictions: XPassPredictResponse[]; error?: never } | { error: string; predictions?: never });
const SIGNED_POINTS = new Intl.NumberFormat("en", {
  signDisplay: "exceptZero",
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

const PRESETS: readonly { label: string; request: XPassPredictRequest }[] = [
  {
    label: "Through the lines",
    request: {
      start_x: 72,
      start_y: 34,
      end_x: 104,
      end_y: 46,
      under_pressure: true,
      height_name: "Low Pass",
      is_cross: false,
    },
  },
  {
    label: "Safe recycle",
    request: {
      start_x: 48,
      start_y: 28,
      end_x: 56,
      end_y: 40,
      under_pressure: false,
      height_name: "Ground Pass",
      is_cross: false,
    },
  },
  {
    label: "Cross into box",
    request: {
      start_x: 98,
      start_y: 12,
      end_x: 112,
      end_y: 38,
      under_pressure: true,
      height_name: "High Pass",
      is_cross: true,
    },
  },
];

function sameRequest(a: XPassPredictRequest, b: XPassPredictRequest): boolean {
  return (
    a.start_x === b.start_x &&
    a.start_y === b.start_y &&
    a.end_x === b.end_x &&
    a.end_y === b.end_y &&
    a.under_pressure === b.under_pressure &&
    a.height_name === b.height_name &&
    a.is_cross === b.is_cross
  );
}

function bandTone(band: XPassDifficultyBand | undefined): {
  stroke: string;
  bar: string;
  badge: string;
} {
  switch (band) {
    case "Easy":
      return {
        stroke: "#0f766e",
        bar: "bg-teal-700",
        badge: "border-teal-200 bg-teal-50 text-teal-800",
      };
    case "Medium":
      return {
        stroke: "#b45309",
        bar: "bg-amber-600",
        badge: "border-amber-200 bg-amber-50 text-amber-800",
      };
    case "Hard":
      return {
        stroke: "#c2410c",
        bar: "bg-orange-600",
        badge: "border-orange-200 bg-orange-50 text-orange-800",
      };
    default:
      return {
        stroke: "#b91c1c",
        bar: "bg-red-600",
        badge: "border-red-200 bg-red-50 text-red-800",
      };
  }
}

function ProbabilityReadout({ score, label }: { score: XPassPredictResponse; label?: string }) {
  const percent = (score.probability * 100).toFixed(1);
  const tone = bandTone(score.difficulty_band);
  return (
    <div className="min-w-0 space-y-2">
      {label && <p className="text-xs font-medium text-muted-foreground">{label}</p>}
      <div className={cn("flex flex-wrap items-baseline gap-2", label && "flex-col")}>
        <span className={cn(
          "font-semibold tracking-tight text-foreground tabular-nums",
          label ? "text-2xl sm:text-3xl" : "text-4xl sm:text-5xl",
        )}>
          {percent}%
        </span>
        <span className={cn("rounded-full border px-2.5 py-0.5 text-xs font-medium", tone.badge)}>
          {score.difficulty_band}
        </span>
      </div>
      <div
        role="meter"
        aria-label={label ? `${label} expected completion` : "Expected pass completion probability"}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Number(percent)}
        className="relative h-2 w-full overflow-hidden rounded-full bg-secondary"
      >
        <div className={cn("h-full rounded-full", tone.bar)} style={{ width: `${percent}%` }} />
        {[40, 60, 85].map((threshold) => (
          <span key={threshold} aria-hidden="true" className="absolute inset-y-0 w-px bg-card/80" style={{ left: `${threshold}%` }} />
        ))}
      </div>
      {!label && (
        <div className="relative h-4 text-[10px] text-muted-foreground tabular-nums">
          {[40, 60, 85].map((threshold) => (
            <span key={threshold} className="absolute -translate-x-1/2" style={{ left: `${threshold}%` }}>
              {threshold}%
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function XPassSimulator() {
  const markerId = useId();
  const [params, setParams] = useState<XPassPredictRequest>(PRESETS[0].request);
  const [clickStage, setClickStage] = useState<"start" | "end">("start");
  const [mode, setMode] = useState<ModelMode>("champion");
  const [models, setModels] = useState<XPassModelInfo[]>([]);
  const [result, setResult] = useState<ScoreResult>();
  const hitAreaRef = useRef<SVGRectElement | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    fetchXPassModels(controller.signal)
      .then(({ models }) => {
        if (!controller.signal.aborted) setModels(models);
      })
      .catch(() => {
        // Scoring reports outages directly and supplies provenance on success.
      });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = window.setTimeout(async () => {
      try {
        const aliases = mode === "compare" ? ["champion", "challenger"] : [mode];
        const predictions = await Promise.all(
          aliases.map((model_alias) => predictXPass({ ...params, model_alias }, controller.signal)),
        );
        if (controller.signal.aborted) return;
        setResult({ mode, params, predictions });
      } catch (err) {
        if (controller.signal.aborted) return;
        setResult({
          mode,
          params,
          error: err instanceof Error ? err.message : "Could not score this pass.",
        });
        controller.abort();
      }
    }, 80);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [mode, params]);

  const handlePitchClick = useCallback(
    (event: MouseEvent<SVGRectElement>) => {
      const rect = hitAreaRef.current;
      const svg = rect?.ownerSVGElement;
      if (!rect || !svg) return;
      const matrix = rect.getScreenCTM();
      if (!matrix) return;
      const point = svg.createSVGPoint();
      point.x = event.clientX;
      point.y = event.clientY;
      const transformed = point.matrixTransform(matrix.inverse());
      const x = Math.round(Math.max(0, Math.min(120, transformed.x)) * 2) / 2;
      const y = Math.round(Math.max(0, Math.min(80, transformed.y)) * 2) / 2;

      if (clickStage === "start") {
        setParams((prev) => ({
          ...prev,
          start_x: x,
          start_y: y,
          end_x: prev.end_x === x && prev.end_y === y ? (x >= 110 ? x - 10 : x + 10) : prev.end_x,
        }));
        setClickStage("end");
      } else {
        setParams((prev) =>
          Math.hypot(x - prev.start_x, y - prev.start_y) < 1
            ? prev
            : { ...prev, end_x: x, end_y: y },
        );
        setClickStage("start");
      }
    },
    [clickStage],
  );

  const updateCoord = (key: "start_x" | "start_y" | "end_x" | "end_y", raw: string, max: number) => {
    const parsed = Number(raw);
    if (!Number.isFinite(parsed)) return;
    const clamped = Math.round(Math.max(0, Math.min(max, parsed)) * 2) / 2;
    setParams((prev) => {
      const next = { ...prev, [key]: clamped };
      if (Math.hypot(next.end_x - next.start_x, next.end_y - next.start_y) < 0.5) return prev;
      return next;
    });
  };

  const dx = params.end_x - params.start_x;
  const dy = params.end_y - params.start_y;
  const lengthYards = Math.hypot(dx, dy);
  const arrowTrim = lengthYards > 3 ? 2.2 / lengthYards : 0;
  const lineEndX = params.end_x - dx * arrowTrim;
  const lineEndY = params.end_y - dy * arrowTrim;

  const currentResult = result?.mode === mode && result.params === params ? result : undefined;
  const loading = !currentResult;
  const error = currentResult?.error;
  const [prediction, comparison] = currentResult?.predictions ?? [];
  const delta = prediction && comparison ? (prediction.probability - comparison.probability) * 100 : 0;
  const tone = bandTone(prediction?.difficulty_band);
  const maxAbsDelta = Math.max(
    0.05,
    ...(prediction?.contributions.map((c) => Math.abs(c.delta)) ?? [0.05]),
  );
  const isUnavailable = Boolean(error && /unavailable|503|fetch|network/i.test(error));

  const startLabelY = params.start_y < 10 ? params.start_y + 5.6 : params.start_y - 4.4;
  const endLabelY = params.end_y > 70 ? params.end_y - 4.4 : params.end_y + 5.6;

  return (
    <div className="h-full overflow-y-auto px-4 pt-16 pb-10 sm:px-6 lg:px-8">
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-5">
        <header className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-semibold tracking-tight text-foreground sm:text-2xl">
              Pass completion simulator
            </h1>
            <p className="mt-0.5 text-sm text-muted-foreground">
              Click the pitch to set a start point, then click a target. Scored live by the{" "}
              <span className="font-medium text-foreground">xPass</span> model.
            </p>
          </div>
          <div
            className={cn(
              "inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium tabular-nums",
              prediction
                ? "border-teal-200 bg-teal-50/80 text-teal-900"
                : error
                  ? "border-red-200 bg-red-50 text-red-800"
                  : "border-border bg-card text-muted-foreground",
            )}
          >
            <span
              aria-hidden="true"
              className={cn(
                "size-1.5 rounded-full",
                prediction ? "bg-teal-600" : error ? "bg-red-500" : "bg-muted-foreground",
              )}
            />
            {prediction
              ? `Live — ${prediction.model_version} (${prediction.elapsed_ms.toFixed(1)} ms)`
              : error
                ? "Scorer offline"
                : "Connecting to scorer"}
          </div>
        </header>

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-[minmax(0,1.65fr)_minmax(310px,1fr)]">
          <section className="flex flex-col gap-4 rounded-xl border border-border bg-card p-4 sm:p-5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
              <span>
                Next click sets{" "}
                <strong className="font-semibold text-foreground">
                  {clickStage === "start" ? "start point" : "target point"}
                </strong>
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                {PRESETS.map((preset) => {
                  const active = sameRequest(params, preset.request);
                  return (
                    <button
                      key={preset.label}
                      type="button"
                      aria-pressed={active}
                      onClick={() => {
                        setParams(preset.request);
                        setClickStage("start");
                      }}
                      className={cn(
                        "rounded-full border px-2.5 py-1 text-xs transition-colors",
                        active
                          ? "border-foreground bg-foreground/5 font-medium text-foreground"
                          : "border-border bg-background text-muted-foreground hover:border-foreground/30 hover:text-foreground",
                      )}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="overflow-hidden rounded-lg border border-border/70 bg-[#eef5f2]">
              <SoccerPitch mode="full" className="block w-full select-none">
                <defs>
                  <marker
                    id={markerId}
                    markerWidth="6"
                    markerHeight="6"
                    refX="5"
                    refY="3"
                    orient="auto"
                  >
                    <path d="M0,0 L6,3 L0,6 Z" fill={prediction ? tone.stroke : "#334155"} />
                  </marker>
                </defs>

                <circle
                  cx={params.end_x}
                  cy={params.end_y}
                  r={7}
                  fill="none"
                  stroke={prediction ? tone.stroke : "#334155"}
                  strokeOpacity={0.22}
                  strokeWidth={0.45}
                  strokeDasharray="1.5 1.5"
                />
                <line
                  x1={params.start_x}
                  y1={params.start_y}
                  x2={lineEndX}
                  y2={lineEndY}
                  stroke={prediction ? tone.stroke : "#334155"}
                  strokeWidth={1.15}
                  strokeLinecap="round"
                  markerEnd={`url(#${markerId})`}
                />
                <circle
                  cx={params.start_x}
                  cy={params.start_y}
                  r={1.7}
                  fill={prediction ? tone.stroke : "#0f172a"}
                  stroke="#ffffff"
                  strokeWidth={0.55}
                />
                <circle
                  cx={params.end_x}
                  cy={params.end_y}
                  r={1.7}
                  fill="#ffffff"
                  stroke={prediction ? tone.stroke : "#0f172a"}
                  strokeWidth={0.75}
                />

                <g transform={`translate(${Math.max(12, Math.min(108, params.start_x))}, ${startLabelY})`}>
                  <rect x={-11.5} y={-2.8} width={23} height={4.4} rx={1.1} fill="rgba(255,255,255,0.92)" stroke="rgba(15,23,42,0.16)" strokeWidth={0.25} />
                  <text textAnchor="middle" y={0.3} fontSize={2.35} fill="#0a0a0a" fontWeight={600}>
                    Start ({params.start_x.toFixed(1)}, {params.start_y.toFixed(1)})
                  </text>
                </g>

                <g transform={`translate(${Math.max(12.5, Math.min(107.5, params.end_x))}, ${endLabelY})`}>
                  <rect x={-12} y={-2.8} width={24} height={4.4} rx={1.1} fill="rgba(255,255,255,0.92)" stroke="rgba(15,23,42,0.16)" strokeWidth={0.25} />
                  <text textAnchor="middle" y={0.3} fontSize={2.35} fill="#0a0a0a" fontWeight={600}>
                    Target ({params.end_x.toFixed(1)}, {params.end_y.toFixed(1)})
                  </text>
                </g>

                <rect
                  ref={hitAreaRef}
                  x={0}
                  y={0}
                  width={120}
                  height={80}
                  fill="transparent"
                  className="cursor-crosshair"
                  onClick={handlePitchClick}
                />
              </SoccerPitch>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border/70 pt-3">
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  aria-pressed={params.under_pressure}
                  onClick={() => setParams((prev) => ({ ...prev, under_pressure: !prev.under_pressure }))}
                  className={cn(
                    "rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
                    params.under_pressure
                      ? "border-foreground bg-foreground text-primary-foreground"
                      : "border-border bg-background text-muted-foreground hover:text-foreground",
                  )}
                >
                  Under pressure
                </button>

                <SquashPillToggle<XPassHeight>
                  items={HEIGHT_TOGGLE_ITEMS}
                  value={params.height_name}
                  onChange={(height_name) => setParams((prev) => ({ ...prev, height_name }))}
                  ariaLabel="Pass height"
                  size="sm"
                />

                <button
                  type="button"
                  aria-pressed={params.is_cross}
                  onClick={() => setParams((prev) => ({ ...prev, is_cross: !prev.is_cross }))}
                  className={cn(
                    "rounded-full border px-3 py-1.5 text-xs font-medium transition-colors",
                    params.is_cross
                      ? "border-foreground bg-foreground text-primary-foreground"
                      : "border-border bg-background text-muted-foreground hover:text-foreground",
                  )}
                >
                  Cross
                </button>
              </div>

              <div className="flex items-center gap-3 text-xs text-muted-foreground tabular-nums">
                <span>{lengthYards.toFixed(1)} yd</span>
                <button
                  type="button"
                  onClick={() => {
                    setParams(PRESETS[0].request);
                    setClickStage("start");
                  }}
                  className="inline-flex items-center gap-1 rounded-full border border-border px-2.5 py-1 text-xs text-muted-foreground transition-colors hover:text-foreground"
                >
                  <RotateCcw aria-hidden="true" className="size-3" />
                  Reset
                </button>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              {(
                [
                  { key: "start_x", label: "Start X", max: 120 },
                  { key: "start_y", label: "Start Y", max: 80 },
                  { key: "end_x", label: "Target X", max: 120 },
                  { key: "end_y", label: "Target Y", max: 80 },
                ] as const
              ).map((field) => (
                <label
                  key={field.key}
                  className="flex items-center justify-between gap-2 rounded-lg border border-border bg-background px-2.5 py-1.5 text-muted-foreground"
                >
                  <span>{field.label}</span>
                  <input
                    type="number"
                    min={0}
                    max={field.max}
                    step={0.5}
                    value={params[field.key]}
                    onChange={(e) => updateCoord(field.key, e.target.value, field.max)}
                    className="w-14 bg-transparent text-right font-medium text-foreground tabular-nums focus:outline-none"
                  />
                </label>
              ))}
            </div>
          </section>

          <aside
            aria-busy={loading}
            className="flex flex-col justify-between gap-5 rounded-xl border border-border bg-card p-5"
          >
            <div className="flex flex-col gap-5">
              <div className="self-start">
                <SquashPillToggle
                  items={MODEL_TOGGLE_ITEMS}
                  value={mode}
                  onChange={setMode}
                  ariaLabel="xPass models"
                  size="sm"
                />
              </div>
              <div aria-live="polite">
                <p className="text-xs font-medium text-muted-foreground">
                  Expected completion (average player)
                </p>

                {error ? (
                  <div
                    role="alert"
                    className="mt-3 rounded-lg border border-red-200 bg-red-50/70 p-3 text-xs leading-relaxed text-red-900"
                  >
                    <p className="font-semibold">
                      {isUnavailable ? "Live scorer unavailable" : "Could not score this pass"}
                    </p>
                    <p className="mt-1 text-red-800">
                      {error}
                      {isUnavailable && (
                        <>
                          {" "}
                          Start the BentoML service with{" "}
                          <code className="rounded bg-red-100 px-1 py-0.5 font-mono text-[11px]">
                            docker compose --profile serving up -d xpass-scorer
                          </code>
                          .
                        </>
                      )}
                    </p>
                  </div>
                ) : prediction && comparison ? (
                  <div className="mt-3 space-y-3">
                    <div className="grid grid-cols-2 gap-4">
                      <ProbabilityReadout score={prediction} label="WC 2022" />
                      <ProbabilityReadout score={comparison} label="External" />
                    </div>
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="text-muted-foreground">WC 2022 − External</span>
                      <span className={cn(
                        "rounded-full px-2.5 py-0.5 font-semibold tabular-nums",
                        Math.abs(delta) < 0.05 ? "bg-secondary text-muted-foreground"
                          : delta > 0 ? "bg-teal-50 text-teal-800" : "bg-amber-50 text-amber-800",
                      )}>
                        {SIGNED_POINTS.format(delta).replace("-", "−")} pp
                      </span>
                    </div>
                    <p className="text-[11px] text-muted-foreground">Pitch arrow shows WC 2022 difficulty.</p>
                  </div>
                ) : prediction ? (
                  <div className="mt-2"><ProbabilityReadout score={prediction} /></div>
                ) : (
                  <p className="mt-3 text-sm text-muted-foreground">Scoring pass…</p>
                )}
              </div>

              {prediction && <div className="border-t border-border/70 pt-4">
                <div className="mb-3 flex items-center justify-between">
                  <h2 className="text-xs font-semibold text-foreground">
                    {mode === "compare" ? "Factor contributions (WC 2022 model)" : "Factor contributions"}
                  </h2>
                  <span className="text-[11px] text-muted-foreground">
                    vs. neutral baseline
                  </span>
                </div>

                {prediction.contributions.length > 0 ? (
                  <div className="flex flex-col gap-2.5">
                    {prediction.contributions.slice(0, 6).map((item) => {
                      const pctDelta = item.delta * 100;
                      const widthPct = Math.min(100, (Math.abs(item.delta) / maxAbsDelta) * 100);
                      const positive = item.delta >= 0;
                      return (
                        <div
                          key={item.feature}
                          className="grid grid-cols-[minmax(0,1fr)_72px_48px] items-center gap-2 text-xs sm:grid-cols-[minmax(0,1fr)_88px_52px]"
                        >
                          <span title={item.label} className="truncate text-muted-foreground">
                            {item.label}
                          </span>
                          <div className="relative flex h-3 items-center">
                            <div className="absolute top-0 bottom-0 left-1/2 w-px bg-border" />
                            <div className="flex w-1/2 justify-end pr-0.5">
                              {!positive && (
                                <div
                                  className="h-2.5 rounded-l-sm bg-red-500/80 motion-safe:transition-[width] motion-safe:duration-200"
                                  style={{ width: `${widthPct}%` }}
                                />
                              )}
                            </div>
                            <div className="flex w-1/2 justify-start pl-0.5">
                              {positive && (
                                <div
                                  className="h-2.5 rounded-r-sm bg-teal-600/85 motion-safe:transition-[width] motion-safe:duration-200"
                                  style={{ width: `${widthPct}%` }}
                                />
                              )}
                            </div>
                          </div>
                          <span
                            className={cn(
                              "text-right font-medium tabular-nums",
                              positive ? "text-teal-700" : "text-red-700",
                            )}
                          >
                            {positive ? "+" : ""}
                            {pctDelta.toFixed(1)}%
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ) : (
                  <p className="text-xs text-muted-foreground">
                    No active factor adjustments.
                  </p>
                )}
              </div>}
            </div>

            {currentResult?.predictions && (
              <footer className="space-y-2 border-t border-border/70 pt-3 text-[11px] text-muted-foreground tabular-nums">
                {currentResult.predictions.map((score) => {
                  const model = models.find((item) => item.model_alias === score.model_alias
                    && item.mlflow_run_id === score.mlflow_run_id);
                  const passCount = score.train_pass_count ?? model?.train_pass_count;
                  return (
                    <div key={score.model_alias}>
                      <p className="font-medium text-foreground">
                        {score.display_label ?? model?.display_label ?? score.model_alias}
                        {passCount != null && ` · ${passCount.toLocaleString("en-US")} open-play passes`}
                      </p>
                      <p title={score.mlflow_run_id}>
                        {score.model_version} · Run {score.mlflow_run_id.slice(0, 8)}
                      </p>
                    </div>
                  );
                })}
              </footer>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}
