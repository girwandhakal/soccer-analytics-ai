"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  apiFetch,
  type MatchListRow,
  type Paginated,
  type TeamSeasonRow,
} from "@/lib/api";

const STAGES = [
  "Group Stage",
  "Round of 16",
  "Quarter-finals",
  "Semi-finals",
  "3rd Place Final",
  "Final",
];

export default function MatchesPage() {
  const [matches, setMatches] = useState<MatchListRow[]>([]);
  const [teams, setTeams] = useState<TeamSeasonRow[]>([]);
  const [stage, setStage] = useState("");
  const [teamId, setTeamId] = useState("");
  const [loadedKey, setLoadedKey] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const queryString = (() => {
    const params = new URLSearchParams({ limit: "64" });
    if (stage) params.set("stage_name", stage);
    if (teamId) params.set("team_id", teamId);
    return params.toString();
  })();

  const loading = loadedKey !== queryString;

  useEffect(() => {
    apiFetch<Paginated<TeamSeasonRow>>("/api/v1/teams?sort=team_name&order=asc&limit=32")
      .then((res) => setTeams(res.items))
      .catch(() => {});
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    apiFetch<Paginated<MatchListRow>>(`/api/v1/matches?${queryString}`, {
      signal: controller.signal,
    })
      .then((res) => {
        setMatches(res.items);
        setError(null);
        setLoadedKey(queryString);
      })
      .catch((err) => {
        if (err instanceof Error && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Failed to load matches");
        setLoadedKey(queryString);
      });

    return () => controller.abort();
  }, [queryString]);

  return (
    <div className="explorer-page">
      <div className="explorer-heading">
        <h1 className="page-title">Matches</h1>
        <span className="rounded-full bg-accent px-3 py-1 text-xs text-primary tabular-nums">
          {matches.length} matches
        </span>
      </div>

      <div className="explorer-grid">
        <aside className="explorer-filters" aria-label="Filters">
          <select
            value={stage}
            onChange={(e) => setStage(e.target.value)}
            className="explorer-control"
            aria-label="Stage"
          >
            <option value="">All stages</option>
            {STAGES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>

          <select
            value={teamId}
            onChange={(e) => setTeamId(e.target.value)}
            className="explorer-control"
            aria-label="Team"
          >
            <option value="">All teams</option>
            {teams.map((t) => (
              <option key={t.team_id} value={t.team_id}>
                {t.team_name}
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

          {loading ? (
            <p className="py-8 text-sm text-muted-foreground">Loading...</p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {matches.map((m) => (
                <Link
                  key={m.match_id}
                  href={`/matches/${m.match_id}`}
                  className="fixture"
                >
                  <div className="mb-2 flex items-center justify-between text-xs text-muted-foreground">
                    <span>{m.stage_name}</span>
                    <span className="tabular-nums">{m.match_date}</span>
                  </div>
                  <div className="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2 text-sm font-semibold">
                    <span className="wrap-break-word">{m.home_team_name}</span>
                    <span className="rounded-md bg-primary px-2.5 py-1.5 font-semibold text-primary-foreground tabular-nums">
                      {m.home_score} – {m.away_score}
                    </span>
                    <span className="text-right wrap-break-word">{m.away_team_name}</span>
                  </div>
                  {m.home_xg !== null && m.away_xg !== null && (
                    <div className="mt-3 flex items-center justify-between gap-2 border-t border-border pt-2 text-xs text-muted-foreground tabular-nums">
                      <span className="shrink-0">xG {m.home_xg.toFixed(2)}</span>
                      <span className="text-center">{m.stadium_name}</span>
                      <span className="shrink-0">xG {m.away_xg.toFixed(2)}</span>
                    </div>
                  )}
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
