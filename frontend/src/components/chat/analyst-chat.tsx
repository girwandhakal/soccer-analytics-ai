"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AssistantRuntimeProvider,
  makeAssistantToolUI,
  useLocalRuntime,
  type ChatModelAdapter,
  type ChatModelRunResult,
  type ThreadMessageLike,
} from "@assistant-ui/react";
import {
  CircleDot,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Trash2,
} from "lucide-react";
import { Thread } from "@/components/thread.aui";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  createConversation,
  deleteConversation,
  getConversation,
  listConversations,
  streamConversationTurn,
  subscribeToChatRecommendations,
  type ChartSpec,
  type ConversationSummary,
  type ConversationTurn,
  type DatasetSpec,
  type SSEVisualsEvent,
} from "@/lib/api";
import { cn } from "@/lib/utils";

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
      <div className="my-2 flex flex-col gap-4 motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200">
        {charts.map((chart) => {
          const dataset = datasetMap.get(chart.data_source);
          if (!dataset) return null;
          const secondaryDataset = chart.secondary_data_source
            ? datasetMap.get(chart.secondary_data_source)
            : undefined;
          return (
            <ChartRenderer
              key={chart.id}
              chart={chart}
              dataset={dataset}
              secondaryDataset={secondaryDataset}
            />
          );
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

function turnsToInitialMessages(turns: ConversationTurn[]): ThreadMessageLike[] {
  const messages: ThreadMessageLike[] = [];
  for (const turn of turns) {
    messages.push({
      role: "user",
      content: [{ type: "text", text: turn.user_message }],
    });

    const content: Exclude<ThreadMessageLike["content"], string>[number][] = [];
    if (turn.reasoning_steps.length > 0) {
      content.push({
        type: "reasoning",
        text: turn.reasoning_steps.map((s) => `✓ ${s.label}`).join("\n\n"),
      });
    }
    const visualPart = buildVisualPart(
      { charts: turn.charts, datasets: turn.datasets },
      turn.client_turn_id || turn.turn_id,
    );
    if (visualPart) {
      content.push(visualPart);
    }
    content.push({ type: "text", text: turn.answer_markdown });
    messages.push({ role: "assistant", content });
  }
  return messages;
}

function ChatThreadPane({
  initialConversationId,
  initialTurns,
  onConversationCreated,
  onTurnCompleted,
}: {
  initialConversationId: string | null;
  initialTurns: ConversationTurn[];
  onConversationCreated: (conversationId: string) => void;
  onTurnCompleted: () => void;
}) {
  const conversationIdRef = useRef<string | null>(initialConversationId);
  const [lastCompletedTurnId, setLastCompletedTurnId] = useState<string>();
  const [recommendation, setRecommendation] = useState<{
    feedKey: string;
    prompt: string | null;
  }>();
  const feedKey = `${initialConversationId ?? ""}/${lastCompletedTurnId ?? ""}`;
  useEffect(
    () => subscribeToChatRecommendations(initialConversationId, (prompt) => {
      setRecommendation({ feedKey, prompt });
    }),
    [initialConversationId, feedKey],
  );

  const initialMessages = useMemo(
    () => turnsToInitialMessages(initialTurns),
    [initialTurns],
  );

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
          if (abortSignal?.aborted) return;
          onConversationCreated(created.conversation_id);
        }

        const activeId = conversationIdRef.current;
        const clientTurnId = crypto.randomUUID();
        for await (const ev of streamConversationTurn(
          activeId,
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
              setLastCompletedTurnId(ev.data.turn_id);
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
        onTurnCompleted();
      },
    }),
    [onConversationCreated, onTurnCompleted],
  );

  const runtime = useLocalRuntime(adapter, {
    initialMessages,
    adapters: {
      suggestion: {
        generate: async () => STARTER_PROMPTS.map((prompt) => ({ prompt })),
      },
    },
  });

  // A keyed remount owns a separate thread, so cancel the old stream on exit.
  useEffect(() => () => { void runtime.thread.cancelRun(); }, [runtime]);

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <VisualResponseToolUI />
      <div className="min-w-0 flex-1 overflow-hidden pt-14">
        <Thread recommendation={recommendation?.feedKey === feedKey ? recommendation.prompt : null} />
      </div>
    </AssistantRuntimeProvider>
  );
}

export function AnalystChat() {
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [thread, setThread] = useState<{
    key: number;
    id: string | null;
    turns: ConversationTurn[];
  }>({ key: 0, id: null, turns: [] });
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const refreshId = useRef(0);

  const refreshConversations = useCallback(() => {
    // A slower response must not overwrite history after a later mutation.
    const requestId = ++refreshId.current;
    return listConversations()
      .then((list) => {
        if (requestId === refreshId.current) setConversations(list);
      })
      .catch(() => {
        if (requestId === refreshId.current) setError("Could not load chat history.");
      })
      .finally(() => {
        if (requestId === refreshId.current) setLoading(false);
      });
  }, []);

  useEffect(() => {
    void refreshConversations();
    return () => { refreshId.current += 1; };
  }, [refreshConversations]);

  const handleNewChat = () => {
    setThread((previous) => ({ key: previous.key + 1, id: null, turns: [] }));
  };

  const selectConversation = async (conversationId: string) => {
    if (thread.id === conversationId) return;
    setBusy(true);
    setError(null);
    try {
      const detail = await getConversation(conversationId);
      setThread((previous) => ({ key: previous.key + 1, id: detail.conversation_id, turns: detail.turns }));
      if (window.matchMedia("(max-width: 639px)").matches) setSidebarOpen(false);
    } catch {
      setError("Could not open this chat.");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteConversation = async (conversationId: string) => {
    setBusy(true);
    setError(null);
    setDeletingId(conversationId);
    try {
      await deleteConversation(conversationId);
      setConversations((previous) => previous.filter((chat) => chat.conversation_id !== conversationId));
      setThread((previous) => previous.id === conversationId
        ? { key: previous.key + 1, id: null, turns: [] }
        : previous);
      void refreshConversations();
    } catch {
      setError("Could not delete this chat.");
    } finally {
      setBusy(false);
      setDeletingId(null);
    }
  };

  const handleConversationCreated = useCallback((id: string) => {
    // Keep the same runtime when an unsaved thread receives its server ID.
    setThread((previous) => previous.key === thread.key ? { ...previous, id } : previous);
    void refreshConversations();
  }, [thread.key, refreshConversations]);

  return (
    <div className="relative flex h-full overflow-hidden">
      <aside
        aria-label="Conversations"
        className={cn(
          "flex shrink-0 flex-col border-r motion-safe:transition-[width,background-color,border-color] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          sidebarOpen
            ? "absolute inset-y-0 left-0 z-20 w-64 border-border bg-card pt-14 sm:static sm:bg-card/80 sm:pt-0"
            : "w-12 border-transparent bg-transparent",
        )}
      >
        <div className="flex h-14 items-center justify-between gap-2 px-3">
          <div className="flex shrink-0 items-center gap-2.5 text-xs font-semibold tracking-tight text-foreground sm:text-sm">
            <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-2xs">
              <CircleDot aria-hidden="true" className="size-4" />
            </span>
            <span className={cn("whitespace-nowrap", !sidebarOpen && "sr-only")}>
              World Cup <span className="font-medium text-muted-foreground">2022</span>
            </span>
          </div>
          {sidebarOpen && (
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              aria-label="Collapse sidebar"
              className="shrink-0 rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <PanelLeftClose className="size-4" />
            </button>
          )}
        </div>

        {sidebarOpen ? (
          <nav
            className="w-64 flex-1 space-y-1 overflow-y-auto px-2 pb-2"
            aria-label="Saved conversations"
          >
            <button
              type="button"
              disabled={busy}
              onClick={handleNewChat}
              aria-label="New Chat"
              className="group/new flex w-full items-center gap-2 rounded-lg border border-dashed border-border/80 px-3 py-2 text-left text-xs font-medium text-muted-foreground hover:border-primary/40 hover:bg-accent/50 hover:text-primary disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:active:scale-[0.98]"
            >
              <Plus className="size-3.5 shrink-0 motion-safe:transition-transform motion-safe:duration-200 group-hover/new:motion-safe:rotate-90" />
              <span>New Chat</span>
            </button>
            {error && <p role="alert" className="px-3 py-2 text-xs text-destructive">{error}</p>}
            {loading ? (
              <div className="space-y-1.5 pt-1" aria-hidden="true">
                {["w-4/5", "w-3/5", "w-11/12", "w-2/3"].map((w, idx) => (
                  <div key={idx} className="flex h-8 items-center rounded-lg px-3">
                    <div className={cn("h-3 animate-pulse rounded bg-secondary/80", w)} />
                  </div>
                ))}
              </div>
            ) : (
              conversations.map((c) => {
                const selected = thread.id === c.conversation_id;
                const isDeleting = deletingId === c.conversation_id;
                return (
                  <div
                    key={c.conversation_id}
                    className={cn(
                      "dashboard-item-in group flex items-center gap-1 rounded-lg pr-1 motion-safe:transition-[opacity,transform] motion-safe:duration-150",
                      isDeleting && "pointer-events-none scale-95 opacity-0",
                      selected
                        ? "bg-accent text-primary"
                        : "text-foreground hover:bg-secondary/80",
                    )}
                  >
                    <button
                      type="button"
                      disabled={busy}
                      aria-current={selected ? "true" : undefined}
                      onClick={() => void selectConversation(c.conversation_id)}
                      className={cn(
                        "min-w-0 flex-1 truncate px-3 py-2 text-left text-xs motion-safe:transition-transform motion-safe:duration-100 motion-safe:active:scale-[0.98]",
                        selected && "font-semibold",
                      )}
                    >
                      {c.title}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDeleteConversation(c.conversation_id)}
                      aria-label={`Delete ${c.title}`}
                      title={`Delete ${c.title}`}
                      className="shrink-0 rounded-md p-1.5 text-muted-foreground opacity-100 sm:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 hover:text-destructive disabled:pointer-events-none motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-110 motion-safe:active:scale-90"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })
            )}
          </nav>
        ) : (
          <div className="flex w-12 flex-col items-center gap-1.5">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open sidebar"
              title="Open sidebar"
              className="rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <PanelLeftOpen className="size-4" />
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleNewChat}
              aria-label="New Chat"
              title="New Chat"
              className="rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <Plus className="size-4" />
            </button>
          </div>
        )}
      </aside>

      <ChatThreadPane
        key={thread.key}
        initialConversationId={thread.id}
        initialTurns={thread.turns}
        onConversationCreated={handleConversationCreated}
        onTurnCompleted={refreshConversations}
      />
    </div>
  );
}
