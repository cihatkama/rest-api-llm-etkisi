Episodes: 52 | Model(s): oracle:-:-

| Variant | Design | Docs | n | Success % | 95% CI | Mean calls | Failed-call % | Recovery % | Mean in tok | Mean out tok |
|---|---|---|---|---|---|---|---|---|---|---|
| GD | good | rich | 13 | 100.0 | [77.2, 100.0] | 2.00 | 7.7 | 100.0 | 0 | 0 |
| GP | good | poor | 13 | 100.0 | [77.2, 100.0] | 2.00 | 7.7 | 100.0 | 0 | 0 |
| BD | bad | rich | 13 | 100.0 | [77.2, 100.0] | 2.15 | 7.1 | 100.0 | 0 | 0 |
| BP | bad | poor | 13 | 100.0 | [77.2, 100.0] | 2.15 | 7.1 | 100.0 | 0 | 0 |

**2x2 effects (percentage points):**

- Main effect of design (D+ minus D-): +0.0
- Main effect of documentation (Doc+ minus Doc-): +0.0
- Interaction (docs effect under D+ minus under D-): +0.0

**Success % by task category:**

| Variant | lookup | multi-step | pagination | recovery | write |
|---|---|---|---|---|---|
| GD | 100 | 100 | 100 | 100 | 100 |
| GP | 100 | 100 | 100 | 100 | 100 |
| BD | 100 | 100 | 100 | 100 | 100 |
| BP | 100 | 100 | 100 | 100 | 100 |

_(logistic regression skipped: ModuleNotFoundError)_