# Verified Delivery Harness

A Factory contract v1 delivery harness. It takes a client request, discovers the rules with the client's people, writes a versioned mold, builds and checks the application, and serves live traffic. A later change order is built beside the running version and switched in only after the new version passes its gate.

This repository is the public grading copy:

- Harness: [https://github.com/YosephMelak/delivery-harness](https://github.com/YosephMelak/delivery-harness)
- Holdout checks: [https://github.com/YosephMelak/checks-repo](https://github.com/YosephMelak/checks-repo)

Holdout checks live in the sibling repository so building stages cannot read them. Product molds used for grading are copied into this repository under `molds/`.

## Requirements

- Python 3.12 or later
- Git
- Docker, if you are building the sandbox image

## Start the harness

1. Copy the example environment file and fill in local values. Keep secrets out of git.

   ```bash
   cp .env.example .env
   ```

   Set `SIMHOURS_SIGNING_SECRET` (or `SIMHOURS_REGISTRATION_SECRET`) for HTTPS mode. Relay mode uses `SIMHOURS_RELAY_KEY` instead. Model and GitHub App credentials are optional locally and required when the harness must call a live gateway or push product repositories.

2. Install the package.

   ```bash
   python -m pip install -e ".[dev]"
   ```

3. Start the Front Door.

   ```bash
   python -m harness.front_door
   ```

   The server binds `HOST` and `PORT` from the environment (defaults `0.0.0.0:8080`). For a Sim Hours HTTPS endpoint, place the process behind a public `https` URL and set `HARNESS_PUBLIC_BASE_URL`. For outbound relay mode, set `SIMHOURS_RELAY_URL` and `SIMHOURS_RELAY_KEY`.

4. Run the test suite.

   ```bash
   python -m pytest
   ```

### Sandbox image

```bash
docker build --platform linux/amd64 -t verified-delivery-harness:latest .
```

The image entrypoint runs `python -m harness.front_door` on `$PORT`. Sandbox runs should receive `SIMHOURS_*` variables, including the model gateway URLs, API key, budget, git remote, and workdir.

## What the harness does

| Stage | Role |
| --- | --- |
| Front Door | Serves Factory contract v1 MCP tools: `describe`, `submit_order`, `order_status`, and `deliver`. Incoming Sim Hours requests are checked with a bearer secret and an HMAC-SHA256 signature. |
| Discovery | Asks the client's people, within the contract limits, and writes every question and answer to `conversations/`. |
| Mold | Turns those answers into `MOLD.yaml` and `MOLD.md`. The mold is the source for later code generation. |
| Build loop | Runs `analyse`, `plan`, `implement`, and `evaluate`, and records each stage in `ledger/`. |
| Holdout gate | An isolated examiner writes checks from the mold, then the gate requires rule coverage, repeated money-moving checks, Z3 invariants, and a mutation record before release. |
| Deploy | Starts the passing version, health-checks it, and routes `deliver` traffic to the live slot. Duplicate `request_id` values return the stored result. |
| Change-over | Keeps the current version serving while a new version is built. Traffic switches only after the new version passes the gate and reports healthy. |

Architecture detail is in [DESIGN.md](DESIGN.md). Claims, backing files, and known gaps are in [CLAIMS.md](CLAIMS.md).

## Repository layout

| Path | Contents |
| --- | --- |
| `src/harness/front_door/` | MCP server, request authentication, SQLite order and delivery store, outbound relay worker |
| `src/harness/world_client/` | World MCP client with `ask_person` limits and conversation logging |
| `src/harness/discovery/` | Discovery waves and the mold schema |
| `src/harness/orchestrator/` | Stage pipeline, policy generator, router, and order runner |
| `src/harness/examiner/` | Holdout examiner, release gate, Z3 checks, and mutation tester |
| `src/harness/deployer/` | Blue-green deployer and traffic switch |
| `src/harness/telemetry/` | Stage ledger and delivery watcher |
| `tests/` | Unit and integration tests |
| `ledger/` | One stage log per product, plus delivery watch events |
| `conversations/` | Discovery transcripts that produced each mold |
| `deliveries/` | Live delivery records for submitted Sim Hours runs |
| `molds/` | Copies of product molds held in this harness repository |
| `evidence/checks/` | Friday gate, mutation, invariant, and suite records copied into this repository |
| `RELEASES.md` | Released versions, commits, times, and Sim Hours runs |
| `RESULTS.md` | Reconciled cost, time, and delivery figures |
| `CLAIMS.md` | Claims, known gaps, and a client trust note |
| `DESIGN.md` | Front door, discovery, routing, checks, deployment, and change-over |
| `MOLD_TRACE.md` | One Friday rule traced from question to logged answer to mold decision |
| `TRACEABILITY.md` | Friday issue, ledger, and `RELEASES.md` rows for the shipped commits |
| `RUNBOOK.md` | How to read handled, rejected, and deferred deliveries |
| `../checks-repo/` | Live holdout suites, gates, invariants, and mutation results |

`workdir/` is a gitignored runtime directory. It holds the Front Door database, product working copies, application state, and spend files. Do not commit `.env`, private keys, or `workdir/`.

## Registered coding harnesses and models

`describe` reports the harnesses and models from configuration.

- Coding harnesses: `verified-delivery-harness-loop` by default. Override with `HARNESS_REGISTERED_HARNESSES`. The stage router also sends `evaluate` to `isolated-examiner`.
- Models: `default-reasoning` and `default-fast` by default. Override with `HARNESS_REGISTERED_MODELS`. Live model names come from `submit_order.model_gateway`, `SIMHOURS_MODEL_*`, or `HARNESS_DEFAULT_MODEL`.
- Routing policies in `src/harness/orchestrator/router.py`: `tpm-split`, `balanced`, `all-strong`, and `copperline-pi`. Logged stages in this repository used `tpm-split`.

## Recorded evidence

Submitted Sim Hours runs recorded in this repository:

- Halden Trail Interim run `01a28046-b404-7202-a808-71e29012c674`, score `55`
- Larkspur Pantry Friday run `01a28f38-0c68-768d-bd0d-07a0f3282335`, score `79`

Release commits are listed in [RELEASES.md](RELEASES.md). Totals are reconciled in [RESULTS.md](RESULTS.md). Weaknesses found in the logs and debriefs are listed in [CLAIMS.md](CLAIMS.md).

## Attribution

Third-party packages used by this harness: `fastapi`, `uvicorn`, `httpx`, `pydantic`, `pyyaml`, `z3-solver`, `PyJWT`, and `pytest`.

Original work in this repository is the code under `src/harness/` and `tests/`: configuration, guardrails, Git identity, the Front Door MCP server, the World client, discovery and mold generation, the stage loop and ledger, the isolated examiner and gate, deployment, and the blue-green traffic channel.

The holdout checks, gate records, invariants, and mutation results produced by this harness are published at [https://github.com/YosephMelak/checks-repo](https://github.com/YosephMelak/checks-repo).
