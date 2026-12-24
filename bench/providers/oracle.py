"""Oracle 'provider': replays the hand-written reference solution of each task.

It is a validity control, not a model: running the whole matrix with the oracle
must yield 100% success, which proves every task is solvable in every variant
and that the checks accept a correct solution.
"""
from __future__ import annotations

import json

from .base import EpisodeResult, Provider


class OracleProvider(Provider):
    name = "oracle"

    def __init__(self, task, design: str):
        self.task, self.design = task, design

    def run(self, prompt, tools, execute, max_steps=15) -> EpisodeResult:
        res = EpisodeResult()

        def call(name, args):
            text, _ = execute(name, args)
            res.steps += 1
            body = text.split("\n", 1)[1] if text.startswith("HTTP ") else "{}"
            return json.loads(body)

        res.final_answer = self.task.oracle[self.design](call)
        return res
