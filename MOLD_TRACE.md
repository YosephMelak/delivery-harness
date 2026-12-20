# Mold rule trace

This file traces one Friday rule from the client question to the logged answer and the mold decision. It also records what `mold.py` now checks.

## Example: R1 Missing Item Remedy

Submitted Friday run: `01a28f38-0c68-768d-bd0d-07a0f3282335`

1. Question, asked of Aoife:

   `conversations/01a28f38-0c68-768d-bd0d-07a0f3282335_larkspur-order-1.jsonl`  
   `question_index: 1`  
   `persona_id: aoife`  
   Question: "When an item is missing versus spoiled, is the remedy a card refund or store credit, and is a photo required?"

2. Logged answer:

   "Missing items are refunded to the card at the meal's price. Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money."

3. Mold decision:

   v1 mold, stored at `molds/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335/versions/v1/MOLD.yaml`:

   - `id: R1`
   - `action: Refund the meal's price to the card`
   - `source_citation: conversation:q1 (aoife)`
   - `is_default: false`
   - `decision_reason: Aoife confirmed missing items are refunded to the card at the meal's price.`

   The same R1 citation is kept on the v3 harness mold at `molds/larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335/MOLD.yaml`.

## How defaults are marked

A value that nobody supplied is stored with `is_default: true` and `source_citation: default`. A client answer is stored with `is_default: false`.

Friday v1 marked the fail-closed approval default:

- `source_citation: default`
- `is_default: true`

Friday v3 has no `is_default: true` entries. That gap is disclosed in `CLAIMS.md`.

## What mold.py checks

`validate_mold` requires every rule and decision to have a non-empty `source_citation` and `decision_reason`. A citation that starts with `default` must have `is_default: true`, and `is_default: true` must cite a default source.

`validate_mold_against_conversation` then checks each `conversation:qN (persona)` citation against the logged turns:

- question `N` must exist
- the logged `persona_id` must match the cited persona
- the logged answer must be non-empty

Those checks confirm that the cited turn exists. They do not prove that the answer text supports the rule wording.

## Citation gap on the stored Friday v3 mold

v3 R6 cites `conversation:q4 (tomas)`. In the order conversation, question 4 was answered by Róisín, and Tomás's office-approval answer is question 8. The v1 mold cited `conversation:q8 (tomas)` for that rule. The stored v3 file was left unchanged so the submitted evidence stays intact. New molds are rejected if the cited question or persona does not match the conversation log.
