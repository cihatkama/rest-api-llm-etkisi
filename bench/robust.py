"""Task-level inference for the 2x2 design; also valid when success is at ceiling.

    python -m bench.robust results/gemini.jsonl [--out results/robust.md]

Logistic regression breaks down when whole cells succeed (perfect separation), and
repetitions of one task are not independent. So each task contributes one mean per
variant, and the 13 task-level contrasts are tested with an exact two-sided sign-flip
permutation test; 95% CIs are percentile bootstraps over tasks. P-values are also
given Holm-adjusted over all contrasts and outcomes in the table.
"""
from __future__ import annotations

import argparse
import pathlib
import random
from collections import defaultdict
from itertools import product

from .analyze import load

OUTCOMES = {
    "success (pp)": lambda r: 100 * r["success"],
    "tool calls": lambda r: r["tool_calls"],
    "failed calls": lambda r: r["failed_calls"],
    "model turns": lambda r: r["model_turns"],
    "total tokens": lambda r: r["input_tokens"] + r["output_tokens"],
}
CONTRASTS = {
    "design (D+ - D-)": dict(GD=.5, GP=.5, BD=-.5, BP=-.5),
    "docs (Doc+ - Doc-)": dict(GD=.5, GP=-.5, BD=.5, BP=-.5),
    "interaction": dict(GD=1, GP=-1, BD=-1, BP=1),
    "design without docs (GP - BP)": dict(GP=1, BP=-1),
    "design with docs (GD - BD)": dict(GD=1, BD=-1),
}


def sign_flip_p(d: list) -> float:
    obs = abs(sum(d)) - 1e-9
    hits = sum(abs(sum(s * x for s, x in zip(signs, d))) >= obs for signs in product((1, -1), repeat=len(d)))
    return hits / 2 ** len(d)


def bootstrap_ci(d: list, n: int = 10000, seed: int = 42):
    rng = random.Random(seed)
    means = sorted(sum(rng.choices(d, k=len(d))) / len(d) for _ in range(n))
    return means[int(.025 * n)], means[int(.975 * n) - 1]


def holm(ps: list) -> list:
    out, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(sorted(range(len(ps)), key=ps.__getitem__)):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = running
    return out


def summarise(rows) -> str:
    rows = [r for r in rows if r["stop"] != "error"]
    tasks = sorted({r["task"] for r in rows})
    table = []
    for outcome, f in OUTCOMES.items():
        cell = defaultdict(list)
        for r in rows:
            cell[r["variant"], r["task"]].append(f(r))
        mean = {k: sum(v) / len(v) for k, v in cell.items()}
        for name, w in CONTRASTS.items():
            d = [sum(c * mean[v, t] for v, c in w.items()) for t in tasks]
            table.append((outcome, name, sum(d) / len(d), *bootstrap_ci(d), sign_flip_p(d)))
    adjusted = holm([t[-1] for t in table])
    out = [f"Episodes: {len(rows)}, tasks: {len(tasks)}\n",
           "| Outcome | Contrast | Estimate | 95% CI | p (exact) | p (Holm) |", "|---|---|---|---|---|---|"]
    out += [f"| {o} | {c} | {e:+.2f} | [{lo:+.2f}, {hi:+.2f}] | {p:.4f} | {a:.4f} |"
            for (o, c, e, lo, hi, p), a in zip(table, adjusted)]
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser()
    p.add_argument("files", nargs="+")
    p.add_argument("--out")
    a = p.parse_args(argv)
    text = summarise(load(a.files))
    print(text)
    if a.out:
        pathlib.Path(a.out).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
