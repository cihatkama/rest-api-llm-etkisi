"""Summarise one or more result files (JSONL) into Markdown tables.

    python -m bench.analyze results/anthropic-*.jsonl [--out results/summary.md]

Reports, per variant: success rate with Wilson 95% CI, mean tool calls,
failed-call rate, recovery rate, tokens; main effects and the interaction
contrast of the 2x2 design; success by task category; pass^k per variant.
If `statsmodels` is installed, a logistic regression
success ~ design * docs + C(task) is fitted as well.
"""
from __future__ import annotations

import argparse
import json
import math
import pathlib
from collections import defaultdict
from itertools import combinations


def wilson(k: int, n: int, z: float = 1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - m) / d, (c + m) / d)


def pass_hat_k(c: int, n: int, k: int) -> float:
    """Unbiased pass^k estimator (tau-bench): C(c,k)/C(n,k)."""
    return math.comb(c, k) / math.comb(n, k) if n >= k else float("nan")


def load(paths):
    rows = []
    for p in paths:
        with open(p, encoding="utf-8") as fh:
            rows += [json.loads(line) for line in fh if line.strip()]
    return rows


def summarise(rows) -> str:
    out = []
    errors = [r for r in rows if r["stop"] == "error"]
    rows = [r for r in rows if r["stop"] != "error"]  # API/harness errors are not model failures
    by_v = defaultdict(list)
    for r in rows:
        by_v[r["variant"]].append(r)
    models = sorted({f"{r['provider']}:{r.get('model') or '-'}:{r.get('effort') or '-'}" for r in rows})
    out.append(f"Episodes: {len(rows)} | Model(s): {', '.join(models)}\n")
    if errors:
        out.append(f"Excluded: {len(errors)} episodes that ended in an API or harness error.\n")
    out.append("| Variant | Design | Docs | n | Success % | 95% CI | Mean calls | Failed-call % | Recovery % "
               "| Mean in tok | Mean out tok |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|")
    rate = {}
    for v in ("GD", "GP", "BD", "BP"):
        rs = by_v.get(v)
        if not rs:
            continue
        n, k = len(rs), sum(r["success"] for r in rs)
        lo, hi = wilson(k, n)
        calls = sum(r["tool_calls"] for r in rs)
        failed = sum(r["failed_calls"] for r in rs)
        had_fail = [r for r in rs if r["failed_calls"] > 0]
        rec = sum(r["recovered"] for r in had_fail)
        rate[v] = k / n
        out.append(f"| {v} | {rs[0]['design']} | {rs[0]['docs']} | {n} | {100*k/n:.1f} | "
                   f"[{100*lo:.1f}, {100*hi:.1f}] | {calls/n:.2f} | {100*failed/max(calls,1):.1f} | "
                   f"{(100*rec/len(had_fail)) if had_fail else float('nan'):.1f} | "
                   f"{sum(r['input_tokens'] for r in rs)/n:.0f} | {sum(r['output_tokens'] for r in rs)/n:.0f} |")
    if all(v in rate for v in ("GD", "GP", "BD", "BP")):
        design_eff = (rate["GD"] + rate["GP"]) / 2 - (rate["BD"] + rate["BP"]) / 2
        docs_eff = (rate["GD"] + rate["BD"]) / 2 - (rate["GP"] + rate["BP"]) / 2
        inter = (rate["GD"] - rate["GP"]) - (rate["BD"] - rate["BP"])
        out.append("\n**2x2 effects (percentage points):**\n")
        out.append(f"- Main effect of design (D+ minus D-): {100*design_eff:+.1f}")
        out.append(f"- Main effect of documentation (Doc+ minus Doc-): {100*docs_eff:+.1f}")
        out.append(f"- Interaction (docs effect under D+ minus under D-): {100*inter:+.1f}")

    out.append("\n**Success % by task category:**\n")
    cats = sorted({r["category"] for r in rows})
    out.append("| Variant | " + " | ".join(cats) + " |")
    out.append("|---|" + "---|" * len(cats))
    for v in ("GD", "GP", "BD", "BP"):
        rs = by_v.get(v)
        if not rs:
            continue
        cells = []
        for c in cats:
            cr = [r for r in rs if r["category"] == c]
            cells.append(f"{100*sum(r['success'] for r in cr)/len(cr):.0f}" if cr else "-")
        out.append(f"| {v} | " + " | ".join(cells) + " |")

    reps = defaultdict(list)
    for r in rows:
        reps[(r["variant"], r["task"])].append(r["success"])
    max_n = max((len(x) for x in reps.values()), default=0)
    if max_n >= 2:
        out.append("\n**pass^k (mean over tasks):**\n")
        ks = [k for k in (1, 2, 3, 5, 8) if k <= max_n]
        out.append("| Variant | " + " | ".join(f"pass^{k}" for k in ks) + " |")
        out.append("|---|" + "---|" * len(ks))
        for v in ("GD", "GP", "BD", "BP"):
            cells = []
            for k in ks:
                vals = [pass_hat_k(sum(s), len(s), k) for (vv, _), s in reps.items() if vv == v and len(s) >= k]
                cells.append(f"{sum(vals)/len(vals):.2f}" if vals else "-")
            if any(c != "-" for c in cells):
                out.append(f"| {v} | " + " | ".join(cells) + " |")

    try:
        import pandas as pd
        import statsmodels.formula.api as smf

        df = pd.DataFrame(rows)
        df["design_good"] = (df["design"] == "good").astype(int)
        df["docs_rich"] = (df["docs"] == "rich").astype(int)
        df["success"] = df["success"].astype(int)
        if df["success"].nunique() == 2:
            fit = smf.logit("success ~ design_good * docs_rich + C(task)", data=df).fit(disp=False)
            out.append("\n**Logistic regression** `success ~ design_good * docs_rich + C(task)`:\n")
            out.append("```\n" + fit.summary2().tables[1].to_string() + "\n```")
    except Exception as exc:  # optional dependency or perfect separation
        out.append(f"\n_(logistic regression skipped: {type(exc).__name__})_")
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="+")
    p.add_argument("--out")
    a = p.parse_args(argv)
    text = summarise(load(a.files))
    print(text)
    if a.out:
        pathlib.Path(a.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
