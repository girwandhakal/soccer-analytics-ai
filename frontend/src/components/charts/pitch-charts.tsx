"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import * as d3 from "d3";
import { findSimilarSequences, type ChartSpec, type DatasetSpec, type JsonScalar, type SequenceSearchResponse } from "@/lib/api";
import { SoccerPitch } from "./soccer-pitch";

type TooltipState = {
  title: string;
  lines: string[];
  clientX?: number;
  clientY?: number;
} | null;

function num(val: JsonScalar | undefined, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function firstInitialLast(fullName: string): string {
  const parts = fullName.trim().split(/\s+/);
  if (parts.length <= 1) return fullName.trim();
  return `${parts[0][0]}. ${parts[parts.length - 1]}`;
}

function ShotMapLayer({
  chart,
  dataset,
  onHover,
  radiusScale,
  color,
  onSelect,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  onHover: (tip: TooltipState) => void;
  radiusScale?: (x: number) => number;
  color?: string;
  onSelect?: (id: string, label: string) => void;
}) {
  const xKey = chart.x_key ?? "location_x";
  const yKey = chart.y_key ?? "location_y";
  const x2Key = chart.x2_key ?? "end_location_x";
  const y2Key = chart.y2_key ?? "end_location_y";
  const sizeKey = chart.size_key ?? "statsbomb_xg";
  const colorKey = chart.color_key ?? "outcome_name";
  const labelKey = chart.label_key ?? "player_name";

  const [hoveredIdx, setHoveredIdx] = useState<number | null>(null);

  const rScale = useMemo(
    () => d3.scaleSqrt().domain([0, 0.85]).range([1.1, 4.2]).clamp(true),
    [],
  );

  return (
    <g>
      {dataset.rows.map((row, idx) => {
        const x = num(row[xKey]);
        const y = num(row[yKey]);
        const x2 = row[x2Key] != null ? num(row[x2Key]) : null;
        const y2 = row[y2Key] != null ? num(row[y2Key]) : null;
        const xg = num(row[sizeKey], 0.05);
        const outcome = String(row[colorKey] ?? "Shot");
        const isGoal = outcome === "Goal" || row.is_goal === true;
        const player = firstInitialLast(String(row[labelKey] ?? ""));
        const minute = row.minute != null ? `${row.minute}'` : "";
        const label = [minute, player].filter(Boolean).join(" ");
        const radius = (radiusScale ?? rScale)(xg);
        const isHovered = hoveredIdx === idx;
        const shotId = typeof row.event_id === "string" ? row.event_id : null;
        const select = shotId && onSelect ? () => onSelect(shotId, label || "Shot") : undefined;

        return (
          <g
            key={shotId ?? idx}
            role={select ? "button" : undefined}
            tabIndex={select ? 0 : undefined}
            aria-label={select ? "Select shot by " + label : undefined}
            onClick={select}
            onKeyDown={select ? (event) => {
              if (event.key === "Enter" || event.key === " ") {
                event.preventDefault();
                select();
              }
            } : undefined}
            className="pitch-draw-in cursor-pointer focus-visible:outline-2 focus-visible:outline-teal-700"
            style={{ animationDelay: `${Math.min(idx * 12, 260)}ms` }}
            onMouseEnter={(e) => {
              setHoveredIdx(idx);
              onHover({
                title: label,
                lines: [],
                clientX: e.clientX,
                clientY: e.clientY,
              });
            }}
            onMouseMove={(e) => {
              if (!isHovered) return;
              onHover({
                title: label,
                lines: [],
                clientX: e.clientX,
                clientY: e.clientY,
              });
            }}
            onMouseLeave={() => {
              setHoveredIdx(null);
              onHover(null);
            }}
          >
            {(isGoal || isHovered) && x2 !== null && y2 !== null && (
              <line
                x1={x}
                y1={y}
                x2={x2}
                y2={y2}
                stroke={isGoal ? "#e11d48" : "#0f766e"}
                strokeWidth={isHovered ? 0.55 : 0.35}
                strokeDasharray={isGoal ? undefined : "1 0.8"}
                opacity={isHovered ? 0.85 : 0.45}
              />
            )}
            <circle
              cx={x}
              cy={y}
              r={isHovered ? radius * 1.25 : radius}
              fill={color ?? (isGoal ? "#e11d48" : "#0f766e")}
              fillOpacity={isGoal ? 0.88 : 0.42}
              stroke={isHovered ? "#0f172a" : "#ffffff"}
              strokeWidth={isHovered ? 0.55 : 0.35}
            />
          </g>
        );
      })}
    </g>
  );
}

function DualShotMap({ chart, dataset, secondaryDataset, onHover, expanded }: {
  chart: ChartSpec; dataset: DatasetSpec; secondaryDataset?: DatasetSpec;
  onHover: (tip: TooltipState) => void; expanded: boolean;
}) {
  const datasets = [dataset, secondaryDataset].filter((ds): ds is DatasetSpec => !!ds);
  const maxXg = Math.max(0.01, ...datasets.flatMap((ds) =>
    ds.rows.map((row) => num(row[chart.size_key ?? "statsbomb_xg"]))));
  const scale = d3.scaleSqrt().domain([0, maxXg]).range([1.1, 4.2]).clamp(true);
  return (
    <svg viewBox="0 0 176 76" className="h-auto w-full"
      style={expanded ? { maxWidth: "calc((90vh - 11rem) * 2.315)" } : undefined}
      role="img" aria-label="Two shot maps with shared xG scale">
      {datasets.map((ds, idx) => {
        const x = idx * 90;
        return (
          <g key={ds.id}>
            <text
              x={x + 43}
              y={5.5}
              textAnchor="middle"
              fontSize="3.3"
              fontWeight="700"
              fill={idx === 0 ? "#0f766e" : "#e11d48"}
            >
              {chart.comparison_labels?.[idx] ?? ds.title}
            </text>
            <SoccerPitch mode="attacking_half" x={x} y={9} width={86} height={65} className="overflow-visible">
              <ShotMapLayer chart={chart} dataset={ds} onHover={onHover} radiusScale={scale}
                color={idx === 0 ? "#0f766e" : "#e11d48"} />
            </SoccerPitch>
          </g>
        );
      })}
    </svg>
  );
}

function PassNetworkLayer({
  chart,
  dataset,
  secondaryDataset,
  onHover,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  onHover: (tip: TooltipState) => void;
}) {
  const xKey = chart.x_key ?? "avg_x";
  const yKey = chart.y_key ?? "avg_y";
  const nodeIdKey = chart.node_id_key ?? "player_id";
  const sizeKey = chart.size_key ?? "passes_count";
  const labelKey = chart.label_key ?? "player_name";
  const sourceKey = chart.source_key ?? "player_id";
  const targetKey = chart.target_key ?? "recipient_id";
  const weightKey = chart.weight_key ?? "pass_count";

  const nodeMap = useMemo(() => {
    const map = new Map<string, Record<string, JsonScalar>>();
    for (const r of dataset.rows) {
      map.set(String(r[nodeIdKey]), r);
    }
    return map;
  }, [dataset.rows, nodeIdKey]);

  const edges = secondaryDataset?.rows ?? [];
  const maxWeight = Math.max(1, ...edges.map((e) => num(e[weightKey], 1)));
  const maxPasses = Math.max(1, ...dataset.rows.map((n) => num(n[sizeKey], 1)));

  const edgeWidth = useMemo(
    () => d3.scaleLinear().domain([1, maxWeight]).range([0.35, 2.2]).clamp(true),
    [maxWeight],
  );
  const nodeRadius = useMemo(
    () => d3.scaleSqrt().domain([1, maxPasses]).range([1.6, 4.0]).clamp(true),
    [maxPasses],
  );

  return (
    <g>
      {edges.map((edge, idx) => {
        const src = nodeMap.get(String(edge[sourceKey]));
        const dst = nodeMap.get(String(edge[targetKey]));
        if (!src || !dst) return null;
        const x1 = num(src[xKey]);
        const y1 = num(src[yKey]);
        const x2 = num(dst[xKey]);
        const y2 = num(dst[yKey]);
        const weight = num(edge[weightKey], 1);
        const mx = (x1 + x2) / 2;
        const my = (y1 + y2) / 2;
        const dx = x2 - x1;
        const dy = y2 - y1;
        // Slight perpendicular offset separates reciprocal A->B and B->A pass links.
        const cx = mx - dy * 0.08;
        const cy = my + dx * 0.08;

        return (
          <path
            key={idx}
            d={`M ${x1} ${y1} Q ${cx} ${cy} ${x2} ${y2}`}
            fill="none"
            stroke="#0f766e"
            strokeWidth={edgeWidth(weight)}
            strokeOpacity={0.22 + (weight / maxWeight) * 0.55}
            className="pitch-draw-in cursor-pointer hover:stroke-opacity-100"
            style={{ animationDelay: `${Math.min(idx * 8, 220)}ms` }}
            onMouseEnter={() =>
              onHover({
                title: `${String(src[labelKey] ?? "")} → ${String(dst[labelKey] ?? "")}`,
                lines: [`${weight} completed passes`],
              })
            }
            onMouseLeave={() => onHover(null)}
          />
        );
      })}

      {dataset.rows.map((node, idx) => {
        const x = num(node[xKey]);
        const y = num(node[yKey]);
        const passes = num(node[sizeKey], 1);
        const name = String(node[labelKey] ?? "");
        const r = nodeRadius(passes);

        return (
          <g
            key={idx}
            className="pitch-draw-in cursor-pointer"
            style={{ animationDelay: `${120 + Math.min(idx * 18, 220)}ms` }}
            onMouseEnter={() =>
              onHover({
                title: name,
                lines: [
                  `Completed passes: ${passes}`,
                  node.progressive_passes != null
                    ? `Progressive passes: ${node.progressive_passes}`
                    : "",
                ].filter(Boolean),
              })
            }
            onMouseLeave={() => onHover(null)}
          >
            <circle
              cx={x}
              cy={y}
              r={r}
              fill="#ffffff"
              stroke="#0f766e"
              strokeWidth={0.7}
            />
            <text
              x={x}
              y={y - r - 1.1}
              textAnchor="middle"
              fill="#0f172a"
              fontSize="2.55"
              fontWeight="600"
              style={{ paintOrder: "stroke", stroke: "#eef5f2", strokeWidth: 0.7 }}
            >
              {firstInitialLast(name)}
            </text>
          </g>
        );
      })}
    </g>
  );
}

function PitchHeatmapLayer({
  chart,
  dataset,
  onHover,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  onHover: (tip: TooltipState) => void;
}) {
  const xKey = chart.x_key ?? "bin_x";
  const yKey = chart.y_key ?? "bin_y";
  const weightKey = chart.weight_key ?? "event_count";

  const maxWeight = Math.max(1, ...dataset.rows.map((r) => num(r[weightKey], 0)));
  const colorScale = useMemo(
    () => d3.scaleLinear<string>().domain([0, maxWeight]).range(["#eef5f2", "#0f766e"]),
    [maxWeight],
  );
  const cellW = 10;
  const cellH = 10;

  return (
    <g>
      {dataset.rows.map((row, idx) => {
        const cx = num(row[xKey]);
        const cy = num(row[yKey]);
        const count = num(row[weightKey], 0);
        return (
          <rect
            key={idx}
            x={cx - cellW / 2}
            y={cy - cellH / 2}
            width={cellW}
            height={cellH}
            fill={colorScale(count)}
            fillOpacity={Math.min(0.85, 0.15 + (count / maxWeight) * 0.7)}
            stroke="rgba(15,23,42,0.08)"
            strokeWidth={0.2}
            className="cursor-pointer"
            onMouseEnter={() =>
              onHover({
                title: `Zone (${cx.toFixed(0)}, ${cy.toFixed(0)})`,
                lines: [`${count} events`],
              })
            }
            onMouseLeave={() => onHover(null)}
          />
        );
      })}
    </g>
  );
}

function PassSonarLayer({
  chart,
  dataset,
  onHover,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  onHover: (tip: TooltipState) => void;
}) {
  const angleKey = chart.x_key ?? "angle";
  const lenKey = chart.y_key ?? "length";
  const weightKey = chart.weight_key ?? "count";

  const maxWeight = Math.max(1, ...dataset.rows.map((r) => num(r[weightKey], 1)));
  const rScale = useMemo(
    () => d3.scaleLinear().domain([0, maxWeight]).range([4, 24]).clamp(true),
    [maxWeight],
  );
  const arcGen = d3.arc<d3.DefaultArcObject>();

  return (
    <g transform="translate(60, 40)">
      {dataset.rows.map((row, idx) => {
        const angle = num(row[angleKey]);
        const weight = num(row[weightKey], num(row[lenKey], 1));
        const outerRadius = rScale(weight);
        const pathData =
          arcGen({
            startAngle: angle - Math.PI / 12,
            endAngle: angle + Math.PI / 12,
            outerRadius,
            innerRadius: 2,
          }) ?? "";

        return (
          <path
            key={idx}
            d={pathData}
            fill="#0f766e"
            fillOpacity={0.65}
            stroke="#ffffff"
            strokeWidth={0.35}
            className="pitch-draw-in cursor-pointer"
            style={{ animationDelay: `${Math.min(idx * 16, 240)}ms` }}
            onMouseEnter={() =>
              onHover({
                title: String(row[chart.label_key ?? ""] ?? "Pass direction"),
                lines: [`Count / Weight: ${weight}`],
              })
            }
            onMouseLeave={() => onHover(null)}
          />
        );
      })}
    </g>
  );
}

type SequenceRow = DatasetSpec["rows"][number];
type FramePlayer = { location: [number, number]; teammate?: boolean; keeper?: boolean };

const PASS_COLOR = "#0f766e";
const CARRY_COLOR = "#a6530a";
const SHOT_COLOR = "#be123c";
const OPPONENT_COLOR = "#334155";
const KEEPER_COLOR = "#6d28d9";
const REPLAY_CONTROL = "rounded-md border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 disabled:opacity-45";

function clock(row: SequenceRow) {
  return row.minute == null ? "—" : String(row.minute) + ":" + String(row.second ?? 0).padStart(2, "0");
}

function readFrame(value: JsonScalar | undefined): FramePlayer[] {
  if (typeof value !== "string") return [];
  try {
    const players: FramePlayer[] | null = JSON.parse(value);
    return Array.isArray(players) ? players : [];
  } catch {
    return [];
  }
}

function SimilarPlays({ referenceId, dataset }: { referenceId: string; dataset: DatasetSpec }) {
  const [result, setResult] = useState<SequenceSearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const pending = useRef<AbortController | null>(null);

  useEffect(() => () => pending.current?.abort(), []);

  async function loadSimilar() {
    const request = new AbortController();
    pending.current = request;
    setLoading(true);
    setError(null);
    try {
      setResult(await findSimilarSequences(referenceId, {
        signal: request.signal,
        filters: {
          season_id: dataset.provenance.season_id,
          competition_id: dataset.provenance.competition_id,
        },
      }));
    } catch (err) {
      if (!request.signal.aborted) setError(err instanceof Error ? err.message : "Similar plays are unavailable.");
    } finally {
      if (!request.signal.aborted) setLoading(false);
    }
  }

  return (
    <div className="mt-2">
      {result ? (
        <section aria-label="Similar plays" className="mt-3 border-t border-border pt-3">
          <div className="mb-2 flex items-center justify-between gap-2">
            <h4 className="text-sm font-semibold text-foreground">Similar plays</h4>
            <button type="button" className={REPLAY_CONTROL} onClick={() => setResult(null)}>Close</button>
          </div>
          <SequenceMapLayer dataset={result.datasets[0]} events={result.datasets[1]} allowSimilar={false} />
        </section>
      ) : (
        <button type="button" className={REPLAY_CONTROL} onClick={loadSimilar} disabled={loading}>
          {loading ? "Finding similar plays…" : "Find Similar Plays"}
        </button>
      )}
      {error && <p role="alert" className="mt-2 text-xs text-destructive">{error}</p>}
    </div>
  );
}

function SequencePitch({ steps, activeIndex, frame }: {
  steps: SequenceRow[]; activeIndex: number; frame: FramePlayer[];
}) {
  const markerId = useId();
  return (
    <SoccerPitch mode="full" className="mx-auto h-auto max-h-[min(52vh,25rem)] w-full">
      <defs>
        <marker id={markerId} viewBox="0 0 6 6" refX={5.5} refY={3} markerWidth={4} markerHeight={4} orient="auto">
          <path d="M0 0L6 3L0 6Z" fill={PASS_COLOR} />
        </marker>
      </defs>
      {steps.map((event, index) => {
        if (event.x == null || event.y == null) return null;
        const x = num(event.x);
        const y = num(event.y);
        const isPass = event.type_name === "Pass";
        const isCarry = event.type_name === "Carry";
        const isShot = event.type_name === "Shot";
        const active = index === activeIndex;
        const color = isShot ? SHOT_COLOR : isCarry || event.type_name === "Dribble" ? CARRY_COLOR : PASS_COLOR;
        const radius = isShot ? 1.5 + 2.5 * Math.sqrt(Math.max(0, num(event.xg))) : 0.9;

        return (
          <g key={String(event.event_id ?? event.step_index)} opacity={index > activeIndex ? 0.24 : 1}>
            {(isPass || isCarry || isShot) && event.end_x != null && event.end_y != null && (
              <line x1={x} y1={y} x2={num(event.end_x)} y2={num(event.end_y)}
                stroke={color} strokeWidth={active ? 1.05 : 0.7}
                strokeDasharray={isCarry ? "2.5 1.6" : undefined}
                markerEnd={isPass ? "url(#" + markerId + ")" : undefined} />
            )}
            <circle cx={x} cy={y} r={radius} fill={color} stroke="white" strokeWidth={0.35} />
            {active && <circle cx={x} cy={y} r={radius + 1.2} fill="none" stroke={color} strokeWidth={0.4} />}
          </g>
        );
      })}
      {frame.map(({ location: [x, y], teammate, keeper }, index) => (
        <circle key={index} cx={x} cy={y} r={1.55}
          fill={keeper ? KEEPER_COLOR : teammate ? PASS_COLOR : OPPONENT_COLOR}
          stroke="white" strokeWidth={0.48} />
      ))}
    </SoccerPitch>
  );
}

function SequenceReplay({ row, dataset, steps, staticFrame, allowSimilar }: {
  row: SequenceRow; dataset: DatasetSpec; steps: SequenceRow[]; staticFrame: boolean; allowSimilar: boolean;
}) {
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [freeze, setFreeze] = useState(false);
  const last = steps.length - 1;
  const activeIndex = staticFrame ? last : Math.min(step, last);
  const active = steps[activeIndex];
  const availableFrame = readFrame(active?.freeze_frame_json);

  useEffect(() => {
    if (!playing || step >= last) return;
    const timer = window.setTimeout(() => {
      const next = step + 1;
      setStep(next);
      if (next === last) setPlaying(false);
    }, 700);
    return () => window.clearTimeout(timer);
  }, [last, playing, step]);

  function goTo(next: number) {
    setPlaying(false);
    setStep(next);
  }

  const pitch = <SequencePitch steps={steps} activeIndex={activeIndex} frame={freeze ? availableFrame : []} />;
  if (staticFrame) return pitch;

  return (
    <>
      <div className="mb-2 text-xs text-muted-foreground">
        <span className="font-semibold text-foreground">{row.team_name} in {row.match_label}</span>
        <span className="ml-2 tabular-nums">{clock(row)}{row.max_xg != null && row.shot_outcome ? " / " + num(row.max_xg).toFixed(2) + " xG" : ""}</span>
        <p className="mt-0.5">{[row.stage_name, row.play_pattern, row.shot_outcome, row.match_reasons].filter(Boolean).join(" / ")}</p>
      </div>
      {pitch}
      {active && (
        <div className="mt-2 space-y-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className={REPLAY_CONTROL} onClick={() => goTo(step - 1)} disabled={step === 0}>Prev</button>
            <button type="button" className={REPLAY_CONTROL} disabled={last <= 0} onClick={() => {
              if (!playing && step === last) setStep(0);
              setPlaying(!playing);
            }}>{playing ? "Pause" : "Play"}</button>
            <button type="button" className={REPLAY_CONTROL} onClick={() => goTo(step + 1)} disabled={step >= last}>Next</button>
            <input aria-label="Replay step" type="range" min={0} max={Math.max(0, last)} value={activeIndex}
              onChange={(event) => goTo(Number(event.target.value))} className="min-w-16 flex-1 accent-teal-700" />
          </div>
          <p className="tabular-nums text-muted-foreground">
            {activeIndex + 1}/{steps.length} · {clock(active)} · {active.type_name}{active.player_name ? " / " + active.player_name : ""}
          </p>
          {row.has_360 === true && (
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <button type="button" className={REPLAY_CONTROL} aria-pressed={freeze} onClick={() => setFreeze(!freeze)}>
                360° Freeze Frame
              </button>
              {freeze && <span className="text-muted-foreground">
                {availableFrame.length ? "Teal teammates / slate opponents / purple keepers" : "No 360° frame at this step"}
              </span>}
            </div>
          )}
        </div>
      )}
      {allowSimilar && typeof row.possession_uid === "string" && (
        <SimilarPlays referenceId={row.possession_uid} dataset={dataset} />
      )}
    </>
  );
}

function SequenceMapLayer({ dataset, events, staticFrame = false, allowSimilar = true }: {
  dataset: DatasetSpec; events?: DatasetSpec; staticFrame?: boolean; allowSimilar?: boolean;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const ranked = [...dataset.rows].sort((a, b) => num(a.rank) - num(b.rank));
  const row = ranked.find((item) => item.possession_uid === selected) ?? ranked[0];
  if (!events || !row) {
    return staticFrame ? <SoccerPitch mode="full" /> : (
      <p className="py-4 text-sm text-muted-foreground">{events ? "No matching possessions." : "Possession events are unavailable."}</p>
    );
  }
  const steps = events.rows.filter((step) => step.possession_uid === row.possession_uid)
    .sort((a, b) => num(a.step_index) - num(b.step_index));
  const fallback = dataset.provenance.scope_note?.includes("(fts_fallback)") ?? false;

  return (
    <div>
      {!staticFrame && (
        <>
          {fallback && <p className="mb-2 text-xs text-muted-foreground">{dataset.provenance.scope_note?.replace(" (fts_fallback)", "")}</p>}
          <div role="group" aria-label="Ranked possessions" className="mb-2 flex gap-1.5 overflow-x-auto p-1">
            {ranked.map((item) => {
              const uid = String(item.possession_uid);
              // RRF peaks at 1 / 61 when a play leads both ranked lists.
              const score = fallback ? num(item.similarity_score) : num(item.similarity_score) * 61;
              const percent = Math.min(100, Math.round(score * 100));
              return (
                <button type="button" key={uid} onClick={() => setSelected(uid)}
                  aria-pressed={row === item} title={String(item.match_label)}
                  className={REPLAY_CONTROL + " shrink-0 whitespace-nowrap rounded-full tabular-nums aria-pressed:border-teal-700 aria-pressed:bg-teal-50 aria-pressed:text-teal-900"}>
                  #{item.rank} · {clock(item)} · {percent}%{fallback ? " keyword" : ""}
                </button>
              );
            })}
          </div>
        </>
      )}
      <SequenceReplay key={String(row.possession_uid)} row={row} dataset={dataset} steps={steps}
        staticFrame={staticFrame} allowSimilar={allowSimilar} />
    </div>
  );
}

export const SHOT_MAP_LEGEND = [
  { label: "Goal", color: "#e11d48", opacity: 1 },
  { label: "Saved / Missed (sized by xG)", color: "#0f766e", opacity: 0.6 },
];

export function isPitchChart(type: ChartSpec["type"]) {
  return type === "shot_map" || type === "dual_shot_map" || type === "pass_network" ||
    type === "pitch_heatmap" || type === "pass_sonar" || type === "sequence_map";
}

export function PitchChart({
  chart,
  dataset,
  secondaryDataset,
  expanded = false,
  fillContainer = false,
  staticFrame = false,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  expanded?: boolean;
  fillContainer?: boolean;
  staticFrame?: boolean;
}) {
  const [tooltip, setTooltip] = useState<TooltipState>(null);
  const [shot, setShot] = useState<{ id: string; label: string } | null>(null);
  const hasSelectableShots = !staticFrame && dataset.columns.some((column) => column.key === "event_id") && dataset.rows.length > 0;
  const pitchMode =
    chart.pitch_mode ?? (chart.type === "shot_map" ? "attacking_half" : "full");

  if (chart.type === "sequence_map") {
    return <SequenceMapLayer dataset={dataset} events={secondaryDataset} staticFrame={staticFrame} />;
  }

  return (
    <div className={fillContainer && !expanded && !shot ? "relative flex h-full w-full flex-col justify-between" : "relative"}>
      <div
        className={
          expanded
            ? "mx-auto flex max-w-4xl items-center justify-center"
            : fillContainer
              ? "flex min-h-0 w-full flex-1 items-center justify-center"
              : chart.type === "dual_shot_map"
                ? "mx-auto w-full max-w-3xl"
                : "mx-auto max-w-2xl"
        }
      >
        {chart.type === "dual_shot_map" ? (
          <DualShotMap chart={chart} dataset={dataset} secondaryDataset={secondaryDataset}
            onHover={setTooltip} expanded={expanded} />
        ) : <SoccerPitch
          mode={pitchMode}
          className={
            expanded
              ? "max-h-[calc(90vh-11rem)] w-auto max-w-full"
              : fillContainer
                ? "h-full w-auto max-w-full"
                : ""
          }
        >
          {chart.type === "shot_map" && (
            <ShotMapLayer chart={chart} dataset={dataset} onHover={setTooltip}
              onSelect={staticFrame ? undefined : (id, label) => setShot({ id, label })} />
          )}
          {chart.type === "pass_network" && (
            <PassNetworkLayer
              chart={chart}
              dataset={dataset}
              secondaryDataset={secondaryDataset}
              onHover={setTooltip}
            />
          )}
          {chart.type === "pitch_heatmap" && (
            <PitchHeatmapLayer chart={chart} dataset={dataset} onHover={setTooltip} />
          )}
          {chart.type === "pass_sonar" && (
            <PassSonarLayer chart={chart} dataset={dataset} onHover={setTooltip} />
          )}
        </SoccerPitch>}
      </div>

      {tooltip &&
        tooltip.clientX != null &&
        tooltip.clientY != null &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            className="pointer-events-none fixed z-50 whitespace-nowrap rounded-md border border-border bg-card/95 px-2.5 py-1.5 text-xs text-foreground shadow-md tabular-nums"
            style={{
              left: tooltip.clientX + 12,
              top: tooltip.clientY - 12,
            }}
          >
            <div className="font-semibold">{tooltip.title}</div>
            {tooltip.lines.map((line, i) => (
              <div key={i} className="text-muted-foreground">
                {line}
              </div>
            ))}
          </div>,
          document.body,
        )}

      {chart.type === "shot_map" && (
        <div className="mt-2 flex min-h-7 flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
          <div className="flex items-center gap-3">
            {SHOT_MAP_LEGEND.map(({ label, color, opacity }) => (
              <span key={label} className="inline-flex items-center gap-1.5">
                <span className="size-2.5 rounded-full" style={{ backgroundColor: color, opacity }} />
                {label}
              </span>
            ))}
          </div>
          {hasSelectableShots && !shot && <span>Select a shot to find similar plays.</span>}
          {shot && (
            <div className="w-full">
              <p className="mb-2 font-medium text-foreground">{shot.label}</p>
              <SimilarPlays key={shot.id} referenceId={shot.id} dataset={dataset} />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
