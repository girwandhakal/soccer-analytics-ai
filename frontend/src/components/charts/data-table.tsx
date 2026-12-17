"use client";

import type { DatasetSpec } from "@/lib/api";

export function formatCell(value: unknown, type: string): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") {
    if (type === "integer" || Number.isInteger(value)) return String(value);
    return value.toFixed(2);
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return String(value);
}

export function DataTable({ dataset }: { dataset: DatasetSpec }) {
  return (
    <div className="overflow-x-auto rounded-lg border border-border bg-card">
      <table className="w-full border-collapse text-left text-sm">
        <thead>
          <tr className="border-b border-border bg-secondary">
            {dataset.columns.map((col) => (
              <th
                key={col.key}
                className="px-3 py-2 text-xs font-semibold text-foreground whitespace-nowrap"
              >
                {col.label}
                {col.unit ? ` (${col.unit})` : ""}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {dataset.rows.map((row, idx) => (
            <tr
              key={idx}
              className="border-b border-border/60 last:border-b-0 hover:bg-secondary/60"
            >
              {dataset.columns.map((col) => {
                const isNumeric =
                  col.type === "number" || col.type === "integer";
                return (
                  <td
                    key={col.key}
                    className={`px-3 py-2 whitespace-nowrap ${
                      isNumeric ? "tabular-nums text-right" : "text-left"
                    }`}
                  >
                    {formatCell(row[col.key], col.type)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
