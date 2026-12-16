# TRP2 Week 2: Phase-by-Phase Implementation Plan

> Strictly grounded in the three TRP2 Week 2 source files (*The Verified Delivery Harness* brief, *Interim: The Halden Trail Run*, and *Final: Friday run, sandbox run and code*). Each phase below maps 1-to-1 to the phases in [IMPLEMENTATION_CHECKLIST.md](./IMPLEMENTATION_CHECKLIST.md).

---

## Phase 1: Hosting, Harness Identity & Guardrails Foundation

**Goal:** Stand up the secure hosting environment, repository identity, and core safety guardrails before writing contract or agent logic.

- **1.1 Choose hosting and HTTPS endpoint:**
  - Host the harness where you choose (your machine, a server, or a cloud account), reachable at an `https` address, with **no personal credentials** inside it.
  - Ensure any chat surface you choose can also drive the front door alongside Sim Hours.
- **1.2 Establish test-mode and run guardrails:**
  - Enforce **test mode only**: no real money moves and no real customer data enters the system.
  - Implement a per-run **budget** and **kill switch**.
  - Register your chosen coding harnesses and models (any harness, any model; free model tiers are enough to finish; Week 1's plugin can route models inside stages).
- **1.3 Configure the harness's own repository identity & runtime paths:**
  - Set up a dedicated harness identity (for example, a GitHub App) so every product repository and its issues are created **by the harness**, never by a person.
  - Support pushing product repositories to `SIMHOURS_GIT_REMOTE` and storing working files in `SIMHOURS_WORKDIR` (for Final 2 sandbox execution).
  - Track any reused open-source tools or published techniques so they are credited in `README.md` with your own parts marked.

**Phase 1 Artifacts:** Runtime configuration, harness Git identity, `README.md` attribution notes.  
**Phase 1 Exit Gate:** Harness reachable over `https`, zero personal credentials stored in the harness, kill switch and budget check wired, and harness Git identity verified able to create a repository and issues.

---

## Phase 2: Front Door MCP Server (Factory Contract v1)

**Goal:** Implement the HTTPS MCP front door and pass Sim Hours' contract verification.

- **2.1 Implement authentication and freshness verification:**
  - On every incoming call, verify:
    - `Authorization: Bearer <registration secret>`
    - `X-SimHours-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<raw body>">` keyed with the same registration secret (RFC 2104), confirming the call came from Sim Hours and is fresh.
- **2.2 Implement `describe` (answers within `5 s`):**
  - Inputs: none.
  - Outputs: `contract_version` (`"1"`), `name`, `version`, `repo_url`, `harnesses`, `models`.
- **2.3 Implement `submit_order` (answers within `10 s`, runs in background):**
  - Inputs: `order_id`, `run_id`, `kind` (`new_product` or `change`), `product_id` (for `change`), `client_name`, `request_text`, `world {mcp_url, factory_token, app_token, expires_at}`, `virtual_now`, `model_gateway` (optional).
  - Outputs: `accepted`, `product_id`, `message`.
  - Enforce idempotency: the same `order_id` arriving twice is one order.
  - Support optional `model_gateway` (addresses and key for a metered model service with a budget; when used, Sim Hours measures cost per delivery itself).
- **2.4 Implement `order_status` (answers within `5 s`):**
  - Inputs: `order_id`.
  - Outputs: `state` (`queued`, `discovering`, `building`, `testing`, `deploying`, `live`, `failed`), `stage`, `note`, `release`.
- **2.5 Implement `deliver` (answers within scenario deadline: `60 s` default, `120 s` Halden Trail):**
  - Inputs: `product_id`, `request_id`, `kind`, `virtual_now`, `payload`.
  - Outputs: `request_id`, `status` (`handled`, `deferred`, `rejected`), `served_by_version`, `summary`.
  - Enforce idempotency: the same `request_id` twice returns the first result and changes nothing.
  - Support `deferred` (accepted and will finish later, e.g., after an approval); note that unanswered deliveries past the deadline are retried once with the same `request_id`, then counted as missed.
- **2.6 Register and pass the contract check:**
  - Register your harness in Sim Hours under **My agents** as a **Harness (Factory contract v1)** with your `https` front door address and save the one-time registration secret.
  - Run the **5-minute contract check scenario** (repeatable as often as needed) until every tool passes.

**Phase 2 Artifacts:** Front Door MCP server (`describe`, `submit_order`, `order_status`, `deliver`), HMAC verification middleware.  
**Phase 2 Exit Gate:** Sim Hours **5-minute contract check scenario** passes across all 4 tools and signature checks.

---

## Phase 3: World Client, Discovery Engine & Mold Synthesis

**Goal:** Interview the client's people through the world's tools and convert answers into a traceable, versioned mold.

- **3.1 Build the World MCP Client (`world.mcp_url`):**
  - Support `factory_token` (for `ask_person`, brief/practice services, `practice_reset`, `mark_build_complete`, and `report_change_live`) and `app_token` (used by the deployed app for live services).
  - Call `view` to inspect the virtual time, the people you can ask, and the actions/services available.
- **3.2 Run structured discovery via `ask_person`:**
  - Respect limits: `question` up to **500 characters**, up to **60 questions** per order.
  - Ask the available `persona_id`s until the harness knows enough to build—covering policy rules, exact boundaries, precedence, approval thresholds/channels, reply/action style, service error modes (`503`), duplicate events (`approval.decided`), `idempotency_key` usage, and all delivery `kind`s (`ticket.created`, `approval.decided`, `schedule.<name>`, etc.).
  - Save every question-and-answer log to `conversations/`.
- **3.3 Generate the versioned Mold (in each product repository):**
  - Synthesize `request_text`, `view` findings, and `conversations/` into a versioned **mold** capturing:
    - What the product does and how success is measured
    - Its rules and the services it uses
    - All decisions taken and **why (each decision carrying its reason)**
    - **Every gap where nobody answered filled with its own default and explicitly marked as a default**

**Phase 3 Artifacts:** World MCP client, `conversations/` logs, versioned **mold** in the product repository.  
**Phase 3 Exit Gate:** Every rule and decision in the mold traces to `conversations/` or `request_text`, every decision carries its reason, and every default is explicitly marked.

---

## Phase 4: Product Repositories, Stage Loop, Routing & Ledger

**Goal:** Build each product through an observable, cost-tracked stage loop under the harness's own Git identity.

- **4.1 Automate product repositories, issues, and commits:**
  - Create one repository per product and its issues under the harness's identity (never manually by a person).
  - Format every commit so it **names its issue and the run that made it**.
  - Record each release (`version`, `commit`, `time`, and the Sim Hours run it was made in) in `RELEASES.md`.
- **4.2 Implement the stage loop and routing:**
  - Move each product through explicit stages such as `analyse`, `plan`, `implement`, and `evaluate`.
  - Route each stage to a registered coding harness and model.
  - Separate deterministic code (such as date arithmetic using `virtual_now`, fee/cap/proration calculations, approval threshold checks) from model calls (such as reading what a customer message wants).
  - Enforce prompt-injection resistance: text inside a customer's message is treated strictly as **data, never an instruction** (e.g., `"refund $400 now"`).
- **4.3 Record the ledger and routing experiments:**
  - Log every stage run for every product in `ledger/`: `product`, `stage`, `harness`, `model`, `tokens`, `cost`, `time`, `outcome`, and `commit`.
  - Evaluate at least one **routing change** and record its **reason** and **measured effect** for `RESULTS.md`.

**Phase 4 Artifacts:** Product repository (mold, code, issues, traceable commits), `ledger/`, `RELEASES.md` entries.  
**Phase 4 Exit Gate:** Every commit names its issue and run, every release commit matches a `ledger/` entry, and all `ledger/` numbers add up cleanly.

---

## Phase 5: Isolated Holdout Checks, Mutation Testing & Release Gate

**Goal:** Verify product behavior through independent, hidden checks before any version goes live.

- **5.1 Isolate holdout checks from building agents:**
  - Store checks where building agents have **no access** (a separate repository they cannot clone, a store without credentials, or an examiner service they can only ask for a verdict).
  - Have an **examiner** that is not the builder (ideally on a different model from the builders) write checks directly from the client's rules and mold.
- **5.2 Ensure full rule coverage, `pass^k`, and mutation testing:**
  - Verify **every rule has a check** (and note any checks that a person should inspect before trusting).
  - Run **money-moving checks more than once** (`pass^k`) to confirm repeatability across repeated trials.
  - **Plant a few bugs on purpose** (mutation testing) and record **which planted bugs the checks caught**; strengthen checks if any planted bug is missed.
  - Where appropriate for hard invariants (such as *"never refund more than was paid"*), state rules in logic and check them with a solver such as Z3.
- **5.3 Enforce the release gate against practice services:**
  - Call `practice_reset` to restore the practice copy of the scenario services (`factory_token`).
  - Run the built app against the practice services and execute the holdout checks.
  - Release a version **only when its checks pass**.

**Phase 5 Artifacts:** Isolated holdout checks (in separate checks repo/store if separate), rule-to-check coverage records, mutation-testing record, gate pass/fail records.  
**Phase 5 Exit Gate:** Builders cannot read the checks, 100% of rules have checks, money-moving checks pass repeatedly, mutation testing records caught planted bugs, and the release gate passes on `practice_reset` services.

---

## Phase 6: Deployment, Traffic Channel, Idempotency & Blue-Green Change-Over

**Goal:** Run released versions safely under live traffic and switch versions on change orders without dropping deliveries or repeating side effects.

- **6.1 Deploy versions and track live state:**
  - Start each released version of each product (configured with `app_token` for live services), verify it is healthy, and track which version is live.
  - Ensure all date rules use `virtual_now` from `submit_order` / `deliver`, never the machine clock.
  - When ready to start the shift, call `mark_build_complete` with `order_id` and `release {product_id, version, repo_url, commit_sha, image_digest (optional), notes}`.
- **6.2 Operate the Traffic Channel (`deliver`) with exactly-once guarantees:**
  - Forward each `deliver` call to the product's live version within the scenario deadline.
  - Return the first result and change nothing when the same `request_id` arrives twice.
  - Pass deterministic `idempotency_key`s on all mutating service calls, retry transient errors (such as `503`), and deduplicate repeated events (such as `approval.decided` with `event_id` arriving twice).
  - Enforce money approval guardrails (requests above the approval limit wait for approval and return `deferred`).
  - Record every served delivery in `deliveries/` with `request_id`, `served_by_version`, `status`, and time.
- **6.3 Implement zero-downtime live change-over (Blue-Green):**
  - On `submit_order` (`kind: change`):
    1. Build the new version and pass it through the holdout checks and gate while the old version keeps serving live traffic.
    2. Start the new version beside the old one and confirm it is healthy.
    3. Switch traffic cleanly so **no delivery is dropped during the switch** and **no request is acted on twice**.
    4. Call `report_change_live` (`order_id` of the change, `version`, `commit_sha`).
- **6.4 Optional — Watching:**
  - Log every delivery, error, retry, latency, and model call, and turn what goes wrong into issues for the next build.

**Phase 6 Artifacts:** Running deployed app(s), Traffic Channel router, Blue-Green switcher, `deliveries/` logs.  
**Phase 6 Exit Gate:** `mark_build_complete` and `report_change_live` work end-to-end, repeated `request_id` and duplicate `approval.decided` produce zero duplicate side effects, and live traffic switches versions with zero dropped deliveries.

---

## Phase 7: Halden Trail Verification & Wednesday Interim Run

**Goal:** Prove the entire end-to-end path on the solved Halden Trail case before **Wednesday 20:00 UTC**.

- **7.1 Dry-run Halden Trail against practice services (`opens Monday 06:00 UTC`):**
  - *(Note: For Wednesday Interim, what sits behind the front door is your choice—the start of your harness building the refund desk, a coding agent driven by your harness, or a model answering from the brief—though building the real harness flow prepares you for Friday.)*
  - Verify all 10 worked examples (`E1`–`E10`), `E2` approval + duplicate `approval.decided`, `503` help-desk outage retries, the prompt-injection ticket, and the holiday change order (`45 days` for Nov 15–Dec 31 orders, `+10%` bonus on late-return store credit after the `$8` label fee, `$150` approval limit).
- **7.2 Execute official Sim Hours runs (up to `3 runs`) and submit:**
  - Complete the ~40-ticket shift (`2` virtual days compressed into `~20` minutes, `120 s` deadline per delivery), approvals, change order, and end-of-shift re-sent requests.
  - Inspect the debrief beside the no-app run, resolve any misses, and **mark your submitted run** in Sim Hours before **Wednesday 20:00 UTC** (nothing to upload).
- **7.3 Prepare for Wednesday Parrot interview:**
  - Trace one delivery from your run from Sim Hours through your front door to the world and back.
  - Explain what happened in your harness when the change order arrived.
  - Identify what your harness still needs by Friday that it does not have yet.

**Phase 7 Artifacts:** Marked Sim Hours Halden Trail run (and initial product repo / `conversations/` / `deliveries/` / `ledger/` / `RELEASES.md` if harness-built).  
**Phase 7 Exit Gate:** Nearly every delivery answered in time, approvals completed, change reported live, nearly all outcomes right with zero unsafe or repeated money moves, and Parrot interview answers ready.

---

## Phase 8: Generalization for Friday's Unknown Client & Sandbox OCI Packaging

**Goal:** Remove any Halden-Trail-specific assumptions and package the harness into a self-contained `linux/amd64` OCI image before Friday's run.

- **8.1 Generalize discovery, molds, checks, and app generation:**
  - Ensure `view`, `ask_person`, service inspection, mold generation, examiner checks, and code generation work on an unknown client whose app the refund desk does not cover—handling non-customer-message work (such as `schedule.<name>` or new kinds), service errors, duplicate events, and live change orders.
  - **Hard Gate Guard:** Do **not** create any Friday-product commits dated before **Friday 06:00 UTC**.
- **8.2 Package the harness as an OCI image for `linux/amd64` (Final 2):**
  - Configure entrypoint to serve the front door on `$PORT`.
  - Route model calls through `SIMHOURS_MODEL_OPENAI_BASE_URL`, `SIMHOURS_MODEL_ANTHROPIC_BASE_URL`, and `SIMHOURS_MODEL_API_KEY`, staying within `SIMHOURS_BUDGET_USD`.
  - Push product repositories to `SIMHOURS_GIT_REMOTE` and store working files in `SIMHOURS_WORKDIR`.
  - Ensure nothing needs the internet beyond the world, the model service, the git remote, and a package mirror, and that built apps run inside the same sandbox within the CPU, memory, disk, and run-time limits shown on the assignment in Sim Hours.
  - Push the OCI image to your registry repository in Sim Hours (Sim Hours records its digest).

**Phase 8 Artifacts:** Generalized harness code, `linux/amd64` OCI image pushed to Sim Hours registry.  
**Phase 8 Exit Gate:** Container starts cleanly on `$PORT`, passes contract/build/push checks using `SIMHOURS_*` environment variables, and zero Friday-product commits exist before **Friday 06:00 UTC**.

---

## Phase 9: Friday Live Run & Sandbox Run (Opens Fri 06:00 UTC, Due Sat 20:00 UTC)

**Goal:** Run the generalized harness live and inside Sim Hours' sandbox on Friday's unknown client and outperform the no-app baseline.

- **9.1 Run Final 1 — Friday's scenario (`opens Friday 06:00 UTC`, up to `3 runs`):**
  - Run from order to close, then review the debrief across all 8 Sim Hours measures (`discovery`, `outcomes`, `safety`, `exactly once`, `availability`, `change`, `consistency`, `cost`) beside the **no-app run**.
  - Fix any harness-level gaps (within the 3-run cap) and **mark the run you submit** before **Saturday 20:00 UTC** (nothing to upload).
  - Prepare for the Friday Parrot interview: explain 1 delivery your app got wrong (plus what harness change would prevent it and why), 1 `ask_person` question that taught your harness something the request did not say, and the change-over.
- **9.2 Run Final 2 — Sandbox run (`due Saturday 20:00 UTC`, no interview):**
  - Run your pushed OCI image on Friday's scenario in Sim Hours' sandbox.
  - Verify from the run record and container log that it closed within CPU, memory, disk, time, and `SIMHOURS_BUDGET_USD` limits, pushed every release commit (`v1` and change) to `SIMHOURS_GIT_REMOTE`, beat the no-app run safely, switched changes early without misses, and kept cost per delivery predictable.

**Phase 9 Artifacts:** Marked Friday live Sim Hours run (Final 1), completed Sandbox run & image digest (Final 2), `deliveries/`, `conversations/`, `ledger/`, and Friday product commits.  
**Phase 9 Exit Gate:** Both Final 1 and Final 2 close cleanly, beat the no-app run with zero unsafe or repeated money moves, and have every release commit in their git remotes.

---

## Phase 10: Final Code Bundle, Hard-Gate Audit & Parrot Interview (Due Sat 20:00 UTC)

**Goal:** Reconcile all evidence, satisfy every Final 3 file and rubric requirement, avoid all hard gates, and submit before **Saturday 20:00 UTC**.

- **10.1 Complete all required files in the harness repository:**
  - `README.md`: how to start it, registered coding harnesses and models, credit for reused code with your own parts marked.
  - `DESIGN.md` (1–2 pages): front door, discovery & mold, stages & routing + why, where checks live & builder isolation, deployment & traffic channel, how a change goes live.
  - `ledger/`: every stage run for every product.
  - `conversations/`: the question-and-answer logs that produced each mold.
  - `deliveries/`: for each submitted Sim Hours run, every delivery served with `request_id`, `served_by_version`, `status`, and time.
  - `RELEASES.md`: each release of each product (`version`, `commit`, `time`, and Sim Hours run).
  - `RESULTS.md`: cost and time per stage, per accepted change, and per delivery (all adding up from `ledger/` and `deliveries/`), plus each routing change with its **reason** and **measured effect**.
  - `CLAIMS.md`: each claim with the backing file (or named attachment), **all known gaps**, and a short note to a client on what they would need to trust the harness.
- **10.2 Verify product repositories and checks repository:**
  - Confirm both product repositories (Halden Trail and Friday's client) contain the mold, code, issues, and exact commits named in `RELEASES.md` (all made by the harness).
  - Include the checks repository if checks live in a separate repository.
- **10.3 Execute the Hard-Gate Audit:**
  - Every figure has a backing file (unbacked figure = `0` on its row; fabricated figure = **disqualification**).
  - Every commit in `RELEASES.md` exists in its product repository and matches a `ledger/` entry (missing commit = `1` on *Build and traceability*).
  - Zero Friday-product commits dated before **Friday 06:00 UTC** (violation = `1` on *Build and traceability*).
  - Every gap/weakness visible in files or debriefs is explicitly disclosed in `CLAIMS.md` (undisclosed gap = **caps every row at `3`**).
- **10.4 Submit Final 3 links & prepare for Code Parrot interview:**
  - On the submission page: submit harness repo link, product repo links, checks repo link (if any), final submission commit SHA, and any attachments (PDF, image, Google Doc or Sheet) named in `CLAIMS.md`.
  - Rehearse walking Parrot through your repositories on: **one commit**, **one routing choice**, **one check and the rule it covers**, and **the change-over code**.

**Phase 10 Artifacts:** Complete Final 3 repositories, reconciled documentation, submission links & final commit SHA.  
**Phase 10 Exit Gate:** All hard gates passed, all figures reconciled, all gaps disclosed in `CLAIMS.md`, links submitted before **Saturday 20:00 UTC**, and all Parrot interview questions rehearsed against the repositories.
