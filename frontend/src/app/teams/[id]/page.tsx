"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { apiFetch, type TeamDetail } from "@/lib/api";

export default function TeamDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<TeamDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<TeamDetail>(`/api/v1/teams/${id}`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load team"));
  }, [id]);

  if (error) {
    return (
      <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        <Link href="/teams" className="text-sm text-primary hover:underline">
          ← Teams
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

  const t = data.team;

  return (
    <div className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
      <Link href="/teams" className="text-xs text-muted-foreground hover:text-primary">
        ← Teams
      </Link>

      <div className="mt-3 mb-6 border-b border-border pb-4">
        <h1 className="text-2xl font-semibold tracking-tight">{t.team_name}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {t.matches_played} matches · {t.wins}W {t.draws}D {t.losses}L
        </p>
      </div>

      <div className="mb-8 grid grid-cols-2 gap-3 sm:grid-cols-6">
        {[
          { label: "Goals For", value: t.goals_for },
          { label: "Goals Against", value: t.goals_against },
          { label: "xG", value: t.xg.toFixed(2) },
          { label: "Goals - xG", value: t.goals_minus_xg.toFixed(2) },
          {
            label: "Possession",
            value:
              t.avg_possession_share !== null ? `${t.avg_possession_share.toFixed(1)}%` : "—",
          },
          {
            label: "Pass %",
            value:
              t.pass_completion_pct !== null ? `${t.pass_completion_pct.toFixed(1)}%` : "—",
          },
        ].map((stat) => (
          <div key={stat.label} className="rounded-md border border-border bg-card/50 p-3">
            <div className="text-xs text-muted-foreground">{stat.label}</div>
            <div className="mt-1 text-xl font-semibold tabular-nums">{stat.value}</div>
          </div>
        ))}
      </div>

      <section className="mb-8">
        <h2 className="mb-3 text-sm font-medium text-muted-foreground">Matches</h2>
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                <th className="px-3 py-2">Date</th>
                <th className="px-3 py-2">Stage</th>
                <th className="px-3 py-2">Opponent</th>
                <th className="px-3 py-2 text-right">Score</th>
                <th className="px-3 py-2 text-right">xG</th>
                <th className="px-3 py-2 text-right">Shots</th>
                <th className="px-3 py-2 text-right">Poss%</th>
              </tr>
            </thead>
            <tbody>
              {data.matches.map((m) => (
                <tr key={m.match_id} className="border-b border-border/60 last:border-b-0 hover:bg-card/60">
                  <td className="px-3 py-2 tabular-nums text-muted-foreground">{m.match_date}</td>
                  <td className="px-3 py-2 text-muted-foreground">{m.stage_name}</td>
                  <td className="px-3 py-2">
                    <Link href={`/matches/${m.match_id}`} className="font-medium hover:text-primary hover:underline">
                      {m.side === "home" ? "vs" : "@"} {m.opponent_team_name}
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums font-medium">
                    {m.goals_for}–{m.goals_against}
                  </td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.xg.toFixed(2)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{m.shots}</td>
                  <td className="px-3 py-2 text-right tabular-nums">
                    {m.possession_events_share !== null
                      ? `${m.possession_events_share.toFixed(1)}%`
                      : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <h2 className="mb-3 text-sm font-medium text-muted-foreground">Squad</h2>
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                <th className="px-3 py-2">Player</th>
                <th className="px-3 py-2">Role</th>
                <th className="px-3 py-2 text-right">MP</th>
                <th className="px-3 py-2 text-right">Min</th>
                <th className="px-3 py-2 text-right">G</th>
                <th className="px-3 py-2 text-right">A</th>
                <th className="px-3 py-2 text-right">xG</th>
                <th className="px-3 py-2 text-right">Prog P</th>
              </tr>
            </thead>
            <tbody>
              {data.squad.map((p) => (
                <tr key={p.player_id} className="border-b border-border/60 last:border-b-0 hover:bg-card/60">
                  <td className="px-3 py-2 font-medium">
                    <Link href={`/players/${p.player_id}`} className="hover:text-primary hover:underline">
                      {p.player_name}
                    </Link>
                  </td>
                  <td className="px-3 py-2 text-muted-foreground">{p.role_bucket ?? "—"}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.matches_played}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{Math.round(p.minutes_played)}</td>
                  <td className="px-3 py-2 text-right tabular-nums font-medium">{p.goals}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.assists}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.xg.toFixed(2)}</td>
                  <td className="px-3 py-2 text-right tabular-nums">{p.progressive_passes}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
