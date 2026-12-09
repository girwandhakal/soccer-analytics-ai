"use client";

import { MarkdownText } from "@/components/markdown-text";
import {
  Reasoning,
  ReasoningContent,
  ReasoningRoot,
  ReasoningText,
  ReasoningTrigger,
} from "@/components/reasoning.aui";
import { ToolFallback } from "@/components/tool-fallback.aui";
import {
  ToolGroupContent,
  ToolGroupRoot,
  ToolGroupTrigger,
} from "@/components/tool-group.aui";
import { TooltipIconButton } from "@/components/tooltip-icon-button";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import {
  ActionBarPrimitive,
  AuiIf,
  type AssistantState,
  ComposerPrimitive,
  ErrorPrimitive,
  groupPartByType,
  MessagePrimitive,
  SuggestionPrimitive,
  ThreadPrimitive,
  type ToolCallMessagePartComponent,
  useAuiState,
} from "@assistant-ui/react";
import {
  ArrowDownIcon,
  ArrowUpRightIcon,
  ArrowUpIcon,
  CheckIcon,
  CopyIcon,
  RefreshCwIcon,
  SquareIcon,
  TriangleAlertIcon,
} from "lucide-react";
import {
  createContext,
  useContext,
  useState,
  type ComponentType,
  type FC,
  type PropsWithChildren,
} from "react";

export type ThreadGroupPart = MessagePrimitive.GroupedParts.GroupPart;

const DefaultToolGroup: FC<PropsWithChildren<{ group: ThreadGroupPart }>> = ({
  group,
  children,
}) => {
  const [open, setOpen] = useState(false);

  return (
    <ToolGroupRoot
      variant="ghost"
      open={open || group.counts.requiresAction > 0}
      onOpenChange={setOpen}
    >
      <ToolGroupTrigger
        count={group.indices.length}
        active={group.status.type === "running"}
      />
      <ToolGroupContent>{children}</ToolGroupContent>
    </ToolGroupRoot>
  );
};

const reasoningDuration = (timing: ThreadGroupPart["timing"]) =>
  timing?.completedAt === undefined
    ? undefined
    : Math.round((timing.completedAt - timing.startedAt) / 1000);

export type ThreadComponents = {
  Welcome?: ComponentType | undefined;
  ToolFallback?: ToolCallMessagePartComponent | undefined;
  ToolGroup?:
    | ComponentType<PropsWithChildren<{ group: ThreadGroupPart }>>
    | undefined;
  ReasoningGroup?:
    | ComponentType<PropsWithChildren<{ group: ThreadGroupPart }>>
    | undefined;
  ComposerExtra?: ComponentType | undefined;
};

const baseGroupBy = groupPartByType({
  reasoning: ["group-chainOfThought", "group-reasoning"],
  "tool-call": ["group-chainOfThought", "group-tool"],
  "standalone-tool-call": [],
});

const messageGroupBy = (
  part: Parameters<typeof baseGroupBy>[0],
  context?: Parameters<typeof baseGroupBy>[1],
) => {
  // Keep charts inline with the answer.
  if (part.type === "tool-call" && part.toolName === "visual_response") {
    return [] as const;
  }
  return baseGroupBy(part, context);
};

export type ThreadProps = {
  components?: ThreadComponents | undefined;
  autoFocus?: boolean | undefined;
};

const EMPTY_COMPONENTS: ThreadComponents = {};
const ThreadComponentsContext = createContext<ThreadComponents>(EMPTY_COMPONENTS);

const isNewChatView = (s: AssistantState) => s.thread.messages.length === 0;

export const Thread: FC<ThreadProps> = ({
  components = EMPTY_COMPONENTS,
  autoFocus = true,
}) => {
  const isEmpty = useAuiState(isNewChatView);

  return (
    <ThreadComponentsContext.Provider value={components}>
      <ThreadRoot isEmpty={isEmpty} autoFocus={autoFocus} />
    </ThreadComponentsContext.Provider>
  );
};

const ThreadRoot: FC<{ isEmpty: boolean; autoFocus: boolean }> = ({
  isEmpty,
  autoFocus,
}) => {
  const { Welcome = ThreadWelcome } = useContext(ThreadComponentsContext);

  return (
    <ThreadPrimitive.Root
      className="aui-root aui-thread-root flex h-full flex-col bg-background font-heading"
      style={{
        ["--thread-max-width" as string]: "48rem",
      }}
    >
      <ThreadPrimitive.Viewport
        turnAnchor="top"
        className="relative flex flex-1 flex-col overflow-x-auto overflow-y-auto"
      >
        <div
          className={cn(
            "mx-auto w-full flex-1",
            isEmpty ? "chat-start" : "flex max-w-(--thread-max-width) flex-col px-4 pt-6",
          )}
        >
          <AuiIf condition={isNewChatView}>
            <div className="chat-pitch" aria-hidden="true">
              <div className="chat-pitch-lines"><span /></div>
            </div>
            <Welcome />
          </AuiIf>

          <div className="mb-10 flex flex-col gap-y-6 empty:hidden">
            <ThreadPrimitive.Messages>
              {() => <ThreadMessage />}
            </ThreadPrimitive.Messages>
          </div>

          <ThreadPrimitive.ViewportFooter
            className={cn(
              "flex flex-col gap-3 overflow-visible",
              !isEmpty && "sticky bottom-0 mt-auto bg-background pt-2 pb-6",
            )}
          >
            <ThreadScrollToBottom />
            <Composer autoFocus={autoFocus} />
            <AuiIf condition={(s) => isNewChatView(s) && s.composer.isEmpty}>
              <ThreadSuggestions />
            </AuiIf>
          </ThreadPrimitive.ViewportFooter>
        </div>
      </ThreadPrimitive.Viewport>
    </ThreadPrimitive.Root>
  );
};

const ThreadMessage: FC = () => {
  const role = useAuiState((s) => s.message.role);
  if (role === "user") return <UserMessage />;
  return <AssistantMessage />;
};

const ThreadScrollToBottom: FC = () => (
  <ThreadPrimitive.ScrollToBottom
    render={
      <TooltipIconButton
        tooltip="Scroll to bottom"
        variant="outline"
        className="absolute -top-11 z-10 self-center rounded-md border bg-background p-2 disabled:invisible"
      />
    }
  >
    <ArrowDownIcon className="size-4" />
  </ThreadPrimitive.ScrollToBottom>
);

const ThreadWelcome: FC = () => (
  <div className="chat-start-heading">
    <h1 className="text-4xl font-medium tracking-tight text-primary sm:text-5xl xl:text-6xl">
      Ask the Analyst
    </h1>
  </div>
);

const ThreadSuggestions: FC = () => (
  <div className="flex flex-col divide-y divide-border/70">
    <ThreadPrimitive.Suggestions>
      {() => <ThreadSuggestionItem />}
    </ThreadPrimitive.Suggestions>
  </div>
);

const ThreadSuggestionItem: FC = () => (
  <SuggestionPrimitive.Trigger
    send
    render={
      <button
        type="button"
        className="group flex min-h-11 w-full items-center justify-between gap-3 rounded-sm px-2 py-2 text-left font-sans text-sm text-foreground hover:bg-accent hover:text-primary motion-safe:transition-colors"
      />
    }
  >
    <SuggestionPrimitive.Title />
    <ArrowUpRightIcon aria-hidden="true" className="size-4 shrink-0 text-primary motion-safe:transition-transform group-hover:motion-safe:-translate-y-0.5 group-hover:motion-safe:translate-x-0.5" />
  </SuggestionPrimitive.Trigger>
);

const Composer: FC<{ autoFocus: boolean }> = ({ autoFocus }) => {
  const { ComposerExtra } = useContext(ThreadComponentsContext);
  return (
    <ComposerPrimitive.Root className="relative flex w-full flex-col">
      <div className="flex w-full flex-col gap-2 rounded-xl border border-input bg-popover p-2.5 shadow-sm focus-within:border-primary focus-within:ring-2 focus-within:ring-primary/15 motion-safe:transition-shadow">
        <ComposerPrimitive.Input
          placeholder="Ask about the World Cup…"
          className="max-h-40 min-h-10 w-full resize-none bg-transparent px-1.5 py-1 font-sans text-base leading-6 text-foreground placeholder:text-muted-foreground/70 outline-none"
          rows={1}
          autoFocus={autoFocus}
          enterKeyHint="send"
          aria-label="Message input"
        />
        <div className="flex items-center justify-between">
          <div>{ComposerExtra ? <ComposerExtra /> : null}</div>
          <div className="flex items-center gap-1.5">
            <AuiIf condition={(s) => !s.composer.canCancel}>
              <ComposerPrimitive.Send
                render={
                  <Button
                    type="button"
                    variant="default"
                    size="icon"
                    className="size-9 rounded-lg bg-primary text-primary-foreground motion-safe:active:scale-95 hover:bg-primary/90"
                    aria-label="Send message"
                    title="Send"
                  />
                }
              >
                <ArrowUpIcon className="size-4" />
              </ComposerPrimitive.Send>
            </AuiIf>
            <AuiIf condition={(s) => s.composer.canCancel}>
              <ComposerPrimitive.Cancel
                render={
                  <Button
                    type="button"
                    variant="default"
                    size="icon"
                    className="size-9 rounded-lg bg-primary text-primary-foreground motion-safe:active:scale-95"
                    aria-label="Stop"
                  />
                }
              >
                <SquareIcon className="size-3.5 fill-current" />
              </ComposerPrimitive.Cancel>
            </AuiIf>
          </div>
        </div>
      </div>
    </ComposerPrimitive.Root>
  );
};

const MessageError: FC = () => (
  <MessagePrimitive.Error>
    <ErrorPrimitive.Root className="mt-2 flex items-center gap-2 rounded-md border border-destructive/40 bg-destructive/5 p-3 text-sm text-destructive">
      <TriangleAlertIcon className="size-4 shrink-0" />
      <ErrorPrimitive.Message className="min-w-0 flex-1" />
    </ErrorPrimitive.Root>
  </MessagePrimitive.Error>
);

const AssistantMessage: FC = () => {
  const {
    ToolFallback: ToolFallbackComponent = ToolFallback,
    ToolGroup,
    ReasoningGroup,
  } = useContext(ThreadComponentsContext);
  const activeStage = useAuiState((s) => s.message.metadata.custom.activeStage);
  const isRunning = useAuiState((s) => s.message.runState === "in-progress");
  const hasStages = useAuiState((s) => {
    const stages = s.message.metadata.custom.thinkingStages;
    return Array.isArray(stages) && stages.length > 0;
  });
  const showStepsInFooter = !isRunning && hasStages && !ReasoningGroup;

  return (
    <MessagePrimitive.Root
      data-role="assistant"
      className="relative motion-safe:animate-in motion-safe:fade-in motion-safe:duration-200"
    >
      <div className="leading-relaxed text-foreground wrap-break-word">
        <MessagePrimitive.GroupedParts groupBy={messageGroupBy}>
          {({ part, children }) => {
            switch (part.type) {
              case "group-chainOfThought":
                return <div>{children}</div>;
              case "group-tool":
                return ToolGroup ? (
                  <ToolGroup group={part}>{children}</ToolGroup>
                ) : (
                  <DefaultToolGroup group={part}>{children}</DefaultToolGroup>
                );
              case "group-reasoning": {
                if (ReasoningGroup) {
                  return <ReasoningGroup group={part}>{children}</ReasoningGroup>;
                }
                if (showStepsInFooter) return <></>;
                const running = part.status.type === "running";
                const triggerLabel =
                  running && typeof activeStage === "string" ? activeStage : "Thinking";
                return (
                  <ReasoningRoot>
                    <ReasoningTrigger
                      active={running}
                      label={triggerLabel}
                      duration={reasoningDuration(part.timing)}
                    />
                    <ReasoningContent>
                      <ReasoningText>
                        <ThinkingStages>{children}</ThinkingStages>
                      </ReasoningText>
                    </ReasoningContent>
                  </ReasoningRoot>
                );
              }
              case "text":
                return <MarkdownText />;
              case "reasoning":
                return <Reasoning {...part} />;
              case "tool-call":
                return part.toolUI ?? <ToolFallbackComponent {...part} />;
              case "indicator":
                return (
                  <span
                    className="inline-block py-1 text-sm text-muted-foreground shimmer motion-reduce:animate-none"
                    role="status"
                  >
                    Thinking
                  </span>
                );
              default:
                return null;
            }
          }}
        </MessagePrimitive.GroupedParts>
        <MessageError />
      </div>

      {!isRunning && (
        <div className="mt-1 flex items-start gap-2 font-sans">
          <AssistantActionBar />
          {showStepsInFooter && (
            <ReasoningRoot variant="ghost" className="mb-0 w-fit min-w-0">
              <ReasoningTrigger label="Steps" className="min-h-8 w-fit px-1.5 text-xs" />
              <ReasoningContent>
                <ReasoningText className="mt-1 rounded-md bg-accent px-3 py-2">
                  <ThinkingStages />
                </ReasoningText>
              </ReasoningContent>
            </ReasoningRoot>
          )}
        </div>
      )}
    </MessagePrimitive.Root>
  );
};

function ThinkingStages({ children }: PropsWithChildren) {
  const stages = useAuiState((s) => s.message.metadata.custom.thinkingStages) as
    | { label: string; phase: "start" | "done" }[]
    | undefined;
  if (!stages) return children;

  return (
    <ol className="space-y-2">
      {stages.map(({ label, phase }, index) => (
        // A turn appends stages in order, and the final response uses different stage IDs.
        <li key={`${index}-${label}`} className="thinking-stage-row flex items-center gap-2">
          <span
            key={phase}
            aria-hidden="true"
            className="thinking-stage-mark grid size-4 shrink-0 place-items-center text-primary"
          >
            {phase === "done" ? <CheckIcon className="size-3" /> : "•"}
          </span>
          <span>{label}</span>
          <span className="sr-only">{phase === "done" ? "Complete" : "In progress"}</span>
        </li>
      ))}
    </ol>
  );
}

const AssistantActionBar: FC = () => (
  <ActionBarPrimitive.Root
    autohide="never"
    className="mt-1 flex shrink-0 gap-1 text-muted-foreground"
  >
    <ActionBarPrimitive.Copy render={<TooltipIconButton tooltip="Copy" />}>
      <AuiIf condition={(s) => s.message.isCopied}>
        <CheckIcon className="size-3.5 text-primary motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150" />
      </AuiIf>
      <AuiIf condition={(s) => !s.message.isCopied}>
        <CopyIcon className="size-3.5" />
      </AuiIf>
    </ActionBarPrimitive.Copy>
    <ActionBarPrimitive.Reload render={<TooltipIconButton tooltip="Retry" />}>
      <RefreshCwIcon className="size-3.5" />
    </ActionBarPrimitive.Reload>
  </ActionBarPrimitive.Root>
);

const UserMessage: FC = () => (
  <MessagePrimitive.Root
    className="grid grid-cols-[minmax(48px,1fr)_auto] justify-items-end"
    data-role="user"
  >
    <div className="col-start-2 max-w-xl rounded-xl rounded-tr-sm bg-primary px-4 py-2 font-sans text-sm text-primary-foreground wrap-break-word">
      <MessagePrimitive.Parts />
    </div>
  </MessagePrimitive.Root>
);
