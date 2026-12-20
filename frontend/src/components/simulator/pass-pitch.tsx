"use client";

import { useId, useRef, useState, type KeyboardEvent, type MouseEvent, type PointerEvent } from "react";
import { SoccerPitch } from "@/components/charts/soccer-pitch";
import { Button } from "@/components/ui/button";
import type { XPassPredictRequest } from "@/lib/api";

export type Endpoint = "start" | "end";
type Point = { x: number; y: number };

const ENDPOINTS = [{ key: "start", label: "Start" }, { key: "end", label: "Target" }] as const;
const PITCH_INK = "#304b42";
const ARROW_STEPS: Record<string, Point> = {
  ArrowUp: { x: 0, y: -1 },
  ArrowDown: { x: 0, y: 1 },
  ArrowLeft: { x: -1, y: 0 },
  ArrowRight: { x: 1, y: 0 },
};

function pitchPoint(event: MouseEvent<SVGGraphicsElement>): Point | undefined {
  const matrix = event.currentTarget.getScreenCTM();
  // The inverse transform also accounts for scaling and margins in the SVG viewBox.
  return matrix ? new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()) : undefined;
}

export function PassPitch({
  pass,
  onMove,
}: {
  pass: XPassPredictRequest;
  onMove: (endpoint: Endpoint, x: number, y: number) => void;
}) {
  const markerId = useId();
  const hintId = useId();
  const [placement, setPlacement] = useState<Endpoint>();
  const drag = useRef<{ pointerId: number; offset: Point } | null>(null);
  const dx = pass.end_x - pass.start_x;
  const dy = pass.end_y - pass.start_y;
  const distance = Math.hypot(dx, dy);
  const trim = Math.min(2.7 / distance, 0.65);

  function grab(event: PointerEvent<SVGGElement>, point: Point) {
    if (event.button !== 0 || !event.isPrimary) return;
    const cursor = pitchPoint(event);
    if (!cursor) return;
    event.currentTarget.setPointerCapture(event.pointerId);
    drag.current = { pointerId: event.pointerId, offset: { x: point.x - cursor.x, y: point.y - cursor.y } };
  }

  function move(event: PointerEvent<SVGGElement>, endpoint: Endpoint) {
    const active = drag.current;
    if (active?.pointerId !== event.pointerId) return;
    const cursor = pitchPoint(event);
    if (cursor) onMove(endpoint, cursor.x + active.offset.x, cursor.y + active.offset.y);
  }

  function nudge(event: KeyboardEvent<HTMLButtonElement>, endpoint: Endpoint) {
    if (event.key === "Escape") setPlacement(undefined);
    const step = ARROW_STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    const stride = event.shiftKey ? 5 : 0.5;
    const x = endpoint === "start" ? pass.start_x : pass.end_x;
    const y = endpoint === "start" ? pass.start_y : pass.end_y;
    onMove(endpoint, x + step.x * stride, y + step.y * stride);
  }

  return (
    <>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5">
        <p id={hintId} aria-live="polite" className="text-sm text-muted-foreground">
          {placement
            ? "Pick a " + (placement === "start" ? "start" : "target") + " on the pitch, or use the arrow keys."
            : "Drag Start or Target to change the pass."}
        </p>
        <div className="flex gap-1">
          {ENDPOINTS.map(({ key, label }) => (
            <Button
              key={key}
              type="button"
              size="sm"
              variant={placement === key ? "secondary" : "ghost"}
              aria-pressed={placement === key}
              aria-describedby={hintId}
              aria-keyshortcuts="ArrowUp ArrowDown ArrowLeft ArrowRight"
              onClick={() => setPlacement(placement === key ? undefined : key)}
              onKeyDown={(event) => nudge(event, key)}
              className="min-h-9"
            >
              Set {label.toLowerCase()}
            </Button>
          ))}
        </div>
      </div>
      <div className="overflow-hidden rounded-lg bg-[#eef5f2]">
        <SoccerPitch className="block w-full lg:max-h-[min(55dvh,37rem)]">
          <defs>
            <marker id={markerId} markerWidth="4" markerHeight="4" refX="3.7" refY="2" orient="auto">
              <path d="M0 0 L4 2 L0 4 Z" fill={PITCH_INK} />
            </marker>
          </defs>
          {distance >= 4 && (
            <line
              x1={pass.start_x}
              y1={pass.start_y}
              x2={pass.end_x - dx * trim}
              y2={pass.end_y - dy * trim}
              stroke={PITCH_INK}
              strokeWidth={0.95}
              strokeLinecap="round"
              markerEnd={"url(#" + markerId + ")"}
            />
          )}
          {ENDPOINTS.map(({ key, label }) => {
            const start = key === "start";
            const x = start ? pass.start_x : pass.end_x;
            const y = start ? pass.start_y : pass.end_y;
            const labelY = y + (start ? (y < 8 ? 6.5 : -4.5) : (y > 72 ? -4.5 : 6.5));
            return (
              <g
                key={key}
                className="touch-none cursor-grab active:cursor-grabbing"
                onPointerDown={(event) => grab(event, { x, y })}
                onPointerMove={(event) => move(event, key)}
                onLostPointerCapture={() => { drag.current = null; }}
              >
                <circle cx={x} cy={y} r={6.5} fill="transparent" />
                {placement === key && (
                  <circle cx={x} cy={y} r={3.35} fill="none" stroke={PITCH_INK} strokeWidth={0.35} />
                )}
                <circle cx={x} cy={y} r={2} fill={start ? PITCH_INK : "white"} stroke={start ? "white" : PITCH_INK} strokeWidth={0.65} />
                <text
                  x={Math.max(7, Math.min(113, x))}
                  y={labelY}
                  textAnchor="middle"
                  className="text-[3.8px] sm:text-[2.9px]"
                  fontWeight={650}
                  fill={PITCH_INK}
                  stroke="#eef5f2"
                  strokeWidth={1.2}
                  strokeLinejoin="round"
                  paintOrder="stroke"
                >
                  {label}
                </text>
              </g>
            );
          })}
          {placement && (
            <rect
              width={120}
              height={80}
              fill="transparent"
              className="cursor-crosshair"
              onClick={(event) => {
                const point = pitchPoint(event);
                if (point) onMove(placement, point.x, point.y);
                setPlacement(undefined);
              }}
            />
          )}
        </SoccerPitch>
      </div>
    </>
  );
}
