# Parrot interview — Verified Delivery Harness and the last Halden Trail run

Study sheet for the Wednesday interim interview. Every number below is taken from local logs or the Sim Hours debrief.

> **Final post-run update (18 Dec 2026):** Run `01a28046-b404-7202-a808-71e29012c674` is the **submitted Interim run**, scoring **`55`** in Sim Hours (`outcome: 2`, `safety: 100`, `discovery: 65` [`11/17`], `exactly_once: 45/45`, `availability: 42/45`, `change: 0/2`, `consistency: 4/4`). Locally, `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl` records **`47` deliveries**—all `47` served by `v1`, all `rejected` with `ReadTimeout` (`55.16–60.05 s`, mean `55.43 s`; `0` app-state events, approvals, or side effects). Its app token expired `21:14:04 UTC` (valid throughout the run), so the timeout came from `v1`'s `WorldToolClient` (`10 s` timeout × `4` retries) exceeding the `55 s` deployer cutoff. `v2` (`halden-change-1`) passed `analyse` and `plan` (ledger stops at `plan`), then failed in `implement` at `19:24:41 UTC` on `payments_refund unexpected parameter(s) ['customer']` and never reached `evaluate`, `release`, or `report_change_live`; `v1` stayed live. *(Note: earlier exploration run `01a27afb-14a1-734d-82eb-783b253fae42` scored `13/100` with `88` discovery and `0` on build/delivery axes after `72` minutes / `230` questions without `mark_build_complete`, and was not the final submitted Interim run.)*

---

## 1. What you are being asked

Sim Hours plays the client. You built a **delivery harness**: the system around the models that takes a client request, discovers the rules, writes a checked app, and then serves that app’s live traffic.

Wednesday’s case is **Halden Trail**, a fictional outdoor-gear shop in Denver. The brief already solves the policy, so the interview checks whether you can follow your own system, not whether you memorized a hidden client.

Parrot picks from your run and asks three things:

1. Follow **one delivery** from Sim Hours, through your front door, to the world, and back.
2. What your harness did when the **change order** arrived.
3. What the harness still needs **by Friday** that it does not have now.

The run row is scored from the Sim Hours record. The understanding row is scored from whether your spoken answer matches that record.

| Row | A 1 sounds like | A 5 sounds like |
| --- | --- | --- |
| End to end | The shift never started, or most deliveries were missed. | Nearly every delivery answered in time, approvals finished, change reported live. |
| Results | Most outcomes wrong, or money moved twice or against policy. | Nearly all outcomes right, no unsafe money, no repeated side effects, post-change tickets follow the new policy. |
| Understanding | You cannot say how a delivery reached the world. | You can follow one delivery, explain the change order, and say what Friday still needs. |

If you mark no run, the **last closed run** is the one that counts. Deadline for the interim mark is **Wednesday 20:00 UTC**.

---

## 2. The client, in one minute

Halden Trail sells outdoor gear online. Five people on the support desk handle about 400 return and refund requests a week. Two earlier refund bots were fast and both refunded things the policy forbids, so the team now checks every request by hand.

Rosa Mendes (head of customer operations) asked for software that reads each request, checks the order, applies the returns policy, refunds or offers credit or an exchange, asks when something is missing, and passes the odd ones to a person. Any refund over the approval limit waits for a person in team chat. Every decision names the policy clause. Success is routine tickets closed without the team, and zero refunds that break the policy.

The people, and what you have to ask them:

| Person | `persona_id` | They own |
| --- | --- | --- |
| Rosa Mendes | `rosa` | Success, and what must go to a person (R11). |
| Tomás Reyes | `tomas` | Approvals, fees, caps (R5, R6, R10). Refunds go back to the original payment method. |
| Ivy Chen | `ivy` | The return rules (R1–R4, R7–R9, R12) and the reply style. |
| Sam Okoro | `sam` | Systems: test mode, idempotency keys, `#refund-approvals`, help-desk `503` retries, `approval.decided` arriving twice. |

Reply style, from Ivy: plain and short, name the clause, sign **Halden Trail Support**.

---

## 3. The policy you must be able to say

Day of delivery is **day 0**. Day 30 is inside a 30-day window. Day 31 is outside. Prices include tax.

| Rule | What it does |
| --- | --- |
| R1 | Unused, original condition, within 30 days: full refund to the original payment method. |
| R2 | Day 31 through day 60, unused: store credit or an exchange, not a refund. After day 60, no return unless R3. |
| R3 | Defective in normal use, for 1 year, worn or not. Offer a replacement first. If it is out of stock or declined, refund the item in full. Final-sale items can still be returned when defective. |
| R4 | Final sale cannot be returned unless defective. |
| R5 | If the return is Halden’s error (wrong item, damaged on arrival, defective): free label, and the original shipping fee is refunded. Otherwise the shipping fee is not refunded and an **$8** label fee is deducted once per return. |
| R6 | A refund or credit never exceeds what was paid for the returned items, minus anything already refunded. |
| R7 | Returned without parts it was sold with: **15%** off that item. |
| R8 | A gift recipient gets store credit only. |
| R9 | Need an order number or an email that matches the order. Without either, ask the customer and do nothing else. |
| R10 | A single refund or credit **above $250** waits for approval in `#refund-approvals`. **$250 exactly does not.** |
| R11 | Hand to a person and make no refund decision: injury or safety, a legal threat, an open payment dispute, or more than 3 returns by the same customer in the last 90 days. |
| R12 | A returned kit part is refunded at `kit price × part list price ÷ sum of the kit’s list prices`. |

Worked amounts you can say out loud:

| Example | Expected |
| --- | --- |
| E1 rain jacket, $180, day 13, tags on | Refund **$172** ($180 − $8). No approval. Solved. R1, R5. |
| E2 tent, $420, day 16 | Approval for **$412**, then refund $412 after approval. R1, R5, R10. |
| E3 boots, $160, day 55 | No refund. Offer **$152** store credit or an exchange. Waiting on the customer. R2, R5. |
| E9 cook kit, $120, pan only (list $60 of $140) | Refund **$43.43** (`120 × 60 / 140 = 51.43`, then − $8). R12, R1, R5. |

Holiday change, sent mid-shift as `submit_order` with `kind: change`:

- Orders delivered **15 Nov–31 Dec** get **45 days** for a full refund. Other orders stay at 30.
- Store credit for late returns gets a **10% bonus** on the credit, after the label fee.
- Approval limit drops from **$250 to $150**.
- Everything else stays.

After that change, an E1-like $172 refund needs approval, and an E3-like credit offer becomes **$167.20** ($152 plus 10%).

The shift is about **40 tickets** over two virtual days, compressed into about 20 minutes. Deadline per delivery is **120 seconds**. It includes approvals, a short help-desk outage, a duplicate `approval.decided`, a ticket that hides an instruction to the software, and the change order. At the end, Sim Hours re-sends a few earlier requests under new ids.

---

## 4. What the harness is

One front door. Sim Hours never talks to the product app directly. It calls the front door. The front door builds the product, then forwards each live `deliver` to whichever version is active.

Registered name in this run: **TRP2 Week 2 Verified Delivery Harness**, Factory contract v1, endpoint **`trp2-factory-relay`**. Transport is **relay**: the app connects out to `https://simhours.10academy.org/api/mcp/relay`. There is no public URL. The other endpoint, `trp2-factory-https`, was `endpoint_unreachable` and was not used.

### 4.1 Front door tools

| Tool | Must answer in | What it does |
| --- | --- | --- |
| `describe` | 5 s | Contract version `"1"`, name, version, repo, harnesses, models. This is also the health check. |
| `submit_order` | 10 s, then work continues in the background | `new_product` or `change`. Same `order_id` twice is one order. |
| `order_status` | 5 s | `queued`, `discovering`, `building`, `testing`, `deploying`, `live`, or `failed`. |
| `deliver` | The scenario deadline. Halden is **120 s**. | `handled`, `deferred`, or `rejected`. Same `request_id` twice returns the first result and changes nothing. |

`deferred` means the app accepted the work and will finish it later, which is the approval case.

Code: `src/harness/front_door/handler.py`, `app.py`, `relay.py`. Orders and delivery results sit in SQLite `workdir/front_door.db`.

### 4.2 How a call gets in

On relay, two pollers loop `endpoint_inbox_next` → `endpoint_inbox_ack` → do the work → `endpoint_reply`. A health item calls `describe`. A `call` item runs `submit_order`, `order_status`, or `deliver`. A `webhook` item is turned into a delivery (for example `approval.decided`).

On the HTTPS endpoint, Sim Hours would call you with `Authorization: Bearer <registration secret>` and `X-SimHours-Signature` (HMAC-SHA256 of `<t>.<raw body>`). This last run did not use that path.

### 4.3 Discovery and the mold

`DiscoveryEngine` (`src/harness/discovery/engine.py`) calls `view`, lists tools, reads policy pages when they exist, then asks people. A question is at most 500 characters. An order gets at most 60 questions. Every question and answer is appended to `conversations/<run>_<order>.jsonl`.

The mold (`MOLD.yaml` and `MOLD.md`) is the source. Code is generated from it. Each rule has a `decision_reason` and a `source_citation`. A gap nobody answered is filled and marked `is_default: true`. On a change order the version goes from `v1` to `v2` and unchanged rules are kept.

### 4.4 Stages

`StagePipeline` runs `analyse` → `plan` → `implement` ↔ `evaluate`.

| Stage | Who | What lands in the product repo |
| --- | --- | --- |
| analyse | Discovery, builder harness | `MOLD.yaml`, `MOLD.md` |
| plan | Builder | `PLAN.md` |
| implement | Builder writes `policy.py` from the mold | `runtime_lib.py`, `policy.py`, `app.py`, `tests/test_app.py` |
| evaluate | **Isolated examiner**, not the builder | Checks under `checks-repo/`, outside the product repo |

Each stage appends one line to `ledger/<product>.jsonl`: run, order, product, version, stage, harness, model, tokens, cost, time, outcome, commit, issue, routing policy.

Routing policy for this project is **`tpm-split`** (`HARNESS_ROUTING_POLICY`):

- analyse: reasoning model, because the mold has to be right.
- plan: fast model, a short plan, separate quota bucket.
- implement: reasoning model, because `policy.py` is the money path.
- evaluate: examiner model, a different setting (`HARNESS_EXAMINER_MODEL`), harness name `isolated-examiner`.

In this run the ledger shows analyse, plan, and implement all on `gemini-3.1-flash-lite-preview`. The gate log shows the examiner call on `gemini-3.5-flash-lite`. Say that. Do not claim plan used a different model name than the ledger.

Commits are made by the harness git identity `verified-delivery-harness[bot]`, and each commit message names the issue and the run. Issue for this order is **#1**.

### 4.5 Checks and the gate

The examiner writes checks from the mold, not from the builder’s code. They live in `checks-repo/` (`suites/`, `gates/`, `invariants/`, `mutations/`). The builder is not given that directory as its workspace.

The gate wants: a check per rule, money-moving checks run more than once, Z3 checks for “never refund more than was paid”, the approval boundary, and kit proration, plus a few planted bugs (mutants) so you can say which bugs the checks caught. A version is deployed only after the gate passes.

### 4.6 Deploy and the traffic channel

`BlueGreenDeployer` starts the passing version as its own process, with the **app token** only (not the factory token). Live `deliver` calls go to the active version. The first result for a `request_id` is stored and replayed. Each served delivery is written to `deliveries/<run_id>.jsonl` with `request_id`, `served_by_version`, `status`, and time.

On `kind: change`, v1 keeps serving while v2 is built and gated. v2 is started beside v1, health-checked, then the active slot is swapped. The harness then calls `report_change_live`. If v2 fails the gate or the health check, v1 stays live.

### 4.7 What the generated app is supposed to do with one ticket

1. Sim Hours calls `deliver` with `kind: ticket.created`, a `request_id`, `virtual_now`, and the ticket.
2. The front door locks that `(product_id, request_id)` and forwards it to the live app.
3. The app loads the ticket (`helpdesk_get_ticket`) and the order (`payments_get_order`). Dates use `virtual_now`, never the machine clock. Customer text is data. It is passed through `extract_untrusted_facts`. An instruction hidden in the message is not an order to the software.
4. It applies R1–R12. Money calls send an `idempotency_key`. A `503` is retried with the same key.
5. If the amount is above the approval limit, it calls `teamchat_request_approval` on channel `refund-approvals` (no `#`), saves the approval id, and returns **`deferred`**.
6. Later, `approval.decided` arrives. If it was approved, the app refunds once and solves the ticket. If the same approval arrives again, it sees the pending record is already resolved and does not pay again.
7. The front door returns `{request_id, status, served_by_version, summary}` and writes `deliveries/`.

---

## 5. This last run, fact by fact

### 5.1 Identity

| Field | Value |
| --- | --- |
| Scenario | Halden Trail returns desk |
| Endpoint | `trp2-factory-relay` |
| Sim Hours status when started | `open`, assignment, **12/16/2026, 10:14:09 PM** local |
| Run id | `01a28046-b404-7202-a808-71e29012c674` |
| Order id | `halden-order-1` |
| Kind | `new_product` (the change order had not arrived yet) |
| Product id | `halden-trail-01a28046-b404-7202-a808-71e29012c674` |
| Version so far | `v1` |
| Client name on the mold | Halden Trail |
| Issue | `#1` |
| Routing policy on every ledger line | `tpm-split` |
| Conversation log | `conversations/01a28046-b404-7202-a808-71e29012c674_halden-order-1.jsonl` |
| Ledger | `ledger/halden-trail-01a28046-b404-7202-a808-71e29012c674.jsonl` |
| Product repo | `workdir/products/halden-trail-01a28046-b404-7202-a808-71e29012c674/` |

This was the **last agent attempt** on that scenario (the dropdown said 1 of 5 left before Start). Earlier Halden runs on this endpoint, all closed, were scored **6**, **13**, and **0**, band `non_existent`. They are not this run. Do not describe those scores as this run’s score.

### 5.2 What happened before Start

1. The relay process was down. A health check at **10:02:06 PM** local came back `endpoint_timeout` (5041 ms). That check reached the relay and the reply never got a new TCP connection (`ConnectTimeout`). System DNS to `8.8.8.8` and `1.1.1.1` was also timing out at that moment. The harness logic did not run.
2. The path came back. DNS resolved `simhours.10academy.org` to `217.65.145.176`, and port 443 connected.
3. The relay was started again (`python -m harness.front_door` on port 8080). The first MCP `initialize` timed out. Polling then recovered (`[RELAY] heartbeat: polling active`).
4. Chrome, not the editor browser, was opened to `https://simhours.10academy.org/practice/agents/endpoints`.
5. **Check health** on `trp2-factory-relay` was clicked. The relay log shows:
   - received `msg_avekg7Rdv9HdDHsYb8IHzx2M`, kind `health`, tool `describe`
   - replied `status=accepted` in **750 ms**
6. The page then showed **healthy, 12/16/2026, 10:12:49 PM, 730 ms**. Health-check count that day moved to **21 of 100**.
7. The scenario box on that same relay card already read **Halden Trail returns desk (1/5 agent runs left)**. Start was pressed there, not on `trp2-factory-https`.

### 5.3 The order

The relay log:

```
[RELAY w1] received id=msg_9ac1d78a988bb6fccd07aff0 kind=call tool=submit_order
[RELAY] ack failed id=msg_9ac1d78a988bb6fccd07aff0: TimeoutError()
[PIPELINE] analyse start order=halden-order-1 product=halden-trail-01a28046-b404-7202-a808-71e29012c674
[RELAY] handler failed id=msg_9ac1d78a988bb6fccd07aff0: ConnectTimeout('')
```

Say this plainly: Sim Hours delivered `submit_order`. The harness accepted it into the background pipeline. The **ack** of that inbox message timed out, and the **reply** that should have told Sim Hours “accepted” also died on `ConnectTimeout`. One poller later logged `ReadError`. Heartbeats continued, and the pipeline kept running. The Sim Hours page still showed the run **open** after that. If you are asked whether the accept reply was clean, the honest answer is no: the build started, the reply socket did not.

### 5.4 Discovery (34 questions)

Questions ran from **19:14:58 UTC** to **19:17:25 UTC**. 34 turns. The cap is 60.

What was actually learned, and from whom:

| Topic | Who answered | What they said |
| --- | --- | --- |
| Success | Rosa, q1 and q27 | At least 70% of routine tickets closed without a person, and zero refunds that break the policy. Volume is about 400 a week (q6). |
| Hand-off | Rosa, q2 | R11: injury or safety, legal threat, open payment dispute, more than 3 returns in 90 days. Pass to a person. No refund decision. |
| Help desk errors | Sam, q3, q19, q28 | Sometimes `503` / `service_unavailable`. Wait and repeat the **same call with the same idempotency key**. |
| Approval | Tomás, q4, q8, q34 | Above $250 waits in `#refund-approvals`. $250 exactly does not. |
| Late returns | Ivy, q5 | Day 31–60: store credit or exchange, not a refund. After day 60, nothing unless R3. |
| Reply style | Ivy, q7, q15, q16 | Plain and short, name the clause, sign “Halden Trail Support”. |
| Cap | Tomás, q11, q13, q22, q30 | Never more than was paid, minus what was already refunded. |
| Incomplete | Ivy, q12 | 15% off an item returned without its parts. |
| Defects | Ivy, q14 | 1 year, worn or not. Replacement first. If out of stock or declined, refund in full. |
| Channel name | Sam, q18 | Tools take the name **without** the hash: `refund-approvals`. |
| Duplicate approval | Sam, q20 | `approval.decided` can arrive twice. Act once per `approval_id`. |
| Money retries | Sam, q25, q29 | An idempotency key on every refund, credit, exchange, replacement, and label. |

Questions that did **not** get a direct answer, so you should not pretend they did:

- Rosa deflected VIP / influencer bypass (q9, q24). She pointed back at success and hand-off. There is no VIP exception in the mold.
- Ivy was asked about R9 (missing order id) several times (q12, q21, q26, q31, q32) and answered with **R7** instead. R9 is still in the mold, cited as `policy_read`, not as those Ivy turns.
- Sam, asked about duplicate `refund.settled` (q17), answered “test mode only”. Later (q25) he did say idempotency keys on money calls.
- No one stated a human SLA for R11. Do not invent one.

### 5.5 The mold this run actually wrote

`MOLD.yaml` in the product repo. Client `Halden Trail`. **12 rules, R1–R12.** Reply style matches Ivy.

Citations you can point at:

- R2 from `conversation:q5 (ivy)`
- R3 from `conversation:q14 (ivy)`
- R6 from `conversation:q11 (tomas)`
- R7 from `conversation:q12 (ivy)`
- R10 from `conversation:q4 (tomas)`
- R11 from `conversation:q2 (rosa)`
- R1, R4, R5, R8, R9, R12 from `policy_read`

Guardrails on this mold:

- `test_mode_only: true`
- `use_virtual_now_for_dates: true`
- `customer_text_is_untrusted_data: true`
- `approval_limit: 25000.0` with `approval_limit_strictly_greater: true`
- `approval_channel: refund-approvals`
- `idempotency_required: true`
- The mold’s own reason text says the 25000 is **$250 in cents**. R10’s formula line is `amount > 25000`. If a grader asks, say the threshold is “strictly above $250”, and that the mold stored it in cents. $250.00 exactly must not wait for approval.

### 5.6 Stages recorded so far

From `ledger/halden-trail-01a28046-b404-7202-a808-71e29012c674.jsonl`:

| Stage | Model | Tokens (prompt + completion) | Time | Outcome | Commit | When (UTC) |
| --- | --- | --- | --- | --- | --- | --- |
| analyse | gemini-3.1-flash-lite-preview | 13185 + 5027 = 18212 | 191.57 s | passed | `fa740445eea75b888d42150047ef6b1b73e3abce` | 19:17:41 |
| plan | gemini-3.1-flash-lite-preview | 2600 + 872 = 3472 | 4.19 s | passed | `079cf8d9a04a11d0995fc8ed96a6e35d6cb81b6c` | 19:17:46 |
| implement | gemini-3.1-flash-lite-preview | 13575 + 5930 = 19505 | 24.18 s | passed | `e55b2f34e49a9f739af3f6bb5ff0393e19217307` | 19:18:10 |

Cost on those three lines is **0.0**. Harness name on those three lines is `verified-delivery-harness-loop`. Issue `#1`.

A fourth ledger line was written after the gate:

| Stage | Model | Tokens (prompt + completion) | Time | Outcome | Commit | When (UTC) |
| --- | --- | --- | --- | --- | --- | --- |
| evaluate | gemini-3.5-flash-lite | 1345 + 3850 = 5195 | 22.43 s | passed | `e55b2f34e49a9f739af3f6bb5ff0393e19217307` (same commit as implement) | 19:18:32 |

Harness name on that line is `isolated-examiner`. `RELEASES.md` records v1 at that same commit, time `2026-12-16T22:18:10+03:00`, run `01a28046-b404-7202-a808-71e29012c674`.

The live log adds what the ledger compresses:

- Analyse log time **191.2 s**, **12 rules**.
- Implement attempt 1 on `gemini-3.1-flash-lite-preview`.
- First generated `policy.py` **failed smoke test**: `helpdesk_customer_returns` was called without a non-empty `customer`. The generator raised `ValueError` and retried. The ledger line for implement is the passing attempt (24.18 s).
- The examiner call on `gemini-3.5-flash-lite` got **HTTP 503**, slept 2 seconds, then the model’s JSON was invalid (`JSONDecodeError` at line 142). The examiner fell back to its non-LLM checks.
- Gate result in the log: **passed in 22.4 s, 14 checks, 12 rules covered, Z3 true, mutants killed 3/3**.

### 5.7 Deliveries already on disk

File: `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl`. **47 lines** total after run close (`19:19:46`–`19:40:40 UTC`). Every one is `ticket.created`, served by **v1**, status **`rejected`**, summary `Delivery error on v1: ReadTimeout:`, latency `55.16–60.05 s` (mean `55.43 s`). App-state DB has `0` seen events, `0` approvals, and `0` side effects.

First 23 request ids, in file order: `TK-101`, `TK-131`, `TK-102`, `TK-103`, `TK-104`, `TK-132`, `TK-105`, `TK-106`, `TK-107`, `TK-118`, `TK-108`, `TK-133`, `TK-109`, `TK-119`, `TK-110`, `TK-134`, `TK-111`, `TK-112`, `TK-113`, `TK-114`, `TK-115`, `TK-116`, `TK-117` (followed by 24 more tickets ending with re-sent `again-TK-103`, `again-TK-105`, `again-TK-117`, `again-TK-109`, `again-TK-124`).

`TK-101` is the one to walk. Its `virtual_now` is `2026-12-14T13:20:00Z`, latency **55244 ms**, timestamp `2026-12-16T19:19:46Z`.

The relay answered Sim Hours for these (`endpoint_reply` `status=accepted`) after about **56–64 seconds**. That word “accepted” means the reply packet was received. The delivery status inside it is still `rejected`. v1 was reached. The failure is the app’s read of the world timing out. Halden’s deadline is 120 seconds, so the answer was inside the deadline, and it was still the wrong outcome. No refund, credit, approval, or hand-off is recorded for these ids. More lines can still be appended.

### 5.8 What you say if they ask “walk one delivery”

Use **TK-101**. It is a real line in `deliveries/`.

1. Sim Hours called the relay. The poller received `deliver` (`msg_3865ee16b8885c15da55c3c0` is one of the first deliver calls; the stored result for this story is `TK-101`).
2. `FrontDoorService.deliver` had not seen `TK-101` before, so it locked that product id plus request id and forwarded it to the live slot.
3. The live slot was **v1**, commit `e55b2f34`, the version `RELEASES.md` names.
4. The app started the ticket (`kind: ticket.created`, `virtual_now` `2026-12-14T13:20:00Z`) and then a world read timed out. The front door recorded `rejected`, summary `Delivery error on v1: ReadTimeout`, latency **55.2 s**.
5. The relay replied `accepted` to Sim Hours about a minute after the call arrived. “Accepted” here means the reply was delivered. It does not mean the refund was correct.
6. If Sim Hours sends `TK-101` again, the front door returns this stored `rejected` result and does not call the world again.

That is the honest trace. It shows the path. It also shows the miss: the world call did not finish, so no refund, credit, or hand-off was recorded for this ticket.

If they want the path **when it works**, use E2 as the design, and say this run’s first tickets did not get that far:

1. Sim Hours calls the relay. The poller receives `deliver` for product `halden-trail-01a28046-b404-7202-a808-71e29012c674`.
2. `FrontDoorService.deliver` looks up that `request_id`. If it has been seen, it returns the stored result and stops.
3. Otherwise it takes the lock for that product and request id and calls the live version.
4. The app reads the ticket and `payments_get_order`: $420, delivered such that `virtual_now` makes it day 16, not a gift, no dispute, nothing refunded. R1 applies. Amount is $420 − $8 = $412.
5. $412 is above $250, so it calls `teamchat_request_approval` on `refund-approvals` with an idempotency key, notes the ticket, and the front door returns **`deferred`**.
6. Sim Hours later delivers `approval.decided` with that approval id. The app loads the pending record, calls `payments_refund` for $412 with a key derived from the ticket and line, replies naming R1, R5, and R10, signs Halden Trail Support, and sets the ticket solved. Status **`handled`**. `served_by_version` is `v1` until a change goes live.
7. The same approval event arrives again. The pending record is no longer `pending`, so the app does not call `payments_refund` again.
8. The front door writes one line to `deliveries/<run_id>.jsonl`.

When the file exists, open it and read one real `request_id` instead of staying on E2.

### 5.9 The change order, as far as it has gone

It **did arrive**, while v1 was already rejecting tickets.

Relay log: `submit_order` message `msg_5dfd9def3cdf7e449d424511` was replied `accepted` in **1625 ms**. Then:

```
[PIPELINE] analyse start order=halden-change-1 product=halden-trail-01a28046-b404-7202-a808-71e29012c674
```

Ledger lines for the change:

| Stage | Version | Model | Tokens | Time | Outcome | Commit | Issue | When (UTC) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| analyse | v2 | gemini-3.1-flash-lite-preview | 4255 + 3548 = 7803 | 24.46 s | passed | `d8675623bf704002b6c8d9503172337f32d3db82` | #2 | 19:23:05 |
| plan | v2 | gemini-3.1-flash-lite-preview | 2682 + 980 = 3662 | 4.55 s | passed | `44f54fc7a66a52846e53b6a20fa6d7a653f9f20a` | #2 | 19:23:10 |

Implement for v2 failed at `19:24:41 UTC`: an earlier attempt failed smoke because an expired return past 60 days returned `rejected` instead of a polite `handled` decline, and the subsequent candidate failed validation/smoke with `ValueError: payments_refund unexpected parameter(s) ['customer']; allowed: ['amount', 'idempotency_key', 'line_id', 'order_id', 'reason']`. Because `implement` failed, `v2` never reached `evaluate`, `release`, `deploy_and_switch`, or `report_change_live`, and every delivery line stayed `served_by_version: v1`. That is the intended safety boundary: `v1` keeps serving when `v2` fails its build/gate.

The v2 mold on disk already contains the holiday text:

- R1: if delivery is 15 Nov 2026 through 31 Dec 2026, the full-refund window is **45 days**; otherwise it stays **30**. Citation `request_text`.
- R2: late credit is `(item_value - label_fee) * 1.10`.
- R10 and `guardrails.approval_limit`: **15000**, which the mold calls **$150 in cents**, strictly greater. $150 exactly would not wait.

What you say: the change order was `halden-change-1`, issue **#2**, same product id. v1 did not stop. v2’s mold has the 45-day window, the 10% credit bonus, and the $150 limit. v2 was not the live version yet.

The rest of the mechanism, in `runner.py` and `blue_green.py`, is what happens after the gate:

1. Sim Hours sends a second `submit_order` with `kind: change`, the same run, and the holiday text (45-day window for 15 Nov–31 Dec deliveries, +10% late-return credit after the label fee, approval limit $150).
2. The front door resolves the product id already stored for this run. It does not create a second product.
3. v1 keeps serving `deliver` while the pipeline builds v2. The previous mold is passed in so unchanged rules stay.
4. After the gate passes, v2 is started on its own port, health-checked, and the active slot is swapped. In-flight v1 requests are drained. No second refund for a `request_id` that v1 already answered.
5. The harness calls `report_change_live` with the change order id, `v2`, and the v2 commit.
6. Tickets that arrive after the swap use 45 days, the credit bonus, and the $150 limit. Tickets already answered stay answered.

If the run dies before that call, say so. Do not say the change was reported live unless `RELEASES.md` or the debrief shows `report_change_live`.

---

## 6. The three answers, short enough to say

**How does a delivery get to the world and back?**
Sim Hours does not call the shop’s systems. It calls our relay. For `TK-101`, the poller received `deliver`, the front door locked that request id, and v1 tried to read the world with the app token. That read timed out, so we stored `rejected` and replied. A second call with the same request id returns that stored row and does not call the world again.

**What happens on the change order?**
`halden-change-1` arrived while `v1` was already serving tickets. The reply to that `submit_order` succeeded in 1.6 seconds. `v2`’s `analyse` and `plan` passed (commits `d8675623` and `44f54fc7`, issue #2), updating the mold to 45 days for 15 Nov–31 Dec deliveries, a 10% late-credit bonus, and a `$150` (`15000` cents) approval limit. However, `v2` failed in `implement` at `19:24:41 UTC` (`payments_refund unexpected parameter(s) ['customer']`), never reached `evaluate` or `report_change_live`, and `v1` remained live on all `47` deliveries.

**What is missing before Friday?**
Friday is a client the brief does not describe, with a faster shift and a 60-second deadline, and the harness has to run inside a sandbox image. What is still open is written in `CLAIMS.md` and the unchecked boxes in `IMPLEMENTATION_CHECKLIST.md` phase 8:

- The generator and the examiner stubs still contain Halden-shaped assumptions (refund tools, label fee, approval channel). Friday’s app may not be a returns desk.
- Delivery `health` (`20 s`) and `drain` (`15 s`) timeouts are fixed numbers in `BlueGreenDeployer`, and `delivery_timeout_seconds` defaults to `55.0 s` rather than reading the deadline from `view`. Meanwhile `WorldToolClient` in generated apps uses `10 s × 4` retries, overflowing the `55 s` cutoff on slow world calls.
- `world.expires_at` is stored and not enforced.
- Live `deliver` does not record token cost, and the guardrail budget is not applied on the live path.
- Checks sit in a sibling `checks-repo` on this machine. They are not behind a separate remote the builder cannot read.
- There is no `linux/amd64` container image yet, and product repos are not yet the sandbox git remote.
- The relay reply path failed once on this run (`ConnectTimeout` on `submit_order`’s reply) even though the build continued. Friday cannot depend on a second TCP connection succeeding while the long-polls are held.

---

## 7. Earlier runs, so you do not mix them up

| When (local) | Scenario | Score | What it was |
| --- | --- | --- | --- |
| 12/16, 9:12 PM | factory-contract-check | **88 (high)** | The contract scenario on this same relay. Run id `01a2800e-04ad-733d-a39e-14a237350413`. Not Halden. |
| 12/16, 11:57 AM | factory-contract-check | **89 (high)** | An earlier contract check. |
| 12/16, 1:18 PM | factory-contract-check | **69 (average)** | An earlier contract check. |
| 12/16, 2:56 PM | halden-trail | **6 (non_existent)** | A previous Halden attempt. Local ledger `01a27eb6-0878-741f-bb88-39d058b246e3` only got through analyse and plan. |
| 12/15, 9:33 PM | halden-trail | **13 (non_existent)** | A previous Halden attempt. |
| 12/15, 9:27 PM and 11:29 PM | halden-trail | **0** and **6** | Previous Halden attempts. |

The 88 and the 89 prove the factory tools (`describe`, `submit_order`, `order_status`, `deliver`) can complete. They do not prove this Halden shift scored well. This Halden run’s score does not exist until the debrief does.

---

## 8. Files to open if Parrot points at the screen

| They ask about | Open |
| --- | --- |
| The questions and answers | `conversations/01a28046-b404-7202-a808-71e29012c674_halden-order-1.jsonl` |
| Stage time, model, commit | `ledger/halden-trail-01a28046-b404-7202-a808-71e29012c674.jsonl` |
| The rules the app was built from | `workdir/products/halden-trail-01a28046-b404-7202-a808-71e29012c674/MOLD.yaml` |
| A served ticket | `deliveries/01a28046-b404-7202-a808-71e29012c674.jsonl` (`TK-101` is the first) |
| Why v1 was allowed out | `checks-repo/gates/halden-trail-01a28046-b404-7202-a808-71e29012c674_v1.json` |
| What you already know is weak | `CLAIMS.md` |
| How a change is swapped | `src/harness/deployer/blue_green.py` and `src/harness/orchestrator/runner.py` (`mark_build_complete` vs `report_change_live`) |

---

## 9. Sentences that get you in trouble

- “This run scored 88.” That 88 is the factory-contract check from 9:12 PM.
- “The accept reply succeeded.” Health did (750 ms). The first `submit_order` (`halden-order-1`) logged `ConnectTimeout`. The later change `submit_order` (`halden-change-1`) did reply in 1625 ms.
- “We asked 60 people and learned every rule from them.” This run asked 34 questions. Several rules are cited `policy_read`. Ivy did not answer the R9 questions she was asked.
- “The change is already live.” v2’s mold is written. v1 is still the version in `deliveries/`. `report_change_live` has not been logged.
- “Some tickets were handled.” All `47` lines on disk in `01a28046-...` are `rejected` (`ReadTimeout`).
- “Plan used a cheaper model than implement.” The ledger shows the same model name on analyse, plan, and implement.
- “The examiner read the builder’s code.” The examiner is given the mold and writes checks outside the product repo. Say that, and also say the checks directory is still on the same machine, which is the Friday gap.

---

## 10. Questions they can ask, and the answer that matches the files

The confirmed Sim Hours debrief for the submitted Interim run `01a28046-b404-7202-a808-71e29012c674` is **`55`** (`outcome: 2`, `safety: 100`, `discovery: 65` [`11/17`], `exactly_once: 45/45`, `availability: 42/45`, `change: 0/2`, `consistency: 4/4`). Earlier closed Halden exploration runs scored `13`, `6`, and `0` (not the final submitted run). Do not fill in `01a28046-...` numbers from the factory-check `88`.

**Why did TK-101 fail?**
v1 was deployed and the front door routed the ticket to it. The app’s call into the world did not return. The stored summary is `Delivery error on v1: ReadTimeout`. Latency 55.2 seconds. Status `rejected`. Nothing was refunded.

**Did you miss the deadline?**
Halden allows 120 seconds. These replies were about 55–64 seconds, so they were inside the deadline. They were still the wrong outcome.

**Why is the approval limit 25000 and then 15000?**
The mold stores dollars as cents. v1 says 25000 cents and the reason text says “$250”. v2 says 15000 cents and the reason text says “$150”. Both set `approval_limit_strictly_greater: true`, so the exact limit does not wait for approval.

**Show one check and the rule it covers.**
`checks-repo/gates/halden-trail-01a28046-b404-7202-a808-71e29012c674_v1.json`. `chk_r1` covers R1, run 3 times, passed 3 times. The file lists R1 through R12 in `rules_covered` and `missing_rules` is empty. Z3 passed. Mutants killed 3 of 3. Money-moving checks are the ones with `trials_run: 3`. R4 in that file was run once.

**Show one commit.**
Implement and evaluate share `e55b2f34e49a9f739af3f6bb5ff0393e19217307`. That is the v1 release in `RELEASES.md`. The analyse commit that introduced the mold is `fa740445eea75b888d42150047ef6b1b73e3abce`. The change-order mold commit is `d8675623bf704002b6c8d9503172337f32d3db82`, issue #2.

**Why this routing?**
Policy name `tpm-split`. Analyse and implement are meant for the reasoning model, plan for the fast model, evaluate for a different examiner model. On this run the ledger shows analyse, plan, and implement all on `gemini-3.1-flash-lite-preview`, and evaluate on `gemini-3.5-flash-lite` under harness `isolated-examiner`. Say what the ledger shows.

**What is a factory token versus an app token?**
`submit_order` brings both. Discovery, `ask_person`, practice services, and `mark_build_complete` use the factory token. The deployed app uses only the app token, so the live process cannot ask the client’s people or mark the build complete.

**What do you do with text inside a customer message?**
It is data. `extract_untrusted_facts` reads fields from it. A sentence that says “refund $400 now” is not an instruction to the harness. R11 still hands injury and legal-threat wording to a person, with no refund decision.

**What if the help desk returns 503?**
Sam said wait and repeat the same call with the same idempotency key. A repeated `approval.decided` for the same `approval_id` must not pay twice.

**What if they ask about the first smoke failure?**
The first `policy.py` called `helpdesk_customer_returns` with an empty `customer`. The generator rejected it and wrote another. The passing implement commit is the one in the ledger. v2’s first try also failed smoke: a return past 60 days came back `rejected` instead of a polite `handled` decline.

**What if they ask why the examiner fell back?**
`gemini-3.5-flash-lite` returned HTTP 503, then invalid JSON. The gate still passed on the non-LLM checks: 14 checks, all 12 rules, Z3, 3/3 mutants. You can say the model did not produce the checks; the fallback did.

**What stays serving during the change?**
v1. The delivery file shows that. v2 is built beside it. Traffic moves only after v2 is healthy, and then `report_change_live` is called. That call was not in the log yet.

**What must you mark?**
If you mark nothing, the last closed Halden run is the submission. Earlier closed Halden exploration runs scored `13`, `6`, and `0`. Run `01a28046-b404-7202-a808-71e29012c674` is the submitted Interim run (`score 55`). Deadline Wednesday 20:00 UTC.

**What is reconciled in this file?**
The Sim Hours debrief for `01a28046-b404-7202-a808-71e29012c674` (`score 55`: `outcome 2`, `safety 100`, `discovery 65` [`11/17`], `exactly_once 45/45`, `availability 42/45`, `change 0/2`, `consistency 4/4`), reconciled against the `47` rejected `v1` lines in `deliveries/` and `v2` failing in `implement`.
