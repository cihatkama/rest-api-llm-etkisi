"""Run the 2x2 experiment: variants x tasks x repetitions.

Examples
--------
  # validity control (no model, no key): must print 100% for every variant
  python -m bench.run --provider oracle

  # Claude (credentials: `ant auth login` or ANTHROPIC_API_KEY)
  python -m bench.run --provider anthropic --model claude-opus-5-5 --effort medium --reps 5

  # open-weight model via Ollama
  python -m bench.run --provider openai --model qwen3:14b --base-url http://localhost:11434/v1 --reps 5
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import json
import pathlib
import random
import time

from fastapi.testclient import TestClient

from .app import VARIANTS, create_app
from .providers.base import ApiUnavailable, EpisodeResult
from .tasks import TASKS, TASKS_BY_ID
from .tools import Executor, is_failed_call, openapi_to_tools


def make_provider(args, task, design):
    if args.provider == "oracle":
        from .providers.oracle import OracleProvider
        return OracleProvider(task, design)
    if args.provider == "anthropic":
        from .providers.anthropic_provider import AnthropicProvider
        return AnthropicProvider(model=args.model or "claude-opus-5-5", effort=args.effort)
    if args.provider == "openai":
        from .providers.openai_compat import OpenAICompatProvider
        if not args.model:
            raise SystemExit("--model is required for --provider openai")
        return OpenAICompatProvider(model=args.model, base_url=args.base_url, temperature=args.temperature,
                                    reasoning_effort=args.reasoning_effort)
    raise SystemExit(f"unknown provider {args.provider}")


def run_episode(args, variant: str, task, rep: int) -> dict:
    app = create_app(variant)
    client = TestClient(app)
    tools = openapi_to_tools(app.openapi())
    executor = Executor(client, tools)

    def execute(name, tool_args):
        rec = executor(name, tool_args)
        return executor.render(rec), bool(rec.error)

    before = app.store.snapshot()
    provider = make_provider(args, task, app.design)
    t0 = time.perf_counter()
    try:
        result = provider.run(task.prompt, tools, execute, max_steps=args.max_steps)
        err = result.error
    except ApiUnavailable:  # not an outcome of the model: let main() stop, so --resume can redo the episode
        raise
    except Exception as exc:  # record provider/API errors instead of crashing the whole run
        result, err = EpisodeResult(stop="error"), f"{type(exc).__name__}: {exc}"
    duration = time.perf_counter() - t0
    success = result.stop == "end" and task.check(before, app.store, result.final_answer or "")
    failed = [is_failed_call(r) for r in executor.log]
    return {
        "timestamp": dt.datetime.now(dt.timezone.utc).isoformat(),
        "provider": args.provider, "model": args.model, "served_model": result.served_model,
        "effort": args.effort if args.provider == "anthropic" else args.reasoning_effort,
        "temperature": args.temperature if args.provider == "openai" else None,
        "variant": variant, "design": app.design, "docs": app.docs,
        "task": task.id, "category": task.category, "rep": rep,
        "success": bool(success), "stop": result.stop, "error": err,
        "model_turns": result.steps, "tool_calls": len(executor.log),
        "failed_calls": sum(failed), "recovered": bool(success and any(failed)),
        "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
        "cached_tokens": result.cached_tokens, "api_retries": result.api_retries,
        "api_wait_s": round(result.api_wait_s, 3),
        "duration_s": round(duration, 3), "final_answer": result.final_answer,
        "calls": [{"tool": r.tool, "args": r.args, "status": r.status, "failed": f}
                  for r, f in zip(executor.log, failed)],
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--provider", choices=["oracle", "anthropic", "openai"], default="oracle")
    p.add_argument("--model")
    p.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh", "max"])
    p.add_argument("--base-url")
    p.add_argument("--temperature", type=float, default=0.0)
    p.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                   help="for --provider openai; omitted = the model's default")
    p.add_argument("--variants", default=",".join(VARIANTS))
    p.add_argument("--tasks", default=",".join(TASKS_BY_ID))
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--max-steps", type=int, default=15)
    p.add_argument("--seed", type=int, default=42, help="seed for the randomized run order")
    p.add_argument("--workers", type=int, default=1, help="episodes run in parallel")
    p.add_argument("--out", default=None)
    p.add_argument("--resume", action="store_true",
                   help="continue --out: skip recorded episodes, redo those with stop=error")
    args = p.parse_args(argv)

    variants = [v.strip() for v in args.variants.split(",")]
    tasks = [TASKS_BY_ID[t.strip()] for t in args.tasks.split(",")]
    plan = [(v, t, r) for v in variants for t in tasks for r in range(args.reps)]
    random.Random(args.seed).shuffle(plan)  # randomize order to avoid drift/ordering effects

    out = pathlib.Path(args.out or f"results/{args.provider}-{dt.datetime.now():%Y%m%d-%H%M%S}.jsonl")
    out.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    if out.exists():
        if not args.resume:
            raise SystemExit(f"{out} already exists; use --resume or another --out")
        rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines() if x.strip()]
        if any((x["provider"], x["model"]) != (args.provider, args.model) for x in rows):
            raise SystemExit(f"{out} holds results of another provider or model")
        rows = [x for x in rows if x["stop"] != "error"]
        done = {(x["variant"], x["task"], x["rep"]) for x in rows}
        plan = [(v, t, r) for v, t, r in plan if (v, t.id, r) not in done]
        print(f"Resuming: {len(rows)} episodes kept, {len(plan)} to run")

    unavailable = None
    with out.open("w", encoding="utf-8") as fh:
        for x in rows:
            fh.write(json.dumps(x, ensure_ascii=False) + "\n")
        fh.flush()
        with cf.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(run_episode, args, v, t, r): (v, t, r) for v, t, r in plan}
            for i, fut in enumerate(cf.as_completed(futures), 1):
                v, t, r = futures[fut]
                try:
                    row = fut.result()
                except cf.CancelledError:
                    continue
                except ApiUnavailable as exc:
                    if unavailable is None:
                        unavailable = exc
                        for f in futures:
                            f.cancel()
                    continue
                rows.append(row)
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                fh.flush()
                print(f"[{i}/{len(plan)}] {v} {t.id} rep{r}: {'OK ' if row['success'] else 'FAIL'} "
                      f"calls={row['tool_calls']} failed={row['failed_calls']} stop={row['stop']}", flush=True)
    print("\nSuccess rate by variant:")
    for v in variants:
        rs = [x for x in rows if x["variant"] == v and x["stop"] != "error"]
        ok, n = sum(x["success"] for x in rs), len(rs)
        print(f"  {v}: {ok}/{n} = {100 * ok / max(n, 1):.1f}%")
    errors = sum(x["stop"] == "error" for x in rows)
    if errors:
        print(f"  ({errors} episodes ended in an API/harness error and are not counted)")
    if unavailable:
        raise SystemExit(f"\nSTOPPED, API unavailable: {unavailable}\nContinue later with --resume --out {out}")
    print(f"\nResults written to {out}\nAnalyse with: python -m bench.analyze {out}")


if __name__ == "__main__":
    main()
