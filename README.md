# Verified Delivery Harness (TRP2 Week 2)

A Factory contract v1 delivery harness that turns a client's request into a discovered mold, verified application, and live-served deployment with blue-green change-overs.

## How to Start

1. Copy `.env.example` to `.env` and fill in `SIMHOURS_REGISTRATION_SECRET` (plus optional model/GitHub bot credentials). Never commit `.env` or personal credentials.
2. Install dependencies (`python -m pip install -e ".[dev]"`).
3. Start the Front Door server (implemented in Phase 2):
   - Local: `python -m harness.front_door` (or `uvicorn harness.front_door.app:app --host 0.0.0.0 --port ${PORT:-8080}`) behind an HTTPS endpoint (e.g. `ngrok`) or outbound relay (`SIMHOURS_RELAY_KEY`).
   - Sandbox (Final 2): Build `docker build --platform linux/amd64 -t verified-delivery-harness:latest .`; entrypoint runs `python -m harness.front_door` on `$PORT` with `SIMHOURS_*` environment variables.

## Registered Coding Harnesses and Models

- **Coding harnesses:** `verified-delivery-harness-loop`, `isolated-examiner`
- **Models:** Configured dynamically from `submit_order.model_gateway`, `SIMHOURS_MODEL_*`, or `HARNESS_REGISTERED_MODELS`.

## Attribution: Reused Code vs. Own Parts

- **Third-party open-source packages:** `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pyyaml`, `z3-solver`, `PyJWT`, `pytest`.
- **Own work:** All modules under `src/harness/` (configuration, guardrails, isolated Git identity, Front Door MCP server, World client, discovery/mold generator, stage loop & ledger, isolated holdout examiner & gate, deployment & blue-green traffic channel).
