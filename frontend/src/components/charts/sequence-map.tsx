"use client";

import { Check, ChevronDown, ChevronLeft, ChevronRight, Pause, Play, StepBack, StepForward, Users, X } from "lucide-react";
import { type PointerEvent, useEffect, useId, useRef, useState } from "react";
import { TooltipIconButton } from "@/components/tooltip-icon-button";
import { findSimilarSequences, type DatasetSpec, type JsonScalar, type SequenceSearchResponse } from "@/lib/api";
import { cn } from "@/lib/utils";
import { SoccerPitch } from "./soccer-pitch";

type SequenceRow = DatasetSpec["rows"][number];
type FramePlayer = { location: [number, number]; teammate?: boolean; keeper?: boolean };

const PASS_COLOR = "#0f766e";
const CARRY_COLOR = "#b45309";
const SHOT_COLOR = "#e11d48";
const OPPONENT_COLOR = "#334155";
const KEEPER_COLOR = "#6d28d9";
const RECENT_STEPS = 6;
const REPLAY_CONTROL =
  "rounded-md border border-border bg-card px-2.5 py-1.5 text-xs font-medium text-foreground hover:bg-secondary focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-teal-700 disabled:opacity-45";

function num(val: JsonScalar | undefined, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function stepColor(typeName: JsonScalar | undefined): string {
  if (typeName === "Shot") return SHOT_COLOR;
  if (typeName === "Carry" || typeName === "Dribble") return CARRY_COLOR;
  return PASS_COLOR;
}

function clock(row: SequenceRow) {
  return row.minute == null ? "—" : String(row.minute) + ":" + String(row.second ?? 0).padStart(2, "0");
}

function eventName(row: SequenceRow) {
  return row.type_name === "Shot" && row.outcome_name === "Goal" ? "Goal" : String(row.type_name ?? "Event");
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

function SequencePitch({
  steps,
  activeIndex,
  frame,
  focusHalf,
  staticFrame,
}: {
  steps: SequenceRow[];
  activeIndex: number;
  frame: FramePlayer[];
  focusHalf: boolean;
  staticFrame: boolean;
}) {
  const passMarkerId = useId();
  const shotMarkerId = useId();

  const visibleSteps = steps.slice(0, activeIndex + 1);
  const firstRecent = Math.max(0, activeIndex - RECENT_STEPS + 1);

  return (
    <SoccerPitch
      mode="full"
      focusHalf={focusHalf}
      className={`mx-auto block h-auto w-full ${staticFrame ? "max-h-[min(52vh,25rem)]" : ""}`}
    >
      <defs>
        <marker id={passMarkerId} viewBox="0 0 6 6" refX={5.2} refY={3} markerWidth={3.8} markerHeight={3.8} orient="auto">
          <path d="M0 0L6 3L0 6Z" fill={PASS_COLOR} />
        </marker>
        <marker id={shotMarkerId} viewBox="0 0 6 6" refX={5.2} refY={3} markerWidth={3.8} markerHeight={3.8} orient="auto">
          <path d="M0 0L6 3L0 6Z" fill={SHOT_COLOR} />
        </marker>
      </defs>

      {visibleSteps.map((event, index) => {
        if (event.x == null || event.y == null || event.end_x == null || event.end_y == null) return null;
        const x = num(event.x);
        const y = num(event.y);
        const isPass = event.type_name === "Pass";
        const isCarry = event.type_name === "Carry" || event.type_name === "Dribble";
        const isShot = event.type_name === "Shot";
        if (!isPass && !isCarry && !isShot) return null;
        const active = index === activeIndex;
        const color = stepColor(event.type_name);
        const endX = num(event.end_x);
        const endY = num(event.end_y);

        return (
          <g key={String(event.event_id ?? event.step_index)} opacity={active || staticFrame ? 1 : index >= firstRecent ? 0.65 : 0.13}>
            <line
              x1={x} y1={y} x2={endX} y2={endY}
              stroke={color}
              strokeWidth={active ? 1.1 : 0.8}
              strokeDasharray={isCarry ? "2.2 1.3" : undefined}
              strokeLinecap="round"
              markerEnd={isPass ? `url(#${passMarkerId})` : isShot ? `url(#${shotMarkerId})` : undefined}
            />
            {isShot && event.outcome_name === "Goal" && (
              <circle cx={endX} cy={endY} r={1.8} fill="none" stroke={SHOT_COLOR} strokeWidth={0.55} />
            )}
          </g>
        );
      })}

      {frame.map(({ location: [x, y], teammate, keeper }, index) => (
        <circle
          key={`frame-${index}`}
          cx={x}
          cy={y}
          r={1.45}
          fill={keeper ? KEEPER_COLOR : teammate ? PASS_COLOR : OPPONENT_COLOR}
          stroke="white"
          strokeWidth={0.45}
        />
      ))}

      {visibleSteps.map((event, index) => {
        if (event.x == null || event.y == null) return null;
        const x = num(event.x);
        const y = num(event.y);
        const isShot = event.type_name === "Shot";
        const active = index === activeIndex;
        if (!staticFrame && index < firstRecent) return null;
        const color = stepColor(event.type_name);
        const radius = isShot ? Math.max(1.8, 1.5 + 2.2 * Math.sqrt(Math.max(0, num(event.xg)))) : active ? 1.85 : 1.45;

        return (
          <g
            key={String(event.event_id ?? event.step_index)}
            opacity={active || staticFrame ? 1 : 0.65}
          >
            {active && <circle cx={x} cy={y} r={radius + 1.15} fill="none" stroke={color} strokeWidth={0.55} />}
            {event.type_name === "Dribble" ? (
              <rect x={x - 1} y={y - 1} width={2} height={2} transform={`rotate(45 ${x} ${y})`} fill={color} stroke="white" strokeWidth={0.45} />
            ) : (
              <circle cx={x} cy={y} r={radius} fill={color} stroke="white" strokeWidth={0.45} />
            )}
          </g>
        );
      })}

    </SoccerPitch>
  );
}

function ReplayScrubber({
  steps,
  index,
  onSeek,
}: {
  steps: SequenceRow[];
  index: number;
  onSeek: (index: number) => void;
}) {
  const [hovered, setHovered] = useState<number | null>(null);
  const last = steps.length - 1;
  const preview = steps[hovered ?? index] ?? steps[index];
  const progress = last > 0 ? (index / last) * 100 : 0;

  function eventAtPointer(event: PointerEvent<HTMLInputElement>) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    // The first and last markers sit 8px inside the pointer target.
    const fraction = (event.clientX - left - 8) / Math.max(1, width - 16);
    return Math.min(last, Math.max(0, Math.round(fraction * last)));
  }

  return (
    <div className="flex min-w-0 flex-1 items-center gap-3">
      <div className="relative min-w-0 flex-1">
        <input
          type="range"
          min={0}
          max={Math.max(last, 0)}
          step={1}
          value={index}
          disabled={last <= 0}
          aria-label="Sequence event"
          aria-valuetext={`Event ${index + 1} of ${steps.length}, ${eventName(steps[index])}`}
          onChange={(event) => onSeek(event.currentTarget.valueAsNumber)}
          onPointerDown={(event) => {
            if (!event.isPrimary || event.button !== 0) return;
            event.preventDefault();
            event.currentTarget.focus({ preventScroll: true });
            event.currentTarget.setPointerCapture(event.pointerId);
            onSeek(eventAtPointer(event));
          }}
          onPointerMove={(event) => {
            const next = eventAtPointer(event);
            if (event.currentTarget.hasPointerCapture(event.pointerId)) onSeek(next);
            if (event.pointerType === "mouse") setHovered(next);
          }}
          onPointerUp={(event) => {
            if (event.currentTarget.hasPointerCapture(event.pointerId)) onSeek(eventAtPointer(event));
          }}
          onPointerLeave={() => setHovered(null)}
          onKeyDown={() => setHovered(null)}
          className="peer relative z-10 m-0 block h-11 w-full cursor-pointer touch-pan-y opacity-0 disabled:cursor-default"
        />
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-2 top-1/2 h-1 -translate-y-1/2 rounded-full bg-muted-foreground/30 peer-focus-visible:outline-2 peer-focus-visible:outline-offset-8 peer-focus-visible:outline-teal-700"
        >
          <span className="absolute inset-y-0 left-0 rounded-full bg-teal-700" style={{ width: `${progress}%` }} />
          {steps.map((event, eventIndex) => {
            if (eventIndex !== 0 && eventIndex !== last && event.type_name !== "Shot") return null;
            return (
              <span
                key={String(event.event_id ?? event.step_index)}
                className={`absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 border border-card ${
                  event.type_name === "Shot" ? "rotate-45 bg-rose-600" : "rounded-full bg-muted-foreground"
                }`}
                style={{ left: `${last > 0 ? (eventIndex / last) * 100 : 0}%` }}
              />
            );
          })}
          <span
            className="absolute top-1/2 z-10 size-3.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-card bg-teal-700 ring-1 ring-teal-700"
            style={{ left: `${progress}%` }}
          />
        </div>
        <span
          aria-hidden="true"
          className={`pointer-events-none absolute bottom-full left-1/2 z-20 hidden w-max max-w-full -translate-x-1/2 rounded-md bg-foreground px-2.5 py-1 text-center text-xs text-background ${hovered === null ? "pointer-fine:peer-focus-visible:block" : "pointer-fine:block"}`}
        >
          {eventName(preview)}
        </span>
      </div>
      <span className="shrink-0 whitespace-nowrap text-xs font-medium text-muted-foreground tabular-nums">
        {index + 1} of {steps.length}
      </span>
    </div>
  );
}

function SequenceReplay({
  steps,
  staticFrame,
}: {
  steps: SequenceRow[];
  staticFrame: boolean;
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

  const frame = freeze ? availableFrame : [];
  const hasAnyFrame = steps.some((event) => readFrame(event.freeze_frame_json).length > 0);
  const goal = steps.find((event) => eventName(event) === "Goal" && event.is_possession_team !== false);
  // Keep framing constant across all steps and any available 360° frames in the sequence.
  const focusHalf =
    steps.some((event) => event.x != null) &&
    steps.every(
      (event) =>
        (event.x == null || num(event.x) >= 54) &&
        (event.end_x == null || num(event.end_x) >= 54) &&
        readFrame(event.freeze_frame_json).every(({ location }) => location[0] >= 54),
    );
  const pitch = (
    <SequencePitch steps={steps} activeIndex={activeIndex} frame={frame} focusHalf={focusHalf} staticFrame={staticFrame} />
  );
  if (staticFrame) return pitch;
  if (!active) return <p className="py-4 text-sm text-muted-foreground">No events in this possession.</p>;

  const PlaybackIcon = playing ? Pause : Play;

  return (
    <>
      <div className={`mx-auto w-full ${focusHalf ? "max-w-80" : "max-w-xl"}`}>
        {pitch}
        <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground" aria-label="Pitch legend">
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 border-t-2 border-teal-700" aria-hidden="true" /> Pass
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="w-3 border-t-2 border-dashed border-amber-700" aria-hidden="true" /> Carry
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="size-1.5 rotate-45 bg-amber-700" aria-hidden="true" /> Dribble
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="size-2 rounded-full bg-rose-600" aria-hidden="true" /> Shot
          </span>
        </div>

        <div className="mt-1 flex min-w-0 items-center gap-1 sm:gap-2">
          <TooltipIconButton
            type="button"
            tooltip="Previous event"
            className="size-8 shrink-0"
            disabled={activeIndex === 0}
            onClick={() => goTo(activeIndex - 1)}
          >
            <StepBack aria-hidden="true" className="size-4" />
          </TooltipIconButton>
          <TooltipIconButton
            type="button"
            tooltip={playing ? "Pause" : "Play"}
            side="top"
            className="size-9 shrink-0 rounded-full bg-teal-800 text-white hover:bg-teal-900 hover:text-white focus-visible:ring-teal-700"
            disabled={last <= 0}
            onClick={() => {
              if (!playing && activeIndex === last) setStep(0);
              setPlaying(!playing);
            }}
          >
            <PlaybackIcon aria-hidden="true" className="size-4 fill-current" />
          </TooltipIconButton>
          <TooltipIconButton
            type="button"
            tooltip="Next event"
            className="size-8 shrink-0"
            disabled={activeIndex === last}
            onClick={() => goTo(activeIndex + 1)}
          >
            <StepForward aria-hidden="true" className="size-4" />
          </TooltipIconButton>
          <ReplayScrubber steps={steps} index={activeIndex} onSeek={goTo} />
          {hasAnyFrame && (
            <TooltipIconButton
              type="button"
              tooltip={freeze ? "Hide 360° frame" : availableFrame.length ? "Show 360° frame" : "No 360° frame at this event"}
              side="top"
              className="size-9 shrink-0 rounded-full border border-border bg-card text-muted-foreground hover:bg-secondary hover:text-foreground aria-pressed:border-teal-700 aria-pressed:bg-teal-50 aria-pressed:text-teal-900 disabled:opacity-40"
              aria-pressed={freeze}
              disabled={!availableFrame.length && !freeze}
              onClick={() => setFreeze(!freeze)}
            >
              <Users aria-hidden="true" className="size-4" />
            </TooltipIconButton>
          )}
        </div>

        <div className="border-t border-border pt-2">
          <p className="flex flex-wrap items-baseline gap-x-2 text-sm">
            <span className="text-xs text-muted-foreground tabular-nums">{clock(active)}</span>
            <strong className={eventName(active) === "Goal" ? "font-semibold text-rose-700" : "font-semibold"}>{eventName(active)}</strong>
            {active.player_name && <span className="text-muted-foreground">{active.player_name}</span>}
          </p>
          {goal && active !== goal && (
            <button type="button" className="mt-0.5 text-xs font-medium text-rose-700 underline-offset-2 hover:underline focus-visible:underline" onClick={() => goTo(steps.indexOf(goal))}>
              Goal {goal.player_name} {clock(goal)}
            </button>
          )}
        </div>
        {freeze && (
          <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
            {frame.length ? (
              [
                ["Teammate", PASS_COLOR],
                ["Opponent", OPPONENT_COLOR],
                ["Keeper", KEEPER_COLOR],
              ].map(([label, color]) => (
                <span key={label} className="inline-flex items-center gap-1.5">
                  <span className="size-2 rounded-full" style={{ backgroundColor: color }} />
                  {label}
                </span>
              ))
            ) : "No 360° frame at this event"}
          </div>
        )}
      </div>
    </>
  );
}

export function SimilarPlays({ referenceId, dataset }: { referenceId: string; dataset: DatasetSpec }) {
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
      setResult(
        await findSimilarSequences(referenceId, {
          signal: request.signal,
          filters: {
            season_id: dataset.provenance.season_id,
            competition_id: dataset.provenance.competition_id,
          },
        }),
      );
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
            <button type="button" className={REPLAY_CONTROL} onClick={() => setResult(null)}>
              Close
            </button>
          </div>
          <SequenceMapLayer dataset={result.datasets[0]} events={result.datasets[1]} />
        </section>
      ) : (
        <button type="button" className={REPLAY_CONTROL} onClick={loadSimilar} disabled={loading}>
          {loading ? "Finding similar plays…" : "Find Similar Plays"}
        </button>
      )}
      {error && (
        <p role="alert" className="mt-2 text-xs text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

function rankingValue(row: SequenceRow, scopeNote: string): string {
  if (scopeNote.startsWith("Ordered by shortest duration.") || scopeNote.startsWith("Ordered by longest duration.")) {
    return num(row.duration_sec).toLocaleString(undefined, { maximumFractionDigits: 1 }) + " sec";
  }
  if (scopeNote.startsWith("Ordered by highest xG.")) return num(row.max_xg).toFixed(2) + " xG";
  const passes = num(row.pass_count);
  return passes === 1 ? "1 pass" : passes + " passes";
}

function SequencePicker({
  rows,
  selectedIndex,
  scopeNote,
  onSelect,
}: {
  rows: SequenceRow[];
  selectedIndex: number;
  scopeNote: string;
  onSelect: (index: number) => void;
}) {
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const row = rows[selectedIndex];
  const metric = rankingValue(row, scopeNote);
  const match = String(row.match_label ?? "Possession");

  useEffect(() => {
    if (!open) return;
    function handleOutsidePress(event: globalThis.PointerEvent) {
      if (event.target instanceof Node && !containerRef.current?.contains(event.target)) {
        setOpen(false);
      }
    }
    document.addEventListener("pointerdown", handleOutsidePress);
    return () => document.removeEventListener("pointerdown", handleOutsidePress);
  }, [open]);

  function closePicker() {
    setOpen(false);
    triggerRef.current?.focus();
  }

  if (rows.length === 1) {
    return (
      <p className="mb-2 flex flex-wrap justify-center gap-x-3 text-center text-sm tabular-nums">
        <span className="text-muted-foreground">{match}</span>
        <strong className="font-semibold">{metric}</strong>
      </p>
    );
  }

  const ExpansionIcon = open ? X : ChevronDown;
  return (
    <div
      ref={containerRef}
      role="group"
      aria-label="Ranked possessions"
      className="relative mb-2 h-9"
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.stopPropagation();
          closePicker();
        }
      }}
    >
      {/* The centered panel expands over the pitch without moving the replay. */}
      <div className={cn(
        "absolute top-0 left-1/2 z-30 -translate-x-1/2 overflow-hidden border bg-card motion-safe:transition-[width,border-radius,border-color,box-shadow] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
        open
          ? "w-[min(100%,24rem)] rounded-xl border-foreground shadow-[0_10px_24px_-6px_rgba(10,10,10,0.14)] ring-1 ring-foreground"
          : "w-[min(100%,19rem)] rounded-lg border-border",
      )}>
        <div className="flex h-[34px] items-center">
          <TooltipIconButton
            type="button"
            tooltip="Previous possession"
            className="size-8 shrink-0"
            onClick={() => onSelect(selectedIndex - 1)}
            disabled={selectedIndex === 0}
          >
            <ChevronLeft className="size-4" aria-hidden="true" />
          </TooltipIconButton>
          <button
            ref={triggerRef}
            type="button"
            onClick={() => setOpen(!open)}
            aria-expanded={open}
            aria-controls={panelId}
            title={match}
            className="flex h-full min-w-0 flex-1 items-center justify-center gap-3 rounded-sm px-1 text-xs tabular-nums hover:bg-secondary focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-700"
          >
            <span className="truncate text-muted-foreground">{match}</span>
            <strong className="shrink-0 text-sm font-semibold">{metric}</strong>
            <ExpansionIcon aria-hidden="true" className="size-3 shrink-0 text-muted-foreground" />
          </button>
          <TooltipIconButton
            type="button"
            tooltip="Next possession"
            className="size-8 shrink-0"
            onClick={() => onSelect(selectedIndex + 1)}
            disabled={selectedIndex === rows.length - 1}
          >
            <ChevronRight className="size-4" aria-hidden="true" />
          </TooltipIconButton>
        </div>
        <div
          id={panelId}
          inert={!open}
          aria-hidden={!open}
          className={cn(
            "grid motion-safe:transition-[grid-template-rows,opacity] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
            open ? "grid-rows-[1fr] opacity-100" : "pointer-events-none grid-rows-[0fr] opacity-0",
          )}
        >
          <div className="min-h-0 overflow-hidden">
            <div className="max-h-52 space-y-0.5 overflow-y-auto overscroll-contain border-t border-border p-1.5">
              {rows.map((item, index) => (
                <button
                  type="button"
                  key={String(item.possession_uid)}
                  onClick={() => {
                    onSelect(index);
                    closePicker();
                  }}
                  aria-pressed={index === selectedIndex}
                  title={String(item.match_label ?? "Possession")}
                  className="flex w-full items-center gap-3 rounded-md px-2 py-1.5 text-left text-xs tabular-nums hover:bg-secondary focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-teal-700 aria-pressed:bg-secondary"
                >
                  <span className="min-w-0 flex-1 truncate">{item.match_label ?? "Possession"}</span>
                  <strong className="shrink-0 font-semibold">{rankingValue(item, scopeNote)}</strong>
                  <Check aria-hidden="true" className={cn("size-3.5 shrink-0", index !== selectedIndex && "invisible")} />
                </button>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function SequenceMapLayer({
  dataset,
  events,
  staticFrame = false,
}: {
  dataset: DatasetSpec;
  events?: DatasetSpec;
  staticFrame?: boolean;
}) {
  const [selected, setSelected] = useState<string | null>(null);
  const ranked = [...dataset.rows].sort((a, b) => num(a.rank) - num(b.rank));
  const selectedIndex = staticFrame ? 0 : Math.max(0, ranked.findIndex((item) => item.possession_uid === selected));
  const row = ranked[selectedIndex];
  if (!events || !row) {
    return staticFrame ? (
      <SoccerPitch mode="full" />
    ) : (
      <p className="py-4 text-sm text-muted-foreground">{events ? "No matching possessions." : "Possession events are unavailable."}</p>
    );
  }
  const steps = events.rows
    .filter((step) => step.possession_uid === row.possession_uid)
    .sort((a, b) => num(a.step_index) - num(b.step_index));
  return (
    <div>
      {!staticFrame && (
        <SequencePicker
          rows={ranked}
          selectedIndex={selectedIndex}
          scopeNote={dataset.provenance.scope_note ?? ""}
          onSelect={(index) => setSelected(String(ranked[index].possession_uid))}
        />
      )}
      <SequenceReplay
        key={String(row.possession_uid)}
        steps={steps}
        staticFrame={staticFrame}
      />
    </div>
  );
}
