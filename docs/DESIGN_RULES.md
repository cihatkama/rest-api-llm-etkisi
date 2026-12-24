# Design rules manipulated in the experiment

Each rule is applied in the D+ design (`bench/apis/good.py`) and violated in the D− design
(`bench/apis/bad.py`). Business logic is shared (`bench/domain.py`), so the two designs differ only in
their interface. Rule sources: Fielding [A1], Massé [A2], RFC 9110 [A3], RFC 9457 [A4], and the rule
catalogue used by Kotstein & Bogner [A10] and Bogner et al. [A11].

| # | Rule (D+) | Violation (D−) | Agent step most affected | Example task(s) |
|---|---|---|---|---|
| R1 | Plural nouns for resources, no verbs in URIs, hierarchy for relations (`/customers/{id}/orders`) | Verbs and mixed casing (`/api/getBookList`, `/api/cust_lookup`, `/api/OrderInfo`) | Tool selection, planning | T05–T07 |
| R2 | HTTP methods by RFC 9110 semantics (GET safe, POST create, PATCH update) | POST for everything, incl. reads | Tool selection, side-effect safety | all |
| R3 | Meaningful status codes (201 + Location, 404, 409, 422) | Always `200 OK` | Interpreting results | T09, T12 |
| R4 | RFC 9457 `application/problem+json` with actionable `detail` and extension members (`available`, `allowed`, `errors`) | Envelope `{"c": 2, "res": null}`, no message | Error recovery | T09, T12 |
| R5 | Consistent camelCase, self-explanatory names, natural units (`price` in EUR, `status` as words) | Cryptic and inconsistent names (`bid`, `em`, `nm`, `q1`, `BkId`, `ttl`), price in cents, status as magic numbers | Parameter filling, answer correctness | T01, T08, T13 |
| R6 | Typed bodies with constraints (enums, minimums, list of objects for order lines) | Loose types (`bk: "1:2,4:1"` string, `st: int`) | Parameter filling | T05, T06, T10 |
| R7 | Hypermedia links (`_links`, allowed next actions) and cursor pagination with `next` link and `totalCount` | No links; page number + `more` flag only | Planning, completeness | T02, T11 |

## Documentation factor

`bench/docs.py` adds (Doc+) or removes (Doc−) all natural-language text in the OpenAPI document.
For D−, Doc+ also explains every implicit convention (cents, status codes, line encoding, envelope
codes). Consequently **every task is solvable from the documentation in BD**, and the oracle check
(`python -m bench.run --provider oracle`) verifies that every task is solvable in all four variants.

## What is held constant

Same domain data and business rules; same task prompts; same tool-conversion code (one tool per
operation, tool name = `method_path`); same system prompt; same step limit; same model settings.
