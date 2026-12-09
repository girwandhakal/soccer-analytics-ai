"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  apiFetch,
  type ChartSpec,
  type DatasetSpec,
  type Paginated,
  type TeamSeasonRow,
} from "@/lib/api";

const SORT_OPTIONS = [
  { value: "goals_for", label: "Goals For" },
  { value: "xg", label: "xG" },
  { value: "goals_minus_xg", label: "Goals - xG" },
  { value: "goal_diff", label: "Goal Diff" },
  { value: "avg_possession_share", label: "Possession %" },
  { value: "pass_completion_pct", label: "Pass %" },
  { value: "progressive_passes", label: "Progressive Passes" },
  { value: "team_name", label: "Name" },
];

export default function TeamsPage() {
  const [teams, setTeams] = useState<TeamSeasonRow[]>([]);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("goals_for");
  const [loadedKey, setLoadedKey] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const queryString = (() => {
    const params = new URLSearchParams({
      sort,
      order: sort === "team_name" ? "asc" : "desc",
      limit: "32",
    });
    if (q.trim()) params.set("q", q.trim());
    return params.toString();
  })();

  const loading = loadedKey !== queryString;

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<Paginated<TeamSeasonRow>>(`/api/v1/teams?${queryString}`, {
      signal: controller.signal,
    })
      .then((res) => {
        setTeams(res.items);
        setError(null);
        setLoadedKey(queryString);
      })
      .catch((err) => {
        if (err instanceof Error && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Failed to load teams");
        setLoadedKey(queryString);
      });

    return () => controller.abort();
  }, [queryString]);

  const { chart, dataset } = useMemo(() => {
    const top10 = teams.slice(0, 10);
    const ds: DatasetSpec = {
      id: "team_xg_top10",
      title: "Goals vs xG (Top 10)",
      columns: [
        { key: "team_name", label: "Team", type: "string" },
        { key: "goals_for", label: "Goals", type: "integer" },
        { key: "xg", label: "xG", type: "number", unit: "xG" },
      ],
      rows: top10.map((t) => ({
        team_name: t.team_name,
        goals_for: t.goals_for,
        xg: Number(t.xg.toFixed(2)),
      })),
      provenance: {
        competition_id: 43,
        season_id: 106,
        metric_catalog_version: "v1.0.0",
        truncated: false,
      },
    };
    const ch: ChartSpec = {
      id: "team_xg_chart",
      type: "bar_chart",
      title: "Goals vs xG",
      data_source: ds.id,
      x_key: "team_name",
      y_key: "goals_for",
      series_keys: ["goals_for", "xg"],
    };
    return { chart: ch, dataset: ds };
  }, [teams]);

  return (
    <div className="explorer-page">
      <div className="explorer-heading">
        <h1 className="page-title">Teams</h1>
        <span className="rounded-full bg-accent px-3 py-1 text-xs text-primary tabular-nums">
          {teams.length} teams
        </span>
      </div>

      <div className="explorer-grid">
        <aside className="explorer-filters" aria-label="Filters">
          <input
            type="search"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Search team"
            aria-label="Search team"
            className="explorer-control"
          />
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value)}
            className="explorer-control"
            aria-label="Sort by"
          >
            {SORT_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                Sort: {opt.label}
              </option>
            ))}
          </select>
        </aside>

        <div className="min-w-0">
          {error && (
            <p className="mb-4 rounded-md border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}

          {teams.length > 0 && (
            <div className="mb-6">
              <ChartRenderer chart={chart} dataset={dataset} />
            </div>
          )}

          <div className="explorer-table">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs font-medium">
                  <th className="px-3 py-2.5">Team</th>
                  <th className="px-3 py-2.5 text-right">MP</th>
                  <th className="px-3 py-2.5 text-right">W</th>
                  <th className="px-3 py-2.5 text-right">D</th>
                  <th className="px-3 py-2.5 text-right">L</th>
                  <th className="px-3 py-2.5 text-right">GF</th>
                  <th className="px-3 py-2.5 text-right">GA</th>
                  <th className="px-3 py-2.5 text-right">GD</th>
                  <th className="px-3 py-2.5 text-right">xG</th>
                  <th className="px-3 py-2.5 text-right">G-xG</th>
                  <th className="px-3 py-2.5 text-right">Poss%</th>
                  <th className="px-3 py-2.5 text-right">Pass%</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={12} className="px-3 py-8 text-center text-muted-foreground">
                      Loading...
                    </td>
                  </tr>
                ) : (
                  teams.map((t) => (
                    <tr
                      key={t.team_id}
                      className="border-b border-border/60 last:border-b-0"
                    >
                      <td className="px-3 py-2 font-medium whitespace-nowrap">
                        <Link
                          href={`/teams/${t.team_id}`}
                          className="text-foreground hover:text-primary hover:underline underline-offset-2"
                        >
                          {t.team_name}
                        </Link>
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.matches_played}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.wins}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.draws}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.losses}</td>
                      <td className="px-3 py-2 text-right tabular-nums font-medium">{t.goals_for}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.goals_against}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.goal_diff}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.xg.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{t.goals_minus_xg.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {t.avg_possession_share !== null ? `${t.avg_possession_share.toFixed(1)}%` : "—"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {t.pass_completion_pct !== null ? `${t.pass_completion_pct.toFixed(1)}%` : "—"}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
