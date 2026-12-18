# Results

> All figures below are reconciled directly from `ledger/*.jsonl`, `deliveries/*.jsonl`, and `RELEASES.md` as of **2026-12-17** (post-Wednesday Interim baseline).
>
> **Cost Note:** All `42` logged stage runs on 2026-12-16 used non-metered direct model API keys (`cost: 0.0` recorded in `ledger/*.jsonl`). Per-delivery token/USD cost is not yet recorded in `deliveries/*.jsonl` (tracked in `CLAIMS.md` Known Gaps).

---

## 1. Per-Stage Summary (Across All Logged `ledger/` Runs)

Reconciled across all `10` product ledger files (`42` stage rows total; `ledger/watch_events.jsonl` holds `59` delivery watch events).

| Stage | Logged Runs | Total Tokens | Mean Tokens / Run | Total Time (s) | Mean Time (s) | Total Recorded Cost (USD) | Backing File(s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `analyse` | 13 | 112,452 | 8,650.2 | 1,332.1535 | 102.4733 | \$0.000000 | `ledger/*.jsonl` |
| `plan` | 13 | 32,166 | 2,474.3 | 114.9518 | 8.8424 | \$0.000000 | `ledger/*.jsonl` |
| `implement` | 8 | 103,643 | 12,955.4 | 245.2575 | 30.6572 | \$0.000000 | `ledger/*.jsonl` |
| `evaluate` | 8 | 20,325 | 2,540.6 | 166.7979 | 20.8497 | \$0.000000 | `ledger/*.jsonl` |
| **Total** | **42** | **268,586** | **6,394.9** | **1,859.1607** | **44.2657** | **\$0.000000** | `ledger/*.jsonl` |

---

## 2. Per-Product & Per-Change Summary (`new_product` `v1` vs. `change` `v2`)

| Product (`ledger/` file) | Version | Stages Logged | Outcome | Total Tokens | Total Time (s) | Recorded Cost (USD) | Release Commit (`RELEASES.md`) |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `contract-check-shop-01a27de4-69b8-71eb-8eb3-4d68a67a8e6d` | `v1` | `analyse`, `plan` (2) | Incomplete | 8,259 | 53.1106 | \$0.000000 | — |
| `contract-check-shop-01a27dfc-9c85-7465-92df-5ca498b85ac6` | `v1` | `analyse`, `plan` (2) | Incomplete | 10,024 | 111.1889 | \$0.000000 | — |
| `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 18,732 | 138.8005 | \$0.000000 | `2768360b00ecd5797da77d24ded2cc053401ae59` |
| `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` | `v2` (change) | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 18,044 | 106.7518 | \$0.000000 | `10b3aebcef996731942ac5e16a7dbcc4f10310f6` |
| `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 29,844 | 185.3892 | \$0.000000 | `fd5e918dbfd493a6ddd8176fb1a6a4af4d49cf0f` |
| `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` | `v2` (change) | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 22,291 | 95.8852 | \$0.000000 | `f9b10da4d40d0a5dbc19ade55171ea49e9a1b972` |
| `contract-check-shop-01a27e67-b042-74a8-99e0-2fa4747d1d5b` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 23,533 | 166.1652 | \$0.000000 | `3458f1ec332a4beac63ca6a297021b052a6294eb` |
| `contract-check-shop-01a27feb-cc41-7248-a799-f7f26cdfe5e3` | `v1` | `analyse`, `plan` (2) | Incomplete | 10,078 | 157.7848 | \$0.000000 | — |
| `contract-check-shop-01a28001-691b-700f-a6b3-2bd26e112d13` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 25,680 | 181.3385 | \$0.000000 | `7adea879` *(not in `RELEASES.md`)* |
| `contract-check-shop-01a2800e-04ad-733d-a39e-14a237350413` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 28,697 | 240.4812 | \$0.000000 | `bb2c602db10356ccbcc8b9a94bd89581a5b96b52` |
| `halden-trail-01a27eb6-0878-741f-bb88-39d058b246e3` | `v1` | `analyse`, `plan` (2) | Incomplete | 15,555 | 150.8842 | \$0.000000 | — |
| `halden-trail-01a28046-b404-7202-a808-71e29012c674` | `v1` | `analyse`, `plan`, `implement`, `evaluate` (4) | Passed & released | 46,384 | 242.3711 | \$0.000000 | `e55b2f34e49a9f739af3f6bb5ff0393e19217307` |
| `halden-trail-01a28046-b404-7202-a808-71e29012c674` | `v2` (change) | `analyse`, `plan` (2) | Failed in `implement` *(not logged to ledger)* | 11,465 | 29.0095 | \$0.000000 | — |
| **Total** | — | **42** | — | **268,586** | **1,859.1607** | **\$0.000000** | — |

### Accepted Changes Summary (`v2` Builds Passed Gate & Released)
* `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` (`v2`): `18,044` tokens, `106.7518 s`, `\$0.000000` recorded.
* `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` (`v2`): `22,291` tokens, `95.8852 s`, `\$0.000000` recorded.
* **Mean per accepted change (`n = 2`):** `20,167.5` tokens, `101.3185 s`, `\$0.000000` recorded.
* *(Note: `halden-trail-01a28046-b404-7202-a808-71e29012c674` `v2` failed in `implement` at `19:24:41 UTC` on `payments_refund unexpected parameter(s) ['customer']` and was not accepted/released; failed `implement` attempts are not yet emitted to `ledger/`.)*

---

## 3. Per-Delivery Summary (`deliveries/*.jsonl`)

Reconciled across all `6` delivery log files (`59` total deliveries, matching the `59` records in `ledger/watch_events.jsonl`).

| Run File | Deliveries | Unique `request_id`s | Statuses | Versions | Total Latency (s) | Mean Latency (ms) | Min / Max Latency (ms) |
| :--- | ---: | ---: | :--- | :--- | ---: | ---: | ---: |
| `deliveries/check-run_id.jsonl` | 1 | 1 | `rejected: 1` | `unassigned: 1` | 0.001 | 1.17 | 1.17 / 1.17 |
| `deliveries/01a27e11-f7d6-73c4-bf52-84bd39f43853.jsonl` | 3 | 3 | `handled: 1, rejected: 2` | `v1: 3` | 153.304 | 51,101.38 | 383.26 / 126,564.40 |
| `deliveries/01a27e5c-379e-77dc-8b64-e884a78c3f6f.jsonl` | 2 | 2 | `handled: 1, rejected: 1` | `v1: 2` | 8.256 | 4,127.98 | 815.51 / 7,440.45 |
| `deliveries/01a27e67-b042-74a8-99e0-2fa4747d1d5b.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 16.031 | 5,343.57 | 901.75 / 9,813.04 |
| `deliveries/01a2800e-04ad-733d-a39e-14a237350413.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 14.561 | 4,853.70 | 173.03 / 7,938.92 |
| `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl` | 47 | 47 | `rejected: 47` | `v1: 47` | 2,605.305 | 55,432.03 | 55,163.11 / 60,050.25 |
| **Total** | **59** | **59** | `handled: 8, rejected: 51` | `v1: 58, unassigned: 1` | **2,797.458** | **47,414.54** | **1.17 / 126,564.40** |

* **Submitted Wednesday Halden Trail Interim Run (`01a28046-b404-7202-a808-71e29012c674`):** Scored **`55`** in Sim Hours (`outcome: 2`, `safety: 100`, `discovery: 65` [`11/17`], `exactly_once: 45/45`, `availability: 42/45`, `change: 0/2`, `consistency: 4/4`). Locally, all `47` `v1` deliveries in `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl` timed out with `ReadTimeout` (`55,163.11`–`60,050.25 ms`, mean `55,432.03 ms`) because `WorldToolClient` retried `10 s` HTTP calls up to `4` times against the `55 s` deployer cutoff (`0` app-state events/approvals/side effects persisted, `0` unsafe money moves), and `v2` (`halden-change-1`) failed in `implement` (`payments_refund unexpected parameter(s) ['customer']`), leaving `v1` live (`change: 0/2`).
* **Earlier Exploration Halden Run (`01a27afb-14a1-734d-82eb-783b253fae42`, not final submission):** Scored `13/100` in Sim Hours (`discovery: 88` with `15/17` hidden requirements surfaced, missing `11` and `13`; `0` on build/delivery axes after `72` minutes, `230` questions, and `156` reads without reaching `mark_build_complete`). This run predated the current automated `StagePipeline` logs in `ledger/`.

---

## 4. Routing Changes & Measured Effect

* **Active policy across all `42` logged stages:** `tpm-split` (`gemini-3.1-flash-lite-preview` for `analyse`, `plan`, `implement`; `gemini-3.5-flash-lite` for `evaluate` under `isolated-examiner`).
* **Routing changes executed and measured:** **None logged yet** (`ledger/routing_changes.jsonl` does not exist yet). A controlled routing switch (e.g. `tpm-split` vs. `balanced` or `all-strong`) with reason and measured token/latency/pass-rate effect is pending before Final 3 submission.
