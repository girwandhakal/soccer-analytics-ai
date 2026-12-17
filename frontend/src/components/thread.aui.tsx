"use client";

import Image from "next/image";
import { ChartSkeleton } from "@/components/charts/chart-card";
import { MarkdownText } from "@/components/markdown-text";
import { Reasoning } from "@/components/reasoning.aui";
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
  useAui,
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
  useEffect,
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
  recommendation?: string | null;
};

const EMPTY_COMPONENTS: ThreadComponents = {};
const ThreadComponentsContext = createContext<ThreadComponents>(EMPTY_COMPONENTS);

const isNewChatView = (s: AssistantState) => s.thread.messages.length === 0;

export const Thread: FC<ThreadProps> = ({
  components = EMPTY_COMPONENTS,
  autoFocus = true,
  recommendation = null,
}) => {
  const isEmpty = useAuiState(isNewChatView);

  return (
    <ThreadComponentsContext.Provider value={components}>
      <ThreadRoot isEmpty={isEmpty} autoFocus={autoFocus} recommendation={recommendation} />
    </ThreadComponentsContext.Provider>
  );
};

type ComposerProps = { autoFocus: boolean; recommendation: string | null };

const ThreadRoot: FC<ComposerProps & { isEmpty: boolean }> = ({
  isEmpty,
  autoFocus,
  recommendation,
}) => {
  const { Welcome = ThreadWelcome } = useContext(ThreadComponentsContext);

  return (
    <ThreadPrimitive.Root
      className="aui-root aui-thread-root flex h-full flex-col bg-transparent font-sans"
      style={{
        ["--thread-max-width" as string]: "46rem",
      }}
    >
      <ThreadPrimitive.Viewport
        turnAnchor="top"
        className="page-top-gradient relative flex flex-1 flex-col overflow-x-auto overflow-y-auto"
      >
        <AuiIf condition={isNewChatView}>
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 overflow-hidden select-none"
          >
            <Image
              src="/images/home-soccer-ball.jpg"
              alt=""
              fill
              priority
              sizes="100vw"
              className="object-cover object-right opacity-25 mix-blend-multiply sm:opacity-55 lg:opacity-80"
            />
            {/* Soft left-side scrim keeps the centered prompt column crisp on narrower viewports */}
            <div className="absolute inset-0 bg-gradient-to-r from-background via-background/70 to-transparent lg:via-background/25" />
          </div>
        </AuiIf>

        <div
          className={cn(
            "relative z-10 mx-auto flex w-full flex-1 flex-col pt-16",
            isEmpty ? "chat-start" : "max-w-(--thread-max-width) px-4",
          )}
        >
          <AuiIf condition={isNewChatView}>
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
              !isEmpty &&
                "sticky bottom-0 mt-auto bg-gradient-to-t from-background via-background via-80% to-background/0 pt-6 pb-5",
            )}
          >
            <ThreadScrollToBottom />
            <Composer autoFocus={autoFocus} recommendation={recommendation} />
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
        className="absolute -top-11 z-10 self-center rounded-full border border-input bg-card p-2 text-foreground hover:border-foreground hover:ring-1 hover:ring-foreground disabled:invisible motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:-translate-y-0.5 motion-safe:active:scale-95"
      />
    }
  >
    <ArrowDownIcon className="size-4" />
  </ThreadPrimitive.ScrollToBottom>
);

const ThreadWelcome: FC = () => (
  <div className="chat-start-heading">
    <h1 className="text-3xl font-semibold tracking-tight text-foreground sm:text-4xl">
      Ask the Data Analyst
    </h1>
  </div>
);

const ThreadSuggestions: FC = () => (
  <div className="grid gap-2 sm:grid-cols-2">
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
        className="chat-suggestion-in group flex min-h-11 w-full items-center justify-between gap-3 rounded-xl border border-border bg-card px-3.5 py-2.5 text-left font-sans text-[13px] leading-snug text-foreground hover:border-foreground hover:font-medium hover:ring-1 hover:ring-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:active:scale-[0.99]"
      />
    }
  >
    <SuggestionPrimitive.Title />
    <ArrowUpRightIcon aria-hidden="true" className="size-4 shrink-0 text-muted-foreground group-hover:text-foreground motion-safe:transition-transform group-hover:motion-safe:-translate-y-0.5 group-hover:motion-safe:translate-x-0.5" />
  </SuggestionPrimitive.Trigger>
);

const TYPING_DURATION_MS = 500;

function useTypedRecommendation(recommendation: string | null) {
  const [typed, setTyped] = useState<{ prompt: string; text: string }>();

  useEffect(() => {
    if (!recommendation) return;

    const characters = Array.from(recommendation);
    const weights = characters.map((character) => /[ ,.!?]/.test(character) ? 2 : 1);
    const totalWeight = weights.reduce((total, weight) => total + weight, 0);
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const started = performance.now();
    let index = 0;
    let typedWeight = 0;
    let text = "";
    const typeNext = (now: number) => {
      const elapsed = now - started;
      if (reducedMotion.matches || elapsed >= TYPING_DURATION_MS) {
        setTyped({ prompt: recommendation, text: recommendation });
        return;
      }

      // Give word breaks a brief pause without making longer suggestions take more time.
      const previousIndex = index;
      const budget = (elapsed / TYPING_DURATION_MS) * totalWeight;
      while (index < characters.length - 1 && typedWeight < budget) {
        text += characters[index];
        typedWeight += weights[index];
        index += 1;
      }
      if (index !== previousIndex) setTyped({ prompt: recommendation, text });
      frame = window.requestAnimationFrame(typeNext);
    };

    let frame = window.requestAnimationFrame(typeNext);
    return () => window.cancelAnimationFrame(frame);
  }, [recommendation]);

  return typed?.prompt === recommendation ? typed.text : "";
}

const Composer: FC<ComposerProps> = ({ autoFocus, recommendation }) => {
  const { ComposerExtra } = useContext(ThreadComponentsContext);
  const aui = useAui();
  const typedRecommendation = useTypedRecommendation(recommendation);
  return (
    <ComposerPrimitive.Root className="relative flex w-full flex-col">
      <div className="flex w-full flex-col gap-2 rounded-2xl border border-input bg-secondary/75 p-2.5 motion-safe:transition-[background-color,border-color,box-shadow] motion-safe:duration-200 focus-within:border-foreground focus-within:bg-card focus-within:ring-1 focus-within:ring-foreground focus-within:shadow-[0_10px_28px_-8px_rgba(10,10,10,0.12)]">
        <ComposerPrimitive.Input
          placeholder={recommendation ? typedRecommendation : "Ask about the World Cup…"}
          onKeyDown={(event) => {
            const { key, shiftKey, ctrlKey, altKey, metaKey, repeat, currentTarget } = event;
            if (key !== "Tab" || shiftKey || ctrlKey || altKey || metaKey || repeat) return;
            if (!recommendation || !typedRecommendation || currentTarget.value || event.nativeEvent.isComposing) return;

            event.preventDefault();
            aui.composer().setText(recommendation);
          }}
          className="max-h-40 min-h-10 w-full resize-none bg-transparent px-1.5 py-1 font-sans text-base leading-6 text-foreground placeholder:text-muted-foreground/70 focus:placeholder:text-muted-foreground/45 outline-none focus-visible:outline-none"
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
                    className="size-9 rounded-xl bg-primary text-primary-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-[1.04] motion-safe:active:scale-95 hover:bg-primary/85"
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
                    className="size-9 rounded-xl bg-primary text-primary-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-[1.04] motion-safe:active:scale-95"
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
  const thinkingLabel = useAuiState((s) => {
    const { status, metadata, parts } = s.message;
    const activeStage = metadata.custom.activeStage;
    if (
      status?.type !== "running" ||
      parts.some((part) => part.type === "text" && part.text.trim() !== "")
    ) {
      return null;
    }
    // Keep the dots in place between the writing event and the first text.
    if (activeStage === "Writing answer") return "";
    return typeof activeStage === "string" ? activeStage : "Thinking";
  });

  const isPreparingVisual = useAuiState((s) => {
    const { status, metadata, parts } = s.message;
    if (status?.type !== "running") return false;
    const hasVisual = parts.some(
      (p) => p.type === "tool-call" && p.toolName === "visual_response",
    );
    if (hasVisual) return false;
    const activeStage = metadata.custom.activeStage;
    return (
      typeof activeStage === "string" &&
      /visual|chart|spatial|shot|pass|heatmap/i.test(activeStage)
    );
  });

  return (
    <MessagePrimitive.Root
      data-role="assistant"
      className="chat-message-in relative"
    >
      <div className="min-h-6 leading-relaxed text-foreground wrap-break-word">
        {thinkingLabel !== null && (
          <div
            className="flex min-h-6 items-center gap-2 font-sans text-sm text-muted-foreground"
            role="status"
          >
            <span className="thinking-activity" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            {thinkingLabel ? (
              <span key={thinkingLabel} className="thinking-stage-label">
                {thinkingLabel}
              </span>
            ) : (
              <span className="sr-only">Thinking</span>
            )}
          </div>
        )}
        <MessagePrimitive.GroupedParts groupBy={messageGroupBy} indicator="never">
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
              case "group-reasoning":
                return ReasoningGroup ? <ReasoningGroup group={part}>{children}</ReasoningGroup> : null;
              case "text":
                return (
                  <div className="motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150">
                    <MarkdownText />
                  </div>
                );
              case "reasoning":
                return <Reasoning {...part} />;
              case "tool-call":
                return part.toolUI ?? <ToolFallbackComponent {...part} />;
              default:
                return null;
            }
          }}
        </MessagePrimitive.GroupedParts>
        {isPreparingVisual && (
          <ChartSkeleton
            label={thinkingLabel ? `${thinkingLabel}...` : "Preparing visualization..."}
          />
        )}
        <MessageError />
      </div>

      <div className="mt-1 flex h-6 items-center">
        <AuiIf condition={(s) => s.message.runState !== "in-progress"}>
          <AssistantActionBar />
        </AuiIf>
      </div>
    </MessagePrimitive.Root>
  );
};

const AssistantActionBar: FC = () => (
  <ActionBarPrimitive.Root
    autohide="never"
    className="flex gap-1 text-muted-foreground"
  >
    <ActionBarPrimitive.Copy render={<TooltipIconButton tooltip="Copy" />}>
      <AuiIf condition={(s) => s.message.isCopied}>
        <CheckIcon className="size-3.5 text-primary motion-safe:animate-in motion-safe:fade-in motion-safe:duration-150" />
      </AuiIf>
      <AuiIf condition={(s) => !s.message.isCopied}>
        <CopyIcon className="size-3.5" />
      </AuiIf>
    </ActionBarPrimitive.Copy>
    <ActionBarPrimitive.Reload render={<TooltipIconButton tooltip="Retry" className="group" />}>
      <RefreshCwIcon className="size-3.5 motion-safe:transition-transform motion-safe:duration-200 group-hover:motion-safe:rotate-45" />
    </ActionBarPrimitive.Reload>
  </ActionBarPrimitive.Root>
);

const UserMessage: FC = () => (
  <MessagePrimitive.Root
    className="chat-message-in grid grid-cols-[minmax(48px,1fr)_auto] justify-items-end"
    data-role="user"
  >
    <div className="col-start-2 max-w-xl rounded-2xl rounded-tr-xs bg-foreground px-4 py-2.5 font-sans text-sm text-background wrap-break-word">
      <MessagePrimitive.Parts />
    </div>
  </MessagePrimitive.Root>
);
