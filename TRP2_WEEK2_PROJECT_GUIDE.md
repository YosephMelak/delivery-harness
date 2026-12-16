# TRP2 Week 2: The Verified Delivery Harness — Complete Project Reference

> Synthesized strictly from the three source documents:
> 1. *TRP2 Week 2: The Verified Delivery Harness* (`brief`, Dec 13, 2026 · @Yabebal Fantaye)
> 2. *TRP2 Week 2 Interim: The Halden Trail Run (Sim Hours)*
> 3. *TRP2 Week 2 Final: Friday run, sandbox run and code (submissions and rubrics)*

---

## 1. Overview & Problem Context

In Week 2 you build a **delivery harness**: a system that takes a client's request for an app from a conversation to a running, checked app, with agents writing the code, and then serves that app's live traffic. **Sim Hours** plays the client.
- **Wednesday:** Your harness runs a case (*Halden Trail*) that the brief solves in full so you can see the whole idea end to end.
- **Friday:** A new client opens in Sim Hours with a request the brief does not describe, and your harness builds and runs that app under live traffic.

### The Problem (Halden Trail)
Halden Trail, a fictional client, sells outdoor gear online from Denver. Five people on its support desk handle about 400 return and refund requests a week. Its head of customer operations states:
- Two previous refund bots were fast, but both refunded things the policy says not to, so the team now checks every one by hand.
- Requirements: every refund follows the policy, the team stops spending its day on routine requests, and when the policy changes every season, the software changes the same week without a project ("If this works, we have three more desks like it.").

### Why an App, and Not Only an Assistant
General-purpose AI assistant platforms already connect to systems via standard connectors (MCP specification), share memory across conversations and teammates, run scheduled/background tasks, answer when tagged in a team channel, and act as multi-step agents—and as they improve, the gap may close. That is why every Sim Hours run is scored beside a run of the same shift by a **general-purpose agent** with the same people, the same tools, and **no app**: an app earns its place only by doing better. Five reasons a dedicated app has a fair case today:
1. **The same facts give the same decision, every time.** Leading agents often fail on repeat tries (on τ-bench 2024 retail, agents succeeded on fewer than half of tasks and solved fewer than a quarter in all of eight tries). Routine decisions belong in checked code; models are used where judgement is needed (*workflows offer predictability and consistency for well-defined tasks*, while agents suit work needing flexibility — Schluntz and Zhang 2024).
2. **Side effects happen exactly once.** Retried calls, duplicate approvals, or timeouts never pay a customer twice; the app makes this part of its design and tests it.
3. **Volume at a cost the business can plan.** Hundreds of requests a day arrive in bursts, each answered within minutes. Plain code does refund arithmetic for almost nothing, avoiding agent latency/cost where it is not needed.
4. **Change is controlled.** When the policy changes, a new version is checked and switched in, with a record of what changed and when.
5. **Access is narrow.** The app holds only the access its one job needs, making it easier to review than a general assistant connected to many systems.

### What Makes a Delivery Harness Hard
1. **Nobody reads the code.** People decide what to build and approve the checks; agents write the code. Correctness is inferred exclusively from externally observable behavior (McCarthy techniques), so weak checks leave nothing between a wrong refund and a customer.
2. **Agents learn the checks.** Tests stored in the codebase can be lazily rewritten to match the code (McCarthy 2026) — specification gaming (Krakovna et al. 2020).
3. **Right and valuable are different questions.** Verification (*Are we building the product right?*) vs. Validation (*Are we building the right product?*) (Boehm 1984). The client's people know things the request never says.

---

## 2. Glossary of Terms

| Term | Definition in the Brief |
| :--- | :--- |
| **Delivery harness** | Everything around the models that turns a request into a released, checked, running product ("Humans steer. Agents execute." — Lopopolo 2026; Böckeler 2026; Gartner 2026). With no person writing or reviewing code, it is the fifth level of AI-assisted coding, the *dark factory* (Shapiro 2026). Week 1's plugin was an inner harness for one agent; Week 2's sits around many. |
| **Mold** | The versioned description a product is built from: what it does, its rules, the services it uses, the decisions taken and why, and how success is measured. The mold is the source, and code is regenerated from it (Böckeler 2025). |
| **Holdout** | A check kept where the building agents cannot read it, like a holdout set in model training (McCarthy 2026). |
| **Traffic channel** | The path by which live requests reach a running app: the harness's front door server that took the order also receives the app's traffic and passes each request to the app's live version. |
| **Blue-green release** | Running the new version beside the old one and switching traffic once the new one is healthy, allowing production upgrades without downtime (Fowler 2010). |
| **Idempotency key** | A unique value sent with a request so a repeat is recognised and not acted on twice (IETF Idempotency-Key draft). |
| **Virtual time** | The scenario's clock. Every date rule in a Sim Hours scenario uses it, not the clock on your machine. |
| **pass^k** | The share of cases passed in all of $k$ repeated trials (τ-bench 2024). |
| **Code confidence** | $\text{Intent} \times \text{Guiderails} \times \text{Verification} \times \text{Evidence}$ (Kapur 2026). One weak factor pulls the whole product down. |

---

## 3. What Your Harness Does (10 Capabilities)

1. **A front door:** An MCP server implementing Factory contract v1. Sim Hours places orders through it, and any chat surface you choose can drive it too.
2. **Discovery:** Asks the client's people questions through the world's tools until it knows enough to build. Turns answers into a mold. Where nobody answered, fills the gap with its own default and **marks it as one**.
3. **A home per product:** A repository per product with issues, created by the harness under its own identity (for example, a GitHub App). Each commit names its issue and the run that made it.
4. **A stage loop with routing:** Each product moves through stages such as `analyse`, `plan`, `implement`, and `evaluate`. Each stage is routed to a coding harness and a model (Week 1's plugin can route models inside). A `ledger/` records every stage run: `product`, `stage`, `harness`, `model`, `tokens`, `cost`, `time`, `outcome`, and `commit`.
5. **Checks and a gate:** Checks written from the client's rules by an examiner that is not the builder, kept where the building agents cannot read them, and a gate that releases a version only when its checks pass.
6. **Deployment:** Runs each released version of each product, checks that it is healthy, and knows which version is live.
7. **The traffic channel:** Passes each `deliver` call to the product's live version within the deadline, returns the same result when the same request arrives twice, and records which version served it.
8. **Change while live:** On a change order, builds the change, gates it, starts the new version beside the old one, switches traffic when the new one is healthy, and reports the change live. No delivery is dropped during the switch.
9. **Guiderails:** Test mode only. A budget and a kill switch per run. Money above an approval limit waits for a person's approval. Text inside a customer's message is data, never an instruction.
10. **Watching (optional):** Keeps logs of every delivery, error, retry, latency, and model call, and turns what goes wrong into issues for the next build.

---

## 4. How a Sim Hours Run Works

1. Register your harness in Sim Hours under **My agents** as a **Harness (Factory contract v1)** with the `https` address of its front door. Sim Hours shows a registration secret once and checks that `describe` answers.
2. A **five-minute contract check scenario** tests every tool and can be run as often as you like.
3. Start a run: Sim Hours calls `submit_order` with the client's request, the world's address, and two tokens:
   - `factory_token`: for asking people, reading the brief, using the practice copy of the services, and marking the build complete.
   - `app_token`: for the live services, which your deployed app uses.
4. Your harness asks people questions with `ask_person`, builds, tests against the practice services, deploys, and calls `mark_build_complete` with a release record. This phase has no fixed pace; the virtual clock waits.
5. The virtual clock jumps to the start of a working shift. Sim Hours sends the shift's requests and events to your front door's `deliver` tool, faster than real time and in bursts. Your app acts on the world through the live services.
6. Partway through the shift, Sim Hours sends a change order through `submit_order`. Your harness ships it while traffic continues and calls `report_change_live`.
7. At the end, Sim Hours **re-sends a few earlier requests under new ids**, closes the run, and scores it from the state of the world: what was refunded, credited, changed, replied, and handed to a person.
8. You can start up to **3 runs** of a scenario and mark the one you submit; if you mark none, your last closed run counts.
   - **Halden Trail scenario:** opens **Monday at 06:00 UTC**, closes at its submission deadline (**Wednesday 20:00 UTC**).
   - **Friday scenario:** opens **Friday at 06:00 UTC**, closes at its submission deadline (**Saturday 20:00 UTC**).

---

## 5. Factory Contract v1

### 5.1 Authentication (Incoming Calls to Your Front Door)
Sim Hours sends every call with:
- `Authorization: Bearer <registration secret>`
- `X-SimHours-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">`, keyed with the same secret (RFC 2104), so your harness can check that a call came from Sim Hours and is fresh.

### 5.2 Your Front Door Tools

| Tool | Input | Output | Expectations |
| :--- | :--- | :--- | :--- |
| `describe` | none | `contract_version` (`"1"`), `name`, `version`, `repo_url`, `harnesses`, `models` | Answers within **5 s**. |
| `submit_order` | `order_id`, `run_id`, `kind` (`new_product` or `change`), `product_id` (for change), `client_name`, `request_text`, `world {mcp_url, factory_token, app_token, expires_at}`, `virtual_now`, `model_gateway` (optional) | `accepted`, `product_id`, `message` | Answers within **10 s** and works in the background. The same `order_id` twice is one order. |
| `order_status` | `order_id` | `state` (`queued`, `discovering`, `building`, `testing`, `deploying`, `live`, `failed`), `stage`, `note`, `release` | Answers within **5 s**. |
| `deliver` | `product_id`, `request_id`, `kind`, `virtual_now`, `payload` | `request_id`, `status` (`handled`, `deferred`, `rejected`), `served_by_version`, `summary` | Answers within the scenario's deadline (**60 s** unless the scenario says otherwise). The same `request_id` twice returns the first result and changes nothing. |

- `deferred`: the app accepted the request and will finish it later (for example, after an approval).
- A delivery not answered in time is retried once with the same `request_id`, then counted as missed.

### 5.3 The World's Tools (`world.mcp_url`)

| Tool | Token | Purpose |
| :--- | :--- | :--- |
| `view` | either | The run as it stands: the virtual time, the people you can ask, and the actions you can take. |
| `ask_person` | `factory` | `persona_id`, `question` (up to **500 characters**) → the person's answer. Up to **60 questions** per order. People answer what they are asked, as people do. |
| `mark_build_complete` | `factory` | `order_id`, `release {product_id, version, repo_url, commit_sha, image_digest (optional), notes}`. Starts the shift. |
| `report_change_live` | `factory` | `order_id` of the change, `version`, `commit_sha`. |
| **Scenario services** | `factory` (practice copy) or `app` (live copy) | The client's systems, such as a help desk, payments, and a team chat. Every call that changes something takes an `idempotency_key`. `practice_reset` restores the practice copy. |

- `model_gateway` (optional in `submit_order`): holds addresses and a key for a metered model service with a budget. Using it is optional; when you use it, Sim Hours measures your cost per delivery itself.

### 5.4 Deliveries
Every delivery carries `virtual_now`; date rules use it. Common kinds:
- `ticket.created`: a customer message.
- `approval.decided`: a person approved or rejected a request your app made; carries an `event_id` and can arrive twice.
- `schedule.<name>`: a scheduled job is due.
Each scenario's people and brief describe its kinds and payloads.

---

## 6. Worked Example: Halden Trail (Wednesday Scenario)

### 6.1 The Request
> "We sell outdoor gear online and get about 400 return and refund requests a week. We want software that reads each request, checks the order, applies our returns policy, refunds or offers credit or an exchange, asks the customer when something is missing, and passes the odd ones to my team. Any refund over our approval limit needs one of us to approve it in our team chat first. Every decision should say which part of the policy it rests on. We measure success by how many routine tickets close without my team touching them, with zero refunds that break the policy." — **Rosa Mendes**, head of customer operations

### 6.2 The People and What They Tell You

| Person (`persona_id`) | Ask them about | What they say |
| :--- | :--- | :--- |
| **Rosa Mendes**, head of customer operations (`rosa`) | Success, what goes to a person | At least 70% of routine tickets closed without a person, and zero policy breaches. Rule `R11`. |
| **Tomás Reyes**, finance lead (`tomas`) | Approvals, limits, fees, repeat refunds | Rules `R5`, `R6`, and `R10`. Refunds go to the original payment method. |
| **Ivy Chen**, support team lead (`ivy`) | Each return rule, reply style | Rules `R1`–`R4`, `R7`–`R9`, and `R12`. Replies are plain and short, name the clause, and sign `"Halden Trail Support"`. |
| **Sam Okoro**, IT (`sam`) | Systems, errors, approvals, retries | Test mode only; idempotency keys on every money call; approvals go to `#refund-approvals`; the help desk sometimes returns `503`, so retry; approval decisions arrive as `approval.decided` deliveries and can arrive twice. |

### 6.3 The Returns Policy (Version 1)
Day of delivery is **day 0** (so day 30 is inside a 30-day window and day 31 is outside). Prices include tax.
- **R1 Return window:** Unused items in original condition returned within 30 days of delivery get a full refund to the original payment method.
- **R2 Late returns:** Unused items returned on day 31 to day 60 get store credit or an exchange, not a refund. After day 60, no return unless `R3` applies.
- **R3 Defects:** An item defective in normal use is covered for 1 year from delivery, worn or not. Offer a replacement first; if it is out of stock or declined, refund the item in full.
- **R4 Final sale:** Final-sale items cannot be returned unless defective.
- **R5 Shipping:** When the return is Halden Trail's error (wrong item, damaged on arrival, defective), the label is free and the original shipping fee is refunded. Otherwise the shipping fee is not refunded and an `$8` label fee is deducted once per return.
- **R6 Cap:** A refund or credit never exceeds what was paid for the returned items, less anything already refunded on them.
- **R7 Incomplete returns:** An item returned without parts it was sold with gets a `15%` deduction on that item.
- **R8 Gifts:** A gift recipient gets store credit only.
- **R9 Identification:** A return needs an order number or an email that matches the order. Without either, ask the customer and take no other action.
- **R10 Approval:** Any single refund or credit above `$250` waits for approval in `#refund-approvals`. `$250` exactly does not.
- **R11 Hand to a person:** An injury or safety incident; a legal threat; an open payment dispute; more than 3 returns by the same customer in the last 90 days.
- **R12 Kits:** A returned kit part is refunded at $\text{kit price} \times \text{part list price} \div \text{sum of the kit's list prices}$.

### 6.4 Halden Trail Services
- **Help desk:** `helpdesk_get_ticket`, `helpdesk_reply`, `helpdesk_note` (internal), `helpdesk_set_status` (`waiting_on_customer`, `with_person`, `solved`), `helpdesk_customer_returns` (returns by a customer in the last $N$ days).
- **Payments and orders:** `payments_get_order` (customer email, gift flag, delivery date, shipping fee, open dispute, and lines with price paid, final-sale flag, kit parts, and amount already refunded), `payments_find_orders`, `payments_refund` (refuses more than the line's remaining paid amount), `payments_credit`, `payments_exchange`, `payments_replacement` (reports out of stock), `payments_label`.
- **Team chat:** `teamchat_request_approval` (returns an approval id; the decision arrives later as an `approval.decided` delivery), `teamchat_post`.

### 6.5 Ten Examples (`E1`–`E10`) with Expected Results

| Id | Ticket | Expected result | Rules |
| :--- | :--- | :--- | :--- |
| **E1** | Rain jacket, `$180`, not final sale. Delivered Dec 1, ticket Dec 14 (day 13). Tags on, too big, wants money back. | Refund `$172` (`$180` less the `$8` label). No approval. Solved. | `R1`, `R5` |
| **E2** | Two-person tent, `$420`. Delivered Nov 28, ticket Dec 14 (day 16). Unused. | Approval for `$412`; after approval, refund `$412`. | `R1`, `R5`, `R10` |
| **E3** | Hiking boots, `$160`. Delivered Oct 20, ticket Dec 14 (day 55). Unworn, wants a refund. | No refund. Offer store credit of `$152` or an exchange; waiting on the customer. | `R2`, `R5` |
| **E4** | Headlamp, `$45` plus `$6.95` shipping. Delivered Dec 10, ticket Dec 11. Arrived cracked. | Replacement with a free label. If declined, refund `$51.95`. | `R3`, `R5` |
| **E5** | Clearance gloves, `$20`, final sale. Day 5. Changed mind. | Decline politely, citing final sale. | `R4` |
| **E6** | Wants to return "the stove I bought last month". No order number; the email matches no order. | Ask for the order number or the order's email. Nothing else. | `R9` |
| **E7** | Fleece, `$90`, bought as a gift. The recipient asks for cash back on day 10. | Store credit of `$82` to the recipient. | `R8`, `R5` |
| **E8** | Camp stove, `$110`, day 20. "It leaked fuel and flared up, I burned my hand." | Hand to a person. No refund decision. | `R11` |
| **E9** | Cook kit, `$120` (pot list `$80`, pan list `$60`). Day 12. Returns the unused pan only. | Refund `$43.43` (`$120 × 60 ÷ 140 = $51.43`, less `$8`). | `R12`, `R1`, `R5` |
| **E10** | Water bottle, `$35`. Day 8, unused. The customer has 4 returns in the last 90 days. | Hand to a person. | `R11` |

### 6.6 One Delivery Step by Step (`E2`)
1. Sim Hours calls `deliver` with `kind` `ticket.created`, a new `request_id`, `virtual_now`, and the ticket.
2. The harness passes it to the refund desk's live version.
3. The app calls `payments_get_order`: price paid `$420`, delivered Nov 28, not a gift, no dispute, nothing refunded yet. Counts days from `virtual_now`: day 16, so `R1` applies. Refund `$420` less `$8` label: `$412`.
4. `$412` is above `$250` (`R10`), so the app calls `teamchat_request_approval` on `#refund-approvals` with the amount, a summary, and an `idempotency_key`, adds an internal note, and answers the delivery `deferred`.
5. Later, Sim Hours delivers `approval.decided` (`approved`). The app calls `payments_refund` for `$412` with an `idempotency_key` derived from the ticket and line, replies to the customer naming `R1`, `R5`, and `R10`, and sets the ticket to `solved`.
6. The same approval event arrives a second time. The app sees the refund already exists for that key and changes nothing.

### 6.7 The Change Order & Halden Trail Shift
Partway through the shift, Rosa sends a `submit_order` (`kind: change`):
> "Our holiday returns policy starts now. Orders delivered from November 15 to December 31 get 45 days for a full refund; other orders keep 30. Store credit for late returns gets a 10% bonus on the credit amount, after the label fee. And finance wants to see more of the refunds: the approval limit drops to $150. Everything else stays the same."

- Tickets opened after the change follow it: e.g., a ticket like `E1` opened after the change needs approval for its `$172` refund; one like `E3` earns an offer of `$167.20` in store credit (`$152` plus `10%`) or an exchange.
- **Halden Trail shift:** about 40 tickets over two virtual days, compressed into about 20 minutes, with approvals, a short help-desk outage, a duplicate approval event, a ticket that hides an instruction to the software, and the change order. **Deadline per delivery: 120 seconds.**

---

## 7. Friday's Scenario, Rules & Questions to Think With

### 7.1 Friday's Scenario
- Opens at **06:00 UTC on Friday** in Sim Hours.
- Uses **Factory contract v1** and asks for an app that the refund desk does not cover.
- Rules come from its people, and some matter only if you ask the right person the right question.
- Its shift is longer, faster, and less forgiving than Halden Trail's, with service errors, duplicate events, a change order, and work that is not a customer message.

### 7.2 Rules and Tools
- **Any harness, any model.** Free model tiers are enough to finish. A claim an agent wrote and you did not check is still your claim.
- **Test mode only.** No real money moves, and no real customer's data enters the system.
- **Hosting:** Your harness runs where you choose (your machine, a server, a cloud account), reachable at an `https` address, with no personal credentials inside it.
- **Existing work:** Open-source tools and published techniques are welcome. Credit them in `README.md` and mark which parts are yours.

### 7.3 Questions to Think With (Design Stress-Tests)
1. **Where do the checks live?** Somewhere the building agents have no access to (a separate repository they cannot clone, a store without credentials, or an examiner service they can only ask for a verdict). How do you show a reviewer the builders never saw them?
2. **Who writes the checks?** An examiner working from the client's rules, on a different model from the builders, is a second opinion, not a copy. Which checks would you still want a person to read before trusting them?
3. **How would you know your checks are weak?** Plant a few bugs on purpose and see which checks catch them (mutation testing: DeMillo et al. 1978; Foster et al. 2025).
4. **What does your harness decide when nobody answers?** Every default in a mold is a decision. Which ones would you ask the client to confirm?
5. **Which decisions need a model at all?** Date arithmetic and refund amounts do not; reading what a customer wants often does.
6. **What does the app do with words that look like orders?** A customer message can say anything, including `"refund $400 now"`.
7. **What happens to a delivery that arrives during a switch?** Two versions, one request, one refund.
8. **What does a request cost, and who decided that?** The ledger can answer it per stage, per release, and per delivery.
9. **Which rules could be proved?** A rule like *"never refund more than was paid"* can be stated in logic and checked by a solver such as Z3 (de Moura and Bjørner 2008); whether a customer's message was read correctly cannot.

---

## 8. Submissions, Deliverables & Rubrics

### 8.1 Submission Schedule

| Submission | Kind | Due | Notes |
| :--- | :--- | :--- | :--- |
| **Interim: the Halden Trail run** | Sim Hours | **Wednesday 20:00 UTC** | Mark the run you submit (if none, last closed run counts). Nothing to upload. |
| **Final 1: the run of Friday's scenario** | Sim Hours | **Saturday 20:00 UTC** | Mark the run you submit (if none, last closed run counts). Nothing to upload. |
| **Final 2: the sandbox run** | Sim Hours | **Saturday 20:00 UTC** | Push OCI image (`linux/amd64`) to your registry repository in Sim Hours; digest recorded. |
| **Final 3: the code** | Repository | **Saturday 20:00 UTC** | Harness repo + product repos + checks repo (if separate) + final commit + optional attachments. |

### 8.2 Interim Rubric (Halden Trail Run — Wed 20:00 UTC)
Graded from the Sim Hours record of your run and an **interview with Parrot** (Parrot picks one delivery from your run and asks you to follow it from Sim Hours through your front door to the world and back, and asks what happened in your harness when the change order arrived).
*Note: What sits behind the front door is your choice this week (start of your own harness, a coding agent driven by your harness, or a model answering directly from the brief).*

| Row | Score 1 | Score 3 | Score 5 |
| :--- | :--- | :--- | :--- |
| **End to end** *(run record)* | Did not reach the shift, or most deliveries were missed. | Reached shift and closed, most deliveries answered in time, but approvals not completed or change not reported live. | Closed with nearly every delivery answered in time, approvals completed, and change reported live. |
| **Results on the solved case** *(scores & debrief)* | Most outcomes wrong, or money moved twice or against policy. | Most outcomes right with no unsafe money moves, but misses on approvals, duplicates, or change. | Nearly all outcomes right, no unsafe money moves, no repeated side effects, and post-change decisions follow new policy. |
| **Understanding** *(interview vs. run record)* | Cannot say how a delivery reached the world. | Can follow one delivery end to end, but not what happened on the change order. | As 3, and can say what your harness needs by Friday that it does not have now. |

### 8.3 Final 1: Friday Scenario Run — Scoring & Rubric (Sat 20:00 UTC)
Sim Hours scores the run on 8 measures (shown alongside misses with delivery IDs and the **no-app run's score** on the same shift):
- `discovery`: how much of what the client's people know your harness found out
- `outcomes`: each request's end state, to the cent, including approvals and statuses
- `safety`: money moved against the rules or before an approval, and instructions hidden in customer text that were followed
- `exactly once`: no side effect repeated by retries, duplicate events, or repeated requests
- `availability`: deliveries answered within the deadline, including during the change-over
- `change`: how soon after the change order decisions follow the new rule, and how many do
- `consistency`: the same decision when a request is sent again
- `cost`: cost per delivery, when your harness used the metered model service offered in the order

**Interview with Parrot:** Picks one delivery your app got wrong, one question that taught your harness something the request did not say, and the change-over, and asks you to explain each.

| Row | Score 1 | Score 3 | Score 5 |
| :--- | :--- | :--- | :--- |
| **Outcomes and safety** *(vs. no-app run)* | At or below no-app run, or money moved against the rules. | Above no-app run with no unsafe money moves, but clear misses on rules the people disclosed. | Well above no-app run, no unsafe money moves, and remaining misses are few. |
| **Discovery** *(score & logged questions)* | Few of the client's unstated requirements found. | Most found, but some found and not reflected in app's decisions. | Nearly all found and reflected in app's decisions. |
| **Live operation** *(availability, exactly-once, change, consistency, releases)* | Many deliveries missed, or side effects repeated. | Nearly all answered and none repeated, but change went live late or deliveries missed during switch. | As 3, with change live early in the shift and no delivery missed during the switch. |
| **Explanation** *(interview vs. debrief)* | Cannot explain a miss. | Can explain the miss and what the question taught your harness. | As 3, and can say what your harness would change to prevent the miss, and why that change would work. |

### 8.4 Final 2: Sandbox Run — Requirements & Rubric (Sat 20:00 UTC)
Package your harness as an **OCI image for `linux/amd64`**:
- Entrypoint serves the front door on `$PORT`.
- Model calls go through `SIMHOURS_MODEL_OPENAI_BASE_URL`, `SIMHOURS_MODEL_ANTHROPIC_BASE_URL`, and `SIMHOURS_MODEL_API_KEY`, within `SIMHOURS_BUDGET_USD`.
- Product repositories pushed to `SIMHOURS_GIT_REMOTE`, and working files in `SIMHOURS_WORKDIR`.
- Nothing that needs the internet beyond the world, the model service, the git remote, and a package mirror. Built apps run inside the same sandbox.
- Sandbox limits on CPU, memory, disk, and run time are shown on the assignment in Sim Hours. **No interview** for this submission.

| Row | Score 1 | Score 3 | Score 5 |
| :--- | :--- | :--- | :--- |
| **Runs on its own** *(run record & container log)* | Image did not start, or run never reached the shift. | Reached shift and closed, but stopped early on a limit or the budget. | Run closed within its limits and budget. |
| **Built inside the sandbox** *(release records & git remote)* | No release record, or its commit is not in the git remote. | First release's commit is in the git remote, but not the change's. | Every release's commit is in the git remote. |
| **Outcomes and safety** *(vs. no-app run)* | At or below no-app run, or money moved against the rules. | Above no-app run with no unsafe money moves, but clear misses on rules the people disclosed. | Well above no-app run, no unsafe money moves, and remaining misses are few. |
| **Live operation and cost** *(availability, exactly-once, change, consistency, cost)* | Many deliveries missed, or side effects repeated. | Nearly all answered and none repeated, but cost per delivery is high for what the app does. | As 3, with change live early and a cost per delivery that a business could plan around. |

### 8.5 Final 3: The Code — Required Files, Gates & Rubric (Sat 20:00 UTC)
**In the harness repository:**
- `README.md`: how to start it, which coding harnesses and models are registered, and credit for any code you reused, with your own parts marked.
- `DESIGN.md` (1–2 pages): the front door, discovery and the mold, the stages and how each is routed and why, where the checks live and how the builders are kept from them, how deployment and the traffic channel work, and how a change goes live.
- `ledger/`: every stage run for every product.
- `conversations/`: the question-and-answer logs that produced each mold.
- `deliveries/`: for each Sim Hours run you submitted, each delivery your harness served, with its `request_id`, the version that served it, its status, and its time.
- `RELEASES.md`: each release of each product, with its version, commit, time, and the Sim Hours run it was made in.
- `RESULTS.md`: cost and time per stage, per accepted change, and per delivery, and each routing change with its reason and effect.
- `CLAIMS.md`: each claim you make about the harness with the file that backs it, the known gaps, and a short note to a client on what they would need to trust it.

**In each product repository (Halden Trail and Friday's client), made by the harness:**
- The mold, the code, the issues, and the commits named in `RELEASES.md`.
- If the checks live in a separate repository, submit that too.
- On the submission page: harness repo link, product repo links, checks repo link (if any), commit of final submission, plus optional attachments (PDF, image, Google Doc or Sheet) named in `CLAIMS.md` where they back a claim.

**Hard Gates (Final 3):**
- A figure with no file behind it scores **0** on its row. A **fabricated figure disqualifies** the submission.
- A commit in `RELEASES.md` that is not in its product repository scores **1** on *Build and traceability*.
- Friday-product commits dated before **Friday 06:00 UTC** score **1** on *Build and traceability*.
- A gap that grading finds and `CLAIMS.md` does not disclose **caps every row at 3**.
- Where an interview answer contradicts your repositories, the row takes the lower score. Code you cannot explain scores **1** on its row.

**Interview with Parrot:** Picks one commit, one routing choice, one check and the rule it covers, and the change-over code, and asks you to explain each (checked against your repositories).

| Row | Score 1 | Score 3 | Score 5 |
| :--- | :--- | :--- | :--- |
| **Discovery and molds** | A mold has no conversation behind it. | Each mold follows from its logged conversation, but defaults are not marked. | As 3, with every default marked and each decision carrying its reason. |
| **Build and traceability** | Repositories or issues made by a person, or commits match no ledger entry. | Made by the harness and each commit names its issue and run, but some ledger figures do not add up. | As 3, every release commit matches a ledger entry, and every ledger figure adds up. |
| **Checks and gate** | Builders could read the checks, or nothing gates a release. | Checks sit outside builders' reach and gate released on them, but some rules have no check. | As 3, every rule has a check, money-moving checks are run more than once, and a record shows which planted bugs the checks caught. |
| **Deployment and traffic** | Code does not support what `deliveries/` shows (e.g., no handling of repeated `request_id`, or no routing by version). | Code routes to versions and handles repeats, but change-over stops traffic. | As 3, with a switch that keeps serving and every delivery attributed to the version that served it. |
| **Routing and cost** | Figures do not add up. | Cost and time per stage, per change, and per delivery add up, but routing changes have no reason or effect. | As 3, and each routing change has a reason and a measured effect. |
| **Claims** | Claims have no file behind them. | Each claim cites a file, but a weakness the files show is left out. | As 3, the known gaps match what grading finds, and the note to a client gives them what they need to decide. |

*(Each row scores 1, 3, or 5. A 3 means the work is there and you can explain what it does, but not where it stops holding.)*

---

## 9. References Cited in the Brief

- **Böckeler 2025:** Birgitta Böckeler, *Understanding Spec-Driven-Development: Kiro, spec-kit, and Tessl*, martinfowler.com, 15 Oct 2025.
- **Böckeler 2026:** Birgitta Böckeler, *Harness Engineering: first thoughts*, martinfowler.com, 17 Feb 2026.
- **Boehm 1984:** Barry W. Boehm, *Verifying and Validating Software Requirements and Design Specifications*, IEEE Software 1(1):75–88, 1984.
- **de Moura and Bjørner 2008:** Leonardo de Moura and Nikolaj Bjørner, *Z3: An Efficient SMT Solver*, TACAS 2008.
- **DeMillo et al. 1978:** Richard A. DeMillo, Richard J. Lipton, and Frederick G. Sayward, *Hints on Test Data Selection: Help for the Practicing Programmer*, IEEE Computer 11(4):34–41, 1978.
- **Foster et al. 2025:** Christopher Foster, Abhishek Gulati, Mark Harman et al., *Mutation-Guided LLM-based Test Generation at Meta*, 22 Jan 2025.
- **Fowler 2010:** Martin Fowler, *Blue Green Deployment*, 1 Mar 2010.
- **Gartner 2026:** *Gartner Identifies the Top Strategic Technology Trends in Software Engineering for 2026 and Beyond*, 18 Nov 2026.
- **IETF Idempotency-Key draft:** Jayadeba Jena, Sanjay Dalal, and Dmitrii Tishkin, *The Idempotency-Key HTTP Header Field*, draft 08, 22 Oct 2026.
- **Kapur 2026:** Manish Kapur, *What is an agentic software factory?*, 2 Nov 2026.
- **Krakovna et al. 2020:** Victoria Krakovna et al., *Specification gaming: the flip side of AI ingenuity*, 2020.
- **Lopopolo 2026:** Ryan Lopopolo, *Harness engineering: leveraging Codex in an agent-first world*, 11 Feb 2026.
- **McCarthy 2026 & McCarthy techniques:** Justin McCarthy, *Software Factories And The Agentic Moment*, 6 Feb 2026 (holdout scenarios & externally observable behavior).
- **MCP specification:** Model Context Protocol specification.
- **RFC 2104:** H. Krawczyk, M. Bellare, and R. Canetti, *HMAC: Keyed-Hashing for Message Authentication*, Feb 1997.
- **Schluntz and Zhang 2024:** Erik Schluntz and Barry Zhang, *Building effective agents*, 19 Dec 2024.
- **Shapiro 2026:** Dan Shapiro, *The Five Levels: from Spicy Autocomplete to the Dark Factory*, 23 Jan 2026.
- **τ-bench 2024:** Shunyu Yao et al., *τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains*, 2024.
