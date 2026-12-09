"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import {
  apiFetch,
  type MatchDetail,
  type MatchEventRow,
  type Paginated,
} from "@/lib/api";

const EVENT_PAGE_SIZE = 50;

export default function MatchDetailPage() {
  const { id } = useParams<{ id: string }>();
  const [data, setData] = useState<MatchDetail | null>(null);
  const [events, setEvents] = useState<MatchEventRow[]>([]);
  const [eventTotal, setEventTotal] = useState(0);
  const [period, setPeriod] = useState("");
  const [eventOffset, setEventOffset] = useState(0);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiFetch<MatchDetail>(`/api/v1/matches/${id}`)
      .then(setData)
      .catch((err) => setError(err instanceof Error ? err.message : "Failed to load match"));
  }, [id]);

  useEffect(() => {
    const params = new URLSearchParams({
      limit: String(EVENT_PAGE_SIZE),
      offset: String(eventOffset),
    });
    if (period) params.set("period", period);

    apiFetch<Paginated<MatchEventRow>>(`/api/v1/matches/${id}/events?${params.toString()}`)
      .then((res) => {
        setEvents(res.items);
        setEventTotal(res.total);
      })
      .catch(() => {});
  }, [id, period, eventOffset]);

  if (error) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
        <Link href="/matches" className="text-sm text-primary hover:underline">
          ← Matches
        </Link>
        <p className="mt-4 text-sm text-destructive">{error}</p>
      </div>
    );
  }

  if (!data) {
    return (
      <div className="mx-auto max-w-6xl px-4 py-8 text-sm text-muted-foreground sm:px-6">
        Loading...
      </div>
    );
  }

  const m = data.match;
  const homeStats = data.team_stats.find((t) => t.side === "home");
  const awayStats = data.team_stats.find((t) => t.side === "away");
  const homeLineup = data.lineups.filter((l) => l.team_id === m.home_team_id);
  const awayLineup = data.lineups.filter((l) => l.team_id === m.away_team_id);

  const statRows =
    homeStats && awayStats
      ? [
          { label: "xG", home: homeStats.xg.toFixed(2), away: awayStats.xg.toFixed(2) },
          { label: "Shots", home: homeStats.shots, away: awayStats.shots },
          { label: "On Target", home: homeStats.shots_on_target, away: awayStats.shots_on_target },
          {
            label: "Possession",
            home:
              homeStats.possession_events_share !== null
                ? `${homeStats.possession_events_share.toFixed(1)}%`
                : "—",
            away:
              awayStats.possession_events_share !== null
                ? `${awayStats.possession_events_share.toFixed(1)}%`
                : "—",
          },
          {
            label: "Pass %",
            home:
              homeStats.pass_completion_pct !== null
                ? `${homeStats.pass_completion_pct.toFixed(1)}%`
                : "—",
            away:
              awayStats.pass_completion_pct !== null
                ? `${awayStats.pass_completion_pct.toFixed(1)}%`
                : "—",
          },
          {
            label: "Prog Passes",
            home: homeStats.progressive_passes,
            away: awayStats.progressive_passes,
          },
          { label: "Pressures", home: homeStats.pressures, away: awayStats.pressures },
        ]
      : [];

  return (
    <div className="mx-auto max-w-6xl px-4 py-8 sm:px-6">
      <Link href="/matches" className="text-xs text-muted-foreground hover:text-primary">
        ← Matches
      </Link>

      <div className="mt-3 mb-8 border-b border-border pb-5">
        <div className="mb-1 text-xs text-muted-foreground">
          {m.stage_name} · {m.match_date}
          {m.stadium_name ? ` · ${m.stadium_name}` : ""}
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">
          <Link href={`/teams/${m.home_team_id}`} className="hover:text-primary">
            {m.home_team_name}
          </Link>{" "}
          <span className="mx-2 text-primary tabular-nums">
            {m.home_score} – {m.away_score}
          </span>{" "}
          <Link href={`/teams/${m.away_team_id}`} className="hover:text-primary">
            {m.away_team_name}
          </Link>
        </h1>
      </div>

      {statRows.length > 0 && (
        <section className="mb-8">
          <h2 className="mb-3 text-sm font-medium text-muted-foreground">Team Stats</h2>
          <div className="rounded-md border border-border">
            <table className="w-full border-collapse text-sm">
              <thead>
                <tr className="border-b border-border bg-card text-xs font-medium text-muted-foreground">
                  <th className="px-4 py-2 text-right">{m.home_team_name}</th>
                  <th className="px-4 py-2 text-center">Metric</th>
                  <th className="px-4 py-2 text-left">{m.away_team_name}</th>
                </tr>
              </thead>
              <tbody>
                {statRows.map((row) => (
                  <tr key={row.label} className="border-b border-border/60 last:border-b-0">
                    <td className="px-4 py-2 text-right font-medium tabular-nums">{row.home}</td>
                    <td className="px-4 py-2 text-center text-xs text-muted-foreground">
                      {row.label}
                    </td>
                    <td className="px-4 py-2 text-left font-medium tabular-nums">{row.away}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="mb-8 grid grid-cols-1 gap-6 lg:grid-cols-2">
        {[
          { title: m.home_team_name, rows: homeLineup },
          { title: m.away_team_name, rows: awayLineup },
        ].map((side) => (
          <div key={side.title}>
            <h2 className="mb-3 text-sm font-medium text-muted-foreground">
              {side.title} Lineup
            </h2>
            <div className="overflow-x-auto rounded-md border border-border">
              <table className="w-full border-collapse text-sm">
                <thead>
                  <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                    <th className="px-3 py-2">#</th>
                    <th className="px-3 py-2">Player</th>
                    <th className="px-3 py-2">Role</th>
                    <th className="px-3 py-2 text-right">Min</th>
                    <th className="px-3 py-2 text-right">G</th>
                    <th className="px-3 py-2 text-right">xG</th>
                  </tr>
                </thead>
                <tbody>
                  {side.rows.map((p) => (
                    <tr key={p.player_id} className="border-b border-border/60 last:border-b-0">
                      <td className="px-3 py-1.5 text-muted-foreground tabular-nums">
                        {p.jersey_number}
                      </td>
                      <td className="px-3 py-1.5 font-medium">
                        <Link href={`/players/${p.player_id}`} className="hover:text-primary hover:underline">
                          {p.player_name}
                        </Link>
                      </td>
                      <td className="px-3 py-1.5 text-muted-foreground">{p.role_bucket ?? "—"}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">
                        {Math.round(p.minutes_played)}
                      </td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{p.goals}</td>
                      <td className="px-3 py-1.5 text-right tabular-nums">{p.xg.toFixed(2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </section>

      <section className="mb-8">
        <h2 className="mb-3 text-sm font-medium text-muted-foreground">
          Shots ({data.shots.length})
        </h2>
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                <th className="px-3 py-2">Min</th>
                <th className="px-3 py-2">Team</th>
                <th className="px-3 py-2">Player</th>
                <th className="px-3 py-2">Outcome</th>
                <th className="px-3 py-2 text-right">xG</th>
              </tr>
            </thead>
            <tbody>
              {data.shots.map((s) => (
                <tr key={s.event_id} className="border-b border-border/60 last:border-b-0">
                  <td className="px-3 py-1.5 tabular-nums text-muted-foreground">
                    {s.minute}&apos;
                  </td>
                  <td className="px-3 py-1.5 text-muted-foreground">{s.team_name}</td>
                  <td className="px-3 py-1.5 font-medium">
                    <Link href={`/players/${s.player_id}`} className="hover:text-primary hover:underline">
                      {s.player_name}
                    </Link>
                  </td>
                  <td className={`px-3 py-1.5 ${s.is_goal ? "font-semibold text-primary" : ""}`}>
                    {s.outcome_name}
                  </td>
                  <td className="px-3 py-1.5 text-right tabular-nums">
                    {s.statsbomb_xg.toFixed(2)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section>
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 className="text-sm font-medium text-muted-foreground">
            Events ({eventTotal})
          </h2>
          <select
            value={period}
            onChange={(e) => {
              setPeriod(e.target.value);
              setEventOffset(0);
            }}
            className="h-8 rounded-md border border-border bg-background px-2 text-xs outline-none focus:border-primary"
            aria-label="Period"
          >
            <option value="">All periods</option>
            <option value="1">1st Half</option>
            <option value="2">2nd Half</option>
            <option value="3">ET 1</option>
            <option value="4">ET 2</option>
            <option value="5">Penalties</option>
          </select>
        </div>

        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full border-collapse text-sm">
            <thead>
              <tr className="border-b border-border bg-card text-left text-xs font-medium text-muted-foreground">
                <th className="px-3 py-2">Time</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Team</th>
                <th className="px-3 py-2">Player</th>
              </tr>
            </thead>
            <tbody>
              {events.map((ev) => (
                <tr key={ev.event_id} className="border-b border-border/60 last:border-b-0">
                  <td className="px-3 py-1.5 tabular-nums text-muted-foreground">
                    P{ev.period} · {ev.minute}:{String(ev.second).padStart(2, "0")}
                  </td>
                  <td className="px-3 py-1.5 font-medium">{ev.type_name}</td>
                  <td className="px-3 py-1.5 text-muted-foreground">{ev.team_name}</td>
                  <td className="px-3 py-1.5">{ev.player_name ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
          <span className="tabular-nums">
            {eventTotal === 0 ? 0 : eventOffset + 1}–{Math.min(eventOffset + EVENT_PAGE_SIZE, eventTotal)} of {eventTotal}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              disabled={eventOffset === 0}
              onClick={() => setEventOffset((o) => Math.max(0, o - EVENT_PAGE_SIZE))}
              className="rounded-md border border-border px-3 py-1 text-foreground hover:border-primary hover:text-primary disabled:opacity-40"
            >
              Previous
            </button>
            <button
              type="button"
              disabled={eventOffset + EVENT_PAGE_SIZE >= eventTotal}
              onClick={() => setEventOffset((o) => o + EVENT_PAGE_SIZE)}
              className="rounded-md border border-border px-3 py-1 text-foreground hover:border-primary hover:text-primary disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
