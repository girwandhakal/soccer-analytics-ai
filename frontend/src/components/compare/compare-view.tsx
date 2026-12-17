"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { ArrowLeftRight, Check, ChevronDown } from "lucide-react";
import { ChartSkeleton } from "@/components/charts/chart-card";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import { SquashPillToggle } from "@/components/site-nav";
import {
  fetchComparisonEntities,
  runComparison,
  type ComparisonEntities,
  type ComparisonEntity,
  type ComparisonMode,
  type ComparisonResponse,
  type StageScope,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { DeltaKpiGrid, DeltaKpiGridSkeleton, DeltaKpiLegend } from "./delta-kpi-grid";

type Option = {
  id: number;
  name: string;
  label: string;
  role: string | null;
};

const normalize = (s: string) =>
  s
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase();

function preset(
  options: Option[],
  names: string[],
): [number | null, number | null] {
  return names.map(
    (name) =>
      options.find((o) => normalize(o.name).includes(normalize(name)))?.id ??
      null,
  ) as [number | null, number | null];
}

function toPlayerOptions(
  players: ComparisonEntities["players"],
  includeTeamInLabel: boolean,
): Option[] {
  return players.map((p) => ({
    id: p.player_id,
    name: p.player_name,
    label: includeTeamInLabel ? `${p.player_name} (${p.team_name})` : p.player_name,
    role: p.role_bucket,
  }));
}

function toTeamOptions(teams: ComparisonEntities["teams"]): Option[] {
  return teams.map((t) => ({
    id: t.team_id,
    name: t.team_name,
    label: t.team_name,
    role: null,
  }));
}

function LabeledSquashToggle<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  return (
    <fieldset className="flex items-center gap-2">
      <legend className="sr-only">{label}</legend>
      <span aria-hidden="true" className="text-xs font-medium text-muted-foreground">
        {label}
      </span>
      <SquashPillToggle
        size="sm"
        ariaLabel={label}
        items={options}
        value={value}
        onChange={onChange}
      />
    </fieldset>
  );
}

function EntityMatchupCard({
  side,
  mode,
  options,
  selectedId,
  otherId,
  entityStats,
  minMinutes,
  onChange,
}: {
  side: "A" | "B";
  mode: ComparisonMode;
  options: Option[];
  selectedId: number | null;
  otherId: number | null;
  entityStats: ComparisonEntity | null;
  minMinutes: number;
  onChange: (id: number | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState<string | null>(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const listboxId = useId();
  const inputId = useId();

  const selected = useMemo(
    () => options.find((o) => o.id === selectedId) ?? null,
    [options, selectedId],
  );

  const filtered = useMemo(() => {
    const q = normalize((query ?? "").trim());
    const matches = q
      ? options.filter((o) => normalize(o.label).includes(q))
      : options;
    return matches.slice(0, 50);
  }, [options, query]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(event.target as Node)
      ) {
        setOpen(false);
        setQuery(null);
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    return () => document.removeEventListener("mousedown", onPointerDown);
  }, [open]);

  const displayValue = query !== null ? query : (selected?.label ?? "");
  const ariaLabel = mode === "player" ? `Player ${side === "A" ? "1" : "2"}` : `Team ${side === "A" ? "1" : "2"}`;

  const selectOption = (option: Option) => {
    onChange(option.id);
    setQuery(null);
    setOpen(false);
  };

  return (
    <div ref={containerRef} className="relative">
      <div className="relative flex items-center">
        <span
          aria-hidden="true"
          className={cn(
            "pointer-events-none absolute top-1/2 left-3.5 size-2.5 -translate-y-1/2 rounded-full",
            side === "A"
              ? "bg-foreground"
              : "border-2 border-foreground bg-card",
          )}
        />
        <input
          id={inputId}
          aria-label={ariaLabel}
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          autoComplete="off"
          value={displayValue}
          placeholder={mode === "player" ? "Search player..." : "Search team..."}
          onFocus={() => {
            setOpen(true);
            setActiveIndex(0);
          }}
          onChange={(event) => {
            setQuery(event.target.value);
            setOpen(true);
            setActiveIndex(0);
          }}
          onKeyDown={(event) => {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setOpen(true);
              setActiveIndex((idx) =>
                Math.min(idx + 1, Math.max(0, filtered.length - 1)),
              );
            } else if (event.key === "ArrowUp") {
              event.preventDefault();
              setActiveIndex((idx) => Math.max(idx - 1, 0));
            } else if (event.key === "Enter" && open && filtered[activeIndex]) {
              event.preventDefault();
              selectOption(filtered[activeIndex]);
            } else if (event.key === "Escape") {
              setOpen(false);
              setQuery(null);
            }
          }}
          className="w-full rounded-xl border border-input bg-card py-2.5 pr-10 pl-9 text-sm font-semibold text-foreground outline-none transition-colors placeholder:font-normal placeholder:text-muted-foreground focus:border-foreground focus:ring-1 focus:ring-foreground"
        />
        <div className="absolute top-1/2 right-2.5 flex -translate-y-1/2 items-center gap-1.5">
          {entityStats && !entityStats.eligible && mode === "player" && (
            <span className="rounded border border-foreground/30 bg-secondary px-1.5 py-0.5 text-[11px] font-semibold text-foreground">
              &lt;{minMinutes}&apos;
            </span>
          )}
          <button
            type="button"
            tabIndex={-1}
            aria-label={`Toggle ${ariaLabel} list`}
            onClick={() => {
              setOpen((prev) => !prev);
              setActiveIndex(0);
            }}
            className="rounded p-1 text-muted-foreground hover:text-foreground"
          >
            <ChevronDown
              className={cn(
                "size-4 transition-transform duration-150",
                open && "rotate-180",
              )}
            />
          </button>
        </div>

        {open && (
          <ul
            id={listboxId}
            role="listbox"
            className="chart-modal-in absolute top-full right-0 left-0 z-30 mt-1.5 max-h-64 overflow-y-auto rounded-xl border-2 border-foreground bg-card p-1 shadow-lg"
          >
            {filtered.length === 0 ? (
              <li className="px-3 py-2 text-xs text-muted-foreground">
                No matches
              </li>
            ) : (
              filtered.map((option, idx) => {
                const isSelected = option.id === selectedId;
                const isOther = option.id === otherId;
                const isHighlighted = idx === activeIndex;
                return (
                  <li
                    key={option.id}
                    role="option"
                    aria-selected={isSelected}
                    onMouseDown={(event) => {
                      event.preventDefault();
                      selectOption(option);
                    }}
                    onMouseEnter={() => setActiveIndex(idx)}
                    className={cn(
                      "flex cursor-pointer items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm transition-colors",
                      isHighlighted && !isSelected && "bg-secondary",
                      isSelected && "bg-secondary font-bold text-foreground",
                      isOther && "opacity-50",
                    )}
                  >
                    <span className="truncate">{option.label}</span>
                    {isSelected && (
                      <Check className="size-4 shrink-0 text-foreground" />
                    )}
                  </li>
                );
              })
            )}
          </ul>
        )}
      </div>
    </div>
  );
}

export function CompareView() {
  const [entities, setEntities] = useState<ComparisonEntities | null>(null);
  const [entitiesError, setEntitiesError] = useState<string | null>(null);
  const [mode, setMode] = useState<ComparisonMode>("player");
  const [a, setA] = useState<number | null>(null);
  const [b, setB] = useState<number | null>(null);
  const [stage, setStage] = useState<StageScope>("all");
  const [minutes, setMinutes] = useState("180");
  const [profile, setProfile] = useState<"radar" | "pizza">("radar");
  const [loadedState, setLoadedState] = useState<{
    key: string;
    result: ComparisonResponse | null;
    error: string | null;
  } | null>(null);
  const [handoffState, setHandoffState] = useState<{
    key: string;
    phase: "fading" | "done";
  } | null>(null);

  const options = useMemo<Option[]>(
    () =>
      mode === "player"
        ? toPlayerOptions(entities?.players ?? [], true)
        : toTeamOptions(entities?.teams ?? []),
    [entities, mode],
  );

  useEffect(() => {
    const controller = new AbortController();
    fetchComparisonEntities("", controller.signal)
      .then((data) => {
        setEntities(data);
        const [first, second] = preset(
          toPlayerOptions(data.players, false),
          ["Messi", "Mbappé"],
        );
        setA(first);
        setB(second);
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") setEntitiesError(err.message);
      });
    return () => controller.abort();
  }, []);

  const roleBucket =
    mode === "player" ? (options.find((o) => o.id === a)?.role ?? null) : null;

  const minMinutes = mode === "player" ? Number(minutes) : 0;

  const requestKey = useMemo(() => {
    if (!a || !b || a === b) return null;
    return JSON.stringify({
      mode,
      a,
      b,
      stage,
      roleBucket,
      minMinutes,
    });
  }, [a, b, mode, stage, roleBucket, minMinutes]);

  useEffect(() => {
    if (!requestKey || !a || !b || a === b) return;
    const controller = new AbortController();
    let raf1 = 0;
    let raf2 = 0;
    let doneTimer = 0;

    runComparison(
      {
        mode,
        entity_a_id: a,
        entity_b_id: b,
        stage_scope: stage,
        role_bucket: roleBucket,
        min_minutes: minMinutes,
      },
      controller.signal,
    )
      .then((res) => {
        setLoadedState({ key: requestKey, result: res, error: null });
        // Let ECharts and SVG pitches complete their first paint underneath before crossfading.
        raf1 = window.requestAnimationFrame(() => {
          raf2 = window.requestAnimationFrame(() => {
            setHandoffState({ key: requestKey, phase: "fading" });
            doneTimer = window.setTimeout(() => {
              setHandoffState({ key: requestKey, phase: "done" });
            }, 240);
          });
        });
      })
      .catch((err: Error) => {
        if (err.name !== "AbortError") {
          setLoadedState({ key: requestKey, result: null, error: err.message });
        }
      });

    return () => {
      controller.abort();
      window.cancelAnimationFrame(raf1);
      window.cancelAnimationFrame(raf2);
      window.clearTimeout(doneTimer);
    };
  }, [requestKey, mode, a, b, stage, roleBucket, minMinutes]);

  const loading = Boolean(requestKey && loadedState?.key !== requestKey);
  const result =
    requestKey && loadedState?.key === requestKey ? loadedState.result : null;
  const error =
    entitiesError ??
    (requestKey && loadedState?.key === requestKey ? loadedState.error : null);
  const isFading =
    !loading &&
    handoffState?.key === requestKey &&
    handoffState.phase === "fading";
  const isDone =
    !loading &&
    handoffState?.key === requestKey &&
    handoffState.phase === "done";
  const skeletonVisible = Boolean(requestKey && !error && !isDone);
  const contentReady = Boolean(!loading && result && (isFading || isDone));

  const chooseMode = (next: ComparisonMode) => {
    if (next === mode) return;
    setMode(next);
    const choices =
      next === "player"
        ? toPlayerOptions(entities?.players ?? [], false)
        : toTeamOptions(entities?.teams ?? []);
    const [first, second] = preset(
      choices,
      next === "player" ? ["Messi", "Mbappé"] : ["France", "Argentina"],
    );
    setA(first);
    setB(second);
  };

  const choosePreset = () => {
    const [first, second] = preset(
      options,
      mode === "player" ? ["Messi", "Mbappé"] : ["France", "Argentina"],
    );
    setA(first);
    setB(second);
  };

  const swapEntities = () => {
    setA(b);
    setB(a);
  };

  return (
    <div className="h-full overflow-y-auto bg-background">
      <header className="sticky top-0 z-20 border-b border-border bg-background/90 px-4 backdrop-blur-md sm:px-8">
        <div className="mx-auto flex min-h-14 max-w-6xl items-center pr-44 sm:pr-64">
          <h1 className="truncate text-base font-bold tracking-tight text-foreground sm:text-lg">
            Comparison
          </h1>
        </div>
      </header>

      <div className="mx-auto max-w-6xl space-y-6 px-4 py-6 sm:px-8">
        <section aria-label="Comparison controls" className="space-y-4">
          <div className="grid items-center gap-2.5 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
            <EntityMatchupCard
              side="A"
              mode={mode}
              options={options}
              selectedId={a}
              otherId={b}
              entityStats={result?.entity_a ?? null}
              minMinutes={minMinutes}
              onChange={setA}
            />

            <div className="flex items-center justify-center">
              <button
                type="button"
                onClick={swapEntities}
                disabled={!a && !b}
                aria-label="Swap Entity A and Entity B"
                className="flex size-9 items-center justify-center rounded-full border border-input bg-card text-foreground transition-colors hover:border-foreground hover:ring-1 hover:ring-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring disabled:opacity-40"
              >
                <ArrowLeftRight className="size-3.5" aria-hidden="true" />
              </button>
            </div>

            <EntityMatchupCard
              side="B"
              mode={mode}
              options={options}
              selectedId={b}
              otherId={a}
              entityStats={result?.entity_b ?? null}
              minMinutes={minMinutes}
              onChange={setB}
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border pb-4">
            <div className="flex flex-wrap items-center gap-x-5 gap-y-2.5">
              <LabeledSquashToggle
                label="Compare"
                value={mode}
                onChange={chooseMode}
                options={[
                  { value: "player", label: "Players" },
                  { value: "team", label: "Teams" },
                ]}
              />
              <LabeledSquashToggle
                label="Stage"
                value={stage}
                onChange={setStage}
                options={[
                  { value: "all", label: "All" },
                  { value: "group", label: "Group" },
                  { value: "knockout", label: "Knockout" },
                ]}
              />
              {mode === "player" && (
                <LabeledSquashToggle
                  label="Min"
                  value={minutes}
                  onChange={setMinutes}
                  options={["90", "180", "270"].map((v) => ({
                    value: v,
                    label: `${v}'`,
                  }))}
                />
              )}
            </div>

            <button
              type="button"
              onClick={choosePreset}
              className="rounded-lg border border-input bg-card px-3 py-1.5 text-xs font-medium text-foreground transition-colors hover:border-foreground hover:ring-1 hover:ring-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring"
            >
              {mode === "player" ? "Messi vs Mbappé" : "France vs Argentina"}
            </button>
          </div>
        </section>

        {error && (
          <p
            role="alert"
            className="rounded-xl border border-destructive/40 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            {error}
          </p>
        )}

        <div aria-live="polite" className="space-y-6">
          {!requestKey && !error && (
            <div className="rounded-xl border border-dashed border-foreground/25 bg-card/60 px-6 py-10 text-center">
              <p className="text-sm font-medium text-foreground">
                {a && b && a === b
                  ? "Select two different entities to compare."
                  : "Select two entities to compare."}
              </p>
            </div>
          )}

          {requestKey && !error && (
            <div className="relative min-h-[760px]">
              <div
                className={cn(
                  "space-y-6 motion-safe:transition-opacity motion-safe:duration-220 motion-safe:ease-out",
                  contentReady ? "opacity-100" : "pointer-events-none opacity-0",
                )}
              >
                {result && (
                  <>
                    <section aria-label="Metric differences" className="space-y-3">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <h2 className="text-base font-semibold tracking-tight text-foreground">
                          Per-90 metrics
                        </h2>
                        <DeltaKpiLegend
                          nameA={result.entity_a.entity_name}
                          nameB={result.entity_b.entity_name}
                        />
                      </div>

                      <DeltaKpiGrid
                        metrics={result.deltas}
                        entityA={result.entity_a}
                        entityB={result.entity_b}
                      />
                    </section>

                    <section aria-label="Charts" className="space-y-3">
                      <h2 className="text-base font-semibold tracking-tight text-foreground">
                        Profile &amp; spatial comparison
                      </h2>

                      <div className="grid gap-4 md:grid-cols-2">
                        {result.charts.map((chart) => {
                          const dataset = result.datasets.find(
                            (ds) => ds.id === chart.data_source,
                          );
                          const secondary = result.datasets.find(
                            (ds) => ds.id === chart.secondary_data_source,
                          );
                          const isProfileChart = chart.type === "radar_chart";
                          const displayChart =
                            isProfileChart && profile === "pizza"
                              ? {
                                  ...chart,
                                  type: "pizza_chart" as const,
                                  title: "Percentile pizza",
                                }
                              : chart;
                          return (
                            dataset && (
                              <div
                                key={chart.id}
                                className={
                                  chart.type === "dual_shot_map"
                                    ? "md:col-span-2 mx-auto w-full max-w-3xl"
                                    : undefined
                                }
                              >
                                <ChartRenderer
                                  chart={displayChart}
                                  dataset={dataset}
                                  secondaryDataset={secondary}
                                  headerAction={
                                    isProfileChart ? (
                                      <SquashPillToggle
                                        size="sm"
                                        ariaLabel="Profile chart"
                                        value={profile}
                                        onChange={setProfile}
                                        items={[
                                          { value: "radar", label: "Radar" },
                                          { value: "pizza", label: "Pizza" },
                                        ]}
                                      />
                                    ) : undefined
                                  }
                                />
                              </div>
                            )
                          );
                        })}
                      </div>
                    </section>
                  </>
                )}
              </div>

              {skeletonVisible && (
                <div
                  aria-hidden={!loading}
                  className={cn(
                    "pointer-events-none absolute inset-0 z-10 space-y-6 bg-background motion-safe:transition-opacity motion-safe:duration-220 motion-safe:ease-out",
                    isFading ? "opacity-0" : "opacity-100",
                  )}
                >
                  <section aria-label="Loading metric differences" className="space-y-3">
                    <h2 className="text-base font-semibold tracking-tight text-foreground">
                      Per-90 metrics
                    </h2>
                    <DeltaKpiGridSkeleton />
                  </section>

                  <section aria-label="Loading charts" className="space-y-3">
                    <h2 className="text-base font-semibold tracking-tight text-foreground">
                      Profile &amp; spatial comparison
                    </h2>
                    <div className="grid gap-4 md:grid-cols-2">
                      <ChartSkeleton
                        animate={false}
                        label="Loading profile chart"
                        className="my-0"
                        plotClassName="h-72"
                      />
                      <ChartSkeleton
                        animate={false}
                        label="Loading cohort scatter"
                        className="my-0"
                        plotClassName="h-72"
                      />
                    </div>
                  </section>
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
