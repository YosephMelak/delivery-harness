# Friday holdout evidence copied into the harness repository

Live checks were written to the sibling `checks-repo` so builders could not read them. Final 3 grading uses this harness repository, so the Friday submitted-run gate records are copied here.

| Record | Path |
| --- | --- |
| v1 gate | `gates/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v1.json` |
| v3 gate | `gates/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v3.json` |
| v1 mutations | `mutations/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v1.json` |
| v3 mutations | `mutations/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v3.json` |
| v1 invariants | `invariants/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v1.json` |
| v3 invariants | `invariants/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335_v3.json` |
| v1 suite | `suites/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335/v1/` |
| v3 suite | `suites/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335/v3/` |

v3 gate: 15 checks, rules R1–R8, Z3 passed, 3/5 mutants killed. Surviving mutants: `mut_off_by_one_threshold`, `mut_drop_idempotency_key`.

One check to walk: `chk_R8_missing_item_aoife_above` covers R8. It ran 3 times and passed 3/3. It would miss a `>=` threshold bug; that planted mutant survived.
