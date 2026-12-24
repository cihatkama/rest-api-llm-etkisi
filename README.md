# restapi-llm-bench

**Does RESTful API design matter to LLM agents, once documentation is held constant?**

`restapi-llm-bench` is a small, fully controlled benchmark for that question. One bookstore service
(books, customers, orders) is exposed through **four HTTP interfaces** that form a 2×2 factorial design:

| Variant | Design | Documentation | Example endpoint |
|---|---|---|---|
| **GD** | RESTful (D+) | rich (Doc+) | `PATCH /orders/{orderId}` + descriptions |
| **GP** | RESTful (D+) | none (Doc−) | `PATCH /orders/{orderId}` |
| **BD** | RPC-style, rule-violating (D−) | rich (Doc+) | `POST /api/updOrd` + descriptions |
| **BP** | RPC-style, rule-violating (D−) | none (Doc−) | `POST /api/updOrd` |

All four share the same in-memory domain and business rules, so only the interface differs. An LLM agent
receives one tool per OpenAPI operation and solves 13 tasks (lookups, writes, multi-step workflows,
error recovery, pagination). Success is checked **deterministically from the final database state**
(and, for read tasks, the final answer), not by an LLM judge.

The design rules that are applied/violated (resource URIs, HTTP method semantics, status codes,
RFC 9457 problem details, naming and units, typed constraints, hypermedia/pagination) are listed in
[docs/DESIGN_RULES.md](docs/DESIGN_RULES.md).

## Results (24 December 2026)

Two commercial models, 13 tasks × 4 variants × 5 repetitions = 260 episodes per model. Successful episodes out of 65:

| Model | GD | GP | BD | BP |
|---|---|---|---|---|
| Gemini 3.8 Flash (`gemini-3.8-flash`) | 65 | 65 | 65 | **58** (89.2%) |
| Claude Haiku 5.5 (`claude-haiku-5-5`) | 65 | 65 | 65 | **30** (46.2%) |

* Success dropped only when rule-violating design was combined with missing documentation (BP). On this task set,
  rich documentation fully closed the gap, and RESTful design needed no documentation.
* In BP, Gemini probed by trial and error (6.97 tool calls per episode against 2.11 in GP) and in one episode
  created an unrequested test customer and three orders. Claude mostly stopped early and asked for information.
* **The evidence on success is limited.** With 13 tasks, the GP − BP difference is +53.8 points for Claude
  (exact p = 0.008, 0.19 after Holm correction) and +10.8 points for Gemini (p = 0.50). The increase in Gemini's
  tool calls and tokens stays significant after correction (p = 0.023).
* The text checks accepted 11 hedged BP answers. A stricter count gives 57/65 (Gemini) and 20/65 (Claude), see
  [manual-review.md](results/manual-review.md).
* Three variants are at the ceiling, no open-weight model was run, and Claude was chosen after the Gemini results
  were known.

| File in `results/` | Content |
|---|---|
| `<model>-main.jsonl` | the 260 episodes reported above, with full call logs |
| `<model>-main-summary.md`, `<model>-main-robust.md` | tables from `bench.analyze` and `bench.robust` |
| `<model>-pilot.jsonl` | 52-episode pilot, not part of the reported results |
| `gemini-3.8-flash-pilot-rescored.jsonl`, `-pilot-summary.md` | the same pilot after a fix to the T02 check, which had rejected correct answers |
| `manual-review.md` | answers that the automatic checks score too generously |
| `oracle-sample.jsonl`, `oracle-sample-summary.md` | validity control with reference solutions |

The logistic regression in the summaries does not give usable estimates (perfect separation: three variants have
100% success). Use the task-level exact tests in the `-robust.md` files.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pytest -q                                              # 31 tests, no network needed

# 1) Validity control: replay reference solutions. Must be 100% in every variant.
python -m bench.run --provider oracle

# 2) Claude  (credentials: `ant auth login`, or set ANTHROPIC_API_KEY or BENCH_ANTHROPIC_API_KEY)
python -m bench.run --provider anthropic --model claude-opus-5-5 --effort medium --reps 5

# 3) Any OpenAI-compatible endpoint, e.g. an open-weight model in Ollama
python -m bench.run --provider openai --model qwen3:14b --base-url http://localhost:11434/v1 --reps 5

#    or Gemini (set GEMINI_API_KEY; the free tier allowed only 20 requests per day on 2026-12-24)
python -m bench.run --provider openai --model gemini-3.8-flash --temperature 1.0 --reasoning-effort medium \
    --base-url https://generativelanguage.googleapis.com/v1beta/openai/ --reps 5 --workers 8 --out results/gemini.jsonl
#    stopped by a quota or an outage? repeat the same command with --resume

# 4) Analyse one result file: descriptive tables, then task-level exact tests with Holm correction
python -m bench.analyze results/claude-haiku-5-5-main.jsonl --out results/summary.md
python -m bench.robust results/claude-haiku-5-5-main.jsonl --out results/robust.md
```

The published runs used these settings (seed 42, at most 15 steps; `anthropic` 2.25.0, `openai` 3.76.1):

```bash
python -m bench.run --provider openai --model gemini-3.8-flash --temperature 1.0 --reasoning-effort medium \
    --base-url https://generativelanguage.googleapis.com/v1beta/openai/ --reps 5 --workers 16 --out results/gemini.jsonl
python -m bench.run --provider anthropic --model claude-haiku-5-5 --effort medium --reps 5 --workers 16 --out results/haiku.jsonl
```

Explore the APIs yourself (Swagger UI at `/docs`):

```bash
docker compose up --build        # GD :8001  GP :8002  BD :8003  BP :8004
# or: BENCH_VARIANT=BD uvicorn bench.app:create_app_from_env --factory --port 8003
```

## What gets measured

Each episode is one JSON line in `results/*.jsonl` with: variant, task, repetition, `success`,
`stop` (end / max_steps / refusal / max_tokens / error), model turns, tool calls, **failed calls**
(no request made, HTTP ≥ 400, or HTTP 200 with a non-zero error envelope in D−), **recovered**
(succeeded despite ≥ 1 failed call), input/output tokens, duration, final answer and the full call log.

## Methodological notes

* **Randomised order.** Episodes run in a seeded random order to avoid drift and ordering effects.
* **Repetitions.** Current Claude models do not accept a temperature setting, so use `--reps ≥ 5` and
  report confidence intervals and pass^k (τ-bench) rather than single runs.
* **No silent model switching.** Server-side refusal fallbacks are deliberately not enabled in the
  Claude back-end, because they would replace the model under test. Refusals are recorded as their own
  outcome.
* **API errors are not model failures.** Rate limits and outages are retried; if they persist the run stops and
  can be resumed. Episodes with `stop=error` are left out of every success rate.
* **Fair documentation.** In BD the docs explain every implicit convention (prices in cents, status
  codes, `"bookId:qty"` order lines, error codes), so the bad design is informationally complete.
* **Record everything.** Keep the model id, `effort`, package versions and the date with every result
  file; models change quickly.

## Project layout

```
bench/
  domain.py            shared store and business rules
  apis/good.py         D+ interface (RESTful)
  apis/bad.py          D- interface (RPC-style, rule violations)
  docs.py              Doc+ / Doc- applied to the OpenAPI document
  app.py               variant factory (GD, GP, BD, BP)
  tools.py             OpenAPI -> tool schemas, HTTP executor, failure detection
  tasks.py             13 tasks, state-based checks, oracle solutions
  providers/           anthropic (Anthropic SDK), openai-compat, oracle
  run.py               experiment runner (CLI)
  analyze.py           Markdown summary and statistics
  robust.py            task-level exact tests (use when success is near 100%)
.github/workflows/     GitHub Actions: tests and oracle control
tests/                 API, docs/tools and runner tests (no network)
docs/DESIGN_RULES.md   rule-by-rule mapping between D+ and D-
results/               published results; new .jsonl output is git-ignored
```

## Extending

* **Add a rule ablation:** copy `apis/good.py`, violate one rule, register a new variant in `app.py`.
* **Add tasks:** append a `Task` with a state-based `check` and an oracle solution for each design in
  `tasks.py`; the oracle test guarantees solvability.
* **Add a back-end:** implement `Provider.run()` (see `providers/base.py`).

## Citation

If you use this benchmark, please cite the accompanying paper (to be added) and the prior work it builds
on, in particular Bogner et al., *Empirical Software Engineering* 28:132 (2023) on RESTful design rules
and human understandability.

## License

MIT, see [LICENSE](LICENSE).
