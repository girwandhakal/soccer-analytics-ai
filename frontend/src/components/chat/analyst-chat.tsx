"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import {
  AssistantRuntimeProvider,
  makeAssistantToolUI,
  useLocalRuntime,
  type ChatModelAdapter,
  type ChatModelRunResult,
} from "@assistant-ui/react";
import { CheckIcon, ChevronDownIcon, Loader2Icon, XCircleIcon } from "lucide-react";
import { Thread } from "@/components/thread.aui";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  createConversation,
  streamConversationTurn,
  type ChartSpec,
  type DatasetSpec,
  type JsonScalar,
  type SSEVisualsEvent,
} from "@/lib/api";

type VisualToolArgs = {
  charts: ChartSpec[];
  datasets: DatasetSpec[];
};

type SqlToolArgs = {
  sql: string;
  rowCount: number;
  truncated: boolean;
};

type StageEntry = {
  key: string;
  label: string;
  detail: string;
  phase: "start" | "done";
};

type SqlCallEntry = {
  toolCallId: string;
  args: SqlToolArgs;
  result?: Record<string, JsonScalar>;
  isError?: boolean;
};

const VisualResponseToolUI = makeAssistantToolUI<VisualToolArgs, unknown>({
  toolName: "visual_response",
  render: ({ args }) => {
    const charts = args?.charts ?? [];
    const datasets = args?.datasets ?? [];
    const datasetMap = new Map(datasets.map((ds) => [ds.id, ds]));
    if (!charts.length) return null;

    return (
      <div className="my-2 flex flex-col gap-3 animate-in fade-in slide-in-from-bottom-1 duration-200">
        {charts.map((chart) => {
          const dataset = datasetMap.get(chart.data_source);
          if (!dataset) return null;
          return <ChartRenderer key={chart.id} chart={chart} dataset={dataset} />;
        })}
      </div>
    );
  },
});

function SqlQueryDisclosure({
  sql,
  rowCount,
  truncated,
  running,
  isError,
}: SqlToolArgs & { running: boolean; isError: boolean }) {
  const [open, setOpen] = useState(false);

  return (
    <div className="my-2 text-xs text-muted-foreground">
      <button
        type="button"
        onClick={() => !running && setOpen((prev) => !prev)}
        className="flex items-center gap-1.5 py-1 hover:text-foreground transition-colors"
      >
        {running ? (
          <Loader2Icon className="size-3.5 shrink-0 animate-spin text-primary" />
        ) : isError ? (
          <XCircleIcon className="size-3.5 shrink-0 text-destructive" />
        ) : (
          <CheckIcon className="size-3.5 shrink-0 text-primary" />
        )}
        <span className={running ? "shimmer text-foreground" : ""}>
          {running
            ? "Tool call: Executing SQL"
            : isError
              ? "Tool call: SQL failed"
              : `Tool call: SQL (${rowCount} rows${truncated ? ", capped" : ""})`}
        </span>
        {!running && sql && (
          <ChevronDownIcon
            className={`size-3.5 transition-transform duration-200 ${
              open ? "rotate-0" : "-rotate-90"
            }`}
          />
        )}
      </button>
      {open && sql && (
        <pre className="mt-1 overflow-x-auto rounded-md border border-border bg-card p-2.5 font-mono text-[11px] leading-relaxed text-foreground animate-in fade-in slide-in-from-top-1 duration-150">
          {sql}
        </pre>
      )}
    </div>
  );
}

const SqlQueryToolUI = makeAssistantToolUI<SqlToolArgs, unknown>({
  toolName: "sql_query",
  render: ({ args, status, isError }) => {
    const running = status?.type === "running";
    if (!running && !args?.sql) return null;
    return (
      <SqlQueryDisclosure
        sql={args?.sql ?? ""}
        rowCount={args?.rowCount ?? 0}
        truncated={args?.truncated ?? false}
        running={running}
        isError={Boolean(isError)}
      />
    );
  },
});

const MIN_STAGE_DURATION_MS = 450;

function sleepWithAbort(ms: number, signal?: AbortSignal): Promise<void> {
  if (ms <= 0 || signal?.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    const onAbort = () => {
      clearTimeout(timer);
      resolve();
    };
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

const STARTER_PROMPTS = [
  "Top 10 goal scorers in the 2022 World Cup",
  "Compare Messi and Mbappe's attacking contributions",
  "Which teams underperformed their expected goals the most?",
  "Midfielders with the most progressive passes per 90",
];

function extractLastUserText(
  messages: readonly { role: string; content: readonly { type: string; text?: string }[] }[],
): string {
  for (let i = messages.length - 1; i >= 0; i -= 1) {
    if (messages[i].role === "user") {
      return messages[i].content
        .filter((p) => p.type === "text" && typeof p.text === "string")
        .map((p) => p.text)
        .join("\n")
        .trim();
    }
  }
  return "";
}

function toSqlToolArgs(args?: Record<string, JsonScalar>): SqlToolArgs {
  return {
    sql: String(args?.sql ?? ""),
    rowCount: Number(args?.rowCount ?? 0),
    truncated: Boolean(args?.truncated ?? false),
  };
}

function formatStagesMarkdown(stages: Map<string, StageEntry>): string {
  const lines: string[] = [];
  for (const s of stages.values()) {
    const prefix = s.phase === "start" ? "•" : "✓";
    const suffix = s.phase === "start" ? "..." : "";
    lines.push(
      s.detail
        ? `${prefix} **${s.label}** — ${s.detail}${suffix}`
        : `${prefix} **${s.label}**${suffix}`,
    );
  }
  return lines.join("\n\n");
}

function buildStreamParts(
  stages: Map<string, StageEntry>,
  sqlCalls: Map<string, SqlCallEntry>,
  visuals: SSEVisualsEvent | null,
  answerText: string,
  opts: { reasoningDone: boolean; textDone: boolean },
): NonNullable<ChatModelRunResult["content"]>[number][] {
  const parts: NonNullable<ChatModelRunResult["content"]>[number][] = [];

  if (stages.size > 0) {
    parts.push({
      type: "reasoning",
      text: formatStagesMarkdown(stages),
      status: opts.reasoningDone ? { type: "complete" } : { type: "running" },
    });
  }

  for (const call of sqlCalls.values()) {
    parts.push({
      type: "tool-call",
      toolCallId: call.toolCallId,
      toolName: "sql_query",
      args: call.args,
      argsText: JSON.stringify(call.args),
      ...(call.result !== undefined ? { result: call.result } : {}),
      ...(call.isError ? { isError: true } : {}),
    });
  }

  if (visuals && visuals.charts.length > 0 && visuals.datasets.length > 0) {
    const visArgs: VisualToolArgs = {
      charts: visuals.charts,
      datasets: visuals.datasets,
    };
    parts.push({
      type: "tool-call",
      toolCallId: "visual_response_001",
      toolName: "visual_response",
      args: visArgs,
      argsText: JSON.stringify(visArgs),
      result: { rendered: visuals.charts.length },
    });
  }

  if (answerText) {
    parts.push({
      type: "text",
      text: answerText,
      status: opts.textDone ? { type: "complete" } : { type: "running" },
    });
  }

  return parts;
}

export function AnalystChat() {
  const conversationIdRef = useRef<string | null>(null);
  const [resetKey, setResetKey] = useState(0);
  const [liveStage, setLiveStage] = useState<string | null>(null);

  const adapter = useMemo<ChatModelAdapter>(
    () => ({
      async *run({ messages, abortSignal }): AsyncGenerator<ChatModelRunResult> {
        const userMessage = extractLastUserText(messages);
        if (!userMessage) {
          yield { content: [{ type: "text", text: "" }] };
          return;
        }

        setLiveStage("Resolving entities");

        try {
          if (!conversationIdRef.current) {
            const created = await createConversation();
            conversationIdRef.current = created.conversation_id;
          }

          const clientTurnId = crypto.randomUUID();
          const stages = new Map<string, StageEntry>();
          const sqlCalls = new Map<string, SqlCallEntry>();
          let visuals: SSEVisualsEvent | null = null;
          let answerText = "";
          let reasoningDone = false;
          let stageStartedAt = performance.now();
          let toolStartedAt = 0;

          const waitMinWindow = (startedAt: number) =>
            startedAt > 0
              ? sleepWithAbort(MIN_STAGE_DURATION_MS - (performance.now() - startedAt), abortSignal)
              : Promise.resolve();

          for await (const ev of streamConversationTurn(
            conversationIdRef.current,
            clientTurnId,
            userMessage,
            abortSignal,
          )) {
            if (ev.event === "progress") {
              const stageKey = ev.data.stage || ev.data.node || ev.data.label;
              const phase = ev.data.phase ?? "done";
              if (phase === "start") {
                stageStartedAt = performance.now();
              } else {
                await waitMinWindow(stageStartedAt);
              }
              stages.set(stageKey, {
                key: stageKey,
                label: ev.data.label,
                detail: ev.data.detail,
                phase,
              });
              setLiveStage(ev.data.label);
              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone,
                  textDone: false,
                }),
              };
            } else if (ev.event === "tool_start") {
              toolStartedAt = performance.now();
              setLiveStage("Tool call");
              sqlCalls.set(ev.data.toolCallId, {
                toolCallId: ev.data.toolCallId,
                args: toSqlToolArgs(ev.data.args),
              });
              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone,
                  textDone: false,
                }),
              };
            } else if (ev.event === "tool_result") {
              await waitMinWindow(toolStartedAt);
              toolStartedAt = 0;
              sqlCalls.set(ev.data.toolCallId, {
                toolCallId: ev.data.toolCallId,
                args: toSqlToolArgs(ev.data.args),
                result: ev.data.result ?? { done: true },
                isError: ev.data.isError,
              });
              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone,
                  textDone: false,
                }),
              };
            } else if (ev.event === "visuals") {
              await waitMinWindow(stageStartedAt);
              reasoningDone = true;
              visuals = ev.data;
              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone: true,
                  textDone: false,
                }),
              };
            } else if (ev.event === "answer_start" || ev.event === "text_delta") {
              if (!reasoningDone) {
                await waitMinWindow(stageStartedAt);
                await waitMinWindow(toolStartedAt);
                toolStartedAt = 0;
              }
              reasoningDone = true;
              setLiveStage(null);
              if (ev.event === "text_delta") {
                answerText += ev.data.delta;
              }
              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone: true,
                  textDone: false,
                }),
              };
            } else if (ev.event === "response") {
              const finalPayload = ev.data;
              if (finalPayload.reasoning_steps.length > 0) {
                stages.clear();
                for (const s of finalPayload.reasoning_steps) {
                  stages.set(s.step, {
                    key: s.step,
                    label: s.label,
                    detail: s.detail,
                    phase: "done",
                  });
                }
              }
              if (
                finalPayload.generated_sql &&
                sqlCalls.size === 0
              ) {
                const rowCount = finalPayload.datasets[0]?.rows.length ?? 0;
                const truncated =
                  finalPayload.datasets[0]?.provenance.truncated ?? false;
                sqlCalls.set(`sql_${finalPayload.turn_id}`, {
                  toolCallId: `sql_${finalPayload.turn_id}`,
                  args: {
                    sql: finalPayload.generated_sql,
                    rowCount,
                    truncated,
                  },
                  result: { rowCount },
                });
              }
              if (
                finalPayload.charts.length > 0 &&
                finalPayload.datasets.length > 0
              ) {
                visuals = {
                  charts: finalPayload.charts,
                  datasets: finalPayload.datasets,
                };
              }
              answerText = finalPayload.answer_markdown;

              yield {
                content: buildStreamParts(stages, sqlCalls, visuals, answerText, {
                  reasoningDone: true,
                  textDone: true,
                }),
              };
            }
          }
        } finally {
          setLiveStage(null);
        }
      },
    }),
    [],
  );

  const handleReset = useCallback(() => {
    conversationIdRef.current = null;
    setLiveStage(null);
    setResetKey((k) => k + 1);
  }, []);

  return (
    <ChatSession
      key={resetKey}
      adapter={adapter}
      liveStage={liveStage}
      onReset={handleReset}
    />
  );
}

function ChatSession({
  adapter,
  liveStage,
  onReset,
}: {
  adapter: ChatModelAdapter;
  liveStage: string | null;
  onReset: () => void;
}) {
  const runtime = useLocalRuntime(adapter, {
    adapters: {
      suggestion: {
        generate: async () => STARTER_PROMPTS.map((prompt) => ({ prompt })),
      },
    },
  });

  const ComposerExtra = useCallback(
    () => (
      <button
        type="button"
        onClick={onReset}
        className="px-1.5 py-1 text-xs text-muted-foreground hover:text-primary transition-colors"
      >
        New chat
      </button>
    ),
    [onReset],
  );

  const threadComponents = useMemo(
    () => ({
      liveStage,
      ComposerExtra,
    }),
    [liveStage, ComposerExtra],
  );

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <VisualResponseToolUI />
      <SqlQueryToolUI />
      <div className="h-[calc(100dvh-3.5rem)]">
        <Thread components={threadComponents} />
      </div>
    </AssistantRuntimeProvider>
  );
}
