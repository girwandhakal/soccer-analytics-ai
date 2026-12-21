"use client";

import { useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";
import { SoccerPitch } from "@/components/charts/soccer-pitch";
import type { XPassPredictRequest } from "@/lib/api";

export type PassGeometry = Pick<XPassPredictRequest, "start_x" | "start_y" | "end_x" | "end_y">;

type Point = { x: number; y: number };
type Endpoint = "start" | "target";
type Path = Record<Endpoint, Point>;
type Gesture = {
  pointerId: number;
  origin: Point;
  screen: Point;
  endpoint?: Endpoint;
};

const ENDPOINTS = ["start", "target"] as const;
const PITCH_INK = "#304b42";
const ARROW_STEPS: Record<string, Point> = {
  ArrowUp: { x: 0, y: -1 },
  ArrowDown: { x: 0, y: 1 },
  ArrowLeft: { x: -1, y: 0 },
  ArrowRight: { x: 1, y: 0 },
};

function normalize({ x, y }: Point): Point {
  return {
    x: Math.round(Math.max(0, Math.min(120, x)) * 2) / 2,
    y: Math.round(Math.max(0, Math.min(80, y)) * 2) / 2,
  };
}

function pitchPoint(event: PointerEvent<SVGGElement>): Point | undefined {
  const matrix = event.currentTarget.getScreenCTM();
  // Invert the SVG transform so the same gesture works at every pitch size.
  return matrix ? new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse()) : undefined;
}

function isDrag(event: PointerEvent<SVGGElement>, gesture: Gesture) {
  return Math.hypot(event.clientX - gesture.screen.x, event.clientY - gesture.screen.y) >= 5;
}

function PassArrow({ path, markerId }: { path: Path; markerId: string }) {
  const { start, target } = path;
  const dx = target.x - start.x;
  const dy = target.y - start.y;
  const distance = Math.hypot(dx, dy);
  const trim = distance > 0 ? Math.min(2.7 / distance, 0.4) : 0;
  return (
    <line
      x1={start.x}
      y1={start.y}
      x2={target.x - dx * trim}
      y2={target.y - dy * trim}
      stroke={PITCH_INK}
      strokeWidth={0.95}
      strokeLinecap="round"
      markerEnd={distance >= 4 ? "url(#" + markerId + ")" : undefined}
    />
  );
}

export function PassPitch({
  pass,
  onChange,
}: {
  pass: PassGeometry;
  onChange: (geometry: PassGeometry) => void;
}) {
  const markerId = useId();
  const keyboardHintId = useId();
  const [tapStart, setTapStart] = useState<Point>();
  const [preview, setPreview] = useState<Path>();
  const gestureRef = useRef<Gesture | null>(null);
  const path: Path = { start: { x: pass.start_x, y: pass.start_y }, target: { x: pass.end_x, y: pass.end_y } };

  function commit({ start, target }: Path) {
    if (start.x === target.x && start.y === target.y) return;
    if (start.x === pass.start_x && start.y === pass.start_y && target.x === pass.end_x && target.y === pass.end_y) return;
    onChange({ start_x: start.x, start_y: start.y, end_x: target.x, end_y: target.y });
  }

  function begin(event: PointerEvent<SVGGElement>) {
    if (!event.isPrimary || event.button !== 0) return;
    const point = pitchPoint(event);
    if (!point) return;
    const handle = event.target instanceof Element ? event.target.closest("[data-endpoint]") : null;
    const endpoint = tapStart ? undefined : ENDPOINTS.find((key) => key === handle?.getAttribute("data-endpoint"));
    if (!endpoint) event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    gestureRef.current = { pointerId: event.pointerId, origin: point, screen: { x: event.clientX, y: event.clientY }, endpoint };
  }

  function gesturePath(gesture: Gesture, point: Point): Path {
    const { endpoint, origin } = gesture;
    if (!endpoint) return { start: normalize(origin), target: normalize(point) };
    // Keep the original grip offset so grabbing the edge of a handle doesn't snap it to the pointer.
    const anchor = path[endpoint];
    return { ...path, [endpoint]: normalize({ x: anchor.x + point.x - origin.x, y: anchor.y + point.y - origin.y }) };
  }

  function move(event: PointerEvent<SVGGElement>) {
    const gesture = gestureRef.current;
    if (gesture?.pointerId !== event.pointerId) return;
    const point = pitchPoint(event);
    setPreview(point && isDrag(event, gesture) ? gesturePath(gesture, point) : undefined);
  }

  function clearGesture() {
    gestureRef.current = null;
    setPreview(undefined);
  }

  function finish(event: PointerEvent<SVGGElement>) {
    const gesture = gestureRef.current;
    if (gesture?.pointerId !== event.pointerId) return;
    const point = pitchPoint(event);
    clearGesture();
    if (!point) return;
    if (isDrag(event, gesture)) {
      commit(gesturePath(gesture, point));
      setTapStart(undefined);
    } else if (!gesture.endpoint) {
      const target = normalize(point);
      if (tapStart) {
        if (target.x === tapStart.x && target.y === tapStart.y) return;
        commit({ start: tapStart, target });
        setTapStart(undefined);
      } else {
        setTapStart(target);
      }
    }
  }

  function nudge(event: KeyboardEvent<SVGGElement>, endpoint: Endpoint) {
    const step = ARROW_STEPS[event.key];
    if (!step) return;
    event.preventDefault();
    setTapStart(undefined);
    const stride = event.shiftKey ? 5 : 0.5;
    const { x, y } = path[endpoint];
    commit({ ...path, [endpoint]: normalize({ x: x + step.x * stride, y: y + step.y * stride }) });
  }

  const shown = preview ?? path;
  const awaitingTarget = Boolean(tapStart && !preview);
  return (
    <>
      <p id={keyboardHintId} className="sr-only">Use the arrow keys to move this point. Hold Shift for larger steps.</p>
      <div className="relative overflow-hidden rounded-lg bg-[#eef5f2]">
        <div
          aria-live="polite"
          className="pointer-events-none absolute top-2.5 right-0 left-0 z-10 flex justify-center px-3"
        >
          <span
            className={`rounded-full border border-border/80 bg-card/92 px-3 py-1 text-xs font-medium text-foreground shadow-xs backdrop-blur-xs motion-safe:transition-[opacity,transform] motion-safe:duration-200 ease-[cubic-bezier(0.22,1,0.36,1)] ${
              awaitingTarget ? "translate-y-0 opacity-100" : "-translate-y-1 opacity-0"
            }`}
          >
            {tapStart ? "Tap the target to finish the pass." : ""}
          </span>
        </div>
        <SoccerPitch interactive className="block w-full lg:max-h-[min(55dvh,37rem)]">
          <defs>
            <marker id={markerId} markerWidth="4" markerHeight="4" refX="3.7" refY="2" orient="auto">
              <path d="M0 0 L4 2 L0 4 Z" fill={PITCH_INK} />
            </marker>
          </defs>
          <g
            tabIndex={-1}
            className="touch-none outline-none"
            onPointerDown={begin}
            onPointerMove={move}
            onPointerUp={finish}
            onLostPointerCapture={clearGesture}
            onKeyDown={(event) => {
              if (event.key === "Escape") {
                clearGesture();
                setTapStart(undefined);
              }
            }}
          >
            <rect width={120} height={80} fill="transparent" className="cursor-crosshair" />
            <g
              opacity={awaitingTarget ? 0.3 : 1}
              className="motion-safe:transition-opacity motion-safe:duration-200"
            >
              <g pointerEvents="none" aria-hidden="true">
                <PassArrow path={shown} markerId={markerId} />
              </g>
              {ENDPOINTS.map((endpoint) => {
                const start = endpoint === "start";
                const { x, y } = shown[endpoint];
                const label = start ? "Start" : "Target";
                const labelY = y + (start ? (y < 8 ? 6.5 : -4.5) : (y > 72 ? -4.5 : 6.5));
                return (
                  <g
                    key={endpoint}
                    data-endpoint={endpoint}
                    role="group"
                    tabIndex={0}
                    aria-label={label + " point"}
                    aria-describedby={keyboardHintId}
                    onKeyDown={(event) => nudge(event, endpoint)}
                    className="group/handle cursor-grab outline-none active:cursor-grabbing"
                  >
                    <circle cx={x} cy={y} r={5} fill="transparent" />
                    <circle cx={x} cy={y} r={3.5} fill="none" stroke={PITCH_INK} strokeWidth={0.55} className="opacity-0 group-focus-visible/handle:opacity-100" />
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
                      aria-hidden="true"
                    >
                      {label}
                    </text>
                  </g>
                );
              })}
            </g>
            {awaitingTarget && tapStart && (
              <g pointerEvents="none" aria-hidden="true">
                <circle
                  cx={tapStart.x}
                  cy={tapStart.y}
                  r={3.2}
                  fill={PITCH_INK}
                  opacity={0.22}
                  className="origin-center motion-safe:animate-ping"
                  style={{ transformBox: "fill-box" }}
                />
                <circle cx={tapStart.x} cy={tapStart.y} r={2.4} fill={PITCH_INK} stroke="white" strokeWidth={0.7} />
              </g>
            )}
          </g>
        </SoccerPitch>
      </div>
    </>
  );
}
