"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, type PlayerDetail } from "@/lib/api";

export default function PlayerDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<PlayerDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<PlayerDetail>(`/api/v1/players/${id}`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load player"));
  }, [id]);

  if (error) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        <Link href="/players" className="text-sm text-primary hover:underline">
          ← Players
        </Link>
        <p className="mt-4 text-sm text-destructive">{error}</p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-8 text-sm text-muted-foreground sm:px-6">
        Loading...
      </div>
    );
  }

  const season = data.season_stats[0];
  const percentiles = season
    ? [
        { label: "xG / 90", value: season.xg_per90_pct_rank },
        { label: "npxG / 90", value: season.npxg_per90_pct_rank },
        { label: "xA / 90", value: season.xa_per90_pct_rank },
        { label: "Progressive Passes / 90", value: season.progressive_passes_per90_pct_rank },
        { label: "Tackles + Interceptions / 90", value: season.tackles_interceptions_per90_pct_rank },
      ]
    : [];

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <Link href="/players" className="text-xs text-muted-foreground hover:text-primary">
        ← Players
      </Link>

      <div className="mt-3 mb-6 border-b border-border pb-4">
        <h1 className="text-2xl font-semibold tracking-tight">{data.player.player_name}</h1>
        {season && (
          <p className="mt-1 text-sm text-muted-foreground">
            <Link href={`/teams/${season.team_id}`} className="hover:text-primary hover:underline">
              {season.team_name}
            </Link>
            {season.role_bucket ? ` · ${season.role_bucket}` : ""}
            {` · ${season.matches_played} matches · ${Math.round(season.minutes_played)} min`}
          </p>
        )}
      </div>

      {season && (
        <>
          <div className="mb-8 grid grid-cols-2 gap-3 sm:grid-cols-6">
            {[
              { label: "Goals", value: season.goals },
              { label: "Assists", value: season.assists },
              { label: "xG", value: season.xg.toFixed(2) },
              { label: "xA", value: season.xa.toFixed(2) },
              { label: "Prog Passes", value: season.progressive_passes },
              {
                label: "Pass %",
                value:
                  season.pass_completion_pct !== null
                    ? `${season.pass_completion_pct.toFixed(1)}%`
                    : "—",
              },
            ].map((stat) => (
              <div key={stat.label} className="rounded-md border border-border bg-card/50 p-3">
                <div className="text-xs text-muted-foreground">{stat.label}</div>
                <div className="mt-1 text-xl font-semibold tabular-nums">{stat.value}</div>
              </div>
            ))}
          </div>

          <section className="mb-8">
            <h2 className="mb-3 text-sm font-medium text-muted-foreground">
              Positional Percentiles ({season.role_bucket ?? "All"})
            </h2>
            <div className="space-y-2.5 rounded-md border border-border p-4">
              {percentiles.map((item) => {
                const pct = item.value !== null ? Math.round(item.value * 100) : null;
                return (
                  <div key={item.label} className="grid grid-cols-[12rem_1fr_3rem] items-center gap-3 text-sm">
                    <span className="text-muted-foreground">{item.label}</span>
                    <div className="h-2 w-full rounded-sm bg-muted">
                      <div
                        className="h-2 rounded-sm bg-primary"
                        style={{ width: `${pct ?? 0}%` }}
                      />
                    </div>
                    <span className="text-right text-xs tabular-nums">
                      {pct !== null ? `${pct}` : "—"}
                    </span>
                  </div>
                );
              })}
            </div>
          </section>
        </>
      )}

      <section>
        <h2 className="mb-3 text-sm font-medium text-muted-foreground">Matches</h2>
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2">Stage</th>
                <th className="px-3 py-2">Fixture</th>
                <th className="px-3 py-2 text-right">Min</th>
                <th className="px-3 py-2 text-right">G</th>
                <th className="px-3 py-2 text-right">A</th>
                <th className="px-3 py-2 text-right">Sh</th>
                <th className="px-3 py-2 text-right">xG</th>
                <th className="px-3 py-2 text-right">KP</th>
                <th className="px-3 py-2 text-right">Prog P</th>
              </tr>
            </thead>
            <tbody>
              {data.matches.map((m) => (
                <tr key={m.match_id} className="border-b border-border/60 last:border-b-0 hover:bg-card/60">
                  <td className="px-3 py-2 tabular-nums text-muted-foreground whitespace-nowrap">
                    {m.match_date}
                  </td>
                  <td className="px-3 py-2 text-muted-foreground whitespace-nowrap">
                    {m.stage_name}
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">
                    <Link href={`/matches/${m.match_id}`} className="hover:text-primary hover:underline">
                      {m.home_team_name} {m.home_score}–{m.away_score} {m.away_team_name}
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{Math.round(m.minutes_played)}</td>
                  <td className="px-3 py-2 text-right tabular-nums font-medium">{m.goals}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.assists}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.shots}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.xg.toFixed(2)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.key_passes}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.progressive_passes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
