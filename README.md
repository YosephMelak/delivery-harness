# Verified Delivery Harness (TRP2 Week 2)

A Factory contract v1 delivery harness that turns a client's request into a discovered mold, verified application, and live-served deployment with blue-green change-overs.

Public submission repository: `https://github.com/YosephMelak/delivery-harness`. Public holdout-checks copy: `https://github.com/YosephMelak/checks-repo`.

## How to Start

1. Copy `.env.example` to `.env` and fill in `SIMHOURS_REGISTRATION_SECRET` (plus optional model/GitHub bot credentials). Never commit `.env` or personal credentials.
2. Install dependencies (`python -m pip install -e ".[dev]"`).
3. Start the Front Door server:
   - Local: `python -m harness.front_door` (or `uvicorn harness.front_door.app:app --host 0.0.0.0 --port ${PORT:-8080}`) behind an HTTPS endpoint (e.g. `ngrok`) or outbound relay (`SIMHOURS_RELAY_KEY`).
   - Sandbox (Final 2): Build `docker build --platform linux/amd64 -t verified-delivery-harness:latest .`; entrypoint runs `python -m harness.front_door` on `$PORT` with `SIMHOURS_*` environment variables.

## Repository Layout

- `src/harness/`: Harness package source code:
  - `front_door/`: FastAPI MCP JSON-RPC server (`describe`, `submit_order`, `order_status`, `deliver`), HMAC/bearer auth, SQLite order/delivery store, and outbound relay worker (`relay.py`).
  - `world_client/`: Bounded World MCP client enforcing `ask_person` limits and logging Q&A turns.
  - `discovery/`: Discovery waves (`engine.py`) and Pydantic-validated `MOLD.yaml`/`MOLD.md` schema (`mold.py`).
  - `orchestrator/`: Staged pipeline (`analyse`, `plan`, `implement`, `evaluate`), policy generator (`app_generator.py`), stage/model router (`router.py`), and order runner (`runner.py`).
  - `examiner/`: Holdout check generator (`examiner.py`), release gate (`gate.py`), Z3 invariant verifier (`z3_checks.py`), mutation tester (`mutation.py`), and practice stub.
  - `deployer/`: Zero-downtime `BlueGreenDeployer` (`blue_green.py`) managing candidate ports, health checks, atomic slot swap, and crash recovery.
  - `telemetry/`, `guardrails.py`, `git_identity.py`, `llm.py`, `config.py`: Run ledger/delivery watcher, test-mode/budget/kill-switch guardrails, GitHub App/git identity manager, gateway client, and environment config.
- `tests/`: Phase 1–7 unit and integration test suites (`pytest`).
- `ledger/`, `conversations/`, `deliveries/`: Per-product stage run logs, Q&A transcripts, and live delivery telemetry logs.
- `molds/`: Copies of each product `MOLD.yaml` and `MOLD.md` held in this harness repository for grading. Live molds are also written under gitignored `workdir/products/<product_id>/`.
- `RELEASES.md`, `RESULTS.md`, `CLAIMS.md`, `DESIGN.md`: Release commit manifest, reconciled metrics, backed claims/known gaps, and architecture summary.
- Separate holdout checks repository outside builder reach, storing `suites/`, `gates/`, `invariants/`, and `mutations/`. Public grading copy: `https://github.com/YosephMelak/checks-repo`. Live sibling path: `../checks-repo/`.
- `workdir/` *(gitignored runtime directory)*: `front_door.db`, per-product git repos (`workdir/products/<product_id>`), app state SQLite DBs, and guardrail spend files.

## Registered Coding Harnesses and Models

- **Coding harnesses:** `verified-delivery-harness-loop`, `isolated-examiner`
- **Models:** Configured dynamically from `submit_order.model_gateway`, `SIMHOURS_MODEL_*`, or `HARNESS_REGISTERED_MODELS`.

## Attribution: Reused Code vs. Own Parts

- **Third-party open-source packages:** `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pyyaml`, `z3-solver`, `PyJWT`, `pytest`.
- **Own work:** All modules under `src/harness/` (configuration, guardrails, isolated Git identity, Front Door MCP server, World client, discovery/mold generator, stage loop & ledger, isolated holdout examiner & gate, deployment & blue-green traffic channel).
