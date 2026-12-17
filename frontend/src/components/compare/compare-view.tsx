"use client";

import { useEffect, useMemo, useState } from "react";
import { ArrowLeftRight } from "lucide-react";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  fetchComparisonEntities, runComparison, type ComparisonEntities, type ComparisonMode,
  type ComparisonResponse, type StageScope,
} from "@/lib/api";
import { cn } from "@/lib/utils";

type Option = { id: number; name: string; label: string; role: string | null };
const normalize = (s: string) => s.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
const button = "rounded-md border px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary";

function Pills<T extends string>({ label, value, options, onChange }: {
  label: string; value: T; options: { value: T; label: string }[]; onChange: (value: T) => void;
}) {
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-xs font-semibold text-muted-foreground">{label}</legend>
      <div className="flex flex-wrap gap-1">
        {options.map((option) => (
          <button key={option.value} type="button" aria-pressed={value === option.value}
            className={cn(button, value === option.value
              ? "border-primary bg-primary text-primary-foreground"
              : "border-border bg-card text-foreground hover:border-primary")}
            onClick={() => onChange(option.value)}>{option.label}</button>
        ))}
      </div>
    </fieldset>
  );
}

function EntityPicker({ label, options, id, onChange, color }: {
  label: string; options: Option[]; id: number | null; onChange: (id: number | null) => void; color: string;
}) {
  const selected = options.find((o) => o.id === id);
  const [draft, setDraft] = useState("");
  useEffect(() => { if (selected) setDraft(selected.label); }, [selected]);
  const listId = label.replace(" ", "-");
  return (
    <label className="min-w-0 space-y-1.5">
      <span className="flex items-center gap-2 text-xs font-semibold text-muted-foreground">
        <span className="size-2 rounded-full" style={{ background: color }} />{label}
      </span>
      <input list={listId} value={draft} placeholder="Search names" autoComplete="off"
        className="w-full rounded-lg border border-input bg-card px-3 py-2.5 text-sm text-foreground outline-none focus:border-primary focus:ring-2 focus:ring-primary/20"
        onChange={(event) => {
          const value = event.target.value;
          setDraft(value);
          onChange(options.find((o) => o.label === value)?.id ?? null);
        }} />
      <datalist id={listId}>{options.map((o) => <option key={o.id} value={o.label} />)}</datalist>
    </label>
  );
}

function preset(options: Option[], names: string[]): [number | null, number | null] {
  return names.map((name) => options.find((o) => normalize(o.name).includes(normalize(name)))?.id ?? null) as [number | null, number | null];
}

export function DeltaKpiGrid({ result }: { result: ComparisonResponse }) {
  return (
    <section aria-label="Metric differences" className="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-7">
      {result.deltas.map((metric) => {
        const delta = metric.delta;
        const advantage = delta === null || delta === 0 ? "#64748b" : delta > 0 ? "#0f766e" : "#e11d48";
        return (
          <div key={metric.key} className="rounded-lg border border-border bg-card p-3">
            <div className="min-h-8 text-xs font-semibold text-muted-foreground">{metric.label}</div>
            <div className="mt-1 text-xl font-bold tabular-nums" style={{ color: advantage }}>
              {delta === null ? "—" : (delta > 0 ? "+" : "") + delta.toFixed(2)}
            </div>
            <div className="text-[11px] text-muted-foreground">{metric.unit} difference</div>
            <div className="mt-2 flex justify-between gap-1 border-t border-border pt-1.5 text-xs tabular-nums">
              <span className="text-[#0f766e]">{metric.value_a?.toFixed(2) ?? "—"}</span>
              <span className="text-[#e11d48]">{metric.value_b?.toFixed(2) ?? "—"}</span>
            </div>
          </div>
        );
      })}
    </section>
  );
}

export function CompareView() {
  const [entities, setEntities] = useState<ComparisonEntities | null>(null);
  const [mode, setMode] = useState<ComparisonMode>("player");
  const [a, setA] = useState<number | null>(null);
  const [b, setB] = useState<number | null>(null);
  const [stage, setStage] = useState<StageScope>("all");
  const [role, setRole] = useState<"same" | "all">("same");
  const [minutes, setMinutes] = useState("180");
  const [profile, setProfile] = useState<"radar" | "pizza">("radar");
  const [result, setResult] = useState<ComparisonResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const options = useMemo<Option[]>(() => mode === "player"
    ? (entities?.players ?? []).map((p) => ({
      id: p.player_id, name: p.player_name, label: p.player_name + " (" + p.team_name + ")", role: p.role_bucket,
    }))
    : (entities?.teams ?? []).map((t) => ({
      id: t.team_id, name: t.team_name, label: t.team_name, role: null,
    })), [entities, mode]);

  useEffect(() => {
    const controller = new AbortController();
    fetchComparisonEntities("", controller.signal).then((data) => {
      setEntities(data);
      const players = data.players.map((p) => ({ id: p.player_id, name: p.player_name, label: p.player_name, role: p.role_bucket }));
      const [first, second] = preset(players, ["Messi", "Mbappé"]);
      setA(first); setB(second);
    }).catch((err: Error) => { if (err.name !== "AbortError") setError(err.message); });
    return () => controller.abort();
  }, []);

  const roleBucket = mode === "player" && role === "same" ? options.find((o) => o.id === a)?.role ?? null : null;
  useEffect(() => {
    if (!a || !b || a === b) { setResult(null); setLoading(false); return; }
    const controller = new AbortController();
    setLoading(true); setError(null);
    runComparison({ mode, entity_a_id: a, entity_b_id: b, stage_scope: stage,
      role_bucket: roleBucket, min_minutes: mode === "player" ? Number(minutes) : 0 }, controller.signal)
      .then(setResult)
      .catch((err: Error) => { if (err.name !== "AbortError") { setError(err.message); setResult(null); } })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [a, b, mode, stage, roleBucket, minutes]);

  const chooseMode = (next: ComparisonMode) => {
    if (next === mode) return;
    setMode(next);
    const choices: Option[] = next === "player"
      ? (entities?.players ?? []).map((p) => ({ id: p.player_id, name: p.player_name, label: p.player_name, role: p.role_bucket }))
      : (entities?.teams ?? []).map((t) => ({ id: t.team_id, name: t.team_name, label: t.team_name, role: null }));
    const [first, second] = preset(choices, next === "player" ? ["Messi", "Mbappé"] : ["France", "Argentina"]);
    setA(first); setB(second);
  };
  const choosePreset = () => {
    const [first, second] = preset(options, mode === "player" ? ["Messi", "Mbappé"] : ["France", "Argentina"]);
    setA(first); setB(second);
  };

  return (
    <main className="h-full overflow-y-auto bg-background px-4 pb-10 pt-16 sm:px-8">
      <div className="mx-auto max-w-[1440px] space-y-5">
        <header className="flex items-center gap-3 border-b border-border pb-4">
          <div className="flex size-10 items-center justify-center rounded-lg bg-primary text-primary-foreground">
            <ArrowLeftRight className="size-5" aria-hidden="true" />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight">Comparison workbench</h1>
            <p className="text-sm text-muted-foreground">2022 World Cup · Head to head analysis</p>
          </div>
        </header>

        <section className="space-y-4 rounded-xl border border-border bg-card p-4 sm:p-5" aria-label="Comparison settings">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <Pills label="Compare" value={mode} onChange={chooseMode}
              options={[{ value: "player", label: "Players" }, { value: "team", label: "Teams" }]} />
            <button type="button" onClick={choosePreset} className={cn(button, "border-border hover:border-primary")}>
              {mode === "player" ? "Messi vs Mbappé" : "France vs Argentina"}
            </button>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <EntityPicker key={mode + "a"} label="Entity A" options={options} id={a} onChange={setA} color="#0f766e" />
            <EntityPicker key={mode + "b"} label="Entity B" options={options} id={b} onChange={setB} color="#e11d48" />
          </div>
          <div className="flex flex-wrap gap-x-7 gap-y-4 border-t border-border pt-4">
            <Pills label="Stage" value={stage} onChange={setStage}
              options={[{ value: "all", label: "All" }, { value: "group", label: "Group" }, { value: "knockout", label: "Knockout" }]} />
            {mode === "player" && <>
              <Pills label="Benchmark cohort" value={role} onChange={setRole}
                options={[{ value: "same", label: "Same Role" }, { value: "all", label: "All Roles" }]} />
              <Pills label="Min minutes" value={minutes} onChange={setMinutes}
                options={["90", "180", "270"].map((v) => ({ value: v, label: v + "'" }))} />
            </>}
          </div>
        </section>

        {error && <p role="alert" className="rounded-lg border border-destructive p-3 text-sm text-destructive">{error}</p>}
        <div aria-live="polite">
          {loading && <p className="text-sm text-muted-foreground">Updating comparison…</p>}
          {!loading && !result && !error && <p className="text-sm text-muted-foreground">Choose two different entities to compare.</p>}
          {!loading && result && <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-bold">Metric differences</h2>
              <span className="rounded-full bg-secondary px-3 py-1 text-xs text-muted-foreground">
                Cohort: {result.cohort_label} · n = {result.cohort_size}
              </span>
            </div>
            <div className="flex flex-wrap gap-4 text-xs font-semibold">
              <span className="text-[#0f766e]">● {result.entity_a.entity_name}</span>
              <span className="text-[#e11d48]">● {result.entity_b.entity_name}</span>
            </div>
            <DeltaKpiGrid result={result} />
            <Pills label="Profile chart" value={profile} onChange={setProfile}
              options={[{ value: "radar", label: "Radar" }, { value: "pizza", label: "Pizza" }]} />
            <div className="grid gap-x-4 md:grid-cols-2">
              {result.charts.map((chart) => {
                const dataset = result.datasets.find((ds) => ds.id === chart.data_source);
                const secondary = result.datasets.find((ds) => ds.id === chart.secondary_data_source);
                const displayChart = chart.type === "radar_chart" && profile === "pizza"
                  ? { ...chart, type: "pizza_chart" as const, title: "Percentile pizza" } : chart;
                return dataset && <div key={chart.id} className={chart.type === "dual_shot_map" ? "md:col-span-2" : ""}>
                  <ChartRenderer chart={displayChart} dataset={dataset} secondaryDataset={secondary} />
                </div>;
              })}
            </div>
          </div>}
        </div>
      </div>
    </main>
  );
}
