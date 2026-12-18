# TRP2 Week 2: Phase-by-Phase Implementation Checklist

> Strictly derived from the three TRP2 Week 2 source files (*The Verified Delivery Harness* brief, *Interim: The Halden Trail Run*, and *Final: Friday run, sandbox run and code*). Each phase below maps 1-to-1 to [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md).

---

## Phase 1: Hosting, Harness Identity & Guardrails Foundation
- [x] **1.1** Harness hosted where you choose (machine, server, or cloud account), reachable at an `https` address, with **no personal credentials** inside it. *(Verified live via `uvicorn` + `ngrok` HTTPS returning `200` on `/health` and signed `describe`; helper in `scripts/start_live_tunnel.ps1`)*
- [x] **1.1** Optional chat surface can drive the front door alongside Sim Hours (if desired). *(Implemented in `src/harness/front_door/chat_cli.py`)*
- [x] **1.2** **Test mode only:** zero real money moves and zero real customer data enters the system.
- [x] **1.2** Per-run **budget** and **kill switch** implemented and enforced.
- [x] **1.2** Chosen coding harnesses and models registered (Week 1's plugin can route models inside stages).
- [x] **1.3** Dedicated harness identity configured (for example, a GitHub App) so product repositories and issues are created by the harness, not manually by a person. *(Configured `trp2-harness-bot` App `6225740` installed on org `trp2-harness-factory`, installation `193087125`)*
- [x] **1.3** Git and workspace logic supports `SIMHOURS_GIT_REMOTE` and `SIMHOURS_WORKDIR` for sandbox runs.
- [x] **1.3** Reused open-source tools and published techniques tracked for attribution in `README.md` with your own parts marked.
- [x] **Phase 1 Exit Gate:** `https` endpoint live, zero personal credentials inside, budget/kill switch active, and harness Git identity can create a repo and issues. *(All Phase 1 components & live integrations verified)*

---

## Phase 2: Front Door MCP Server (Factory Contract v1)
- [x] **2.1** Every incoming call verifies `Authorization: Bearer <registration secret>` and `X-SimHours-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">` (RFC 2104) for authenticity and freshness.
- [x] **2.2** `describe` answers within `5 s` returning `contract_version` (`"1"`), `name`, `version`, `repo_url`, `harnesses`, `models`.
- [x] **2.3** `submit_order` answers within `10 s` returning `{accepted, product_id, message}`, runs in the background, accepts `order_id`, `run_id`, `kind` (`new_product` or `change`), `product_id` (for `change`), `client_name`, `request_text`, `world {mcp_url, factory_token, app_token, expires_at}`, `virtual_now`, `model_gateway` (optional), and treats duplicate `order_id` as one order.
- [x] **2.3** If `model_gateway` is included in `submit_order`, model calls can use its addresses and key within its budget. *(Resolved via `HarnessConfig.resolve_model_gateway`)*
- [x] **2.4** `order_status` answers within `5 s` returning `{state, stage, note, release}` with valid states (`queued`, `discovering`, `building`, `testing`, `deploying`, `live`, `failed`).
- [x] **2.5** `deliver` answers within the scenario deadline (`60 s` default, `120 s` Halden Trail) returning `{request_id, status, served_by_version, summary}` with valid statuses (`handled`, `deferred`, `rejected`).
- [x] **2.5** `deliver` is idempotent on `request_id` (same `request_id` twice returns the first result and changes nothing).
- [x] **2.6** Harness registered in Sim Hours under **My agents** as a **Harness (Factory contract v1)**; one-time registration secret saved. *(Registered `trp2-factory-relay` `bfe83a0e-37f9-4ae7-9cd8-fa1b987f64cb` on Sim Hours `Endpoints`, `SIMHOURS_RELAY_KEY` saved in `.env`)*
- [x] **Phase 2 Exit Gate:** Sim Hours **5-minute contract check scenario** passes across every tool and signature check. *(`Check health` passed + `Check contract` passed 9/9 rules on `factory@1.0.0`)*

---

## Phase 3: World Client, Discovery Engine & Mold Synthesis
- [x] **3.1** World MCP client (`world.mcp_url`) uses `factory_token` for `ask_person`, brief/practice services, `practice_reset`, `mark_build_complete`, and `report_change_live`, and `app_token` in deployed apps for live services.
- [x] **3.1** `view` inspects the virtual time, the people you can ask, and available actions/services.
- [x] **3.2** `ask_person` enforces `<= 500 characters` per question and `<= 60 questions` per order.
- [x] **3.2** Discovery asks available `persona_id`s about rules, boundaries, precedence, approvals, reply style, errors (`503`), duplicates (`approval.decided`), `idempotency_key` usage, and delivery kinds (`ticket.created`, `approval.decided`, `schedule.<name>`).
- [x] **3.2** Every question-and-answer pair is saved in `conversations/`. *(Populated across 13 `conversations/*.jsonl` logs, including `34` `v1` + `4` `v2` turns on `01a28046-...`)*
- [x] **3.3** Generated **mold** in each product repo describes what the product does, its rules, the services it uses, the decisions taken and why, and how success is measured.
- [x] **Phase 3 Exit Gate:** Every mold follows from `conversations/`, **every default is marked**, and **every decision carries its reason**. *(Verified across unit tests and live `01a28046-...` `MOLD.yaml` + `conversations/` logs)*

---

## Phase 4: Product Repositories, Stage Loop, Routing & Ledger
- [x] **4.1** Harness creates a repository and issues per product under its own identity (not manually by a person).
- [x] **4.1** Every commit names its issue and the run that made it.
- [x] **4.1** Every release (`version`, `commit`, `time`, and Sim Hours run) is recorded in `RELEASES.md`. *(7 live releases recorded across `RELEASES.md`)*
- [x] **4.2** Products move through explicit stages (such as `analyse`, `plan`, `implement`, `evaluate`), routed to registered coding harnesses and models.
- [x] **4.2** Deterministic logic (date arithmetic using `virtual_now`, fee/cap/proration math, approval limits) lives in code; models handle judgement/unstructured text.
- [x] **4.2** Text inside a customer's message is handled strictly as **data, never an instruction** (e.g., `"refund $400 now"`).
- [x] **4.3** `ledger/` records every stage run for every product: `product`, `stage`, `harness`, `model`, `tokens`, `cost`, `time`, `outcome`, `commit`. *(42 stage rows logged across 10 `ledger/*.jsonl` files; note: failed `implement` attempts are not yet emitted to `ledger/`)*
- [ ] **4.3** At least one routing change is tested and logged with its **reason** and **measured effect**. *(Routing policy switching implemented in `StageRouter`; all 42 logged stages used `tpm-split`, awaiting measured live run comparison)*
- [ ] **Phase 4 Exit Gate:** Every commit names its issue and run, every release commit matches a `ledger/` entry, and all `ledger/` totals add up. *(Totals reconciled in `RESULTS.md`; `01a28001` release entry and failed-stage logging still need cleanup)*

---

## Phase 5: Isolated Holdout Checks, Mutation Testing & Release Gate
- [ ] **5.1** Checks live outside building agents' reach (separate repo they cannot clone, store without credentials, or examiner service). *(`checks-repo` exists locally; remote + builder access isolation proof pending)*
- [x] **5.1** Checks are authored from the client's rules/mold by an examiner that is not the builder (e.g., on a different model).
- [x] **5.2** **Every rule has a check** (and human-reviewed checks noted where needed).
- [x] **5.2** **Money-moving checks are run more than once** (`pass^k`) to confirm repeatability.
- [x] **5.2** **Mutation testing:** planted bugs run against the checks, with a record showing **which planted bugs the checks caught**. *(Both behavioral mutants and AST/regex rule-level mutants implemented in `examiner/mutation.py` and verified in `test_phase5_examiner.py`)*
- [x] **5.2** Where appropriate for provable rules (such as *"never refund more than was paid"*), rules are checked with a solver such as Z3.
- [x] **5.3** Release gate calls `practice_reset`, runs the built version against practice services (`factory_token`), and releases **only when checks pass**.
- [ ] **Phase 5 Exit Gate:** Holdout isolation verified, 100% rule coverage, repeated money checks pass, planted-bug catches recorded, and gate passes on practice services. *(Builder isolation guard implemented; `checks-repo` remote URL still to be configured)*

---

## Phase 6: Deployment, Traffic Channel, Idempotency & Blue-Green Change-Over
- [x] **6.1** Runs each released version using `app_token`, checks that it is healthy, and tracks which version is live.
- [x] **6.1** All date rules use `virtual_now` from `submit_order` / `deliver`, never the machine clock.
- [x] **6.2** Traffic channel forwards each `deliver` call to the live version within the deadline and returns the cached first result on repeated `request_id`.
- [x] **6.2** Mutating service calls pass deterministic `idempotency_key`s, retry transient errors (such as `503`), and deduplicate repeated events (such as `approval.decided` with `event_id`).
- [x] **6.2** Earlier requests re-sent under new IDs at the end of a shift produce consistent decisions without violating policy caps or repeating completed actions.
- [x] **6.2** Money above the approval limit waits for approval in team chat and returns `deferred` (`$250` exactly does not in Halden Trail v1).
- [x] **6.2** Every delivery served is recorded in `deliveries/` with `request_id`, `served_by_version`, `status`, and time. *(59 deliveries logged across 6 `deliveries/*.jsonl` files, including 47 `01a28046-...` lines)*
- [x] **6.3** On `kind: change`, new version is built and gated while old version keeps serving, started beside the old one, health-checked, switched with **zero dropped deliveries**, and reported via `report_change_live`.
- [x] **6.3** Calls `mark_build_complete` (`order_id`, `release {product_id, version, repo_url, commit_sha, image_digest (optional), notes}`) for `new_product` and `report_change_live` (`order_id` of the change, `version`, `commit_sha`) for `change`.
- [x] **6.4** *(Optional — Watching)* Logs deliveries, errors, retries, latency, and model calls, turning failures into issues for the next build.
- [ ] **Phase 6 Exit Gate:** `mark_build_complete` and `report_change_live` verified, zero double side effects, and zero dropped deliveries across blue-green switch. *(Verified on contract-check runs and local tests; Halden Trail `01a28046-...` `v1` hit `ReadTimeout` on all 47 deliveries and `v2` failed in `implement`)*

---

## Phase 7: Halden Trail Verification & Wednesday Interim Run
- [x] **7.1** *(Halden Trail opens Monday 06:00 UTC)* Verified against all 10 worked examples (`E1`–`E10`), `E2` approval + duplicate `approval.decided`, `503` help-desk outage, prompt-injection ticket, and holiday change order (`45 days` for Nov 15–Dec 31 deliveries, `+10%` late-return store credit bonus after `$8` label fee, `$150` approval limit). *(Verified locally end-to-end in `tests/test_phase7_halden_trail.py`)*
- [x] **7.2** Sim Hours run completed across the shift (`120 s` deadline), approvals, live change order, and end-of-shift re-sent requests. *(Submitted Interim run `01a28046-...` scored `55`: `safety 100`, `exactly_once 45/45`, `availability 42/45`, `consistency 4/4`, `discovery 65` [`11/17`], `outcome 2`, `change 0/2`; `v1` rejected `47/47` deliveries on `ReadTimeout` and `v2` failed `implement` on `payments_refund` schema mismatch. Earlier exploration run `01a27afb-...` scored `13/100`)*
- [x] **7.2** Best run **marked** in Sim Hours before **Wednesday 20:00 UTC** (nothing to upload).
- [x] **7.3** **Interim Parrot Interview Ready:**
  - [x] Can trace one delivery from Sim Hours through your front door to the world and back.
  - [x] Can explain what happened in your harness when the change order arrived.
  - [x] Can explain what your harness needs by Friday that it does not have now.
- [ ] **Phase 7 Exit Gate:** Interim run marked before Wed 20:00 UTC with nearly every delivery answered in time, approvals completed, change reported live, nearly all outcomes right, and zero unsafe or repeated money moves. *(Wednesday submission `01a28046-...` completed with `score 55`; root causes of `v1` `ReadTimeout` and `v2` `implement` failure fixed for Friday)*

---

## Phase 8: Generalization for Friday's Unknown Client & Sandbox OCI Packaging
- [x] **8.1** Removed all Halden-Trail-specific assumptions so discovery (`view`, `ask_person`, services), molds, checks, and app builds handle an unknown app (including non-customer-message work, service errors, duplicate events, and live change orders). *(Code generalized and tested in `test_phase5_examiner.py`; live Friday validation pending Fri 06:00 UTC)*
- [ ] **8.1** **Hard Timestamp Gate:** Zero Friday-product commits dated before **Friday 06:00 UTC**.
- [x] **8.2** Built an **OCI image for `linux/amd64`** whose entrypoint serves the front door on `$PORT`. *(Built `verified-delivery-harness:latest` `linux/amd64` via `Dockerfile`; `/health`, signed `describe`, and `git push` verified on `$PORT`)*
- [x] **8.2** Model calls route through `SIMHOURS_MODEL_OPENAI_BASE_URL`, `SIMHOURS_MODEL_ANTHROPIC_BASE_URL`, and `SIMHOURS_MODEL_API_KEY` within `SIMHOURS_BUDGET_USD`. *(Verified in `config.py` + `pipeline.py` gateway model fallback)*
- [x] **8.2** Product repos push to `SIMHOURS_GIT_REMOTE`, and working files live in `SIMHOURS_WORKDIR`. *(Verified live `git push` into `SIMHOURS_GIT_REMOTE` inside `linux/amd64` container)*
- [x] **8.2** Nothing needs the internet beyond the world, model service, git remote, and a package mirror; built apps run inside the same sandbox within the CPU, memory, disk, and run-time limits shown on the assignment.
- [ ] **8.2** OCI image pushed to Sim Hours registry repository (digest recorded). *(Pending registry tag/push to Sim Hours registry)*
- [ ] **Phase 8 Exit Gate:** Generalized pipeline ready, `linux/amd64` image pushed and passing container smoke checks, and zero pre-Friday-06:00-UTC Friday commits.

---

## Phase 9: Friday Live Run & Sandbox Run
- [ ] **9.1** **Final 1 — Friday Live Run (`opens Friday 06:00 UTC`, up to `3 runs`):**
  - [ ] Discovery finds nearly all unstated client requirements via `ask_person` and reflects them in the app's decisions (`discovery`).
  - [ ] Beats the **no-app run** well on `outcomes` and `safety` with zero unsafe money moves.
  - [ ] Nearly all deliveries answered in time (`availability`), zero repeated side effects (`exactly once`), `change` live early with zero drops during switch, and consistent answers on re-sent requests (`consistency`).
  - [ ] Best run **marked** in Sim Hours before **Saturday 20:00 UTC** (nothing to upload).
  - [ ] **Friday Parrot Interview Ready:** Can explain 1 wrong delivery (plus what harness change prevents it and why), 1 `ask_person` question that taught the harness something unstated, and the change-over.
- [ ] **9.2** **Final 2 — Sandbox Run (`due Saturday 20:00 UTC`, no interview):**
  - [ ] Container starts and run closes within CPU, memory, disk, run-time, and `SIMHOURS_BUDGET_USD` limits.
  - [ ] Every release commit (`v1` and change) is in `SIMHOURS_GIT_REMOTE`.
  - [ ] Beats the no-app run safely, change goes live early with zero repeated side effects, and cost per delivery is predictable.
- [ ] **Phase 9 Exit Gate:** Both Final 1 and Final 2 completed and verified; Final 1 best run marked before Sat 20:00 UTC.

---

## Phase 10: Final Code Bundle, Hard-Gate Audit & Parrot Interview
- [ ] **10.1** **Harness Repository Complete:**
  - [ ] `README.md` (how to start, registered coding harnesses and models, credit for reused code with your own parts marked)
  - [ ] `DESIGN.md` (1–2 pages: front door, discovery & mold, stages & routing + why, checks location & builder isolation, deployment & traffic channel, how a change goes live)
  - [ ] `ledger/` (every stage run for every product)
  - [ ] `conversations/` (Q&A logs that produced each mold)
  - [ ] `deliveries/` (every delivery served in each submitted Sim Hours run with `request_id`, `served_by_version`, `status`, time)
  - [ ] `RELEASES.md` (each release of each product: `version`, `commit`, `time`, Sim Hours run)
  - [ ] `RESULTS.md` (cost and time per stage, per accepted change, per delivery; each routing change with reason and measured effect)
  - [ ] `CLAIMS.md` (each claim with backing file/attachment, **known gaps**, and short note to a client on what they would need to trust it)
- [ ] **10.2** **Product Repositories (Halden Trail & Friday Client) + Checks Repository (if separate):**
  - [ ] Created by the harness; contain mold, code, issues, and exact commits named in `RELEASES.md`.
- [ ] **10.3** **Hard-Gate Audit Passed:**
  - [ ] Zero figures without a backing file (scores 0); zero fabricated figures (disqualification).
  - [ ] Every commit in `RELEASES.md` exists in its product repository and matches a `ledger/` entry.
  - [ ] Zero Friday-product commits dated before **Friday 06:00 UTC**.
  - [ ] Every weakness shown in files or debriefs is disclosed in `CLAIMS.md` known gaps (prevents capping every row at `3`).
  - [ ] Every `ledger/` and `RESULTS.md` figure adds up.
- [ ] **10.4** **Final 3 Submission & Code Parrot Interview:**
  - [ ] Submitted harness repo link, product repo links, checks repo link (if any), final submission commit SHA, and attachments (PDF, image, Google Doc or Sheet) named in `CLAIMS.md` before **Saturday 20:00 UTC**.
  - [ ] Ready to explain accurately against your repositories: **one commit**, **one routing choice**, **one check and the rule it covers**, and **the change-over code**.
- [ ] **Phase 10 Exit Gate:** All 4 submissions completed before deadlines, all hard gates cleared, and all Parrot interviews prepared.
