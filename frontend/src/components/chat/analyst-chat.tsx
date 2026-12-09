"use client";

import { useMemo, useRef, useState } from "react";
import {
  AssistantRuntimeProvider,
  makeAssistantToolUI,
  useLocalRuntime,
  type ChatModelAdapter,
  type ChatModelRunResult,
} from "@assistant-ui/react";
import { Thread } from "@/components/thread.aui";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  createConversation,
  streamConversationTurn,
  type ChartSpec,
  type DatasetSpec,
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

const VisualResponseToolUI = makeAssistantToolUI<VisualToolArgs, unknown>({
  toolName: "visual_response",
  render: ({ args }) => {
    const charts = args?.charts ?? [];
    const datasets = args?.datasets ?? [];
    const datasetMap = new Map(datasets.map((ds) => [ds.id, ds]));
    if (!charts.length) return null;

    return (
      <div className="my-2 flex flex-col gap-3">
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
}: SqlToolArgs) {
  const [open, setOpen] = useState(false);

  return (
    <div className="my-1.5 text-xs text-muted-foreground">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="hover:text-primary underline-offset-2 hover:underline transition-colors"
      >
        {open ? "Hide SQL" : `SQL (${rowCount} rows${truncated ? ", capped" : ""})`}
      </button>
      {open && (
        <pre className="mt-1.5 overflow-x-auto rounded-md border border-border bg-card p-2.5 font-mono text-[11px] leading-relaxed text-foreground">
          {sql}
        </pre>
      )}
    </div>
  );
}

const SqlQueryToolUI = makeAssistantToolUI<SqlToolArgs, unknown>({
  toolName: "sql_query",
  render: ({ args }) => {
    if (!args?.sql) return null;
    return (
      <SqlQueryDisclosure
        sql={args.sql}
        rowCount={args.rowCount}
        truncated={args.truncated}
      />
    );
  },
});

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

export function AnalystChat() {
  const conversationIdRef = useRef<string | null>(null);
  const [resetKey, setResetKey] = useState(0);

  const adapter = useMemo<ChatModelAdapter>(
    () => ({
      async *run({ messages, abortSignal }): AsyncGenerator<ChatModelRunResult> {
        const userMessage = extractLastUserText(messages);
        if (!userMessage) {
          yield { content: [{ type: "text", text: "" }] };
          return;
        }

        if (!conversationIdRef.current) {
          const created = await createConversation();
          conversationIdRef.current = created.conversation_id;
        }

        const clientTurnId = crypto.randomUUID();
        const reasoningLines: string[] = [];
        let latestSql = "";

        for await (const ev of streamConversationTurn(
          conversationIdRef.current,
          clientTurnId,
          userMessage,
          abortSignal,
        )) {
          if (ev.event === "progress") {
            if (ev.data.generated_sql) latestSql = ev.data.generated_sql;
            const line = ev.data.detail
              ? `- **${ev.data.label}** — ${ev.data.detail}`
              : `- **${ev.data.label}**`;
            reasoningLines.push(line);
            yield {
              content: [{ type: "reasoning", text: reasoningLines.join("\n") }],
            };
          } else if (ev.event === "response") {
            const finalPayload = ev.data;
            const parts: NonNullable<ChatModelRunResult["content"]>[number][] = [];

            const finalReasoning =
              finalPayload.reasoning_steps.length > 0
                ? finalPayload.reasoning_steps
                    .map((s) => (s.detail ? `- **${s.label}** — ${s.detail}` : `- **${s.label}**`))
                    .join("\n")
                : reasoningLines.join("\n");

            if (finalReasoning) {
              parts.push({ type: "reasoning", text: finalReasoning });
            }

            if (finalPayload.generated_sql || latestSql) {
              const rowCount = finalPayload.datasets[0]?.rows.length ?? 0;
              const truncated = finalPayload.datasets[0]?.provenance.truncated ?? false;
              const sqlArgs: SqlToolArgs = {
                sql: finalPayload.generated_sql ?? latestSql,
                rowCount,
                truncated,
              };
              parts.push({
                type: "tool-call",
                toolCallId: `sql_${finalPayload.turn_id}`,
                toolName: "sql_query",
                args: sqlArgs,
                argsText: JSON.stringify(sqlArgs),
                result: { rowCount },
              });
            }

            if (finalPayload.charts.length > 0 && finalPayload.datasets.length > 0) {
              const visArgs: VisualToolArgs = {
                charts: finalPayload.charts,
                datasets: finalPayload.datasets,
              };
              parts.push({
                type: "tool-call",
                toolCallId: `vis_${finalPayload.turn_id}`,
                toolName: "visual_response",
                args: visArgs,
                argsText: JSON.stringify(visArgs),
                result: { rendered: finalPayload.charts.length },
              });
            }

            parts.push({
              type: "text",
              text: finalPayload.answer_markdown,
            });

            yield { content: parts };
          }
        }
      },
    }),
    [],
  );

  const handleReset = () => {
    conversationIdRef.current = null;
    setResetKey((k) => k + 1);
  };

  return (
    <ChatSession
      key={resetKey}
      adapter={adapter}
      onReset={handleReset}
    />
  );
}

function ChatSession({
  adapter,
  onReset,
}: {
  adapter: ChatModelAdapter;
  onReset: () => void;
}) {
  const runtime = useLocalRuntime(adapter, {
    adapters: {
      suggestion: {
        generate: async () => STARTER_PROMPTS.map((prompt) => ({ prompt })),
      },
    },
  });

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <VisualResponseToolUI />
      <SqlQueryToolUI />
      <div className="h-[calc(100dvh-3.5rem)]">
        <Thread
          components={{
            ComposerExtra: () => (
              <button
                type="button"
                onClick={onReset}
                className="px-1.5 py-1 text-xs text-muted-foreground hover:text-primary transition-colors"
              >
                New chat
              </button>
            ),
          }}
        />
      </div>
    </AssistantRuntimeProvider>
  );
}
