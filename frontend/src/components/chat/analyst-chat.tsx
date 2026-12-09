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
      <div className="my-2 flex flex-col gap-3 motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200">
        {charts.map((chart) => {
          const dataset = datasetMap.get(chart.data_source);
          if (!dataset) return null;
          return <ChartRenderer key={chart.id} chart={chart} dataset={dataset} />;
        })}
      </div>
    );
  },
});

const previousStageLabels: Partial<Record<string, string>> = {
  "Resolving entities": "Understanding question",
  "Generating SQL": "Generating query",
  "Executing SQL": "Checking results",
};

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
    const task = previousStageLabels[label] ?? label;
    lines.push(phase === "start" ? `• ${task}` : `✓ ${task}`);
  }
  return lines.join("\n\n");
}

function buildStreamUpdate(
  stages: Map<string, StageEntry>,
  visualPart: ReturnType<typeof buildVisualPart>,
  answerText: string,
  stageLabel: string,
  complete = false,
): ChatModelRunResult {
  const parts: NonNullable<ChatModelRunResult["content"]>[number][] = [];

  if (stages.size > 0) {
    parts.push({
      type: "reasoning",
      text: formatStageLabels(stages),
      status: complete ? { type: "complete" } : { type: "running" },
    });
  }

  if (visualPart) parts.push(visualPart);

  if (visualPart) {
    // Drop an unfinished Mermaid fence too, so source never flashes during streaming.
    answerText = answerText.replace(
      /^[ \t]*```[ \t]*mermaid\b[^\n]*(?:\n[\s\S]*?(?:^[ \t]*```[ \t]*(?=\r?$)|(?![\s\S]))|$)/gim,
      "",
    ).trim();
  }

  if (answerText) {
    parts.push({
      type: "text",
      text: answerText,
      status: complete ? { type: "complete" } : { type: "running" },
    });
  }

  return {
    content: parts,
    metadata: {
      custom: {
        activeStage: complete ? null : stageLabel,
        thinkingStages: Array.from(stages.values(), ({ label, phase }) => ({
          label: previousStageLabels[label] ?? label,
          phase,
        })),
      },
    },
  };
}

function buildVisualPart(visuals: SSEVisualsEvent, turnId: string) {
  if (!visuals.charts.length || !visuals.datasets.length) return;
  const args: VisualToolArgs = { charts: visuals.charts, datasets: visuals.datasets };
  return {
    type: "tool-call" as const,
    toolCallId: `visual_response_${turnId}`,
    toolName: "visual_response",
    args,
    argsText: JSON.stringify(args),
    result: { rendered: visuals.charts.length },
  };
}

export function AnalystChat() {
  const [resetKey, setResetKey] = useState(0);
  const handleReset = useCallback(() => setResetKey((key) => key + 1), []);
  return <ChatSession key={resetKey} onReset={handleReset} />;
}

function ChatSession({ onReset }: { onReset: () => void }) {
  // A new runtime also needs its own server conversation, even if the old turn is still unwinding.
  const conversationIdRef = useRef<string | null>(null);
  const adapter = useMemo<ChatModelAdapter>(
    () => ({
      async *run({ messages, abortSignal }): AsyncGenerator<ChatModelRunResult> {
        const userMessage = extractLastUserText(messages);
        if (!userMessage) {
          yield { content: [{ type: "text", text: "" }] };
          return;
        }

        let stageLabel = "Understanding question";
        const stages = new Map<string, StageEntry>([
          ["resolving_entities", { label: stageLabel, phase: "start" }],
        ]);
        let visualPart: ReturnType<typeof buildVisualPart>;
        let answerText = "";
        yield buildStreamUpdate(stages, visualPart, answerText, stageLabel);

        if (!conversationIdRef.current) {
          const created = await createConversation();
          conversationIdRef.current = created.conversation_id;
        }

        const clientTurnId = crypto.randomUUID();
        for await (const ev of streamConversationTurn(
          conversationIdRef.current,
          clientTurnId,
          userMessage,
          abortSignal,
        )) {
          let complete = false;
          switch (ev.event) {
            case "progress":
              stageLabel = previousStageLabels[ev.data.label] ?? ev.data.label;
              stages.set(ev.data.stage || ev.data.node || stageLabel, {
                label: stageLabel,
                phase: ev.data.phase ?? "done",
              });
              break;
            case "visuals":
              visualPart = buildVisualPart(ev.data, clientTurnId);
              break;
            case "text_delta":
              answerText += ev.data.delta;
              break;
            case "response":
              if (ev.data.reasoning_steps.length > 0) {
                stages.clear();
                for (const { step, label } of ev.data.reasoning_steps) {
                  stages.set(step, { label, phase: "done" });
                }
              }
              // Reuse the live visual so finishing the answer does not reset chart controls.
              visualPart ??= buildVisualPart(ev.data, clientTurnId);
              answerText = ev.data.answer_markdown;
              complete = true;
              break;
            default:
              continue;
          }
          yield buildStreamUpdate(stages, visualPart, answerText, stageLabel, complete);
        }
      },
    }),
    [],
  );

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

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <VisualResponseToolUI />
      <div className="h-[calc(100dvh-3.5rem)]">
        <Thread components={{ ComposerExtra }} />
      </div>
    </AssistantRuntimeProvider>
  );
}
