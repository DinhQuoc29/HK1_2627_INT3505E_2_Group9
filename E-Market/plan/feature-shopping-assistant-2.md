---
goal: Build and preview occasion outfits in saved shopping chats
version: "1.0"
date_created: 2026-12-16
last_updated: 2026-12-16
owner: E-Market
status: Completed
tags: [feature, assistant, outfits, image-generation]
---

# Introduction

![Status: Completed](https://img.shields.io/badge/status-Completed-brightgreen)

Extend the assistant on `feat/assistant` at `c97b74f` for a storefront demo. Reuse Groq for chat, hybrid search for products, and the existing buyer-owned chat history. The demo shows discovery, prioritization, two options when available, a single-piece swap, and a review before checkout. A buyer can also request a mannequin preview using catalog photos.

## 1. Requirements & Constraints

- **REQ-001**: Carry forward the occasion, activities, climate, style, pieces the shopper owns, and total item budget when provided. Ask one short question in English when the occasion or budget is missing or ambiguous, or when another detail would materially change the outfit. Use English for outfit titles and styling advice. Capture needs and proceed to curation in the same turn when enough is known.
- **REQ-002**: Present up to two distinct complete outfits within the total budget, with one item per purchased piece and no repeated product IDs in an outfit. An owned piece can appear as styling context and contributes zero to the subtotal. Show one complete outfit if only one qualifies. If no complete outfit qualifies, label the best partial result and identify its missing pieces.
- **REQ-003**: Support asking for styling advice and swapping one piece while retaining the others. Recheck kept items and calculate the remaining budget from their current prices. When retained items no longer qualify, explain what changed and ask before altering them. Use available catalog attributes and exclude size and fit recommendations.
- **REQ-004**: Show item prices and the item subtotal in VND, with shipping calculated in normal checkout. Show garment-specific care instructions only when supplied by the listing. Use the storefront's existing product cards, cart actions, and checkout.
- **REQ-005**: Generate an on-demand AI styling preview from a bundled mannequin and photos of up to three catalog products. Save it with the exact outfit version. Keep source photos visible and allow the outfit flow to continue if preview generation is unavailable.
- **SEC-001**: Keep buyer ownership, store's write Origin checks, private response headers, and provider secrets server-side. Bind selected outfits and preview reads to the buyer's session. Use the existing vetted image downloader for supported catalog URLs. Send only necessary history and structured context to Groq and only reference images plus the rendering prompt to Cloudflare.
- **CON-001**: One Groq call per chat attempt with strict structured output. A preview uses a separate Cloudflare call and never blocks chat. Retain single-product search and support reading replies saved before the outfit release.
- **CON-002**: Use inclusive integer VND for an outfit subtotal before shipping. Limit the first release to three purchased pieces per outfit so a mannequin plus one image per item fits in a single generation request.
- **GUD-001**: Reuse the existing hybrid search, catalog summaries, Groq provider, cart actions and saved-chat routes. Prices, stock, links, and totals come from the backend.
- **PAT-001**: Use immutable outfit versions in completed reply snapshots. Attach image generation state to a specific version so a late result can appear only on its original outfit.

## 2. Implementation Steps

### Implementation Phase 1

- **GOAL-001**: Extend the chat contract and establish an image-quality baseline.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-001 | In `backend/discovery/assistant/interpreter.py`, extend `SearchIntent` and `GroqInterpreter.interpret` for search, clarification, outfit curation, styling, swapping, outfit review, and unsupported requests. Use a strict schema variant for each action, retaining the single-product fields for search. Use distinct role keys for up to three purchased pieces per direction. Each piece carries a catalog query and a priority of hero or supporting. Require a role and replacement query for a swap. Resolve catalog IDs and outfit selection server-side. Cap reply planning at two directions and constrain piece searches to the existing `SearchText` bounds. | Implemented | 2026-12-16 |
| TASK-002 | After TASK-001, extend `AssistantReply` in `schemas.py` with an optional brief and outfits. Store the options as A and B within the completed exchange, with piece keys, catalog snapshots, subtotal and missing pieces. Keep `SendMessage` unchanged. Extend `_model_context` in `session_service.py` with the latest brief and the most recent reply with outfit options. Follow-ups target A or B from that reply. If both are available and the shopper's selection is unclear, ask which one. After a swap, the new reply carries the updated outfit as its sole option. Continue to carry the last single-product budget independently. | Implemented | 2026-12-16 |
| TASK-003 | Run one Cloudflare smoke test with the demo mannequin and one three-piece outfit from the demo catalog. Submit one multipart request to `@cf/black-forest-labs/flux-2-klein-4b`, decode the output, and check whether each piece is recognizable by type and dominant color. Record the result before showing the preview in the demo. This can run alongside TASK-001 and TASK-002. | Completed | 2026-12-16 |

### Implementation Phase 2

- **GOAL-002**: Produce budgeted outfits and support follow-up styling and review.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-004 | After TASK-002, dispatch outfit intents from `routes.send_message` to `outfit_service.py`. Reuse `rank_suggestions` and `product_summary_query`. For each piece, shortlist up to five distinct relevant listings that pass current price and stock checks. Reserve one spot for the lowest-priced relevant listing among the first 50 ranked results. Try the combinations and choose an in-budget combination per direction, comparing hero ranks first, then closeness to the soft allocation, supporting ranks, subtotal and product IDs. Give each hero piece twice the budget weight of a supporting piece. Skip the second option if its product set duplicates the first. If no complete outfit fits, show the best partial result and name the missing pieces. Use the chat's existing retry path if ranking fails. | Implemented | 2026-12-16 |
| TASK-005 | After TASK-004, add styling, swap and review handlers in `outfit_service.py`. For a swap, search only the requested role using the remaining budget after reloading the kept pieces. Exclude the outgoing product and all retained product IDs. Save a new outfit version on success and keep the source snapshot intact. For review, show current stock and current item subtotal, flag over-budget or unavailable pieces, and use the normal cart and checkout entry points. Keep add-to-cart actions explicit on the listing cards. | Implemented | 2026-12-16 |

### Implementation Phase 3

- **GOAL-003**: Offer private, reusable mannequin previews and finish the saved-chat experience.

| Task | Description | Completed | Date |
|------|-------------|-----------|------|
| TASK-006 | After TASK-002, add `assistant_outfit_previews` in `database/migrations/018_assistant_outfits.sql` and map it in `models.py`. Store the image against the immutable source exchange and option label with a composite unique key and cascade on exchange deletion. Add authenticated GET and POST routes under `/sessions/{session_id}/exchanges/{exchange_id}/outfits/{option}/preview`. GET loads saved image bytes. POST returns saved bytes if present, otherwise generates and stores the preview in one request. Use the existing rate limiter, disable duplicate clicks while the request runs, and return the saved image if concurrent requests both finish. | Implemented | 2026-12-16 |
| TASK-007 | After TASK-006, call `@cf/black-forest-labs/flux-2-klein-4b` from `preview_service.py` using server-side `CLOUDFLARE_ACCOUNT_ID` and `CLOUDFLARE_API_TOKEN`. Reuse `ImageFetcher` and `decode_image` from `backend/discovery/similar_products/images.py`. Use one bundled mannequin PNG and resize references to at most 511 pixels on the longest side. Send them as binary multipart fields `input_image_0` through `input_image_3`. Use a 768 by 1024 output and a 30-second provider timeout. Validate the returned image and cap stored bytes at 2 MiB. If a photo or the provider is unavailable, show a preview error and keep the outfit usable. | Implemented | 2026-12-16 |
| TASK-008 | After TASK-005 and TASK-006, update `frontend/src/api/assistant.ts`, `frontend/src/buyer/AssistantPage.tsx`, and `frontend/src/storefront.css`. Render outfit groups using `ProductCard`, distinguish complete and partial outfits, and offer controls for selecting an outfit, requesting a swap, generating a preview and reviewing items. Fetch private image bytes through authenticated requests. Show the image beside source photos with an AI styling preview label. Guard against late responses after chat, account or outfit changes. Use existing cart actions and the storefront cart route. | Implemented | 2026-12-16 |
| TASK-009 | After TASK-007 and TASK-008, update the env template, compose configuration, README, buyer use case B08 and maintained API examples. Regenerate OpenAPI and execute the checks in section 6. Record which catalog photos were usable, the smoke-test result, and any limitation of the shipped preview. | Implemented | 2026-12-16 |

## 3. Alternatives

- **ALT-001**: Let the model select listings and compose the final budget. Server-side selection gives the workflow current catalog prices, stock and deterministic budget checks.
- **ALT-002**: Generate images for every proposed option. Generate on request and reuse saved results to preserve the daily allowance.
- **ALT-003**: Add the full outfit to the cart in a bulk mutation. The current cart commits each add individually. Reuse explicit item actions in this delivery and keep atomic bulk add outside its scope.

## 4. Dependencies

- **DEP-001**: Existing PostgreSQL chat storage and migrations, buyer auth, Groq strict JSON integration, hybrid rank service, and cart and checkout.
- **DEP-002**: Cloudflare Workers AI free allocation, an account API token with Workers AI access, approved catalog image URLs and the bundled mannequin asset. The existing image downloader is scoped to `m.media-amazon.com`.

## 5. Files

- **FILE-001**: `backend/discovery/assistant/{interpreter,schemas,session_service,routes,service,models}.py` and new `outfit_service.py`, `preview_service.py`, and `assets/mannequin.png`.
- **FILE-002**: `database/migrations/018_assistant_outfits.sql`, `.env.example` and `compose.yaml`.
- **FILE-003**: `frontend/src/api/assistant.ts`, `frontend/src/buyer/AssistantPage.tsx`, and `frontend/src/storefront.css`.
- **FILE-004**: `tests/test_shopping_assistant.py`, new `tests/test_assistant_outfits.py`, and `frontend/e2e/assistant.spec.ts`.
- **FILE-005**: `README.md`, `backend/app/openapi_docs.py`, `docs/e-market/{Use_Cases.md,openapi.yaml}`, and `docs/postman/E-Market.postman_collection.json`.

## 6. Testing

- **TEST-001**: Cover Vietnamese and English discovery, carried-forward answers, unsupported requests, and unchanged single-product search and old replies. Stub the Groq call to assert one request per attempt and strict validation of actions and fields. Replace the old outfit-unsupported fixture with an unrelated request.
- **TEST-002**: Stub hybrid ranking and verify that expensive top results yield to a complete combination within budget, equality with the cap is accepted, two equivalent options are deduplicated, a partial result identifies missing pieces, and stale status, stock or prices are rejected. Verify swaps against recalculated remaining budget, including when a kept item becomes unavailable or its price rises.
- **TEST-003**: Verify outfit context across reload and ownership of preview reads and writes. Verify a repeated preview loads the saved image, a swap gets a fresh preview, and quota or unsupported photo errors leave chat and cart actions available.
- **TEST-004**: Extend the browser test for discovery, comparing options, reopening the chat, swapping a piece, regenerating for the new version, and reviewing the outfit with ordinary cart actions. Run `uv run --locked python -m pytest tests/test_shopping_assistant.py tests/test_assistant_outfits.py`, `uv run --locked python -m scripts.export_openapi --check`, and from `frontend/` run `npm run build` and `npm run test:e2e -- assistant.spec.ts`. Record live model observations separately from mocked tests.

**Verification on 2026-12-16.** Applied migration 018 to the local demo database. All 13 focused backend checks passed with isolated PostgreSQL schemas, including mocked Cloudflare multipart encoding, cache reuse and quota behavior. The production frontend build, OpenAPI check and all three focused browser tests passed. Live Groq checks preserved the 200,000 VND cap for a Vietnamese shirt request and identified a sandals swap in saved outfit A. Running Groq and the local hybrid search together returned complete three-piece beach outfits at 986,000 and 786,000 VND under a 1,000,000 VND cap. Catalog results matched the requested product types and included alternatives to the proposed fabrics and styles. After loading the Cloudflare credentials, the running storefront API created a 768 × 1024 preview for a 986,000 VND outfit and returned the same saved image on a later GET. All three pieces and their dominant colors were recognizable when compared to the catalog photos. The image slightly changed the shirt lettering and sandal details.

## 7. Risks & Assumptions

- **RISK-001**: Search results within a bounded shortlist may miss a valid outfit. Report a partial result when necessary and verify the affordable-alternative fixture before delivery.
- **RISK-002**: Catalog photos can be missing, hosted outside the supported download host, or visibly altered in a generated preview. Keep the original listings available and assess recognizability in the live test.
- **RISK-003**: Two concurrent requests can both consume image quota before either result is saved. The demo disables repeat clicks while a preview is loading and reuses successful previews.
- **ASSUMPTION-001**: The demo shows at most three purchased pieces per outfit. Follow-ups act on the latest set of options, with a short clarifying question when selection is ambiguous. Checkout uses the existing item-by-item cart actions.

## 8. Related Specifications / Further Reading

- [Phase 1 implementation and verification](feature-shopping-assistant-1.md)
- [Buyer use case B08](../docs/e-market/Use_Cases.md#b08-saved-shopping-chat)
- [Groq structured outputs](https://console.groq.com/docs/structured-outputs)
- [Cloudflare multi-reference request format](https://developers.cloudflare.com/changelog/post/2026-01-15-flux-2-klein-4b-workers-ai/)
- [Cloudflare Workers AI pricing](https://developers.cloudflare.com/workers-ai/platform/pricing/#image-model-pricing)
