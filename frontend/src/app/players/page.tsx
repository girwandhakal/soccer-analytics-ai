"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { apiFetch, type Paginated, type PlayerSeasonRow, type TeamSeasonRow } from "@/lib/api";

const PAGE_SIZE = 25;

const SORT_OPTIONS = [
  { value: "goals", label: "Goals" },
  { value: "xg", label: "xG" },
  { value: "assists", label: "Assists" },
  { value: "xa", label: "xA" },
  { value: "goals_per90", label: "Goals / 90" },
  { value: "xg_per90", label: "xG / 90" },
  { value: "progressive_passes", label: "Progressive Passes" },
  { value: "progressive_passes_per90", label: "Prog Passes / 90" },
  { value: "minutes_played", label: "Minutes" },
];

export default function PlayersPage() {
  const [players, setPlayers] = useState<PlayerSeasonRow[]>([]);
  const [total, setTotal] = useState(0);
  const [teams, setTeams] = useState<TeamSeasonRow[]>([]);
  const [q, setQ] = useState("");
  const [role, setRole] = useState("");
  const [teamId, setTeamId] = useState("");
  const [minMinutes, setMinMinutes] = useState("90");
  const [sort, setSort] = useState("goals");
  const [offset, setOffset] = useState(0);
  const [loadedKey, setLoadedKey] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const queryString = (() => {
    const params = new URLSearchParams({
      sort,
      order: "desc",
      limit: String(PAGE_SIZE),
      offset: String(offset),
      min_minutes: minMinutes,
    });
    if (q.trim()) params.set("q", q.trim());
    if (role) params.set("role_bucket", role);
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
    apiFetch<Paginated<PlayerSeasonRow>>(`/api/v1/players?${queryString}`, {
      signal: controller.signal,
    })
      .then((res) => {
        setPlayers(res.items);
        setTotal(res.total);
        setError(null);
        setLoadedKey(queryString);
      })
      .catch((err) => {
        if (err instanceof Error && err.name === "AbortError") return;
        setError(err instanceof Error ? err.message : "Failed to load players");
        setLoadedKey(queryString);
      });

    return () => controller.abort();
  }, [queryString]);

  return (
    <div className="explorer-page">
      <div className="explorer-heading">
        <h1 className="page-title">Players</h1>
        <span className="rounded-full bg-accent px-3 py-1 text-xs text-primary tabular-nums">
          {total} players
        </span>
      </div>

      <div className="explorer-grid">
        <aside className="explorer-filters" aria-label="Filters">
          <input
            type="search"
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            placeholder="Search player or team"
            aria-label="Search player or team"
            className="explorer-control"
          />
          <select
            value={role}
            onChange={(e) => {
              setRole(e.target.value);
              setOffset(0);
            }}
            className="explorer-control"
            aria-label="Role"
          >
            <option value="">All roles</option>
            <option value="GK">GK</option>
            <option value="DF">DF</option>
            <option value="MF">MF</option>
            <option value="FW">FW</option>
          </select>
          <select
            value={teamId}
            onChange={(e) => {
              setTeamId(e.target.value);
              setOffset(0);
            }}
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
          <select
            value={minMinutes}
            onChange={(e) => {
              setMinMinutes(e.target.value);
              setOffset(0);
            }}
            className="explorer-control"
            aria-label="Minimum minutes"
          >
            <option value="0">Min: 0+</option>
            <option value="90">Min: 90+</option>
            <option value="180">Min: 180+</option>
            <option value="270">Min: 270+</option>
          </select>
          <select
            value={sort}
            onChange={(e) => {
              setSort(e.target.value);
              setOffset(0);
            }}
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

          <div className="explorer-table">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-border text-left text-xs font-medium">
                  <th className="px-3 py-2.5">Player</th>
                  <th className="px-3 py-2.5">Team</th>
                  <th className="px-3 py-2.5">Role</th>
                  <th className="px-3 py-2.5 text-right">Min</th>
                  <th className="px-3 py-2.5 text-right">G</th>
                  <th className="px-3 py-2.5 text-right">A</th>
                  <th className="px-3 py-2.5 text-right">xG</th>
                  <th className="px-3 py-2.5 text-right">xA</th>
                  <th className="px-3 py-2.5 text-right">Prog P</th>
                  <th className="px-3 py-2.5 text-right">G/90</th>
                  <th className="px-3 py-2.5 text-right">xG/90</th>
                </tr>
              </thead>
              <tbody>
                {loading ? (
                  <tr>
                    <td colSpan={11} className="px-3 py-8 text-center text-muted-foreground">
                      Loading...
                    </td>
                  </tr>
                ) : players.length === 0 ? (
                  <tr>
                    <td colSpan={11} className="px-3 py-8 text-center text-muted-foreground">
                      No matching players
                    </td>
                  </tr>
                ) : (
                  players.map((p) => (
                    <tr
                      key={`${p.team_id}-${p.player_id}`}
                      className="border-b border-border/60 last:border-b-0"
                    >
                      <td className="px-3 py-2 font-medium whitespace-nowrap">
                        <Link
                          href={`/players/${p.player_id}`}
                          className="text-foreground hover:text-primary hover:underline underline-offset-2"
                        >
                          {p.player_name}
                        </Link>
                      </td>
                      <td className="px-3 py-2 text-muted-foreground whitespace-nowrap">
                        <Link
                          href={`/teams/${p.team_id}`}
                          className="hover:text-primary hover:underline underline-offset-2"
                        >
                          {p.team_name}
                        </Link>
                      </td>
                      <td className="px-3 py-2 text-muted-foreground">{p.role_bucket ?? "—"}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {Math.round(p.minutes_played)}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums font-medium">{p.goals}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{p.assists}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{p.xg.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{p.xa.toFixed(2)}</td>
                      <td className="px-3 py-2 text-right tabular-nums">{p.progressive_passes}</td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {p.goals_per90 !== null ? p.goals_per90.toFixed(2) : "—"}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums">
                        {p.xg_per90 !== null ? p.xg_per90.toFixed(2) : "—"}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="mt-4 flex items-center justify-between text-xs text-muted-foreground">
            <span className="tabular-nums">
              {total === 0 ? 0 : offset + 1}–{Math.min(offset + PAGE_SIZE, total)} of {total}
            </span>
            <div className="flex gap-2">
              <button
                type="button"
                disabled={offset === 0}
                onClick={() => setOffset((o) => Math.max(0, o - PAGE_SIZE))}
                className="rounded-md border border-border px-3 py-1.5 text-foreground hover:border-primary hover:text-primary disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={offset + PAGE_SIZE >= total}
                onClick={() => setOffset((o) => o + PAGE_SIZE)}
                className="rounded-md border border-border px-3 py-1.5 text-foreground hover:border-primary hover:text-primary disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
