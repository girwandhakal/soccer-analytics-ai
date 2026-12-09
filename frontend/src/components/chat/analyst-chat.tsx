"use client";

import { useCallback, useMemo, useRef, useState } from "react";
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
  type SSEVisualsEvent,
} from "@/lib/api";

type VisualToolArgs = {
  charts: ChartSpec[];
  datasets: DatasetSpec[];
};

type StageEntry = {
  label: string;
  phase: "start" | "done";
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

function formatStageLabels(stages: Map<string, StageEntry>): string {
  const lines: string[] = [];
  for (const { label, phase } of stages.values()) {
    lines.push(phase === "start" ? `• ${label}...` : `✓ ${label}`);
  }
  return lines.join("\n\n");
}

function buildStreamParts(
  stages: Map<string, StageEntry>,
  visuals: SSEVisualsEvent | null,
  answerText: string,
  opts: { reasoningDone: boolean; textDone: boolean },
): NonNullable<ChatModelRunResult["content"]>[number][] {
  const parts: NonNullable<ChatModelRunResult["content"]>[number][] = [];

  if (stages.size > 0) {
    parts.push({
      type: "reasoning",
      text: formatStageLabels(stages),
      status: opts.reasoningDone ? { type: "complete" } : { type: "running" },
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
          let visuals: SSEVisualsEvent | null = null;
          let answerText = "";
          let reasoningDone = false;
          let stageStartedAt = performance.now();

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
                label: ev.data.label,
                phase,
              });
              setLiveStage(ev.data.label);
              yield {
                content: buildStreamParts(stages, visuals, answerText, {
                  reasoningDone,
                  textDone: false,
                }),
              };
            } else if (ev.event === "visuals") {
              await waitMinWindow(stageStartedAt);
              reasoningDone = true;
              visuals = ev.data;
              yield {
                content: buildStreamParts(stages, visuals, answerText, {
                  reasoningDone: true,
                  textDone: false,
                }),
              };
            } else if (ev.event === "answer_start" || ev.event === "text_delta") {
              if (!reasoningDone) {
                await waitMinWindow(stageStartedAt);
              }
              reasoningDone = true;
              setLiveStage(null);
              if (ev.event === "text_delta") {
                answerText += ev.data.delta;
              }
              yield {
                content: buildStreamParts(stages, visuals, answerText, {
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
                    label: s.label,
                    phase: "done",
                  });
                }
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
                content: buildStreamParts(stages, visuals, answerText, {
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
      <div className="h-[calc(100dvh-3.5rem)]">
        <Thread components={threadComponents} />
      </div>
    </AssistantRuntimeProvider>
  );
}
