"use client";

import type { ReactNode } from "react";
import { cn } from "@/lib/utils";

export type PitchMode = "full" | "attacking_half";

const PITCH_LENGTH = 120;
const PITCH_WIDTH = 80;

/**
 * StatsBomb 120x80 SVG pitch canvas in modern studio sage/slate tones.
 * Coordinates use StatsBomb convention: x in [0, 120] (left-to-right), y in [0, 80].
 */
export function SoccerPitch({
  mode = "full",
  focusHalf = false,
  interactive = false,
  children,
  className = "",
  x,
  y,
  width,
  height,
}: {
  mode?: PitchMode;
  focusHalf?: boolean;
  interactive?: boolean;
  children?: ReactNode;
  className?: string;
  x?: number;
  y?: number;
  width?: number;
  height?: number;
}) {
  const isHalf = mode === "attacking_half";
  // Orient attacking_half vertically (goal at top) so the 80x60 half-pitch
  // has a landscape 4:3 aspect ratio that fills wide chart cards without side whitespace.
  // focusHalf crops the horizontal pitch to the attacking half [52, 123] without rotating.
  const viewBox = isHalf ? "-3 -3 86 65" : focusHalf ? "52 -3 71 89" : "-3 -3 126 89";
  const lineColor = "rgba(15, 23, 42, 0.18)";
  const arrowStart = focusHalf ? 82 : 52;
  const arrowEnd = focusHalf ? 104 : 74;

  return (
    <svg
      x={x} y={y} width={width} height={height}
      viewBox={viewBox}
      className={cn("select-none overflow-hidden rounded-lg", className || "h-auto w-full")}
      role={interactive ? "group" : "img"}
      aria-label={isHalf ? "Attacking half soccer pitch" : "Full soccer pitch"}
    >
      <g transform={isHalf ? "translate(0, 120) rotate(-90)" : undefined}>
        {/* Subtle alternating turf bands in cool sage-mist */}
        <rect
          x={0}
          y={0}
          width={PITCH_LENGTH}
          height={PITCH_WIDTH}
          rx={1}
          fill="#eef5f2"
        />
        {Array.from({ length: 12 }).map((_, idx) =>
          idx % 2 === 0 ? (
            <rect
              key={idx}
              x={idx * 10}
              y={0}
              width={10}
              height={PITCH_WIDTH}
              fill="#e4efe9"
              opacity={0.7}
            />
          ) : null,
        )}

        {/* Pitch markings */}
        <g stroke={lineColor} strokeWidth={0.45} fill="none">
          {/* Outer touchline & goal lines */}
          <rect x={0} y={0} width={PITCH_LENGTH} height={PITCH_WIDTH} />

          {/* Halfway line & center circle */}
          <line x1={60} y1={0} x2={60} y2={PITCH_WIDTH} />
          <circle cx={60} cy={40} r={9.15} />
          <circle cx={60} cy={40} r={0.45} fill={lineColor} />

          {/* Left penalty & 6-yard boxes */}
          <rect x={0} y={18} width={18} height={44} />
          <rect x={0} y={30} width={6} height={20} />
          <circle cx={12} cy={40} r={0.45} fill={lineColor} />
          <path d="M 18 32.68 A 9.15 9.15 0 0 1 18 47.32" />

          {/* Right penalty & 6-yard boxes (attacking goal) */}
          <rect x={102} y={18} width={18} height={44} />
          <rect x={114} y={30} width={6} height={20} />
          <circle cx={108} cy={40} r={0.45} fill={lineColor} />
          <path d="M 102 32.68 A 9.15 9.15 0 0 0 102 47.32" />

          {/* Goal mouths */}
          <rect x={-1.8} y={36} width={1.8} height={8} strokeWidth={0.55} />
          <rect x={120} y={36} width={1.8} height={8} strokeWidth={0.55} />
        </g>

        {children}
      </g>

      {/* Attacking direction cue for full pitch (half-pitch goal is at top) */}
      {!isHalf && (
        <g opacity={0.58}>
          <text
            x={arrowStart - 2}
            y={82.9}
            textAnchor="end"
            fontSize="2.3"
            fontWeight="600"
            fill="#475569"
          >
            Attacking
          </text>
          <line
            x1={arrowStart}
            y1={82.2}
            x2={arrowEnd}
            y2={82.2}
            stroke="#475569"
            strokeWidth={0.38}
          />
          <polygon points={`${arrowEnd},81.4 ${arrowEnd + 2},82.2 ${arrowEnd},83`} fill="#475569" />
        </g>
      )}
    </svg>
  );
}
