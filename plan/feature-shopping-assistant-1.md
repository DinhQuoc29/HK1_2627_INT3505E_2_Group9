---
goal: Deliver LLM-assisted single-product search in saved buyer chats
version: "1.0"
date_created: 2026-12-15
last_updated: 2026-12-15
owner: E-Market
status: Completed
tags: [feature, discovery, assistant, persistence]
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-brightgreen)

The first delivery lets a buyer ask for one type of product, see ranked listings within their per-item budget, and resume that conversation later. It moves conversation history to PostgreSQL and uses Groq to interpret the request. Outfit building and total-budget combinations are deferred.

## 1. Requirements & Constraints

- **REQ-001**: For “I want a shirt under VND 200,000” and “Tôi muốn mua áo sơ mi dưới 200 nghìn”, extract a catalog search phrase for shirts and a 200,000 VND per-item cap. Support English and Vietnamese. Keep a prior cap on refinements unless the shopper changes or removes it. Allow a clear product request with no cap. Ask one short question if the product or budget is materially ambiguous.
- **REQ-002**: Return up to five distinct active, in-stock listings in hybrid rank order. Apply an inclusive cap to the listed unit price in VND before ranking and recheck the current catalog before rendering suggestions. Return an explicit empty result when nothing eligible matches. Render listing facts and links from catalog data.
- **REQ-003**: A signed-in buyer can start, list, reopen and continue their own chats across devices. A saved exchange contains the shopper message, its processing status, and the assistant reply with the listing details shown at reply time. Display previous suggestions as historical and open their normal product links for current details.
- **REQ-004**: A failed provider or search request leaves the shopper message saved and retryable. Re-sending a request after a lost response returns its saved reply without another provider call. A newly submitted message must wait while the latest message is unresolved.
- **SEC-001**: Apply the existing buyer auth and storefront mutation Origin check. Scope session and exchange queries by buyer ownership, return 404 for another buyer's session, and send `Cache-Control: no-store` on private responses. Keep provider credentials server-side.
- **SEC-002**: Send only the current shopper message, bounded chat context and relevant search constraints to the provider. Exclude account identifiers, contact details from profiles, auth data, and raw catalog records. Display a brief notice that chat is saved and relevant text goes to an external model. Keep chat text, prompts and provider payloads out of application logs.
- **CON-001**: Use Groq's free plan with `openai/gpt-oss-20b` as the proposed default. Make the model configurable. Make one model request per processing attempt, with explicit shopper retry on transient failures. Use no paid fallback or rule interpreter.
- **CON-002**: Support one product type per request. For an outfit or unrelated request, respond with the supported scope and invite the shopper to name one product. Keep checkout, personalized recommendations, and click tracking outside this delivery.
- **GUD-001**: Keep search behavior in the existing search service. The model produces validated search intent and never supplies product IDs, current prices, inventory, SQL, or product links.
- **PAT-001**: Reuse the existing buyer authentication, SQL migration conventions, catalog summaries, hybrid rank API, authenticated frontend requests, and listing cards.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: Define and verify persistent, buyer-owned chat storage before exposing any routes.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-001 | Add `database/migrations/017_assistant_sessions.sql` and `backend/discovery/assistant/models.py`. Create `assistant_sessions` with UUID primary key, buyer FK to `users(id)`, title, and UTC creation/update times. Create `assistant_exchanges` with bigint identity key, session FK, client message UUID, shopper text, status (`pending`, `completed`, `failed`), attempt UUID, lease expiry, optional JSONB reply, and UTC timestamps. Enforce unique client message UUID per session and consistency between status, lease, and reply. Index sessions by buyer, updated time and ID, and exchanges by session and descending ID. | Completed | 2026-12-15 |
| TASK-002 | After TASK-001, add `backend/discovery/assistant/session_service.py`. Implement `create_session`, `list_sessions`, `get_session`, `claim_exchange`, `complete_exchange`, and `fail_exchange`. Use the client-generated session UUID for idempotent creation. Serialize claims for each chat by briefly locking its owner-scoped session row. A claim saves the shopper message and a 90-second lease before any network call. Completed retries return the stored reply. An in-progress duplicate or new message during an unresolved turn returns 409. A retry of the latest failed exchange or expired lease can claim it again with a fresh attempt UUID. Return 409 when an existing client message UUID is reused with different text. Finalize only if the attempt UUID still matches, so a late attempt cannot overwrite a newer one. Use the first message, trimmed to 60 characters, as the title. | Completed | 2026-12-15 |

### Implementation Phase 2

- **GOAL-002**: Produce a validated search intent with one model call and verify the resulting catalog cards.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-003 | In `backend/discovery/assistant/interpreter.py`, replace the rule and Claude implementations with `GroqInterpreter`. Use the existing `httpx` dependency against `https://api.groq.com/openai/v1/chat/completions` with `GROQ_API_KEY`, optional `EMARKET_ASSISTANT_MODEL`, and a 15-second HTTP timeout. Require strict JSON with all properties present and extra properties forbidden. Validate `action` (`search`, `clarify`, `unsupported`), `query` (nullable, 1–200 characters when present), `max_price_vnd` (nullable positive whole VND within bigint range), and `question` (nullable, 1–250 characters). Search requires a query and no question. Clarify requires a question and no query or price. Unsupported carries no payload fields. Normalize common Vietnamese VND expressions through the prompt and use catalog-friendly search vocabulary. | Completed | 2026-12-15 |
| TASK-004 | In `backend/discovery/assistant/service.py`, implement `build_reply` after TASK-003. For a search action, reuse the current `_eligible_ids` and `request_ranking(RankRequest(q=..., eligible_ids=...))` path. Recheck status, stock and the cap from current catalog rows; preserve ranked order, skip repeated IDs and stop after five. Reuse current catalog-based explanation helpers. Make search failure retryable and render clarify, unsupported and empty-match replies without a second model call. Release the catalog read transaction before calling hybrid search. | Completed | 2026-12-15 |
| TASK-005 | After TASK-002 and TASK-003, build model context from the latest six completed exchanges and the most recent successful search's saved query and cap, even if that search falls outside those six, plus the newly claimed shopper message. Send only message text and prior search constraints, with persisted assistant text trimmed to 500 characters per turn. Use structured output and server validation to enforce available actions regardless of user text. Keep the full history in PostgreSQL. | Completed | 2026-12-15 |

### Implementation Phase 3

- **GOAL-003**: Ship the authenticated saved-chat experience and publish matching API documentation.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-006 | After TASK-002, TASK-004 and TASK-005, update `backend/discovery/assistant/routes.py` and `schemas.py`. Add `POST /api/v1/assistant/sessions` (client UUID), `GET /api/v1/assistant/sessions` (20 per page, keyset by updated time and ID), `GET /api/v1/assistant/sessions/{session_id}` (newest 50 exchanges, older cursor by exchange ID, render in ascending order), and `POST /api/v1/assistant/sessions/{session_id}/messages` (client message UUID and 1–1000 characters of text). Apply auth, Origin validation on writes, privacy headers, and the existing reply rate limiter. Claim before calling the provider, then complete or fail the exchange. Map busy requests to 409, quotas to retryable 429, and provider, schema, or ranking failures to retryable 503. Return the exchange UUID of the client message in error recovery responses and forward a valid provider `Retry-After` when available. Retire `POST /api/v1/assistant/replies` in this release alongside its client migration. | Completed | 2026-12-15 |
| TASK-007 | After TASK-006, update `frontend/src/api/assistant.ts`, `frontend/src/buyer/AssistantPage.tsx`, `frontend/src/main.tsx`, and `frontend/src/storefront.css` as needed. Use `requestForBuyer`, preserve `/assistant` as the entry point, and use `/assistant?session=<uuid>` for a selected chat. Show signed-out buyers the existing sign-in entry point and return them to the assistant after sign-in. Add new chat, session history, older messages, persisted suggestions, loading/error states, and retry with the original client message UUID. Guard against rendering late responses after chat/account switches. Reuse listing cards and links, and label saved results with their original reply time on reopen. A reloaded pending exchange offers retry after lease expiry without duplicating the original message. | Completed | 2026-12-15 |
| TASK-008 | After TASK-006, update `.env.example`, `README.md`, `backend/app/openapi_docs.py`, `docs/course/04-API-Guide.md`, and the maintained Postman examples. Regenerate `docs/e-market/openapi.yaml` via `scripts.export_openapi`. Document setup on the free Groq plan, the buyer-only API and retry behavior, and mark the delivered scope in the product docs after acceptance. | Completed | 2026-12-15 |
| TASK-009 | After TASK-007 and TASK-008, run the focused automated checks in section 6. Smoke-test the normal storefront with a configured free-tier key and seeded, eligible shirts. Record the results and any limitations before marking the plan complete. | Completed | 2026-12-15 |

## 3. Alternatives

- **ALT-001**: Direct model tool calls could issue search requests mid-conversation. Use a single structured intent and let the backend orchestrate search so each attempt uses one provider call and shares storefront catalog validation.
- **ALT-002**: Browser-local history can be implemented without a backend migration. Store buyer-owned history in PostgreSQL so it can be resumed across devices.
- **ALT-003**: Guest identities or retaining the public stateless endpoint would preserve guest chat. This plan proposes signed-in chat with one lifecycle and ownership model. Review this product change at approval.

## 4. Dependencies

- **DEP-001**: PostgreSQL, existing `users` table, migration runner and buyer authentication.
- **DEP-002**: Existing hybrid rank service and catalog read functions. No new search infrastructure is required.
- **DEP-003**: An eligible Groq free account and a server-side `GROQ_API_KEY`. Automated tests replace the external provider with a stub.

## 5. Files

- **FILE-001**: `database/migrations/017_assistant_sessions.sql`, `compose.yaml`, `backend/discovery/assistant/models.py`, and `backend/discovery/assistant/session_service.py` for persistence and retry handling.
- **FILE-002**: `backend/discovery/assistant/{interpreter,service,schemas,routes}.py` for model integration, catalog validation and the HTTP contract.
- **FILE-003**: `frontend/src/{api/assistant.ts,buyer/AssistantPage.tsx,main.tsx,storefront.css}` for authenticated saved chats.
- **FILE-004**: `tests/test_shopping_assistant.py` and `frontend/e2e/assistant.spec.ts` for focused regressions.
- **FILE-005**: `.env.example`, `README.md`, `backend/app/openapi_docs.py`, `docs/e-market/{features.md,Use_Cases.md,Requirements.md,Specifications.md,openapi.yaml}`, `docs/course/04-API-Guide.md`, and `docs/postman/E-Market.postman_collection.json` for configuration, product scope and API examples.

## 6. Testing

- **TEST-001**: In `tests/test_shopping_assistant.py`, stub the provider and ranking interfaces. Verify one provider call per attempt, the English and Vietnamese 200,000 VND shirt cases including an exact-price match, a budget refinement using saved context, clear product search without a cap, clarification, unsupported outfit requests, empty results, invalid structured output, and rejection of stale, inactive, out-of-stock, or over-cap listings. Check rank order, deduplication, and the five-result limit.
- **TEST-002**: Use an isolated migrated PostgreSQL schema. Verify cross-buyer reads and writes fail, missing auth and invalid Origin are rejected, pagination retrieves history, and results persist across requests. Check 429/503 retry, response replay without repeating the provider call, simultaneous sends, stale lease recovery, and late completion from an earlier attempt.
- **TEST-003**: In `frontend/e2e/assistant.spec.ts`, verify a signed-in buyer can create a chat, submit a budgeted request, refresh, reopen it from history and continue. Exercise retry with the original UUID and ensure switching chats avoids displaying a late reply in the wrong chat.
- **TEST-004**: Run `uv run --locked python -m pytest tests/test_shopping_assistant.py` and `uv run --locked python -m scripts.export_openapi --check`. From `frontend/`, run `npm run build` and `npm run test:e2e -- assistant.spec.ts`. Run the live smoke test separately with the free key and verify the suggested listing links, stock, and prices.

**Verification on 2026-12-15.** All 10 focused backend tests passed against isolated PostgreSQL using the project's installed virtual environment. The OpenAPI check, production frontend build, and both focused browser tests passed. A separate live browser smoke test used Groq and the existing search service with a temporary catalog indexed for both text and semantic search. The Vietnamese 200,000 VND request included the exact-price shirt, excluded the over-budget and out-of-stock shirts, survived a reload, and returned only the cheaper shirt after a 160,000 VND follow-up. The selected listing link opened its product page.

## 7. Risks & Assumptions

- **RISK-001**: Valid JSON can contain a misread price or product. Cover Vietnamese shorthand, mixed-language requests and budget refinements with prompt examples and acceptance checks. When the model identifies a material ambiguity, persist a clarification and skip ranking.
- **RISK-002**: Free quotas and availability can change. Surface the retry state without losing the conversation. An expired lease can allow a repeated provider call after an interrupted attempt, but the attempt ID protects the persisted reply.
- **RISK-003**: Price and stock can change after the reply is saved. Label history as historical and show current catalog facts for each newly generated reply.
- **ASSUMPTION-001**: Saved chat is available to authenticated buyers. The proposed change requires sign-in on the existing Assistant page and retires its guest endpoint.
- **ASSUMPTION-002**: Existing chats on the stateless implementation are held by the browser while the page is open. There is no server-side history to backfill. A full conversation is saved going forward; model context is bounded as specified in TASK-005.

## 8. Related Specifications / Further Reading

- [Product discovery features](../docs/e-market/features.md#shopping-assistant)
- [Buyer use case B08](../docs/e-market/Use_Cases.md#b08-saved-shopping-chat)
- [Marketplace specifications](../docs/e-market/Specifications.md)
- [Groq free plan limits](https://console.groq.com/docs/rate-limits) and [structured outputs](https://console.groq.com/docs/structured-outputs)
