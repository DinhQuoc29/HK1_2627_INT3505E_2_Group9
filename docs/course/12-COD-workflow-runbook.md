# COD workflow and verification

This runbook covers MB-06 to MB-08. MB-09 payment sandbox remains separate. COD money
collection and refunds are recorded manually; the application does not transfer money.

## Roles and transitions

| Actor | Action | Result |
| --- | --- | --- |
| Buyer | Places COD checkout | One `placed` order and `pending_collection` amount per shop; seller receives a notification. |
| Seller | Selects **Confirm COD order**, then **Mark as dispatched** | Order becomes `shipping`; buyer receives status notifications. |
| Seller | Selects **Record COD collected** | Payment becomes `collected`. The system creates a reference and the order stays in `shipping`. |
| Buyer | Confirms receipt after the seller records payment | Order becomes `delivered`. The seller receives a notification. |
| Buyer | Reports missing parcel while shipping | `delivery_issue` case opens; receipt confirmation is blocked until admin decides. |
| Admin | Confirms delivery with evidence | Case becomes `resolved_delivered`; order becomes `delivered`. |
| Admin | Cancels delivery with a reason | Order becomes `cancelled`; uncollected COD is voided, collected COD becomes `refund_pending`. |
| Buyer | Requests return within seven days of receipt | `return_request` case opens for damage, wrong item, or mismatch with description. |
| Seller or admin | Approves or rejects return with reason | Approved return assigns return shipping to seller. Admin can override a seller rejection. |
| Seller or admin | Records physical return | Stock is restored once. A collected COD case remains `refund_pending` until manual refund is verified. |
| Seller or admin | Records verified refund reference | Case becomes `refunded`; buyer receives a notification. |

Case state is separate from order state and COD collection state. An approved return does
not automatically change the order's historical `delivered` status. A delivery cancellation
does not restore stock until the parcel comes back. Case records retain the actor, time,
reason, refund amount and reference. The notification inbox is private to each user, and
event keys prevent duplicate messages when a request is retried.

## Local verification on an isolated database

Use a database whose name ends in `_test`. The following commands assume PostgreSQL is
exposed on port `15432`, RabbitMQ on `5673`, Chrome is installed, and the development
passwords from the Compose file are in use. Create `emarket_browser_test` once, then
reset only that database before a browser test run:

```powershell
docker compose exec -T postgres psql -U emarket -d postgres -c "CREATE DATABASE emarket_browser_test"
$env:DATABASE_URL='postgresql+psycopg://emarket:emarket_dev@127.0.0.1:15432/emarket_browser_test'
uv run --locked --env-file .env python -m scripts.reset_demo --yes
```

In separate terminals, start the isolated API and frontend:

```powershell
$env:DATABASE_URL='postgresql+psycopg://emarket:emarket_dev@127.0.0.1:15432/emarket_browser_test'
$env:EMARKET_APP_ORIGIN='http://127.0.0.1:5174'
uv run --locked --env-file .env uvicorn backend.app.main:app --host 127.0.0.1 --port 8011 --forwarded-allow-ips 127.0.0.1 --no-access-log
```

```powershell
$env:EMARKET_API_PROXY_TARGET='http://127.0.0.1:8011'
npm.cmd --prefix frontend run dev -- --host 127.0.0.1 --port 5174
```

Then run the checks from the repository root:

```powershell
$env:TEST_DATABASE_URL='postgresql+psycopg://emarket:emarket_dev@127.0.0.1:15432/emarket_ci_test'
$env:TEST_AMQP_URL='amqp://emarket:emarket_dev@127.0.0.1:5673/emarket_ci_test'
uv run --locked --env-file .env python -m pytest -q
npm.cmd --prefix frontend run build
$env:E2E_DATABASE_NAME='emarket_browser_test'
npm.cmd --prefix frontend run test:e2e
uv run --locked python -m scripts.export_openapi --check
```

While COD collection is pending, **Confirm receipt** stays disabled and the buyer can report
a missing parcel. An early `POST /api/v1/orders/{order_id}/confirm-receipt` returns
`409 order_not_receivable`. After collection, the buyer page enables the button on its
next refresh. An open dispute still requires admin review.

The browser test creates a fresh COD order through the isolated API, then drives the
buyer and seller interfaces through dispatch, receipt, return and manual refund. It
also checks that the buyer's notification opens the correct order. Reruns create a new
order; resetting the isolated database is useful when a clean demo is needed.

The Postman collection has an optional **COD cases and notifications** folder. Set
`orderId` and `shopId` to a COD order and its shop before using that folder. Save a
created case's `caseId` for seller/admin actions. Use the matching buyer, seller, and
admin tokens. Postman requests that change data send the configured `origin` header.

## Demo limits

Dispatch records the time automatically. The seller does not need to enter a carrier or tracking number.
Evidence and refund references are recorded by people; the app does not verify a carrier
signature or bank transfer. Email and payment sandbox integration remain outside MB-06
through MB-08.
