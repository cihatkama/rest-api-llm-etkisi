"""Claude back-end using the official Anthropic Python SDK (manual agentic loop).

A manual loop (instead of the SDK tool runner) is used on purpose: the
experiment must log every tool call and cap the number of steps.

Notes for experimental validity:
  * Server-side refusal fallbacks are intentionally NOT enabled: a silent switch
    to another model would change the model under test. Refusals are recorded
    as their own outcome (stop="refusal").
  * Current Claude models do not accept sampling parameters (temperature), so
    run several repetitions per cell and report pass^k / confidence intervals.
  * `effort` is an experimental parameter; record it with the results.
  * Rate limits and outages are retried by the SDK; if they persist, or the
    account has no credit or access, ApiUnavailable is raised (see base.py).
Credentials: `ant auth login` (or set ANTHROPIC_API_KEY). BENCH_ANTHROPIC_API_KEY,
if set, takes precedence and is sent only to api.anthropic.com, so the benchmark
can use its own key without changing the credentials of other programs.
"""
from __future__ import annotations

import os

from .base import SYSTEM_PROMPT, ApiUnavailable, EpisodeResult, Provider


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "medium", max_tokens: int = 16000):
        import anthropic  # imported lazily so the package works without the SDK installed

        key = os.environ.get("BENCH_ANTHROPIC_API_KEY")
        own = {"api_key": key, "base_url": "https://api.anthropic.com"} if key else {}
        self.client = anthropic.Anthropic(max_retries=6, **own)
        self.model, self.effort, self.max_tokens = model, effort, max_tokens

    def _create(self, **kw):
        import anthropic

        try:
            return self.client.messages.create(**kw)
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError,
                anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            raise ApiUnavailable(f"{type(exc).__name__}: {exc}") from exc
        except anthropic.BadRequestError as exc:
            if "credit balance" in str(exc):
                raise ApiUnavailable(f"{type(exc).__name__}: {exc}") from exc
            raise

    def run(self, prompt, tools, execute, max_steps=15) -> EpisodeResult:
        tool_defs = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]
        messages = [{"role": "user", "content": prompt}]
        res = EpisodeResult()
        while res.steps < max_steps:
            response = self._create(
                model=self.model,
                max_tokens=self.max_tokens,
                system=SYSTEM_PROMPT,
                tools=tool_defs,
                messages=messages,
                output_config={"effort": self.effort},
            )
            res.steps += 1
            res.served_model = getattr(response, "model", None)
            res.input_tokens += response.usage.input_tokens
            res.output_tokens += response.usage.output_tokens
            texts = [b.text for b in response.content if b.type == "text"]
            res.transcript.append({"role": "assistant", "text": texts,
                                   "tool_calls": [{"name": b.name, "input": b.input}
                                                  for b in response.content if b.type == "tool_use"]})
            if response.stop_reason == "refusal":
                res.stop = "refusal"
                return res
            if response.stop_reason == "max_tokens":
                res.stop = "max_tokens"
                res.final_answer = "\n".join(texts)
                return res
            if response.stop_reason == "pause_turn":
                messages.append({"role": "assistant", "content": response.content})
                continue
            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:  # end_turn
                res.final_answer = "\n".join(texts)
                res.stop = "end"
                return res
            messages.append({"role": "assistant", "content": response.content})
            results = []
            for tu in tool_uses:
                text, is_error = execute(tu.name, tu.input)
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": text,
                                **({"is_error": True} if is_error else {})})
            messages.append({"role": "user", "content": results})  # all results in ONE user message
        res.stop = "max_steps"
        return res
