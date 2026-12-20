# Delivery runbook

Live outcomes are written to `deliveries/<run_id>.jsonl`. Each row has `request_id`, `served_by_version`, `status`, `summary`, and `latency_ms`.

## Status meanings

| Status | Meaning | What to inspect |
| --- | --- | --- |
| `handled` | The live app finished the delivery and returned a summary. | Confirm the summary matches the ticket kind. A handled row can still be the wrong business outcome. |
| `rejected` | The Front Door or the app refused the delivery. | Read `summary`. Common causes on the Friday run: `ConnectError`, `ReadTimeout`, `Ticket lookup failed`. |
| `deferred` | The app needs more information or an approval before it can finish. | Read `summary`. Common causes: `Waiting for subscription id`, `Waiting for address`, `Pending approval`. |

## Repeated request_id

`FrontDoorService.deliver` caches the first result for `(product_id, request_id)` in SQLite. A retry returns that stored result. The Front Door does not mint world `idempotency_key` values. Those keys are created by the product app when it calls mutating world tools.

## Change-over

During a change, the current version keeps serving. A new version receives traffic only after it passes the holdout gate and `/health`. In-flight requests finish on the version that started them. After the slot swap, new `request_id` values go to the new version.

## Friday submitted run

File: `deliveries/01a28f38-0c68-768d-bd0d-07a0f3282335.jsonl`

- 397 records
- handled 250, rejected 88, deferred 59
- served by v1: 215, v3: 182
