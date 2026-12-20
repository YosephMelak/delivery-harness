# Traceability: issue to ledger to RELEASES.md

JSONL ledger files are in `ledger/`. This page quotes the Friday submitted-run rows so a reviewer can follow one shipped commit without opening every log line.

Product: `larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335`  
Run: `01a28f38-0c68-768d-bd0d-07a0f3282335`  
Ledger: `ledger/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335.jsonl`

## v1 release

Issue `#2`, order `larkspur-order-1`. Issue `#1` built an earlier v1 cycle that never reached `evaluate`.

| Stage | Outcome | Issue | Commit | Harness | Model | Tokens | Cost |
| --- | --- | --- | --- | --- | --- | ---: | ---: |
| analyse | passed | `#2` | `0389d7ddf1c1c51f64eebfc884715409fec60245` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 12654 | 0.012466 |
| plan | passed | `#2` | `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 4027 | 0.002339 |
| implement | passed | `#2` | `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 0 | 0.0 |
| evaluate | passed | `#2` | `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4` | `isolated-examiner` | `google/gemini-3.5-flash-lite` | 3282 | 0.005833 |

`RELEASES.md` records v1 at `3fb85a72e8e5d806cff5a49994e7132dcd6ac2e4` for this run.

## v3 release

Issue `#4`, order `larkspur-change-1`. v2 issue `#3` failed at `implement`, so v1 stayed live.

| Stage | Outcome | Issue | Commit | Harness | Model | Tokens | Cost |
| --- | --- | --- | --- | --- | --- | ---: | ---: |
| analyse | passed | `#4` | `1ad8b4bb1ce94a6b8fcc81da07cfdde2803b7562` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 7406 | 0.009559 |
| plan | passed | `#4` | `1b076a2ad608c2ece7ee55a1df5b692d49969578` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 3992 | 0.00221 |
| implement | passed | `#4` | `8e5cc4f4b5aecaa81346f46f2fd38dd12f56a30b` | `verified-delivery-harness-loop` | `google/gemini-3.5-flash-lite` | 0 | 0.0 |
| evaluate | passed | `#4` | `8e5cc4f4b5aecaa81346f46f2fd38dd12f56a30b` | `isolated-examiner` | `google/gemini-3.5-flash-lite` | 3519 | 0.006259 |

`RELEASES.md` records v3 at `8e5cc4f4b5aecaa81346f46f2fd38dd12f56a30b` for this run.

Zero-token implement rows are last-chance policy writes that passed smoke without an LLM generate call. Their recorded cost is correctly `0.0`.
