# Stream prompt recommendations in the chat placeholder

| Field | Value |
|---|---|
| Tracking Issue | [#26](https://github.com/girwandhakal/soccer-analytics-ai/issues/26) |
| Status | `Ready` |
| References | [Architecture](../../ARCHITECTURE.md#9-api-and-visual-response-contracts), [Project instructions](../../AGENTS.md), [Metric catalog](../../data/metrics/catalog.json) |

## 1. Objective

Help users discover supported World Cup analyses before their first message and between follow-up turns. The existing input shows a live recommendation as its placeholder. Pressing Tab copies the full recommendation into the input as an editable draft, including while its text is appearing.

## 2. Scope & File Map

- Backend recommendation selection and streaming for new and existing conversations.
- Frontend scope is limited to the existing chat input's placeholder and Tab behavior, plus the data connection needed to supply them.
- Existing layouts, styles, starter buttons, send controls, dashboards, and other views stay as they are. New buttons and database migrations are out of scope.

| Action | Path | Purpose |
|---|---|---|
| Modify | `backend/api/main.py`, `backend/api/schemas.py` | Add the typed recommendation feed alongside the conversation API. |
| Reference | `backend/agents/graph.py`, `data/metrics/catalog.json` | Ground prompts in supported visualizations and metrics. |
| Modify | `frontend/src/components/chat/analyst-chat.tsx`, `frontend/src/components/thread.aui.tsx`, `frontend/src/lib/api.ts` | Connect the active chat to the feed and wire the existing composer. |
| Reference | `frontend/next.config.ts`, `frontend/src/app/api/v1/conversations/[id]/turns/route.ts` | Check whether the fallback proxy streams without buffering. If needed, add a same-origin handler for the recommendation feed using the existing turn proxy as a reference. |
| Create | `tests/test_api_chat_recommendations.py` | Proposed backend contract and timing tests. |
| Reference | `tests/test_api_chat_sse.py` | Existing answer stream regression coverage. |

## 3. Verified Baseline & Invariants

- The chat adapter creates a conversation when the user submits the first prompt. A blank new chat can have no conversation ID.
- The current composer uses the static placeholder “Ask about the World Cup…”. The runtime's existing starter prompts render as buttons below the empty new-chat composer.
- The existing answer stream is a POST to `/api/v1/conversations/{conversation_id}/turns`. Its client already handles answer, progress, and visual events. The conversation detail route reads completed turns in order, and its turn payload exposes resolved entities and effective filters.

## 4. Constraints & Decisions

| Area | Requirement |
|---|---|
| Transport | Add a read-only SSE feed at `GET /api/v1/chat/recommendations` with optional `conversation_id`. Each `recommendation` event contains `kind` (`visualization` or `query`) and `prompt` (nonblank, single-line plain text suitable for submission through the existing chat flow). Send each prompt as one complete event. |
| Context | With no ID, use supported 2022 World Cup starter prompts and create no conversation. With an ID, use conversation-scoped context from the latest completed turn when relevant and available. Fall back to starters for empty history or insufficient context. Follow existing conversation lookup behavior for malformed and missing IDs (422 and 404 respectively). |
| Selection and cadence | Emit the first event immediately once context is available. Emit one replacement every five seconds while the feed is active. Alternate visualization and one-time query throughout each open feed, avoiding repeat text until candidates for that kind have been exhausted. Use supported metrics, entities, and chart types. A one-time query asks for a specific answer without requesting a chart or ongoing monitoring. |
| Placeholder | Reveal the recommended prompt progressively in the existing placeholder over 500 ms while the composer is empty. Give word breaks a brief pause within that duration. Show the full prompt immediately when reduced motion is enabled. Use the existing default placeholder while awaiting the first event or if the feed becomes unavailable. Typing or accepting a prompt takes precedence over any update. |
| Keyboard | Intercept unmodified Tab only when the existing composer has focus, the draft is empty, and a recommendation is visible. Copy the full text of the recommendation currently being displayed, including during the typing animation or at a rotation boundary. Keep it editable and leave sending to the existing submit action. Preserve Shift+Tab and ordinary focus traversal in all other cases, including a second Tab after insertion. |

## 5. Implementation Tasks

### Task 1. Define and stream the recommendations

- **Target** Backend API, response schema, and recommendation tests.
- **Requirements** Provide 24 starter prompts, split evenly between both kinds. When context supports it, offer two contextual candidates of each kind before the starters. Prefer applicable contextual candidates and use starter candidates to preserve alternation. For example, after a question about the final, offer “Show a shot map for the 2022 World Cup final” and “Which team had higher expected goals in the 2022 World Cup final?” as distinct recommendations. Use the existing conversation lookup conventions. Keep context reads bounded and release database connections before waiting between events. End the stream when the subscriber disconnects. Recommendation generation does not submit a turn or execute the proposed analysis.
- **Done check** With a controlled clock, capture whole recommendation events at 0, 5, 10, and 15 seconds. Verify alternating kinds, distinct adjacent prompts, scoped follow-up context, fallback behavior, and cleanup on cancellation.

### Task 2. Use the recommendations in the existing input

- **Target** Chat API client, active chat, and existing composer.
- **Requirements** Start with the blank-chat feed on an unsaved chat and use the conversation feed for an existing chat. Refresh context after a completed answer. Cancel the old subscription when the chat changes or unmounts, and ignore stale events even if one arrives during the switch. Bind the displayed prompt to the same value used for Tab acceptance. Keep the existing composer and submission flow.
- **Done check** In a new chat and after an answer, see the placeholder change after five seconds. Press Tab during the animation and just after completion. Verify that each resulting draft contains the full recommendation for that interval. While typing, wait through a tick and confirm the draft remains unchanged. Switch chats while a recommendation is pending and verify that the previous chat's prompt does not appear.

## 6. Acceptance Criteria & Verification

- [ ] An unsaved chat receives a recommendation before any message is submitted. No conversation or turn is created by opening the feed.
- [ ] An existing chat shows suggestions based on its own latest completed turn when relevant. Empty history and insufficient context use supported starters.
- [ ] A clock-controlled test verifies an immediate first event, one event per five-second interval, and strict alternation across successive replacements. Cancellation stops the stream.
- [ ] End-to-end testing through the normal browser route verifies the stream delivers events as they arrive. The existing placeholder reveals each prompt over 500 ms. With reduced motion enabled, it shows the full recommendation without animation.
- [ ] Tab copies the full current prompt as editable text and triggers no turn request. Drafts survive stream updates. Shift+Tab and ordinary Tab navigation still work outside the acceptance condition.
- [ ] Run `python -m unittest discover -s tests -p test_api_chat_recommendations.py` and `python -m unittest discover -s tests -p test_api_chat_sse.py` from the repository root. Run the existing frontend lint and build checks from `frontend/` and verify the browser scenarios above.
