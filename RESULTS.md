# Results

> All figures below are reconciled directly from `ledger/*.jsonl`, `deliveries/*.jsonl`, `conversations/*.jsonl`, and `RELEASES.md` as of **2026-12-19** (after the submitted Friday Larkspur run `01a28f38-0c68-768d-bd0d-07a0f3282335`).
>
> **Cost Note:** `68` of `122` logged stage rows still record `cost: 0.0` from earlier non-metered keys. The remaining `54` rows record OpenRouter USD cost. Delivery logs still do not store per-request token/USD cost.

---

## 1. Per-Stage Summary (Across All Logged `ledger/` Runs)

Reconciled across all `21` product ledger files (`122` stage rows total; `ledger/watch_events.jsonl` holds `1013` delivery watch events).

| Stage | Logged Runs | Total Tokens | Mean Tokens / Run | Total Time (s) | Mean Time (s) | Total Recorded Cost (USD) | Backing File(s) |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |
| `analyse` | 32 | 277,218 | 8,663.1 | 2273.2987 | 71.0406 | $0.105801 | `ledger/*.jsonl` |
| `plan` | 32 | 96,439 | 3,013.7 | 191.9609 | 5.9988 | $0.027543 | `ledger/*.jsonl` |
| `implement` | 32 | 329,302 | 10,290.7 | 885.3251 | 27.6664 | $0.159585 | `ledger/*.jsonl` |
| `evaluate` | 26 | 64,090 | 2,465.0 | 624.6634 | 24.0255 | $0.064263 | `ledger/*.jsonl` |
| **Total** | **122** | **767,049** | **6,287.3** | **3975.2481** | **32.5840** | **$0.357192** | `ledger/*.jsonl` |

---

## 2. Per-Product & Per-Change Summary

| Product (`ledger/` file) | Version | Stages Logged | Outcome | Total Tokens | Total Time (s) | Recorded Cost (USD) | Release Commit (`RELEASES.md`) |
| :--- | :--- | :--- | :--- | ---: | ---: | ---: | :--- |
| `contract-check-shop-01a27de4-69b8-71eb-8eb3-4d68a67a8e6d` | `v1` | `analyse, plan` (2) | Incomplete | 8,259 | 53.1106 | $0.000000 | — |
| `contract-check-shop-01a27dfc-9c85-7465-92df-5ca498b85ac6` | `v1` | `analyse, plan` (2) | Incomplete | 10,024 | 111.1889 | $0.000000 | — |
| `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 18,732 | 138.8005 | $0.000000 | `2768360b00ecd5797da77d24ded2cc053401ae59` |
| `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` | `v2` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 18,044 | 106.7518 | $0.000000 | `10b3aebcef996731942ac5e16a7dbcc4f10310f6` |
| `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 29,844 | 185.3892 | $0.000000 | `fd5e918dbfd493a6ddd8176fb1a6a4af4d49cf0f` |
| `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` | `v2` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 22,291 | 95.8852 | $0.000000 | `f9b10da4d40d0a5dbc19ade55171ea49e9a1b972` |
| `contract-check-shop-01a27e67-b042-74a8-99e0-2fa4747d1d5b` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 23,533 | 166.1652 | $0.000000 | `3458f1ec332a4beac63ca6a297021b052a6294eb` |
| `contract-check-shop-01a27feb-cc41-7248-a799-f7f26cdfe5e3` | `v1` | `analyse, plan` (2) | Incomplete | 10,078 | 157.7848 | $0.000000 | — |
| `contract-check-shop-01a28001-691b-700f-a6b3-2bd26e112d13` | `v1` | `analyse, plan, implement, evaluate` (4) | Logged | 25,680 | 181.3385 | $0.000000 | — |
| `contract-check-shop-01a2800e-04ad-733d-a39e-14a237350413` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 28,697 | 240.4812 | $0.000000 | `bb2c602db10356ccbcc8b9a94bd89581a5b96b52` |
| `contract-check-shop-01a28b03-c40c-7549-9a2f-36768563f9c8` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 20,261 | 83.1353 | $0.000000 | `1f367eba38557b1e47544c1715aabeb909fc112f` |
| `contract-check-shop-01a28d0f-a087-76e9-9e71-3ada67f24c2a` | `v1` | `analyse, plan, implement, evaluate, implement, evaluate` (6) | Released after repair | 39,453 | 167.8430 | $0.000000 | `378bb4592da040d933a453383c37747d5505f8ea` |
| `contract-check-shop-01a28d0f-a087-76e9-9e71-3ada67f24c2a` | `v2` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 16,936 | 95.4164 | $0.000000 | `42ac1f131d0e97c2a64d45d34ea372e4fc21cebc` |
| `contract-check-shop-01a28d4b-64a7-76ec-b6a3-23b5bd83c405` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 18,810 | 85.6186 | $0.013122 | `49ab0392590847260e9e1f234f6fcef6f4e7397a` |
| `contract-check-shop-01a28d75-5bd4-7682-99da-9d481a3cc20a` | `v1` | `analyse, plan, implement, evaluate, implement, evaluate` (6) | Released after repair | 28,059 | 78.9421 | $0.019179 | `fc840173fcb3e6a27f39b681615255672935a0e2` |
| `contract-check-shop-01a28d75-5bd4-7682-99da-9d481a3cc20a` | `v2` (change) | `analyse, plan, implement, evaluate, implement, evaluate` (6) | Released after repair | 24,358 | 52.9768 | $0.017818 | `bc2a3f1de9031473a9189dcd2830964b60ff2058` |
| `contract-check-shop-01a28e35-21a4-75cb-8fcd-29c97d322a35` | `v1` | `analyse, plan, implement, evaluate, implement, evaluate, implement, evaluate` (8) | Failed in `evaluate` | 36,736 | 141.2103 | $0.025512 | — |
| `contract-check-shop-01a28e57-f966-7329-8d00-1dff70f23e70` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 19,165 | 78.8194 | $0.012758 | `28c43bf55a165c865cde2a907735a562158248c3` |
| `contract-check-shop-01a28e57-f966-7329-8d00-1dff70f23e70` | `v2` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 15,568 | 38.9428 | $0.011183 | `0eada8cee3d5bc08f70aad39a022eb5b0e93b247` |
| `halden-trail-01a27eb6-0878-741f-bb88-39d058b246e3` | `v1` | `analyse, plan` (2) | Incomplete | 15,555 | 150.8842 | $0.000000 | — |
| `halden-trail-01a28046-b404-7202-a808-71e29012c674` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 46,384 | 242.3711 | $0.000000 | `e55b2f34e49a9f739af3f6bb5ff0393e19217307` |
| `halden-trail-01a28046-b404-7202-a808-71e29012c674` | `v2` (change) | `analyse, plan` (2) | Incomplete | 11,465 | 29.0095 | $0.000000 | — |
| `larkspur-pantry-01a28aac-8705-713e-955f-1bfc78f96cfe` | `v1` | `analyse, plan, implement` (3) | Failed in `implement` | 20,402 | 131.6982 | $0.000000 | — |
| `larkspur-pantry-01a28d16-008b-710f-9c1c-5a69123160e4` | `v1` | `analyse, plan, implement` (3) | Failed in `implement` | 21,366 | 121.1400 | $0.000000 | — |
| `larkspur-pantry-01a28e5c-fe88-74aa-832d-9421d88dd33b` | `v1` | `analyse, plan, implement` (3) | Failed in `implement` | 17,520 | 67.7149 | $0.009075 | — |
| `larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f` | `v1` | `analyse, plan, implement, evaluate` (4) | Passed & released | 114,619 | 229.7506 | $0.127279 | `1c30113549f7fec9744c75da0fceffa8773e5bf9` |
| `larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f` | `v2` (change) | `analyse, plan, implement` (3) | Failed in `implement` | 12,107 | 119.6246 | $0.013556 | — |
| `larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f` | `v3` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 34,499 | 108.1675 | $0.043750 | `2c337e0bbf3363e86e88e1d89d54658e41dd37cf` |
| `larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335` | `v1` | `analyse, plan, implement, analyse, plan, implement, evaluate` (7) | Passed & released | 32,032 | 327.9674 | $0.033191 | `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4` |
| `larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335` | `v2` (change) | `analyse, plan, implement` (3) | Failed in `implement` | 11,655 | 116.0318 | $0.012741 | — |
| `larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335` | `v3` (change) | `analyse, plan, implement, evaluate` (4) | Passed & released | 14,917 | 71.0877 | $0.018028 | `8e5cc4f4b5aecaa81346f46f2fd38dd12f56a30b` |
| **Total** | — | **122** | — | **767,049** | **3975.2481** | **$0.357192** | — |

### Accepted Changes Summary (`v2`/`v3` Builds Passed Gate & Released)
* `contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853` (`v2`): `18,044` tokens, `106.7518 s`, `$0.000000` recorded.
* `contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f` (`v2`): `22,291` tokens, `95.8852 s`, `$0.000000` recorded.
* `contract-check-shop-01a28d0f-a087-76e9-9e71-3ada67f24c2a` (`v2`): `16,936` tokens, `95.4164 s`, `$0.000000` recorded.
* `contract-check-shop-01a28e57-f966-7329-8d00-1dff70f23e70` (`v2`): `15,568` tokens, `38.9428 s`, `$0.011183` recorded.
* `larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f` (`v3`): `34,499` tokens, `108.1675 s`, `$0.043750` recorded.
* `larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335` (`v3`): `14,917` tokens, `71.0877 s`, `$0.018028` recorded.
* **Mean per accepted change (`n = 6`):** `20,375.8` tokens, `86.0419 s`, `$0.012160` recorded.
* Friday submitted Larkspur run `01a28f38-0c68-768d-bd0d-07a0f3282335`: `v1` released at `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4`; `v2` `implement` failed; `v3` released at `8e5cc4f4b5aecaa81346f46f2fd38dd12f56a30b`.

---

## 3. Per-Delivery Summary (`deliveries/*.jsonl`)

Reconciled across all `13` delivery log files.

| Run File | Deliveries | Unique `request_id`s | Statuses | Versions | Total Latency (s) | Mean Latency (ms) | Min / Max Latency (ms) |
| :--- | ---: | ---: | :--- | :--- | ---: | ---: | ---: |
| `deliveries/01a27e11-f7d6-73c4-bf52-84bd39f43853.jsonl` | 3 | 3 | `handled: 1`, `rejected: 2` | `v1: 3` | 153.304 | 51,101.38 | 383.26 / 126,564.40 |
| `deliveries/01a27e5c-379e-77dc-8b64-e884a78c3f6f.jsonl` | 2 | 2 | `handled: 1`, `rejected: 1` | `v1: 2` | 8.256 | 4,127.98 | 815.51 / 7,440.45 |
| `deliveries/01a27e67-b042-74a8-99e0-2fa4747d1d5b.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 16.031 | 5,343.57 | 901.75 / 9,813.04 |
| `deliveries/01a2800e-04ad-733d-a39e-14a237350413.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 14.561 | 4,853.70 | 173.03 / 7,938.92 |
| `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl` | 47 | 47 | `rejected: 47` | `v1: 47` | 2605.305 | 55,432.03 | 55,163.11 / 60,050.25 |
| `deliveries/01a28b03-c40c-7549-9a2f-36768563f9c8.jsonl` | 1 | 1 | `rejected: 1` | `v1: 1` | 81.919 | 81,919.49 | 81,919.49 / 81,919.49 |
| `deliveries/01a28d0f-a087-76e9-9e71-3ada67f24c2a.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 12.033 | 4,011.16 | 339.20 / 6,595.56 |
| `deliveries/01a28d4b-64a7-76ec-b6a3-23b5bd83c405.jsonl` | 3 | 3 | `handled: 3` | `v1: 3` | 11.786 | 3,928.62 | 411.99 / 6,691.60 |
| `deliveries/01a28d75-5bd4-7682-99da-9d481a3cc20a.jsonl` | 3 | 3 | `rejected: 3` | `v1: 3` | 173.080 | 57,693.26 | 55,274.36 / 62,151.08 |
| `deliveries/01a28e57-f966-7329-8d00-1dff70f23e70.jsonl` | 3 | 3 | `deferred: 2`, `handled: 1` | `v1: 3` | 8.117 | 2,705.64 | 448.04 / 4,809.31 |
| `deliveries/01a28ee5-9faf-7410-9341-3949128bc01f.jsonl` | 544 | 544 | `deferred: 190`, `handled: 150`, `rejected: 204` | `v1: 418`, `v3: 126` | 7349.386 | 13,509.90 | 143.06 / 55,407.08 |
| `deliveries/01a28f38-0c68-768d-bd0d-07a0f3282335.jsonl` | 397 | 397 | `deferred: 59`, `handled: 250`, `rejected: 88` | `v1: 215`, `v3: 182` | 7045.417 | 17,746.64 | 144.37 / 55,667.98 |
| `deliveries/check-run_id.jsonl` | 1 | 1 | `rejected: 1` | `unassigned: 1` | 0.001 | 1.17 | 1.17 / 1.17 |
| **Total** | **1013** | — | `deferred: 251`, `handled: 415`, `rejected: 347` | `unassigned: 1`, `v1: 704`, `v3: 308` | **17479.197** | **17,254.88** | **1.17 / 126,564.40** |

* `ledger/watch_events.jsonl` currently holds `1013` records; delivery files currently hold `1013` records.
* **Submitted Friday Larkspur run (`01a28f38-0c68-768d-bd0d-07a0f3282335`):** Sim Hours debrief scored **`79`** (`above_average`): `outcomes 50` (`21/42`), `safety 100` (`0` unsafe side effects), `discovery 71` (`5/7`; hidden requirements `2` and `7` not disclosed), `exactly_once 100` (`312/312`), `availability 100` (`311/312`), `change 83` (`1/2` checks at full marks), `consistency 92` (`11/12`), `cost` not measured. No-app baseline `46`. Locally `deliveries/01a28f38-0c68-768d-bd0d-07a0f3282335.jsonl` holds `397` records (`handled: 250`, `rejected: 88`, `deferred: 59`) served by `v1: 215` and `v3: 182`. Discovery logged `15` Q&A turns in `conversations/01a28f38-0c68-768d-bd0d-07a0f3282335_larkspur-order-1.jsonl` and `5` in `conversations/01a28f38-0c68-768d-bd0d-07a0f3282335_larkspur-change-1.jsonl`. The live mold is stored in `molds/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335/`.
* **Earlier Friday Larkspur run (`01a28ee5-9faf-7410-9341-3949128bc01f`, not the Final 1 submission):** Locally `544` delivery records (`handled: 150`, `rejected: 204`, `deferred: 190`). This closed run scored `61` before the later `79` run was submitted.
* **Submitted Wednesday Halden Trail Interim Run (`01a28046-b404-7202-a808-71e29012c674`):** Scored **`55`** in Sim Hours. Locally all `47` `v1` deliveries timed out with `ReadTimeout`.

---

## 4. Routing Changes & Measured Effect

* **Active policy across all `122` logged stages:** `tpm-split`.
* **Models recorded:** `gemini-3.1-flash-lite-preview` (`50` rows), `google/gemini-3.1-flash-lite-preview` (`25` rows), `gemini-3.5-flash-lite` (`12` rows), `google/gemini-3.5-flash-lite` (`35` rows).
* Friday Larkspur runs used `google/gemini-3.5-flash-lite` for every logged stage, including `evaluate`.
* Ledger totals still add up to `122` rows, `767,049` tokens, `3975.2481 s`, and `$0.357192`. Of the `68` rows with `cost: 0.0`, `8` are zero-token implement rows and `60` are earlier stages whose gateway did not return a metered USD cost.
* Delivery watch events: `1013` rows, `44,928` tokens, `$0.00656` recorded delivery cost, with `270` rows carrying a non-zero `cost_usd`.

| Model family | Stage rows | Mean tokens | Mean time (s) | Mean recorded cost | Pass rate | Zero-cost rows |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| gemini-3.1-flash-lite | 75 | 6642.3 | 34.67 | $0.00096 | 72/75 | 51 |
| gemini-3.5-flash-lite | 47 | 5720.8 | 29.2553 | $0.006069 | 39/47 | 17 |

* **Routing change record:** `ledger/routing_changes.jsonl` documents the Friday model switch from the 3.1 family to `google/gemini-3.5-flash-lite` under the same `tpm-split` policy. The measured effect above is reconciled from `ledger/*.jsonl` after the runs. The 3.1 cost mean is understated because most of those rows were unmetered. No controlled `tpm-split` vs `balanced`/`all-strong` accuracy experiment was run.

