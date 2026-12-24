"""Back-end for any OpenAI-compatible Chat Completions endpoint.

Used for hosted models with such an endpoint (e.g. Gemini,
base_url=https://generativelanguage.googleapis.com/v1beta/openai/) and for
open-weight models served by Ollama (http://localhost:11434/v1) or vLLM.
Requires `pip install openai`. Credentials: GEMINI_API_KEY for the Gemini
endpoint (falls back to OPENAI_API_KEY), OPENAI_API_KEY for all others
(any string for Ollama).

Transient API failures (429, 5xx, network) are retried here and logged in
`api_retries`. If they persist, ApiUnavailable is raised, so that an exhausted
quota is never mistaken for a failure of the model.
"""
from __future__ import annotations

import json
import os
import random
import re
import time

from .base import SYSTEM_PROMPT, ApiUnavailable, EpisodeResult, Provider

GEMINI_HOST = "generativelanguage.googleapis.com"


def resolve_api_key(base_url: str | None) -> str:
    """The Gemini key is only ever sent to the Gemini host."""
    if base_url and GEMINI_HOST in base_url:
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise SystemExit("Set GEMINI_API_KEY to use the Gemini endpoint")
        return key
    return os.environ.get("OPENAI_API_KEY", "not-needed")


def error_text(exc) -> str:
    """Full error text. Gemini wraps the error in a list, which the SDK drops from str(exc)."""
    return f"{exc} {getattr(getattr(exc, 'response', None), 'text', '')}".strip()


def suggested_delay(exc) -> float | None:
    """Seconds the server asks us to wait (Retry-After header or Gemini's retryDelay)."""
    header = getattr(getattr(exc, "response", None), "headers", {}).get("retry-after")
    try:
        return float(header)
    except (TypeError, ValueError):
        m = re.search(r"retryDelay\W+([\d.]+)s", error_text(exc))
        return float(m.group(1)) if m else None


class OpenAICompatProvider(Provider):
    name = "openai-compat"

    def __init__(self, model: str, base_url: str | None = None, temperature: float = 0.0,
                 reasoning_effort: str | None = None, max_retries: int = 6):
        from openai import OpenAI

        base_url = base_url or os.environ.get("OPENAI_BASE_URL")
        self.client = OpenAI(base_url=base_url, api_key=resolve_api_key(base_url), max_retries=0, timeout=180)
        self.model, self.temperature = model, temperature
        self.reasoning_effort, self.max_retries = reasoning_effort, max_retries

    def _create(self, res: EpisodeResult, **kw):
        import openai

        for attempt in range(self.max_retries + 1):
            try:
                return self.client.chat.completions.create(**kw)
            except (openai.APIConnectionError, openai.RateLimitError, openai.InternalServerError) as exc:
                daily = isinstance(exc, openai.RateLimitError) and "PerDay" in error_text(exc)
                if daily or attempt == self.max_retries:
                    raise ApiUnavailable(f"{type(exc).__name__}: {error_text(exc)}") from exc
                wait = max(suggested_delay(exc) or 0, min(60, 2 ** (attempt + 1))) + random.uniform(0, 2)
                res.api_retries += 1
                res.api_wait_s += wait
                time.sleep(wait)

    def run(self, prompt, tools, execute, max_steps=15) -> EpisodeResult:
        tool_defs = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                       "parameters": t.input_schema}} for t in tools]
        messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}]
        extra = {"reasoning_effort": self.reasoning_effort} if self.reasoning_effort else {}
        res = EpisodeResult()
        while res.steps < max_steps:
            resp = self._create(res, model=self.model, messages=messages, tools=tool_defs,
                                temperature=self.temperature, **extra)
            res.steps += 1
            res.served_model = resp.model
            if resp.usage:
                prompt_tok, completion_tok = resp.usage.prompt_tokens or 0, resp.usage.completion_tokens or 0
                res.input_tokens += prompt_tok
                # Some endpoints leave thinking tokens out of completion_tokens but count them in the total.
                res.output_tokens += max(completion_tok, (resp.usage.total_tokens or 0) - prompt_tok)
                details = resp.usage.prompt_tokens_details
                res.cached_tokens += (details.cached_tokens or 0) if details else 0
            choice = resp.choices[0] if resp.choices else None
            msg = choice.message if choice else None
            if msg is None:  # e.g. Gemini's MALFORMED_FUNCTION_CALL: the model produced no usable turn
                res.stop = "no_message"
                res.error = f"finish_reason={choice.finish_reason if choice else None}"
                return res
            calls = msg.tool_calls or []
            res.transcript.append({"role": "assistant", "text": [msg.content or ""],
                                   "tool_calls": [{"name": c.function.name, "input": c.function.arguments}
                                                  for c in calls]})
            if not calls:
                res.final_answer = msg.content or ""
                res.stop = "max_tokens" if choice.finish_reason == "length" else "end"
                if res.stop == "end" and choice.finish_reason != "stop":
                    res.error = f"finish_reason={choice.finish_reason}"
                return res
            # model_dump keeps provider-specific extra fields. Gemini 3 needs them: it rejects a tool result
            # whose assistant turn has lost its thought signature.
            messages.append(msg.model_dump(exclude_none=True))
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                    text = execute(c.function.name, args)[0] if isinstance(args, dict) else \
                        "ERROR: tool arguments must be a JSON object."
                except json.JSONDecodeError:
                    text = "ERROR: tool arguments were not valid JSON."
                messages.append({"role": "tool", "tool_call_id": c.id, "content": text})
        res.stop = "max_steps"
        return res
